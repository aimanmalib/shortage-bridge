"""Capture the real pictures the video shows (PRD §10: real product, no mock-ups).

    ~/ops/autopilot/bin/ujian-pelayar.sh python3 video/tangkap.py   → video/assets/<scene>.png

Two kinds of scene:
- VIEWER: a region of the recorded-run viewer (viewer/, served locally on config/viewer.toml [server]).
- TERMINAL: text read at run time from files in this repo (a recorded trace, the live-update log, endpoints.toml,
  eval/results.md, the dry-run output of scripts/build_servers.py), set in the viewer's mono font and colours.
  Nothing in a terminal scene is typed here; each one names the file or command its lines come from.
The lists below are the only place to change what the video shows.
"""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from viewer_shots import serve  # noqa: E402  (same local server the viewer checks use)

V = ROOT / "video"
OUT = V / "assets"
WORK = V / "work" / "term"

# scene id → (viewer hash, CSS selector of the region to frame, evidence chip to click first or "")
# Clicking a chip lights the tool call it cites, so the scene shows an answer number next to the call it came from.
VIEWER = {
    "buka": ("", ".hero", ""),
    "q1": ("#run=Q1-1", ".timeline-col", ""),  # the still behind the q1 scene's terminal recording (video/rakam.py)
    "jawab": ("#run=Q1-1", "#trace", ".answer-col .cite"),
    "q3": ("#run=Q3-1", "#trace", ".answer-col .cite"),
    "selepas": ("", "#update", ""),
    "angka": ("", "#numbers", ""),
}
FINAL_PREFIX = "final-"
LIVE_LOG_GLOB = "live-update-2*.log"  # the default update only; others log to live-update-<name>-<time>.log
PANE_LINES = 22
TERM_W = 1160  # CSS width of a terminal page: narrower than the film frame, so its text is shown larger
# The sticky header would sit over every region screenshot; it is hidden for the captures only.
HIDE = "header.top { visibility: hidden !important; } .skip { display: none !important; }"  # lines of a tool output shown in one pane


def css_tokens() -> dict[str, str]:
    css = (ROOT / "viewer" / "viewer.css").read_text(encoding="utf-8")
    root = css.split("@media", 1)[0]
    return dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{3,8})", root))


def newest(pattern: str) -> Path:
    found = sorted((ROOT / "runs").glob(pattern))
    if not found:
        raise SystemExit(f"no runs/{pattern}")
    return found[-1]


def trace_output(trace: Path, tool: str) -> tuple[dict, str]:
    for line in trace.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("event") == "tool_call" and row.get("name") == tool:
            return row["input"], row["output"]
    raise SystemExit(f"{tool} not in {trace}")


def marks() -> list[str]:
    """Strings the terminal scenes highlight (video/filem.json "sorot"): the two part numbers and the two units."""
    return json.loads((V / "filem.json").read_text(encoding="utf-8")).get("sorot", [])


def lit(line: str) -> str:
    out = html.escape(line)
    for m in marks():
        out = out.replace(html.escape(m), f"<mark>{html.escape(m)}</mark>")
    return out


def pane(title: str, lines: list[str], kind: str = "") -> str:
    body = "\n".join(lit(x) for x in lines)
    return f'<section class="pane {kind}"><h2>{html.escape(title)}</h2><pre>{body}</pre></section>'


def terminal_scenes() -> dict[str, str]:
    """scene id → inner HTML of a terminal page; every line is read from a repo file or command."""
    q1 = sorted(newest(FINAL_PREFIX + "*").glob("ask-Q1-*.jsonl"))[0]
    a_in, a_out = trace_output(q1, "A__get_part_with_stock")
    b_in, b_out = trace_output(q1, "B__get_item_stock")
    rel = q1.relative_to(ROOT)
    masalah = (pane(f"plant A · ERP · part {a_in['part_no']}", a_out.splitlines()[:PANE_LINES], "a")
               + pane(f"plant B · inventory · item {b_in['code']}", b_out.splitlines()[:PANE_LINES], "b")
               + f'<p class="src">recorded tool results, {rel}</p>')

    env = dict(os.environ, SYNAPSE_TELEMETRY="0")
    node = Path.home() / ".nvm/versions/node/v22.23.5/bin"
    env["PATH"] = f"{node}:{env.get('PATH', '')}"
    dry = subprocess.run([sys.executable, "scripts/build_servers.py", "--dry-run"], cwd=ROOT, env=env,
                         capture_output=True, text=True, check=True).stdout.splitlines()
    tools = []
    for label in ("A", "B"):
        t = json.loads((ROOT / "runs" / f"tools-{label}.json").read_text(encoding="utf-8"))
        names = [x["name"] if isinstance(x, dict) else x for x in t["tools"]]
        tools.append(pane(f"plant {label} · tools/list · {t['tool_count']} tools", names, label.lower()))
    synapse = (pane("$ python scripts/build_servers.py --dry-run", dry, "cmd")
               + "".join(tools) + '<p class="src">runs/tools-A.json, runs/tools-B.json</p>')

    ep = tomllib.loads((ROOT / "config" / "endpoints.toml").read_text(encoding="utf-8"))
    selamat = "".join(pane(f"{key} · not_exposed", ep[key]["not_exposed"], "bad") for key in ("plant_a_erp", "plant_b_inventory"))
    selamat += '<p class="src">config/endpoints.toml: these routes are never passed to synapse build, so no tool exists for them</p>'

    log = newest(LIVE_LOG_GLOB)
    keep = [x for x in log.read_text(encoding="utf-8").splitlines()
            if x.startswith(("== ", "plant ", "server ", "runs/tools-B-after", "Q4:", "ask-Q4"))
            and not x.startswith("== before")]
    kemaskini = pane("$ bash demo/live_update.sh", keep, "cmd") + f'<p class="src">{log.relative_to(ROOT)}</p>'

    results = (ROOT / "eval" / "results.md").read_text(encoding="utf-8")
    abl = results.split("## Ablation", 1)[1].split("## Cost", 1)[0]
    rows = [x for x in abl.splitlines() if x.startswith("|") and "---" not in x]
    ablasi = _table(rows[:3]) + '<p class="src">eval/results.md, generated by eval/report.py</p>'
    return {"masalah": masalah, "synapse": synapse, "selamat": selamat, "kemaskini": kemaskini, "ablasi": ablasi}


def _table(rows: list[str]) -> str:
    cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
    head = "".join(f"<th>{html.escape(c)}</th>" for c in cells[0])
    body = "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in cells[1:])
    return f'<section class="pane cmd"><h2>Ablation: selected endpoints against all endpoints</h2><table><tr>{head}</tr>{body}</table></section>'


def page(inner: str, tok: dict[str, str]) -> str:
    fonts = (ROOT / "viewer" / "assets" / "fonts").as_uri()
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><style>
@font-face {{ font-family: "Geist Mono"; src: url("{fonts}/geist-mono-latin.woff2") format("woff2"); font-weight: 100 900; }}
@font-face {{ font-family: "Figtree"; src: url("{fonts}/figtree-latin.woff2") format("woff2"); font-weight: 300 900; }}
body {{ margin: 0; background: {tok['ink']}; color: #fafafa; font: 400 20px/1.5 "Geist Mono", monospace; }}
#t {{ display: flex; flex-wrap: wrap; gap: 24px; padding: 28px; width: {TERM_W}px; box-sizing: border-box; }}
.pane {{ flex: 1 1 460px; min-width: 0; border: 1px solid #3a3e3e; border-radius: 12px; padding: 18px 22px; }}
.pane h2 {{ margin: 0 0 12px; font: 600 21px/1.3 "Figtree", sans-serif; color: #fafafa; }}
.pane pre {{ margin: 0; white-space: pre-wrap; font: inherit; color: #d9d6cf; }}
.pane.a h2::before, .pane.b h2::before {{ content: ""; display: inline-block; width: 14px; height: 14px; border-radius: 50%; margin-right: 10px; }}
.pane.a h2::before {{ background: {tok['a-fill']}; }} .pane.b h2::before {{ background: {tok['b-fill']}; }}
.pane.cmd {{ flex-basis: 100%; }} .pane.cmd h2 {{ font-family: "Geist Mono", monospace; color: {tok['accent']}; }}
.pane.bad pre {{ color: #ff9b85; text-decoration: line-through; text-decoration-thickness: 2px; }}
mark {{ background: {tok['accent']}; color: #0b1010; border-radius: 4px; padding: 0 4px; font-weight: 700; }}
.src {{ flex-basis: 100%; margin: 0; font-size: 16px; color: #a19d95; }}
table {{ border-collapse: collapse; width: 100%; }} th, td {{ text-align: left; padding: 10px 14px; border-bottom: 1px solid #3a3e3e; }}
th {{ color: #a19d95; font-weight: 500; }}
</style></head><body><div id="t">{inner}</div></body></html>"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    tok = css_tokens()
    cfg = tomllib.loads((ROOT / "config" / "viewer.toml").read_text(encoding="utf-8"))["server"]
    httpd = serve(cfg["host"], int(cfg["port"]))
    url = f"http://{cfg['host']}:{cfg['port']}/?lang=en"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": 1600, "height": 900}, device_scale_factor=2)
            pg.emulate_media(color_scheme="light", reduced_motion="reduce")
            for scene, (hash_, sel, chip) in VIEWER.items():
                pg.goto("about:blank")
                pg.goto(url + hash_, wait_until="networkidle")
                pg.wait_for_selector("#timeline .call", timeout=15000)
                pg.add_style_tag(content=HIDE)
                if chip:
                    pg.locator(chip).first.click()
                pg.wait_for_timeout(600)
                el = pg.locator(sel).first
                el.scroll_into_view_if_needed()
                el.screenshot(path=str(OUT / f"{scene}.png"))
                print(scene, "viewer", sel)
            for scene, inner in terminal_scenes().items():
                f = WORK / f"{scene}.html"
                f.write_text(page(inner, tok), encoding="utf-8")
                pg.goto(f.as_uri(), wait_until="load")
                pg.evaluate("document.fonts.ready")
                pg.locator("#t").screenshot(path=str(OUT / f"{scene}.png"))
                print(scene, "terminal")
            b.close()
    finally:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
