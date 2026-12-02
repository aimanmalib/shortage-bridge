"""Judge-day kit (J8): config/judge_day.toml -> one self-contained HTML page, in Malay and English, for the live session.

    .venv/bin/python -m scripts.judge_day_kit            # writes the page named in config/judge_day.toml
    .venv/bin/python -m scripts.judge_day_kit --out x.html

Every word on the page comes from config/judge_day.toml; colours, type and fonts from the viewer's stylesheet, as in the
submission kit. No network; the page loads nothing from outside itself.
"""
from __future__ import annotations

import base64
import html
import json
import math
import re
import tomllib
from pathlib import Path

from scripts.submission_kit import ROOT, cli, source_note, token_css

CONFIG = ROOT / "config" / "judge_day.toml"
e = html.escape


def load_config(path: Path = CONFIG) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def speaking_seconds(text: str, wpm: int) -> int:
    """Seconds to read `text` aloud at `wpm`, rounded up to the next 5."""
    words = len(re.findall(r"\S+", text))
    return int(math.ceil(words * 60 / wpm / 5) * 5)


STYLE = """
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:400 var(--body)/1.55 var(--font)}
main{max-width:46rem;margin:0 auto;padding:calc(var(--u)*4) calc(var(--u)*2.5) var(--section);min-width:0}
header{display:flex;flex-wrap:wrap;align-items:center;gap:calc(var(--u)*1.5);padding-bottom:calc(var(--u)*3);border-bottom:1px solid var(--line)}
header svg{width:44px;height:44px;flex:none}
h1{margin:0;flex:1 1 auto;font-size:var(--h2);font-weight:750;letter-spacing:-.02em;line-height:1.05}
.switch{display:flex;gap:4px;padding:4px;border:1px solid var(--line);border-radius:999px}
.switch button{min-width:44px;min-height:44px;padding:0 calc(var(--u)*1.5);border:0;border-radius:999px;background:none;color:var(--ink);font:700 .95rem/1 var(--font);cursor:pointer}
.switch button[aria-pressed="true"]{background:var(--ink);color:var(--bg)}
h2{margin:calc(var(--u)*7) 0 calc(var(--u)*2);font-size:var(--h3);font-weight:700;letter-spacing:-.01em;line-height:1.2}
p{margin:calc(var(--u)*1.5) 0}
.lead{margin-top:calc(var(--u)*3);max-width:62ch}
.note{color:var(--muted)}
ol{margin:0;padding-left:1.5em}ol li{margin:calc(var(--u)*1.25) 0;padding-left:.25em}
.script{margin:calc(var(--u)*2) 0 0;padding:calc(var(--u)*3);border:2px solid var(--accent);border-radius:var(--radius);background:var(--panel)}
.script p{margin:0 0 1em;font-size:clamp(1.2rem,1.05rem + .7vw,1.45rem);line-height:1.5;max-width:58ch}
.script p:last-of-type{margin-bottom:0}
.meta{display:block;margin-top:calc(var(--u)*2);font:400 var(--small)/1.4 var(--mono);color:var(--muted)}
.cmd{display:flex;flex-wrap:wrap;align-items:center;gap:var(--u);margin:var(--u) 0 calc(var(--u)*1.5)}
.cmd code{flex:1 1 16rem;min-width:0;max-width:100%;padding:calc(var(--u)*1.25) calc(var(--u)*1.5);border-radius:var(--radius-sm);background:var(--ink);color:var(--bg);font:500 .95rem/1.4 var(--mono);overflow-wrap:anywhere}
.cmd button{min-height:44px;padding:0 calc(var(--u)*2.5);border:0;border-radius:var(--radius-sm);background:var(--accent);color:var(--on-accent);font:700 1rem/1 var(--font);cursor:pointer}
.cmd button[data-done]{background:var(--ink);color:var(--bg)}
.cmd.second button{background:none;color:var(--ink);box-shadow:inset 0 0 0 2px var(--ink)}
a{color:inherit;text-underline-offset:.2em;overflow-wrap:anywhere}
.link{display:inline-flex;align-items:center;min-height:44px}
figure{margin:calc(var(--u)*3) 0 0}
figure img{display:block;width:100%;max-width:100%;height:auto;border:1px solid var(--line);border-radius:var(--radius)}
figcaption{margin-top:var(--u);color:var(--muted);font-size:.95rem}
details{border-top:1px solid var(--line)}
details:last-of-type{border-bottom:1px solid var(--line)}
summary{display:flex;align-items:center;justify-content:space-between;gap:var(--u);min-height:52px;padding:var(--u) 0;font-weight:700;cursor:pointer;list-style:none}
summary::-webkit-details-marker{display:none}
summary svg{flex:none;width:20px;height:20px;transition:transform .2s cubic-bezier(.16,1,.3,1)}
details[open] summary svg{transform:rotate(45deg)}
details .say{margin:0 0 calc(var(--u)*1.5);max-width:62ch}
details .ms{margin:0 0 calc(var(--u)*2.5);padding:calc(var(--u)*1.25) calc(var(--u)*1.5);border-radius:var(--radius-sm);background:var(--soft);max-width:62ch}
ul.files{list-style:none;margin:0;padding:0}ul.files li{margin:var(--u) 0}
.count{font:400 var(--small)/1.4 var(--mono);color:var(--muted)}
:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
footer{margin-top:calc(var(--u)*7);color:var(--muted);font:400 var(--small)/1.5 var(--mono);overflow-wrap:anywhere}
html[data-lang="ms"] [data-l="en"],html[data-lang="en"] [data-l="ms"]{display:none}
@media (prefers-reduced-motion:reduce){summary svg{transition:none}}
"""

SCRIPT = """
var root=document.documentElement;
document.querySelectorAll('.switch button').forEach(function(b){b.addEventListener('click',function(){
root.dataset.lang=b.dataset.set;root.lang=b.dataset.set;
document.querySelectorAll('.switch button').forEach(function(o){o.setAttribute('aria-pressed',o===b?'true':'false');});
try{localStorage.setItem('kit-lang',b.dataset.set);}catch(err){}});});
try{var s=localStorage.getItem('kit-lang');if(s){var t=document.querySelector('.switch button[data-set="'+s+'"]');if(t)t.click();}}catch(err){}
document.querySelectorAll('button[data-copy]').forEach(function(b){b.addEventListener('click',function(){
var text=b.dataset.copy,L=LABELS[root.dataset.lang],done=function(){b.textContent=L.copied;b.setAttribute('data-done','');},
fail=function(){b.textContent=L.copy_failed;};
if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(text).then(done,fail);}
else{var a=document.createElement('textarea');a.value=text;document.body.appendChild(a);a.select();
try{document.execCommand('copy')?done():fail();}catch(err){fail();}a.remove();}});});
"""

PLUS = ('<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3v14M3 10h14" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" fill="none"/></svg>')


def both(cfg: dict, render) -> str:
    """One block per language; CSS shows the one picked in the switch."""
    return "".join(render(cfg[lang], lang) for lang in cfg["langs"])


def cmd(t: dict, command: str, second: bool = False) -> str:
    return (f'<div class="cmd{" second" if second else ""}"><code>{e(command)}</code>'
            f'<button type="button" data-copy="{e(command)}">{e(t["copy"])}</button></div>')


def render(cfg: dict, css: str, logo_svg: str, image: bytes, note: str) -> str:
    first = cfg["lang"]
    secs = speaking_seconds(cfg["opening"], cfg["words_per_minute"])
    nwords = len(re.findall(r"\S+", cfg["opening"]))
    opening = "".join(f"<p>{e(p)}</p>" for p in cfg["opening"].split("\n\n"))
    img = base64.b64encode(image).decode()
    width, height = int.from_bytes(image[16:20], "big"), int.from_bytes(image[20:24], "big")

    def lead(t, lang):
        return f'<div data-l="{lang}"><p class="lead">{e(t["lead"])}</p><h2>{e(t["timeline_heading"])}</h2><ol>' + "".join(
            f"<li>{e(s)}</li>" for s in t["timeline"]) + "</ol></div>"

    def opening_head(t, lang):
        return (f'<div data-l="{lang}"><h2 id="opening-{lang}">{e(t["opening_heading"])}</h2>'
                f'<p class="note">{e(t["opening_note"])}</p></div>')

    def opening_meta(t, lang):
        return (f'<span class="meta" data-l="{lang}">{nwords} {e(t["words"])} · {e(t["minutes_label"])} {secs} '
                f'{e(t["seconds"])}</span>')

    def command(t, lang):
        acts = "".join(f"<li>{e(a)}</li>" for a in t["acts"])
        return (f'<div data-l="{lang}"><h2>{e(t["command_heading"])}</h2><p>{e(t["command_note"])}</p>'
                f'{cmd(t, cfg["check_command"], second=True)}{cmd(t, cfg["command"])}<ol>{acts}</ol>'
                f'<p class="note">{e(t["no_key_note"])}</p></div>')

    def share(t, lang):
        return f'<div data-l="{lang}"><h2>{e(t["share_heading"])}</h2><ol>' + "".join(
            f"<li>{e(s)}</li>" for s in t["share"]) + "</ol></div>"

    def fallback(t, lang):
        replay, viewer, video, reset = t["fallback"]
        url = cfg["viewer_url"]
        return (f'<div data-l="{lang}"><h2>{e(t["fallback_heading"])}</h2><ol>'
                f'<li>{e(replay)}{cmd(t, cfg["replay_command"])}</li>'
                f'<li>{e(viewer)} <a class="link" href="{e(url)}">{e(url)}</a></li>'
                f'<li>{e(video)} <a class="link" href="{e(cfg["video_file"])}">{e(cfg["video_file"])}</a></li>'
                f'<li>{e(reset)}{cmd(t, cfg["reset_command"], second=True)}</li></ol>'
                f'<figure><img src="data:image/png;base64,{img}" width="{width}" height="{height}" alt="{e(t["screenshot_alt"])}">'
                f'<figcaption>{e(t["screenshot_caption"])}</figcaption></figure></div>')

    def faq(t, lang):
        items = "".join(
            f'<details><summary><span>{e(f["q"])}</span>{PLUS}</summary><p class="say">{e(f["say"])}</p>'
            + (f'<p class="ms"><strong>{e(t["meaning"])}:</strong> {e(f["ms"])}</p>' if lang == "ms" else "")
            + "</details>" for f in cfg["faq"])
        return f'<div data-l="{lang}"><h2>{e(t["faq_heading"])}</h2><p class="note">{e(t["faq_note"])}</p>{items}</div>'

    def files(t, lang):
        rows = "".join(f'<li><a class="link" href="{e(cfg[key])}">{e(label)}</a> <span class="count">{e(cfg[key])}</span></li>'
                       for label, key in t["files"])
        return f'<div data-l="{lang}"><h2>{e(t["files_heading"])}</h2><ul class="files">{rows}</ul></div>'

    def heading(t, lang):
        return f'<span data-l="{lang}">{e(t["heading"])}</span>'

    def foot(t, lang):
        return f'<span data-l="{lang}">{e(t["generated"])} {e(note)}</span>'

    switch = "".join(
        f'<button type="button" data-set="{lang}" lang="{lang}" aria-pressed="{"true" if lang == first else "false"}">'
        f'{e(lang.upper())}</button>' for lang in cfg["langs"])
    labels = json.dumps({lang: {k: cfg[lang][k] for k in ("copied", "copy_failed")} for lang in cfg["langs"]},
                        ensure_ascii=False)
    t0 = cfg[first]
    return (
        f'<!doctype html><html lang="{e(first)}" data-lang="{e(first)}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
        f'<title>{e(t0["title"])}</title><style>{css}{STYLE}</style></head><body><main>'
        f'<header>{logo_svg}<h1>{both(cfg, heading)}</h1>'
        f'<div class="switch" role="group" aria-label="{e(t0["switch_label"])}">{switch}</div></header>'
        f'{both(cfg, lead)}{both(cfg, opening_head)}'
        f'<div class="script" lang="en">{opening}{both(cfg, opening_meta)}</div>'
        f'{both(cfg, command)}{both(cfg, share)}{both(cfg, fallback)}{both(cfg, faq)}{both(cfg, files)}'
        f'<footer>{both(cfg, foot)}</footer>'
        f'</main><script>var LABELS={labels};{SCRIPT}</script></body></html>\n')


def build(cfg: dict) -> str:
    css_path = ROOT / cfg["tokens_css"]
    return render(cfg, token_css(css_path.read_text(encoding="utf-8"), css_path.parent),
                  (ROOT / cfg["logo"]).read_text(encoding="utf-8").strip(), (ROOT / cfg["screenshot"]).read_bytes(),
                  source_note("config/judge_day.toml"))


def main(argv: list[str] | None = None) -> int:
    return cli(argv, __doc__.splitlines()[0], load_config(), build)


if __name__ == "__main__":
    raise SystemExit(main())
