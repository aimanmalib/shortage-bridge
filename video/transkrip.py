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


# The captions write some small numbers as words ("two plants") and the speech model writes them as digits ("2 plans"),
# or the other way round. Both sides are compared with these words as digits (D25); the plain ratio is kept too.
NUMBER_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
                "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12"}


def as_digits(ws: list[str]) -> list[str]:
    return [NUMBER_WORDS.get(w, w) for w in ws]


def ratio(script: list[str], heard: list[str]) -> float:
    matched = sum(block.size for block in difflib.SequenceMatcher(a=script, b=heard, autojunk=False).get_matching_blocks())
    return round(matched / len(script), 3)


def score(script: str, heard: str) -> dict:
    a, b = words(script), words(heard)
    plain, digits = ratio(a, b), ratio(as_digits(a), as_digits(b))
    return {"script_words": len(a), "heard_words": len(b), "word_match_ratio": digits, "plain_ratio": plain,
            "pass_ratio": PASS_RATIO, "passed": digits >= PASS_RATIO}


def main(argv: list[str]) -> int:
    """`--rescore` compares the heard text already in video/transkrip.json again, without running the speech model."""
    script = " ".join(b["sari"] for b in json.loads((V / "skrip.json").read_text(encoding="utf-8"))["baris"])
    if argv[:1] == ["--rescore"]:
        old = json.loads((V / "transkrip.json").read_text(encoding="utf-8"))
        out = {"engine": old["engine"], "file": old["file"], **score(script, old["heard"]), "heard": old["heard"]}
    else:
        from faster_whisper import WhisperModel

        mp4 = Path(argv[0]) if argv else V / "demo.mp4"
        model = WhisperModel(MODEL, device="cpu", compute_type="int8", local_files_only=True)
        segments, _ = model.transcribe(audio(mp4), language="en", beam_size=5)
        heard = " ".join(s.text.strip() for s in segments)
        out = {"engine": f"faster-whisper {MODEL} (local)",
               "file": str(mp4.relative_to(V.parent)) if mp4.is_relative_to(V.parent) else mp4.name,
               **score(script, heard), "heard": heard}
    a, b, ratio_ = out["script_words"], out["heard_words"], out["word_match_ratio"]
    (V / "transkrip.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"script {a} words, heard {b}, match {ratio_} (plain {out['plain_ratio']})")
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
