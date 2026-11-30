"""Transcribe the finished video locally and compare the words heard with the script (house check V6).

    python3 video/transkrip.py [video/demo.mp4]   → video/transkrip.json

Runs faster-whisper on this machine (no upload). Compares against the "sari" text of video/skrip.json (the captions;
the speech model writes numbers as digits, as the captions do). The ratio is the share of script words found, in order, in what was heard.
A person still listens once before submission; this only catches a missing or garbled line.
"""
from __future__ import annotations

import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

V = Path(__file__).resolve().parent
MODEL = "small.en"  # a faster-whisper model already in the local cache
PASS_RATIO = 0.85


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower().replace("'", ""))


def audio(mp4: Path):
    """16 kHz mono float samples decoded by ffmpeg (the PyAV build on the host cannot open files for faster-whisper)."""
    import numpy as np

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def main(argv: list[str]) -> int:
    from faster_whisper import WhisperModel

    mp4 = Path(argv[0]) if argv else V / "demo.mp4"
    script = " ".join(b["sari"] for b in json.loads((V / "skrip.json").read_text(encoding="utf-8"))["baris"])
    model = WhisperModel(MODEL, device="cpu", compute_type="int8", local_files_only=True)
    segments, _ = model.transcribe(audio(mp4), language="en", beam_size=5)
    heard = " ".join(s.text.strip() for s in segments)
    a, b = words(script), words(heard)
    matched = sum(block.size for block in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_matching_blocks())
    ratio = round(matched / len(a), 3)
    out = {"engine": f"faster-whisper {MODEL} (local)", "file": str(mp4.relative_to(V.parent)) if mp4.is_relative_to(V.parent) else mp4.name,
           "script_words": len(a), "heard_words": len(b), "word_match_ratio": ratio, "pass_ratio": PASS_RATIO,
           "passed": ratio >= PASS_RATIO, "heard": heard}
    (V / "transkrip.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"script {len(a)} words, heard {len(b)}, match {ratio}")
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
