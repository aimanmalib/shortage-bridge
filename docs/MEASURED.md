# Measured: demo video

Measurements of the demo video (`video/demo.mp4`, built by the house video tool, see decision D17). The video file is
not in the repository; the numbers below are read from `video/JANA.json` and `video/transkrip.json`, which are, and
`tests/test_video.py` checks that this page matches them.

| Check | Measured | Rule | Result |
|---|---|---|---|
| File | SHA-256 `4df05830d50707cb456dbf67886257fe848f2e1c2cf01e244559a627f6e3fe1e`, 38247238 bytes | same hash as `video/JANA.json` | pass |
| Frame size | 1920 × 1080 | 1080p | pass |
| Length (V1) | video 135.7 s | at most 180 s, aim 150 s | pass |
| Audio covers the video (V3) | audio 135.68 s against video 135.7 s | within 0.5 s | pass |
| Loudness (V4) | -16.5 LUFS integrated | -16.5 ± 0.5 LUFS | pass |
| Peak (V5) | -3.1 dBTP | at most -1.5 dBTP | pass |
| Opens on the problem (V7) | first scene and voice from 0.3 s; no silence of 1.5 s or more before 6.1 s (ffmpeg `silencedetect`, -40 dB) | problem heard in the first seconds, no silent title card | pass |
| Closing card | 2.53 s of silence after the last line (ffmpeg `silencedetect`, -40 dB) | about 2 to 3 s | pass |
| Words heard (V6, machine) | 0.86 of 258 caption words heard in order | at least 0.85 | pass |
| Words heard (V6, person) | not yet | the author listens once | waiting |
| Voice | the author's cloned voice, every line from the house voice tool | declared on the closing card | pass |
| Music (V8) | none | music at least 10 dB under the voice | does not apply |

Captions are burned into the picture (47 caption cards). Pictures are real viewer screenshots and real terminal output
(`video/tangkap.py`).

## Where the machine transcript differs

The transcript (`video/transkrip.json`, faster-whisper `small.en` run locally) hears "plan" for "plant", "cloud" for
"Claude", "whole" for "hold" and "Shortish" for "Shortage", and garbles the closing web address. The captions on screen
show the right words. When the author listens, these are the lines to check by ear.
