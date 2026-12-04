"""Open the "Ask it live" page in real browsers: overflow, console errors, touch targets, language switch, screenshots.

Run through the shared browser queue on the build host:
  ~/ops/autopilot/bin/ujian-pelayar.sh python3 scripts/ask_shots.py --base http://127.0.0.1:8790 [--out DIR] [--ask Q1]

--base is where the page and its API answer: the local service (see deploy/ask/app.py, ASK_STATIC=viewer) or the hosted
site. Without --ask nothing is asked and no model is called. With --ask one view (--ask-in, the phone by default) presses
the button for that question (a real run: it costs money and counts against the limits) and waits for the oracle's verdict.
Views: WebKit as iPhone 13, Chromium at 1440 x 900. Exits 1 when any check fails.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

TOUCH_PX = 44
OVERFLOW_JS = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
TOUCH_JS = """(min) => Array.from(document.querySelectorAll('a[href], button, summary, textarea, label.own-clock')).filter((n) => {
  const r = n.getBoundingClientRect(); const cs = getComputedStyle(n);
  return r.width > 0 && r.height > 0 && r.right > 0 && cs.visibility !== 'hidden' && !n.closest('[hidden]') && r.height < min;
}).map((n) => (n.id || n.className || n.tagName) + ' ' + Math.round(n.getBoundingClientRect().height) + 'px')"""
FORBIDDEN_CSS_JS = """() => Array.from(document.querySelectorAll('*')).filter((n) => {
  const cs = getComputedStyle(n); return (cs.backdropFilter && cs.backdropFilter !== 'none') || /blur/.test(cs.filter || '');
}).length"""


def check(page, name: str, problems: list[str], phone: bool) -> None:
    over = page.evaluate(OVERFLOW_JS)
    if over > 0:
        problems.append(f"{name}: page is {over} px wider than the screen")
    if phone:
        small = page.evaluate(TOUCH_JS, TOUCH_PX)
        if small:
            problems.append(f"{name}: touch targets under {TOUCH_PX} px: {', '.join(small[:6])}")
    if page.evaluate(FORBIDDEN_CSS_JS):
        problems.append(f"{name}: an element uses blur or backdrop-filter")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default="http://127.0.0.1:8790", help="origin serving /ask and /api/ask")
    parser.add_argument("--out", type=Path, default=Path("docs/screens"), help="folder for the screenshots")
    parser.add_argument("--ask", default=None, metavar="QUESTION_ID", help="press Ask for this question in the first view (a real run)")
    parser.add_argument("--ask-in", choices=["phone", "desktop"], default="phone", help="which view presses Ask")
    parser.add_argument("--wait-s", type=int, default=240, help="how long to wait for the verdict of a real run")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    asked = False
    with sync_playwright() as p:
        views = (("ask-iphone13", p.webkit, dict(p.devices["iPhone 13"]), True),
                 ("ask-desktop", p.chromium, {"viewport": {"width": 1440, "height": 900}}, False))
        for name, kind, options, phone in views:
            browser = kind.launch()
            page = browser.new_context(**options).new_page()
            errors: list[str] = []
            page.on("console", lambda m, errors=errors: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
            response = page.goto(f"{args.base}/ask?lang=en", wait_until="networkidle", timeout=60000)
            if response is None or response.status != 200:
                problems.append(f"{name}: /ask answered {response.status if response else 'nothing'}")
                browser.close()
                continue
            page.wait_for_selector("#picker:not([hidden])", timeout=15000)
            check(page, name, problems, phone)
            page.screenshot(path=str(args.out / f"{name}-idle.png"))
            title_en = page.inner_text("h1")
            page.click("#lang")
            page.wait_for_function("(old) => document.querySelector('h1').textContent !== old", arg=title_en, timeout=10000)
            check(page, f"{name} (ms)", problems, phone)
            page.screenshot(path=str(args.out / f"{name}-ms.png"))
            page.click("#lang")
            page.wait_for_function("(old) => document.querySelector('h1').textContent === old", arg=title_en, timeout=10000)
            page.click("button.qtab:has-text('Your question')")
            page.fill("#own-text", "Which work orders on line 2 are short this week, and can plant B help?")
            check(page, f"{name} (own question)", problems, phone)
            page.screenshot(path=str(args.out / f"{name}-own.png"))
            if args.ask and not asked and phone == (args.ask_in == "phone"):
                asked = True
                page.click(f"button.qtab:has(span.id:text-is('{args.ask}'))")
                page.click("#ask")
                try:
                    page.wait_for_selector(".lcall", timeout=90000)
                    page.screenshot(path=str(args.out / f"{name}-running.png"))
                    page.wait_for_selector("#status.done, #status.bad", timeout=args.wait_s * 1000)
                except Exception as exc:  # a timeout is a failed check, not a crash
                    problems.append(f"{name}: the live run did not finish: {type(exc).__name__}")
                status = page.inner_text("#status-text")
                verdict = page.inner_text("#answer .verdict") if page.query_selector("#answer .verdict") else "(no verdict)"
                calls = page.locator(".lcall").count()
                print(f"{name}: asked {args.ask}: {calls} call(s) on the page; {verdict}; {status}")
                if "PASS" not in verdict:
                    problems.append(f"{name}: asked {args.ask} and the verdict was {verdict!r}")
                page.wait_for_timeout(900)  # let the page come to rest: a shot taken mid-scroll shows the header out of place
                page.screenshot(path=str(args.out / f"{name}-done.png"))
                page.click("#answer .cite >> nth=0")
                page.wait_for_selector(".lcall.lit", timeout=5000)
                page.wait_for_timeout(900)
                check(page, f"{name} (after the run)", problems, phone)
                page.screenshot(path=str(args.out / f"{name}-cited.png"))
            if errors:
                problems.append(f"{name}: console errors: {errors[:3]}")
            print(f"{name}: checked ({'phone' if phone else 'desktop'})")
            browser.close()
    for line in problems:
        print("PROBLEM", line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
