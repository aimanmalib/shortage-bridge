"""Measure the silences of the finished video (decision D25, PASTE board: at most 1.5 s after a line).

    python3 video/senyap.py [video/demo.mp4]   → video/senyap.json

ffmpeg `silencedetect` at the threshold and minimum length in video/filem.json "senyap". Reports every silence, the
longest one between two lines, the closing silence (after the last line) and the share of the film without voice.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

V = Path(__file__).resolve().parent


def silences(log: str, length: float) -> list[tuple[float, float]]:
    """(start, end) pairs from ffmpeg silencedetect output; an open silence at the end runs to `length`."""
    out, start = [], None
    for kind, value in re.findall(r"silence_(start|end): (-?[\d.]+)", log):
        if kind == "start":
            start = max(0.0, float(value))
        elif start is not None:
            out.append((round(start, 2), round(float(value), 2)))
            start = None
    if start is not None:
        out.append((round(start, 2), round(length, 2)))
    return out


def summary(spans: list[tuple[float, float]], length: float) -> dict:
    gaps = [round(b - a, 2) for a, b in spans]
    closing = gaps[-1] if spans and spans[-1][1] >= length - 0.05 else 0.0
    inner = gaps[:-1] if closing else gaps
    return {"length_s": round(length, 2), "silences": [list(s) for s in spans], "total_s": round(sum(gaps), 2),
            "share": round(sum(gaps) / length, 3), "longest_between_lines_s": max(inner, default=0.0),
            "closing_s": closing}


def main(argv: list[str]) -> int:
    mp4 = Path(argv[0]) if argv else V / "demo.mp4"
    cfg = json.loads((V / "filem.json").read_text(encoding="utf-8"))["senyap"]
    length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                                  capture_output=True, text=True, check=True).stdout)
    log = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(mp4), "-af",
                          f"silencedetect=noise={cfg['ambang_db']}dB:d={cfg['min_s']}", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    result = dict(summary(silences(log, length), length), threshold_db=cfg["ambang_db"], min_s=cfg["min_s"],
                  file=mp4.name)
    (V / "senyap.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(f"silence {result['total_s']} s of {result['length_s']} s ({result['share']:.0%}); longest between lines "
          f"{result['longest_between_lines_s']} s; closing {result['closing_s']} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
