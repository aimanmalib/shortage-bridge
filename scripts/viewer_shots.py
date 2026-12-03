"""Render the viewer in real browsers: overflow, console errors, language switch, screenshots, og.png.

Run through the shared browser queue on the build host:
  ~/ops/autopilot/bin/ujian-pelayar.sh python3 scripts/viewer_shots.py [--out docs/screens] [--og viewer/og.png]

Serves viewer/ on config/viewer.toml [server] host:port for the run only. Exits 1 when any check fails.
Checks per view: no horizontal overflow (page, after scrolling, after opening a tool call), no console errors,
the trace and answer render, the BM switch changes the heading.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import sys
import threading
import tomllib
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent

OVERFLOW_JS = "() => ({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})"
# Phone views: every visible link, button and tool-call row is at least TOUCH_PX tall (Apple and WCAG 2.5.5 target size).
TOUCH_PX = 44
TOUCH_JS = """(min) => Array.from(document.querySelectorAll('a[href], button, summary, [role=tab]')).filter((n) => {
  const r = n.getBoundingClientRect(); const cs = getComputedStyle(n);
  return r.width > 0 && r.height > 0 && r.right > 0 && cs.visibility !== 'hidden' && !n.closest('[hidden]') && r.height < min;
}).map((n) => (n.id || n.className || n.tagName) + ' ' + Math.round(n.getBoundingClientRect().height) + 'px')"""
SECTIONS = ("how", "runs", "update", "numbers", "track", "limits")


def serve(host: str, port: int) -> http.server.ThreadingHTTPServer:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):  # keep the browser-queue output short
            pass

    handler = functools.partial(Quiet, directory=str(ROOT / "viewer"))
    httpd = http.server.ThreadingHTTPServer((host, port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def first_failed_run() -> str | None:
    """Id like "Q4-4" of the first failed run in the viewer data; None when every recorded run passed."""
    index = json.loads((ROOT / "viewer" / "data" / "index.json").read_text(encoding="utf-8"))
    for q in index["questions"]:
        for r in q["runs"]:
            if not r["passed"]:
                return f"{q['id']}-{r['run']}"
    return None


def check_view(page, url: str, name: str, out: Path, problems: list[str], scheme: str, lang: str,
               frame_top_max: float = 1.0) -> None:
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.emulate_media(color_scheme=scheme, reduced_motion="reduce")
    page.goto(f"{url}?lang={lang}", wait_until="networkidle")
    page.wait_for_selector("#timeline .call", timeout=15000)
    page.wait_for_timeout(400)

    def overflow(stage: str) -> None:
        m = page.evaluate(OVERFLOW_JS)
        if m["sw"] > m["cw"]:
            problems.append(f"{name}: horizontal overflow {m['sw']} > {m['cw']} ({stage})")

    overflow("load")
    page.screenshot(path=str(out / f"{name}-top.png"))
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(200)
    overflow("scrolled")
    page.locator("#runs").scroll_into_view_if_needed()
    page.locator(".cite").first.click()
    page.wait_for_timeout(300)
    overflow("tool call opened")
    for section in SECTIONS:
        if not page.locator(f"#{section}").count():
            problems.append(f"{name}: section #{section} missing")
        elif section in ("how", "runs", "update", "track", "limits"):
            page.locator(f"#{section}").screenshot(path=str(out / f"{name}-{section}.png"))
    if not name.startswith("desktop"):
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(200)
        top = page.evaluate("() => [document.querySelector('.hero .frame').getBoundingClientRect().top, window.innerHeight]")
        if top[0] > frame_top_max * top[1]:
            problems.append(f"{name}: replay frame starts at {round(top[0])} px, below {frame_top_max} of the first screen ({top[1]} px)")
        else:
            print(f"{name}: replay frame starts at {round(top[0])} of {top[1]} px")
        small = page.evaluate(TOUCH_JS, TOUCH_PX)
        if small:
            problems.append(f"{name}: {len(small)} touch targets under {TOUCH_PX} px: {small[:5]}")
    links = page.evaluate("() => Array.from(document.querySelectorAll('.topbar a')).filter((a) => !a.hidden).map((a) => a.href)")
    if not links or any(h.endswith("#") for h in links):
        problems.append(f"{name}: top bar links missing or dead {links}")
    if not page.locator(".frow").count():
        problems.append(f"{name}: answer fields missing")
    errors = [e for e in errors if "favicon" not in e]
    if errors:
        problems.append(f"{name}: console errors {errors[:3]}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "screens")
    ap.add_argument("--og", type=Path, default=ROOT / "viewer" / "og.png")
    ap.add_argument("--url", help="check a hosted copy (e.g. the public site) instead of a local server; pass --out and --og too")
    args = ap.parse_args(argv)
    full = tomllib.loads((ROOT / "config" / "viewer.toml").read_text(encoding="utf-8"))
    cfg = full["server"]
    frame_top_max = float(full["shots"]["frame_top_max"])
    args.out.mkdir(parents=True, exist_ok=True)
    httpd = None if args.url else serve(cfg["host"], int(cfg["port"]))
    url = args.url.rstrip("/") + "/" if args.url else f"http://{cfg['host']}:{cfg['port']}/"
    problems: list[str] = []
    en = json.loads((ROOT / "viewer/locales/en.json").read_text(encoding="utf-8"))
    ms = json.loads((ROOT / "viewer/locales/ms.json").read_text(encoding="utf-8"))
    try:
        with sync_playwright() as p:
            chromium = p.chromium.launch()
            for scheme in ("light", "dark"):
                ctx = chromium.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                check_view(page, url, f"desktop-{scheme}", args.out, problems, scheme, "en")
                failed = first_failed_run()
                if scheme == "light" and failed:  # a failed run opened by link shows which field differs from the oracle
                    page.goto(url + f"?lang=en#run={failed}", wait_until="networkidle")
                    page.wait_for_selector(".verdict.bad", timeout=15000)
                    if not page.locator(".frow .want").count():
                        problems.append(f"failed run {failed}: oracle value not shown")
                    page.locator("#runs").screenshot(path=str(args.out / "desktop-light-failed-run.png"))
                elif scheme == "light":
                    print("no failed run in viewer/data: failed-run view not checked")
                ctx.close()
            ctx = chromium.new_context(viewport={"width": 980, "height": 800})  # narrowest width with the section nav
            page = ctx.new_page()
            page.goto(url + "?lang=ms", wait_until="networkidle")
            m = page.evaluate(OVERFLOW_JS)
            if m["sw"] > m["cw"]:
                problems.append(f"w980-ms: horizontal overflow {m['sw']} > {m['cw']}")
            page.locator("header.top").screenshot(path=str(args.out / "w980-ms-header.png"))
            ctx.close()
            ctx = chromium.new_context(viewport={"width": 1200, "height": 630}, device_scale_factor=1)
            page = ctx.new_page()
            page.emulate_media(color_scheme="light", reduced_motion="reduce")
            page.goto(url + "?lang=en", wait_until="networkidle")
            page.wait_for_timeout(500)
            page.screenshot(path=str(args.og))
            ctx.close()
            chromium.close()

            webkit = p.webkit.launch()
            phone = p.devices["iPhone 13"]
            for scheme, lang in (("light", "en"), ("dark", "ms")):
                ctx = webkit.new_context(**phone)
                check_view(ctx.new_page(), url, f"iphone13-{scheme}-{lang}", args.out, problems, scheme, lang, frame_top_max)
                ctx.close()
            ctx = webkit.new_context(viewport={"width": 320, "height": 640}, device_scale_factor=2, is_mobile=True, has_touch=True)
            page = ctx.new_page()
            check_view(page, url, "w320-light-en", args.out, problems, "light", "en", frame_top_max)
            page.locator("#lang").click()
            page.wait_for_timeout(300)
            if page.locator("#runs-title").inner_text().strip() != ms["runs.title"]:
                problems.append("w320: BM switch did not change the runs heading")
            page.locator("#lang").click()
            page.wait_for_timeout(300)
            if page.locator("#runs-title").inner_text().strip() != en["runs.title"]:
                problems.append("w320: EN switch did not change the runs heading back")
            ctx.close()
            webkit.close()
    finally:
        if httpd:
            httpd.shutdown()
    size = args.og.stat().st_size if args.og.exists() else 0
    print(f"og.png {size} bytes")
    if size > 300_000:
        problems.append(f"og.png is {size} bytes (limit 300000)")
    for line in problems:
        print("FAIL", line)
    print("viewer shots:", "FAIL" if problems else "PASS", f"({len(problems)} problems)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
