# Transcript cut demo

Run with `tools/transcript_edit.py` on `raw/meir.mp4` (150.000 s, 960x540, 15 fps) and `words/meir.json`.

Sequence that was run:

1. `init`: wrote `transcripts/meir.edit.txt` (23 sentence lines, 439 words).
2. Bracketed the interviewer's question (the two sentences before her answer) and rendered `t1`.
3. Also bracketed the sentence in her answer about her previous career, rendered `t2`.
4. Removed the brackets from that sentence, rendered `t3`.

## Durations

Measured with `ffprobe -show_entries format=duration` on each `render.mp4`:

| version | cut | duration (ffprobe) | duration (edl.json, expected) |
|---|---|---|---|
| t1 | interviewer's question | 133.001 s | 133.000 s |
| t2 | question + previous-career sentence | 128.068 s | 128.067 s |
| t3 | question only (career sentence restored) | 133.001 s | 133.000 s |

- t3 is longer than t2: 133.001 s vs 128.068 s, a difference of 4.933 s, which is the career sentence.
- t3 matches t1: both 133.001 s, and their `edl.json` cut plans (removed intervals, pieces, pauses, long breaks) are identical.

## Bracketed lines

Exact lines from `transcripts/meir.edit.txt` as they were bracketed:

- t1, line 6, `00:01.04`: `00:01.04 | [[You speak often of growing up in Northern Maine and Caribou.]]`
- t1, line 7, `00:05.40`: `00:05.40 | [[Tell me what you kind of, anything about that experience of growing up in Northern Maine that prepared you for this next experience?]]`
- t2 only, line 10, `00:32.75`: `00:32.75 | [[That was something that got me interested in my previous career as a physiologist and a biologist.]]`

Those two sentences are the interviewer's question. Her answer to it starts at 00:14.81. The other interviewer lines (00:45.00, 00:49.84, 01:33.36, 02:17.97) are not bracketed.

Filler words: none bracketed. The transcript has no tokens from the style's filler list (um, uh, uhm, erm, ah, hmm, mm, er). The style keeps discourse words (well, so, actually, like, yeah), so those were not cut either.

## What the cut did

- Removed 0.000 to 14.881 s in t1 (the question plus the lead-in silence). The first kept audio is 14.867 s, with 0.4 s of silence before her speech.
- In t2 the career sentence is removed from 32.55 to 37.91 s. The join keeps 0.2 s of silence on each side, so about 0.4 s in total.
- Pauses over 0.8 s inside the kept speech were shortened to 0.4 s. This includes pauses in the interviewer's turns, because only the question was cut. Silences of 3.0 s or more were left as they are, per the style. The 3.1 s of silence after her last word is also left, because it is not between two words.

Full details are in `edits/t1/edl.json`, `edits/t2/edl.json` and `edits/t3/edl.json`.
