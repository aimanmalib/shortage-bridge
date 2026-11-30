"""Lay out the film from the real voice lengths: writes video/filem.json (timings) and video/index.tmpl (scenes).

    python3 video/susun.py && python3 -P -E ~/hackathon/pakej video bina ~/shortage-bridge

Scene order = skrip.json order. Each scene shows video/assets/<id>.png (from tangkap.py) in a frame; captures taller
than the frame pan slowly downwards. Scene titles live in filem.json "teks" as t_<id>, so they change without code.
The timing values below are the film's pacing; the voice lengths come from video/work/suara/<id>.mp3.
"""
from __future__ import annotations

import json
import pathlib
import subprocess

from PIL import Image

V = pathlib.Path(__file__).resolve().parent
HOLD, INTRO, OUTRO = 3.2, 3.4, 5.0  # seconds after each line · title card · extra on the closing card
FRAME_MAX_W, FRAME_H, PAD = 1444, 740, 28  # widest image shown · visible image height · inner padding
SCALE_MAX = 1.5  # a capture is never shown larger than 1.5 × its CSS size
DPR = 2
FRAME_TOP = 120  # top of the frame area (px); the scene title sits 80 px above each frame  # tangkap.py captures at device scale 2
TEXT_CARDS = {"tutup"}  # scenes without a capture


def dur(scene: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(V / "work" / "suara" / f"{scene}.mp3")], capture_output=True, text=True, check=True)
    return float(out.stdout)


def shot(sid: str, st: float, ln: float) -> tuple[str, list[str]]:
    w, h = Image.open(V / "assets" / f"{sid}.png").size
    css_w = w / DPR
    shown_w = min(FRAME_MAX_W, css_w * SCALE_MAX)
    shown_h = shown_w * h / w
    pan = max(0.0, shown_h - FRAME_H)
    frame_w, frame_h = round(shown_w + 2 * PAD), round(min(FRAME_H, shown_h) + 2 * PAD)
    left = round((1920 - frame_w) / 2)
    top = FRAME_TOP + round((FRAME_H + 2 * PAD - frame_h) / 2)  # short captures sit in the middle of the frame area
    html = (f'<div id="s-{sid}" class="clip scene shot" data-start="{st}" data-duration="{ln}" data-track-index="1" '
            f'data-track-kind="graphics"><div class="label" style="left: {left}px; top: {top - 80}px">{{{{t_{sid}}}}}</div>'
            f'<div class="frame" style="left: {left}px; top: {top}px; width: {frame_w}px; height: {frame_h}px">'
            f'<img id="i-{sid}" src="assets/{sid}.png" alt="" style="width: {round(shown_w)}px"></div></div>')
    tw = [f'tl.fromTo("#s-{sid} .label", {{x: -24, opacity: 0}}, {{x: 0, opacity: 1, duration: 0.5, ease: "expo.out"}}, {st:.2f});',
          f'tl.fromTo("#s-{sid} .frame", {{y: 18, opacity: 0.5}}, {{y: 0, opacity: 1, duration: 0.6, ease: "expo.out"}}, {st:.2f});']
    if pan:
        tw.append(f'tl.fromTo("#i-{sid}", {{y: 0}}, {{y: -{pan:.0f}, duration: {max(ln - 2.0, 1):.2f}, ease: "sine.inOut"}}, {st + 1.0:.2f});')
    return html, tw


def main() -> None:
    lines = [b["id"] for b in json.loads((V / "skrip.json").read_text())["baris"]]
    t, plan = INTRO, []
    for sid in lines:
        length = dur(sid) + HOLD + (OUTRO if sid == lines[-1] else 0)
        plan.append((sid, round(t, 2), round(length, 2)))
        t += length
    filem = json.loads((V / "filem.json").read_text())
    filem.update({"tempoh": round(t, 2), "suara": [{"id": s, "mula": round(st + 0.3, 2)} for s, st, _ in plan]})
    (V / "filem.json").write_text(json.dumps(filem, indent=1, ensure_ascii=False) + "\n")

    scenes = [f'<div id="s-intro" class="clip scene card" data-start="0" data-duration="{INTRO}" data-track-index="1" '
              f'data-track-kind="graphics"><div class="garis-aksen"></div><div id="intro-tajuk" class="tajuk">{{{{tajuk}}}}</div>'
              f'<div id="intro-slogan" class="slogan">{{{{slogan}}}}</div></div>']
    tweens = ['tl.fromTo("#intro-tajuk", {clipPath: "inset(0 100% 0 0)"}, {clipPath: "inset(0 0% 0 0)", duration: 0.8, ease: "power3.out"}, 0.1);',
              'tl.fromTo("#intro-slogan", {y: 24, opacity: 0}, {y: 0, opacity: 1, duration: 0.6, ease: "expo.out"}, 0.7);']
    for sid, st, ln in plan:
        if sid in TEXT_CARDS:
            scenes.append(f'<div id="s-{sid}" class="clip scene card" data-start="{st}" data-duration="{ln}" data-track-index="1" '
                          f'data-track-kind="graphics"><div class="garis-aksen"></div><div id="tutup-tajuk" class="tajuk">{{{{tajuk}}}}</div>'
                          f'<div class="url">{{{{url}}}}</div><div class="url kedua">{{{{repo}}}}</div><div class="halus">{{{{label_ai}}}}</div></div>')
            tweens.append(f'tl.fromTo("#tutup-tajuk", {{clipPath: "inset(0 100% 0 0)"}}, {{clipPath: "inset(0 0% 0 0)", duration: 0.7, ease: "power3.out"}}, {st + 0.1:.2f});')
            continue
        html, tw = shot(sid, st, ln)
        scenes.append(html)
        tweens += tw
    tmpl = (V / "rangka.tmpl").read_text()
    tmpl = tmpl.replace("<!--ADEGAN-->", "\n      ".join(scenes)).replace("/*TWEEN*/", "\n      ".join(tweens))
    (V / "index.tmpl").write_text(tmpl)
    print(f"{len(plan)} scenes, {round(t, 2)} s")


if __name__ == "__main__":
    main()
