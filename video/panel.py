"""Scenes shown in parts (JP1, decision D32): one voice line, several pictures in a row.

video/filem.json "potong" maps a scene id to its parts. Each part is a picture of something real:
- "kod": lines of a committed file (a patch), shown large, from the line holding `dari` to the line holding `hingga`.
- "terminal": lines of a real recording (asciinema .cast), from `dari` to `hingga`; `langkau` drops the lines between
  two markers and shows how many were dropped. Lines appear in order; each `serlah` text lights up at `pada` seconds.
- "gambar": the scene's usual capture (video/assets/<scene>.png), laid out by susun.shot.
Only the last part may leave out `panjang` (it takes the rest of the scene). Nothing on screen is typed here: every row
is a line of the file or recording, cut at `lajur` characters the way the terminal wrapped it.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
LEFT, TOP, W, H, PAD = 132, 120, 1656, 796, 28  # same frame as the picture scenes (susun.py)


def cast_text(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()[1:]
    out = "".join(e[2] for e in map(json.loads, filter(str.strip, lines)) if e[1] == "o")
    return ANSI.sub("", out).replace("\r\n", "\n").replace("\r", "\n").split("\n")


def between(lines: list[str], dari: str, hingga: str) -> list[str]:
    """From the first line holding `dari` to the first line after it holding `hingga`, both kept."""
    lo = next((i for i, x in enumerate(lines) if dari in x), None)
    if lo is None:
        raise ValueError(f"'{dari}' is not in the source")
    hi = next((i for i in range(lo, len(lines)) if hingga in lines[i]), None)
    if hi is None:
        raise ValueError(f"'{hingga}' is not after '{dari}'")
    return lines[lo:hi + 1]


def rows(lines: list[str], part: dict, teks: dict) -> list[tuple[str, str]]:
    """(text, kind) rows: long lines wrapped at `lajur`; each `langkau` span becomes one 'gap' row with its count."""
    skip, out, i = part.get("langkau", []), [], 0
    while i < len(lines):
        line = lines[i]
        out += [(line[j:j + part["lajur"]], kind_of(line, part)) for j in range(0, max(len(line), 1), part["lajur"])]
        span = next((s for s in skip if s["selepas"] in line), None)
        if span:
            end = next((k for k in range(i + 1, len(lines)) if span["sebelum"] in lines[k]), None)
            if end is None:
                raise ValueError(f"'{span['sebelum']}' is not after '{span['selepas']}'")
            out.append((teks["langkau"].replace("{n}", str(end - i - 1)), "gap"))
            i = end
            continue
        i += 1
    if len(out) > part["baris_maks"]:
        raise ValueError(f"{len(out)} rows do not fit in {part['baris_maks']}")
    return out


def kind_of(line: str, part: dict) -> str:
    if part["jenis"] != "kod":
        return "out"
    return {"+": "add", "-": "del", "@": "hunk"}.get(line[:1], "ctx")


def source(part: dict) -> list[str]:
    path = ROOT / part["fail"]
    lines = cast_text(path) if part["jenis"] == "terminal" else path.read_text(encoding="utf-8").splitlines()
    return between(lines, part["dari"], part["hingga"])


def reveal_times(n: int, anchors: dict[int, float], last: float) -> list[float]:
    """Row r appears at anchors[r]; rows between anchors are spread evenly; row 0 at 0, the last row at `last`."""
    end = anchors.get(n - 1, max(last, max(anchors.values(), default=0.0)))
    pts = sorted({0: 0.0, **anchors, n - 1: end}.items())
    if [t for _, t in pts] != sorted(t for _, t in pts):
        raise ValueError(f"highlight times {pts} do not follow the row order")
    times = []
    for r in range(n):
        (a, ta), (b, tb) = next((p, q) for p, q in zip(pts, pts[1:] + [pts[-1]]) if p[0] <= r <= q[0])
        times.append(ta if b == a else ta + (tb - ta) * (r - a) / (b - a))
    return times


def part_html(pid: str, part: dict, teks: dict, st: float) -> tuple[str, list[str]]:
    body = rows(source(part), part, teks)
    marks: dict[int, tuple[str, float]] = {}
    for s in part.get("serlah", []):
        r = next((k for k, (t, _) in enumerate(body) if s["teks"] in t and k not in marks), None)
        if r is None:
            raise ValueError(f"highlight '{s['teks']}' is not on one row")
        marks[r] = (s["teks"], s["pada"])
    typed = part["jenis"] == "terminal"
    times = reveal_times(len(body), {r: p for r, (_, p) in marks.items()}, part.get("tulis_s", 0.0)) if typed else []
    out, tw = [], []
    for k, (text, kind) in enumerate(body):
        esc = html.escape(text, quote=False)
        if k in marks:
            m = html.escape(marks[k][0], quote=False)
            esc = esc.replace(m, f'<mark id="m-{pid}-{k}">{m}</mark>', 1)
            tw.append(f'tl.fromTo("#m-{pid}-{k}", {{backgroundColor: "rgba(255,107,74,0)", color: "#fafafa"}}, '
                      f'{{backgroundColor: "rgba(255,107,74,1)", color: "#0b1010", duration: 0.25, ease: "power2.out"}}, '
                      f'{st + marks[k][1]:.2f});')
        out.append(f'<div id="r-{pid}-{k}" class="tr {kind}">{esc or " "}</div>')
        if typed:
            tw.append(f'tl.fromTo("#r-{pid}-{k}", {{opacity: 0}}, {{opacity: 1, duration: 0.05, ease: "none"}}, '
                      f'{st + times[k]:.2f});')
    style = f'font-size: {part["fon_px"]}px; width: {part["lajur"]}ch'
    return f'<div class="tw" style="{style}">{"".join(out)}</div>', tw


def scenes(sid: str, st: float, ln: float, filem: dict, shot) -> tuple[list[str], list[str], dict[str, float]]:
    """Scene HTML clips, tweens and frame widths for a scene split into parts. `shot` = susun.shot (picture part)."""
    parts, teks = filem["potong"][sid], filem["teks"]
    if any("panjang" not in p for p in parts[:-1]):
        raise ValueError(f"{sid}: only the last part may leave out 'panjang'")
    htmls, tweens, widths, t = [], [], {}, st
    for i, part in enumerate(parts):
        length = round(part.get("panjang", st + ln - t), 2)
        last = i == len(parts) - 1
        if part["jenis"] == "gambar":
            h, tw, share = shot(sid, round(t, 2), length)
            htmls.append(h)
            tweens += tw
            widths[sid] = share
        else:
            pid = f"{sid}-{i}"
            inner, tw = part_html(pid, part, teks, t)
            htmls.append(f'<div id="s-{pid}" class="clip scene shot" data-start="{round(t, 2)}" data-duration="{length}" '
                         f'data-track-index="1" data-track-kind="graphics"><div class="label" style="left: {LEFT}px; '
                         f'top: {TOP - 80}px">{{{{{part["label"]}}}}}</div><div class="frame term" style="left: {LEFT}px; '
                         f'top: {TOP}px; width: {W}px; height: {H}px">{inner}</div></div>')
            tweens += [f'tl.fromTo("#s-{pid} .label", {{x: -24, opacity: 0}}, {{x: 0, opacity: 1, duration: 0.5, '
                       f'ease: "expo.out"}}, {t:.2f});'] + tw
            widths[pid] = round(W / 1920, 3)
        t += length
        if last and abs(t - (st + ln)) > 0.011:
            raise ValueError(f"{sid}: parts last {t - st:.2f} s, the scene {ln} s")
    return htmls, tweens, widths
