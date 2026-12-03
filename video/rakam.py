"""Real terminal recordings for the README and the film (decision D25).

    python3 video/rakam.py rakam [q1|live]   record with asciinema → docs/media/<name>.cast (runs the real demo scripts)
    python3 video/rakam.py gif               agg → docs/media/<name>.gif (the whole recording, idle time capped)
    python3 video/rakam.py klip              after video/susun.py: video/assets/<scene>.mp4 sized and sped up to its scene

Every setting (terminal size, font size, colours, which lines the film shows, the commands) lives in video/filem.json
"rakaman". Nothing on screen is typed here: the film clip is the recorded output between the `dari` and `hingga` lines,
played faster when it is longer than its scene; the scene shows the speed it was played at.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V = ROOT / "video"
MEDIA = ROOT / "docs" / "media"
LOCAL_BIN = Path.home() / ".local" / "bin"
NODE = Path.home() / ".nvm" / "versions" / "node" / "v22.23.5" / "bin"
NAMES = ("q1", "live")


def settings() -> tuple[dict, dict]:
    filem = json.loads((V / "filem.json").read_text(encoding="utf-8"))
    return filem, filem["rakaman"]


def tool(name: str) -> str:
    p = LOCAL_BIN / name
    return str(p) if p.exists() else name


def read_cast(path: Path) -> tuple[dict, list[list]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return json.loads(lines[0]), [json.loads(x) for x in lines[1:] if x.strip()]


def write_cast(path: Path, header: dict, events: list[list]) -> None:
    path.write_text("\n".join([json.dumps(header)] + [json.dumps(e, ensure_ascii=False) for e in events]) + "\n",
                    encoding="utf-8")


def cut(events: list[list], start: str, end: str) -> list[list]:
    """The output from the beginning of the line that prints `start` to the end of the first line after it that prints
    `end`, times from 0. The screen is cleared first, so the clip opens on the `start` line, not on what came before."""
    out = [e for e in events if e[1] == "o"]
    full = "".join(e[2] for e in out)
    si = full.find(start)
    if si < 0:
        raise SystemExit(f"'{start}' is not in the recording")
    ei = full.find(end, si)
    if ei < 0:
        raise SystemExit(f"'{end}' is not after '{start}' in the recording")
    lo = full.rfind("\n", 0, si) + 1
    hi = full.find("\n", ei)
    hi = len(full) if hi < 0 else hi + 1
    kept, off, t0 = [], 0, None
    for t, _, data in out:
        a, b = max(lo, off), min(hi, off + len(data))
        if a < b:
            t0 = t if t0 is None else t0
            kept.append([round(t - t0, 6), "o", data[a - off:b - off]])
        off += len(data)
    kept[0][2] = "\x1b[2J\x1b[H" + kept[0][2]
    return kept


def speed_for(natural: float, scene: float, hold: float) -> float:
    """Play speed so the clip ends `hold` seconds before its scene does; 1 when it already fits. Rounded up to 0.1."""
    room = max(scene - hold, 0.5)
    return 1.0 if natural <= room else math.ceil(natural / room * 10) / 10


def speed_label(k: float, teks: dict, idle: float) -> str:
    """What the scene says about time: waits longer than `idle` seconds were cut (agg), then the clip ran k times faster."""
    text = teks["laju_nyata"] if k == 1 else teks["laju"].replace("{k}", f"{k:g}")
    return text.replace("{idle}", f"{idle:g}")


def env() -> dict:
    e = dict(os.environ, SYNAPSE_TELEMETRY="0", TERM="xterm-256color")
    e["PATH"] = f"{NODE}:{e.get('PATH', '')}"
    return e


def rakam(names: list[str]) -> None:
    _, r = settings()
    MEDIA.mkdir(parents=True, exist_ok=True)
    for name in names:
        c = r[name]
        cast = MEDIA / f"{name}.cast"
        cmd = " ".join(c["arahan"])
        subprocess.run([tool("asciinema"), "rec", "-q", "--overwrite", "--cols", str(r["cols"]), "--rows", str(r["rows"]),
                        "-i", str(r["rekod_idle_s"]), "-t", cmd, "-c", cmd, str(cast)], cwd=ROOT, env=env(), check=True)
        print(f"{cast.relative_to(ROOT)}: recorded '{cmd}'")
        if c.get("selepas"):
            subprocess.run(c["selepas"], cwd=ROOT, env=env(), check=True)


def agg(cast: Path, gif: Path, r: dict) -> None:
    a = r["agg"]
    subprocess.run([tool("agg"), "--font-size", str(a["font_size"]), "--line-height", str(a["line_height"]),
                    "--idle-time-limit", str(a["idle_s"]), "--theme", a["tema"], "--last-frame-duration", "2",
                    str(cast), str(gif)], check=True, capture_output=True)


def gif() -> None:
    _, r = settings()
    for name in NAMES:
        agg(MEDIA / f"{name}.cast", MEDIA / f"{name}.gif", r)
        print(f"docs/media/{name}.gif")


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out)


def klip() -> None:
    filem, r = settings()
    scenes = json.loads((V / "work" / "babak.json").read_text(encoding="utf-8"))  # written by susun.py
    report = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name in NAMES:
            c = r[name]
            if "babak" not in c:  # recorded for the README GIF only; the film shows it through video/panel.py
                continue
            header, events = read_cast(MEDIA / f"{name}.cast")
            part, part_gif = Path(tmp) / f"{name}.cast", Path(tmp) / f"{name}.gif"
            write_cast(part, header, cut(events, c["dari"], c["hingga"]))
            agg(part, part_gif, r)
            natural = duration(part_gif) - 2  # agg holds the last frame 2 s
            scene = scenes[c["babak"]]["panjang"]
            k = speed_for(natural, scene, r["tahan_akhir_s"])
            out = V / "assets" / f"{c['babak']}.mp4"
            w, h = r["lebar_paparan"], r["tinggi_paparan"]
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(part_gif), "-vf",
                            f"setpts=PTS/{k},fps={r['fps']},tpad=stop_mode=clone:stop_duration={scene},"
                            f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
                            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color={r['latar']},format=yuv420p", "-t", f"{scene}", "-an", "-c:v", "libx264",
                            "-crf", "18", "-preset", "slow", "-movflags", "+faststart", str(out)], check=True)
            filem["teks"][f"laju_{c['babak']}"] = speed_label(k, filem["teks"], r["agg"]["idle_s"])
            report[c["babak"]] = {"rakaman": f"docs/media/{name}.cast", "asal_s": round(natural, 2), "laju": k,
                                  "label": speed_label(k, filem["teks"], r["agg"]["idle_s"]), "babak_s": scene}
            print(f"{out.relative_to(ROOT)}: {natural:.1f} s of output at ×{k:g} in a {scene} s scene")
    (V / "klip.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (V / "filem.json").write_text(json.dumps(filem, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("rakam", "gif", "klip"):
        print(__doc__)
        return 2
    if argv[0] == "rakam":
        rakam(argv[1:] or list(NAMES))
    elif argv[0] == "gif":
        gif()
    else:
        klip()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
