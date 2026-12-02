"""Submission kit (P13, J9): the official form's fields -> one self-contained HTML page with a copy button per field.

The fields are the `[[form]]` tables of the config, in the form's order (J9: the form is a Google Form that takes links
only). Without them, the kit falls back to the level-2 sections of docs/submission.md. A field marked `private` (phone,
email) has no value here and no copy button: the author's pre-filled form link holds it, never the repository.

    .venv/bin/python -m scripts.submission_kit            # writes the page named in config/submission_kit.toml
    .venv/bin/python -m scripts.submission_kit --out x.html

Settings and every word on the page: config/submission_kit.toml. Colours, type and fonts: the viewer's stylesheet, so
the kit and the viewer never drift apart. No network; the page loads nothing from outside itself.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "submission_kit.toml"
COMMENT = re.compile(r"<!--.*?-->", re.S)
FONT_URL = re.compile(r'url\("([^"]+\.woff2)"\)')


def load_config(path: Path = CONFIG) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def sections(markdown: str, skip: list[str]) -> list[dict]:
    """Split on level-2 headings ('## Name'); level-3 headings stay inside their field. Comments are dropped."""
    out, name, body = [], None, []
    for line in markdown.splitlines():
        m = re.match(r"^(#{1,2}) (.+)$", line)
        if m:
            if name is not None:
                out.append({"name": name, "text": "\n".join(body)})
            name, body = m.group(2).strip(), []
            continue
        body.append(line)
    if name is not None:
        out.append({"name": name, "text": "\n".join(body)})
    fields = []
    for s in out:
        text = unwrap(COMMENT.sub("", s["text"]).strip())
        text = re.sub(r"\n{3,}", "\n\n", text)
        if s["name"] in skip or not text:
            continue
        fields.append({"name": s["name"], "text": text})
    return fields


def form_fields(cfg: dict) -> list[dict]:
    """The `[[form]]` tables as kit fields, in order. `private` fields carry no text at all."""
    return [{"name": f["label"], "text": "" if f.get("private") else str(f["value"]).strip(),
             "private": bool(f.get("private")), "required": bool(f.get("required"))} for f in cfg.get("form", [])]


def unwrap(text: str) -> str:
    """Join the hard-wrapped lines of each paragraph or list item, so a pasted field has no line breaks mid-sentence."""
    out: list[str] = []
    for line in text.splitlines():
        starts = not line.strip() or re.match(r"^\s*(?:[-*] |#{1,6} |\d+\. )", line)
        if out and out[-1].strip() and not starts and not out[-1].startswith("#"):
            out[-1] = out[-1].rstrip() + " " + line.strip()
        else:
            out.append(line.rstrip())
    return "\n".join(out)


def slots(text: str, pattern: str) -> list[str]:
    return sorted(set(re.findall(pattern, text)))


def token_css(css: str, base: Path) -> str:
    """The stylesheet's head (font faces and the :root token blocks), with fonts inlined as data URIs."""
    head = css.split("*, *::before", 1)[0]

    def inline(m: re.Match) -> str:
        data = base64.b64encode((base / m.group(1)).read_bytes()).decode()
        return f'url("data:font/woff2;base64,{data}")'

    return FONT_URL.sub(inline, head)


STYLE = """
*,*::before,*::after{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:400 var(--body)/1.55 var(--font)}
main{max-width:48rem;margin:0 auto;padding:calc(var(--u)*4) calc(var(--u)*2.5) var(--section);min-width:0}
header{display:flex;align-items:center;gap:calc(var(--u)*1.5);padding-bottom:calc(var(--u)*3);border-bottom:1px solid var(--line)}
header svg{width:44px;height:44px;flex:none}
h1{margin:0;font-size:var(--h2);font-weight:750;letter-spacing:-.02em;line-height:1.05}
h2{margin:calc(var(--u)*6) 0 calc(var(--u)*2);font-size:var(--h3);font-weight:700;letter-spacing:-.01em}
.lead{margin:calc(var(--u)*3) 0 0;max-width:62ch}
ol{margin:0;padding-left:1.4em}ol li{margin:var(--u) 0;padding-left:.2em}
.field{border:1px solid var(--line);border-radius:var(--radius);background:var(--panel);padding:calc(var(--u)*2);margin:calc(var(--u)*2) 0;min-width:0}
.field.open{border-color:var(--accent)}
.row{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:var(--u)}
.row h3{margin:0;font-size:1.05rem;font-weight:700;min-width:0;max-width:100%}
.count{font:400 var(--small)/1.4 var(--mono);color:var(--muted)}
.slot{margin:var(--u) 0 0;padding:calc(var(--u)*.5) var(--u);border-radius:var(--radius-sm);background:var(--soft);font-size:.95rem}
textarea{display:block;width:100%;max-width:100%;margin-top:calc(var(--u)*1.5);padding:calc(var(--u)*1.25);border:1px solid var(--line);border-radius:var(--radius-sm);background:var(--bg);color:var(--ink);font:400 .9rem/1.5 var(--mono);resize:vertical}
button{margin-top:calc(var(--u)*1.25);min-height:44px;padding:0 calc(var(--u)*2.5);border:0;border-radius:var(--radius-sm);background:var(--accent);color:var(--on-accent);font:700 1rem/1 var(--font);cursor:pointer}
button[data-done]{background:var(--ink);color:var(--bg)}
:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
ul.files{list-style:none;margin:0;padding:0}ul.files li{margin:var(--u) 0;overflow-wrap:anywhere}
a{color:inherit;text-underline-offset:.2em}
footer{margin-top:calc(var(--u)*6);color:var(--muted);font:400 var(--small)/1.5 var(--mono);overflow-wrap:anywhere}
"""

SCRIPT = """
document.querySelectorAll('button[data-copy]').forEach(function(b){b.addEventListener('click',function(){
var t=document.getElementById(b.dataset.copy),done=function(){b.textContent=L.copied;b.setAttribute('data-done','');},
fail=function(){t.focus();t.select();b.textContent=L.copy_failed;};
if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(t.value).then(done,fail);}
else{t.focus();t.select();try{document.execCommand('copy')?done():fail();}catch(e){fail();}}});});
"""


def render(cfg: dict, markdown: str, css: str, logo_svg: str, source_note: str) -> str:
    t = cfg[cfg["lang"]]
    e = html.escape
    fields = form_fields(cfg) or sections(markdown, cfg.get("skip_sections", []))
    parts = []
    for i, f in enumerate(fields):
        name = e(f["name"]) + (f' <span class="count">{e(t["required"])}</span>' if f.get("required") else "")
        if f.get("private"):
            parts.append(f'<section class="field"><div class="row"><h3>{name}</h3></div>'
                         f'<p class="slot">{e(t["private_note"])}</p></section>')
            continue
        need = slots(f["text"], cfg["slot_pattern"])
        words = len(re.findall(r"\S+", f["text"]))
        note = (f'<p class="slot">{e(t["slot_note"])} {e(", ".join("<<%s>>" % s for s in need))}</p>' if need else "")
        rows = min(18, max(2, f["text"].count("\n") + 2))
        parts.append(
            f'<section class="field{" open" if need else ""}"><div class="row"><h3 id="f{i}-h">{name}</h3>'
            f'<span class="count">{len(f["text"])} {e(t["chars"])} · {words} {e(t["words"])}</span></div>{note}'
            f'<textarea id="f{i}" rows="{rows}" readonly aria-labelledby="f{i}-h">{e(f["text"])}</textarea>'
            f'<button type="button" data-copy="f{i}">{e(t["copy"])}</button></section>')
    steps = "".join(f"<li>{e(s)}</li>" for s in t["steps"])
    files = "".join(f'<li><a href="{e(name)}">{e(label)}</a> <span class="count">{e(name)}</span></li>'
                    for label, name in t["files"])
    labels = json.dumps({k: t[k] for k in ("copied", "copy_failed")}, ensure_ascii=False)
    return (
        f'<!doctype html><html lang="{e(cfg["lang"])}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
        f'<title>{e(t["title"])}</title><style>{css}{STYLE}</style></head><body><main>'
        f'<header>{logo_svg}<h1>{e(t["heading"])}</h1></header><p class="lead">{e(t["lead"])}</p>'
        f'<h2>{e(t["steps_heading"])}</h2><ol>{steps}</ol>'
        f'<h2>{e(t["fields_heading"])}</h2>{"".join(parts)}'
        f'<h2>{e(t["files_heading"])}</h2><ul class="files">{files}</ul>'
        f'<footer>{e(t["generated"])} {e(source_note)}</footer>'
        f'</main><script>var L={labels};{SCRIPT}</script></body></html>\n')


def source_note(rel: str) -> str:
    try:
        sha = subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%h", "--", rel],
                             capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        sha = ""
    digest = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()[:12]
    return f"{rel} · sha256 {digest}" + (f" · commit {sha}" if sha else "")


def build(cfg: dict) -> str:
    css_path = ROOT / cfg["tokens_css"]
    origin = str(CONFIG.relative_to(ROOT)) if cfg.get("form") else cfg["source"]
    return render(cfg, (ROOT / cfg["source"]).read_text(encoding="utf-8"),
                  token_css(css_path.read_text(encoding="utf-8"), css_path.parent),
                  (ROOT / cfg["logo"]).read_text(encoding="utf-8").strip(), source_note(origin))


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".kit-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def cli(argv: list[str] | None, description: str, cfg: dict, build_page) -> int:
    """Shared by the kits: build the page from `cfg` and write it to `--out` or the config's `out`."""
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--out", help="output file (default: config out)")
    a = p.parse_args(argv)
    out = Path(os.path.expanduser(a.out or cfg["out"]))
    page = build_page(cfg)
    write_atomic(out, page)
    print(f"{out} {len(page.encode())} bytes, sha256 {hashlib.sha256(page.encode()).hexdigest()[:12]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    return cli(argv, __doc__.splitlines()[0], load_config(), build)


if __name__ == "__main__":
    raise SystemExit(main())
