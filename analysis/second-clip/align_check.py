#!/usr/bin/env python3
"""Scratch check: do the word timings in words/ref6.json fall on speech in refs/ref6.mp4?

Run from the work folder with: python3 -I analysis/second-clip/align_check.py
Reads the audio of refs/ref6.mp4 through ffmpeg (16 kHz mono), 50 ms RMS windows.
"""
import array
import json
import math
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RATE = 16000
out = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i",
                      str(ROOT / "refs" / "ref6.mp4"), "-vn", "-ac", "1", "-ar", str(RATE),
                      "-f", "s16le", "-"], capture_output=True, check=True).stdout
a = array.array("h")
a.frombytes(out)
win = RATE // 20  # 50 ms


def db_of(i0, i1):
    acc = 0
    for v in a[i0:i1]:
        acc += v * v
    n = max(1, i1 - i0)
    rms = math.sqrt(acc / n) / 32768.0
    return 20 * math.log10(rms) if rms > 0 else -120.0


# Speech-activity map: 50 ms windows above -35 dBFS.
act = [db_of(i, i + win) > -35.0 for i in range(0, len(a) - win, win)]
frac_active = sum(act) / len(act)

doc = json.loads((ROOT / "words" / "ref6.json").read_text(encoding="utf-8"))
words = [w for s in doc["segments"] for w in s.get("words", []) if w["w"].strip()]
hit = tot = 0
word_db = []
for w in words:
    i0 = int(w["start"] * RATE / win)
    i1 = max(i0 + 1, int(w["end"] * RATE / win))
    flags = act[i0:i1]
    hit += sum(flags)
    tot += len(flags)
    word_db.append(db_of(int(w["start"] * RATE), int(w["end"] * RATE)))
word_active_share = hit / tot if tot else 0.0
# Words whose span is mostly silent: a misaligned transcript would have many.
silent_words = sum(1 for d in word_db if d < -35.0)

print(json.dumps({
    "source_field_in_words_json": doc.get("source"),
    "words": len(words),
    "clip_duration_s": round(len(a) / RATE, 2),
    "share_of_clip_above_-35dB": round(frac_active, 3),
    "share_of_word_time_above_-35dB": round(word_active_share, 3),
    "words_whose_whole_span_is_below_-35dB": silent_words,
    "words_total": len(words),
}, indent=1))
