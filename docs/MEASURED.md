# Measured: demo video

Measurements of the demo video (`video/demo.mp4`, built by the house video tool, see decision D17). The video file is
not in the repository; the numbers below are read from `video/JANA.json` and `video/transkrip.json`, which are, and
`tests/test_video.py` checks that this page matches them.

| Check | Measured | Rule | Result |
|---|---|---|---|
| File | SHA-256 `a04ffd9612cdf6ef8486c0896ed7394da0b6a67bcaaa09859cfe37abda22266e`, 36892644 bytes | same hash as `video/JANA.json` | pass |
| Frame size | 1920 × 1080 | 1080p | pass |
| Length (V1) | video 112.367 s | at most 180 s, aim 125 s (v2 board) | pass |
| Audio covers the video (V3) | audio 112.362 s against video 112.367 s | within 0.5 s | pass |
| Loudness (V4) | -16.5 LUFS integrated | -16.5 ± 0.5 LUFS | pass |
| Peak (V5) | -3.1 dBTP | at most -1.5 dBTP | pass |
| Opens on the problem (V7) | first scene and voice from 0.3 s; first silence of 0.5 s or more starts at 6.12 s (ffmpeg `silencedetect`, -40 dB) | problem heard in the first seconds, no silent title card | pass |
| Closing card | 2.25 s of silence after the last line (ffmpeg `silencedetect`, -40 dB) | about 2 to 3 s | pass |
| Pauses between lines | longest 1.38 s; all silence 16.61 s, 15 % of the video (`video/senyap.py`, -40 dB, at least 0.5 s) | at most 1.5 s after a line (v1: 3.3 s, 29 %) | pass |
| Panel width | narrowest picture frame 86 % of the 1920 px width (`video/lebar.json`) | at least 80 % (v1: 35 to 50 %) | pass |
| Terminal scenes | Q1: `docs/media/q1.cast`, pauses cut to 1 s (`video/klip.json`); live update: the patch, then steps 4–6 of `docs/media/live.cast` line by line with the lines the voice names lit, 101 answer-JSON lines replaced by one row that counts them (`video/panel.py`, decision D32) | real recordings, what was cut stated on screen | pass |
| Subtitles | `video/demo.srt`, the burned caption cards (`video/srt.py`) | a .srt next to the video | pass |
| Words heard (V6, machine) | 0.868 of 258 caption words heard in order, small numbers compared as digits (0.849 word for word) | at least 0.85 | pass |
| Words heard (V6, person) | not yet | the author listens once | waiting |
| Voice | the author's cloned voice, every line from the house voice tool | declared on the closing card | pass |
| Music (V8) | none | music at least 10 dB under the voice | does not apply |

Captions are burned into the picture (47 caption cards). Pictures are real viewer screenshots and real terminal output
(`video/tangkap.py`); the Q1 scene plays a real asciinema recording (`video/rakam.py`, decision D25) and the live-update scenes show the lines
of one (`video/panel.py`, decision D32).

## Where the machine transcript differs

The transcript (`video/transkrip.json`, faster-whisper `small.en` run locally) hears "plan" for "plant", "cloud" for
"Claude", "whole" for "hold", "trap" for "truck", "sides" for "cites" and "write" for "right", and garbles the closing
web address. The captions on screen
show the right words. When the author listens, these are the lines to check by ear.
