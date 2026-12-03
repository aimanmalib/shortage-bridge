"""Lay out the film from the real voice lengths: writes video/filem.json (timings) and video/index.tmpl (scenes).

    python3 video/susun.py && python3 -P -E ~/hackathon/pakej video bina ~/shortage-bridge

Scene order = skrip.json order. Each scene shows video/assets/<id>.png (from tangkap.py) in a frame; captures taller
than the frame pan slowly downwards. Scene titles live in filem.json "teks" as t_<id>, so they change without code.
The pacing (silence after each line, silence after the last line, voice offset) lives in filem.json "rentak"; the voice
lengths come from video/work/suara/<id>.mp3. The film opens on the first scene with the voice (no silent title card,
house check V7): the title sits over that scene as a small mark.
"""
from __future__ import annotations

import json
import pathlib
import subprocess

from PIL import Image

import panel

V = pathlib.Path(__file__).resolve().parent
FRAME_H, PAD = 740, 28  # visible image height · inner padding
DPR = 2  # tangkap.py captures at device scale 2
FRAME_TOP = 120  # top of the frame area (px); the scene title sits 80 px above each frame
TEXT_CARDS = {"tutup"}  # scenes without a capture
WIDTH = 1920
# Widest image shown and the largest enlargement of a capture over its CSS size: video/filem.json "susun" (D25: every
# panel at least 80 % of the frame width, so tool calls stay readable in a small player).
FILEM = json.loads((V / "filem.json").read_text(encoding="utf-8"))
FRAME_MAX_W = FILEM["susun"]["lebar_maks"]
SCALE_MAX = FILEM["susun"]["besar_maks"]


def dur(scene: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(V / "work" / "suara" / f"{scene}.mp3")], capture_output=True, text=True, check=True)
    return float(out.stdout)


def clip_scenes() -> dict[str, dict]:
    """scene id → its terminal recording settings (video/filem.json "rakaman", video/rakam.py)."""
    r = FILEM["rakaman"]
    return {r[n]["babak"]: r for n in ("q1", "live") if "babak" in r[n]}


def shot(sid: str, st: float, ln: float, clips: dict[str, dict] | None = None) -> tuple[str, list[str], float]:
    """Scene HTML, its tweens, and the frame's share of the film width. A scene with a terminal recording shows
    video/assets/<sid>.mp4 (video/rakam.py klip, already sized to `lebar_paparan` × `tinggi_paparan`) over its still."""
    clips = clip_scenes() if clips is None else clips
    if sid in clips:
        r = clips[sid]
        shown_w, shown_h = r["lebar_paparan"], r["tinggi_paparan"]
    else:
        w, h = Image.open(V / "assets" / f"{sid}.png").size
        shown_w = min(FRAME_MAX_W, w / DPR * SCALE_MAX)
        shown_h = shown_w * h / w
    pan = 0.0 if sid in clips else max(0.0, shown_h - FRAME_H)
    view_h = shown_h if sid in clips else min(FRAME_H, shown_h)
    frame_w, frame_h = round(shown_w + 2 * PAD), round(view_h + 2 * PAD)
    left = round((WIDTH - frame_w) / 2)
    top = FRAME_TOP + max(0, round((FRAME_H + 2 * PAD - frame_h) / 2))  # short captures sit in the middle of the frame area
    if sid in clips:
        inner = ""  # the video sits beside the scene, not inside it: a timed <video> may not nest in a timed element
        video = (f'<video id="v-{sid}" class="clip term-clip" src="assets/{sid}.mp4" data-start="{st}" data-duration="{ln}" '
                 f'data-track-index="2" muted playsinline style="left: {left + PAD}px; top: {top + PAD}px; '
                 f'width: {round(shown_w)}px; height: {round(shown_h)}px"></video>')
        speed = f'<div class="laju" style="right: {left}px; top: {top - 64}px">{{{{laju_{sid}}}}}</div>'
    else:
        inner, speed = f'<img id="i-{sid}" src="assets/{sid}.png" alt="" style="width: {round(shown_w)}px">', ""
    html = (f'<div id="s-{sid}" class="clip scene shot" data-start="{st}" data-duration="{ln}" data-track-index="1" '
            f'data-track-kind="graphics"><div class="label" style="left: {left}px; top: {top - 80}px">{{{{t_{sid}}}}}</div>'
            f'{speed}<div class="{"frame term" if sid in clips else "frame"}" style="left: {left}px; top: {top}px; width: {frame_w}px; height: {frame_h}px">'
            f'{inner}</div></div>' + (video if sid in clips else ""))
    tw = [f'tl.fromTo("#s-{sid} .label", {{x: -24, opacity: 0}}, {{x: 0, opacity: 1, duration: 0.5, ease: "expo.out"}}, {st:.2f});',
          f'tl.fromTo("#s-{sid} .frame", {{y: 18, opacity: 0.5}}, {{y: 0, opacity: 1, duration: 0.6, ease: "expo.out"}}, {st:.2f});']
    if sid in clips:
        tw.append(f'tl.fromTo("#v-{sid}", {{y: 18, opacity: 0.5}}, {{y: 0, opacity: 1, duration: 0.6, ease: "expo.out"}}, {st:.2f});')
    if pan:
        tw.append(f'tl.fromTo("#i-{sid}", {{y: 0}}, {{y: -{pan:.0f}, duration: {max(ln - 2.0, 1):.2f}, ease: "sine.inOut"}}, {st + 1.0:.2f});')
    return html, tw, round(frame_w / WIDTH, 3)


def plan_film(lines: list[str], lengths: dict[str, float], pace: dict) -> list[tuple[str, float, float]]:
    """(scene, start, length) for each line: the first scene starts at 0, each line is followed by pace["selepas_baris"]
    seconds, the last one by pace["akhir"] seconds, both counted from the end of the voice."""
    t, plan = 0.0, []
    for sid in lines:
        tail = pace["akhir"] if sid == lines[-1] else pace["selepas_baris"]
        length = pace["mula_suara"] + lengths[sid] + tail
        plan.append((sid, round(t, 2), round(length, 2)))
        t += length
    return plan


def main() -> None:
    lines = [b["id"] for b in json.loads((V / "skrip.json").read_text())["baris"]]
    filem = FILEM
    pace = filem["rentak"]
    lengths = {sid: dur(sid) for sid in lines}
    plan = plan_film(lines, lengths, pace)
    t = plan[-1][1] + plan[-1][2]
    filem.update({"tempoh": round(t, 2), "suara": [{"id": s, "mula": round(st + pace["mula_suara"], 2),
                                                    "panjang": round(lengths[s], 2)} for s, st, _ in plan]})
    (V / "filem.json").write_text(json.dumps(filem, indent=1, ensure_ascii=False) + "\n")

    scenes, tweens, widths = [], [], {}
    for sid, st, ln in plan:
        if sid in TEXT_CARDS:
            scenes.append(f'<div id="s-{sid}" class="clip scene card" data-start="{st}" data-duration="{ln}" data-track-index="1" '
                          f'data-track-kind="graphics"><div class="garis-aksen"></div><div id="tutup-tajuk" class="tajuk">{{{{tajuk}}}}</div>'
                          f'<div class="url">{{{{url}}}}</div><div class="url kedua">{{{{repo}}}}</div><div class="url kedua">{{{{dek}}}}</div>'
                          f'<div class="halus">{{{{label_ai}}}}</div></div>')
            tweens.append(f'tl.fromTo("#tutup-tajuk", {{clipPath: "inset(0 100% 0 0)"}}, {{clipPath: "inset(0 0% 0 0)", duration: 0.7, ease: "power3.out"}}, {st + 0.1:.2f});')
            continue
        if sid in filem.get("potong", {}):  # one voice line over several real pictures (video/panel.py, D32)
            htmls, tw, parts = panel.scenes(sid, st, ln, filem, shot)
            scenes += htmls
            tweens += tw
            widths.update(parts)
            continue
        html, tw, share = shot(sid, st, ln)
        widths[sid] = share
        if sid == lines[0]:  # the title rides on the opening scene instead of a silent card
            html = html.replace('<div class="frame"', '<div id="tanda" class="tanda"><span class="garis-tanda"></span>'
                                '{{tajuk}}</div><div class="frame"', 1)
            tw.append(f'tl.fromTo("#tanda", {{opacity: 0, x: 24}}, {{opacity: 1, x: 0, duration: 0.5, ease: "expo.out"}}, {st:.2f});')
        scenes.append(html)
        tweens += tw
    tmpl = (V / "rangka.tmpl").read_text()
    tmpl = tmpl.replace("<!--ADEGAN-->", "\n      ".join(scenes)).replace("/*TWEEN*/", "\n      ".join(tweens))
    (V / "index.tmpl").write_text(tmpl)
    (V / "work").mkdir(exist_ok=True)
    (V / "work" / "babak.json").write_text(json.dumps({s: {"mula": st, "panjang": ln} for s, st, ln in plan}, indent=1))
    (V / "lebar.json").write_text(json.dumps({"_note": "Frame width / film width of each picture scene (video/susun.py); "
                                              "D25 asks at least 0.8.", "lebar": widths, "min": min(widths.values())},
                                             indent=1) + "\n")
    print(f"{len(plan)} scenes, {round(t, 2)} s, narrowest panel {min(widths.values()):.0%} of the width")


if __name__ == "__main__":
    main()
