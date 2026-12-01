"""Subtitles file for the upload (decision D25): the same caption cards that are burned into the picture.

    python3 video/srt.py   video/index.html → video/demo.srt

The house video tool writes each caption card into video/index.html as
<div id="cap-…" class="clip cap" data-start="S" data-duration="D" …><span>text</span></div>; this reads those cards,
so the .srt and the burned captions cannot drift apart.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

V = Path(__file__).resolve().parent
CARD = re.compile(r'<div id="cap-[^"]*" class="clip cap" data-start="([\d.]+)" data-duration="([\d.]+)"[^>]*><span>(.*?)</span></div>',
                  re.S)


def cards(page: str) -> list[tuple[float, float, str]]:
    return [(float(s), float(s) + float(d), html.unescape(t)) for s, d, t in CARD.findall(page)]


def stamp(t: float) -> str:
    ms = round(t * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt(items: list[tuple[float, float, str]]) -> str:
    return "\n".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{text}\n" for i, (a, b, text) in enumerate(items, 1))


def main() -> int:
    items = cards((V / "index.html").read_text(encoding="utf-8"))
    if not items:
        print("no caption cards in video/index.html", file=sys.stderr)
        return 1
    (V / "demo.srt").write_text(srt(items), encoding="utf-8")
    print(f"video/demo.srt: {len(items)} captions, last ends {items[-1][1]:.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
