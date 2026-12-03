# Edit v1

Built by `tools/transcript_edit.py render` from `transcripts/meir.edit.txt`, styled from `styles/live-shot-plain.json`.

## Duration

- Source 150.000 s; cut content 133.000 s; card 2.800 s; expected 135.800 s.
- Render (ffprobe): 135.801 s, 960x540 at 15 fps.
- Words kept 405 of 439; bracketed lines 2; pauses shortened 5; long breaks left as is 3.

## Loudness (measured on render.mp4 with ebur128)

- Integrated -24.00 LUFS (target -24.0 LUFS).
- True peak -8.50 dBFS (ceiling -1.0 dBFS).
- Loudness range 8.00 LU.

## Captions

- 105 captions, 405 words (every kept word is in one caption). Max 4 words, max 2.0 s on screen; a pause of 0.5 s or more on the output timeline starts a new caption.
- Timing: each caption shows from its first word's start to its last word's end (word edges snapped to silence where Whisper put them inside one).
- Full list with times: `captions.ass` and `edl.json` (`captions`).

## Zooms (slow punch-ins)

- 4 punch-ins, scale 1.00 -> 1.05 over 3.0 s, hold 3.0 s, back over 3.0 s (linear). Captions are not zoomed.
  - 1: starts 32.80 s (00:32.80), top of ramp at 35.80 s (00:35.80), ends 41.80 s (00:41.80)
  - 2: starts 63.08 s (01:03.08), top of ramp at 66.08 s (01:06.08), ends 72.08 s (01:12.08)
  - 3: starts 93.21 s (01:33.21), top of ramp at 96.21 s (01:36.21), ends 102.21 s (01:42.21)
  - 4: starts 124.30 s (02:04.30), top of ramp at 127.30 s (02:07.30), ends 133.30 s (02:13.30)

## Card

- Opening card 2.8 s at 0.0 s: name `Jessica Meir`, subtitle `NASA astronaut, live interview, September 2019`, background `#0B1F3A`, portrait is a still from raw at 40.0 s on the right. Card audio is silent; the speech starts after it.

## Style parameters used

Tags: MEASURED = from the references or the transcript; CHOSEN = my decision.

| parameter | value | tag |
|---|---|---|
| pause_keep_s | 0.4 | CHOSEN |
| gap_max_s | 0.8 | CHOSEN |
| long_break_min_s | 3.0 | CHOSEN |
| loudness_target_lufs | -24.0 | CHOSEN |
| true_peak_ceiling_dbfs | -1.0 | CHOSEN |
| words_per_chunk | 4 | CHOSEN |
| chunk_seconds | 2.0 | CHOSEN |
| chunk_breaks_at_pause_s | 0.5 | CHOSEN |
| font_px | 36 | CHOSEN |
| caption_colour | FFFFFF | CHOSEN |
| caption_margin_frac | 0.08 | CHOSEN |
| punch_in_enabled | True | CHOSEN |
| punch_in_scale | 1.05 | CHOSEN |
| punch_in_hold_s | 3.0 | CHOSEN |
| punch_in_ramp_s | 3.0 | CHOSEN |
| punch_in_every_s | 30.0 | CHOSEN |
| card_duration_s | 2.8 | MEASURED |
| card_background | #0B1F3A | CHOSEN |
| card_name | Jessica Meir | CHOSEN |
| card_subtitle | NASA astronaut, live interview, September 2019 | CHOSEN |
| card_portrait_source_s | 40.0 | CHOSEN |

## Bracketed lines

- line 6 at 00:01.04: `[[You speak often of growing up in Northern Maine and Caribou.]]`
- line 7 at 00:05.40: `[[Tell me what you kind of, anything about that experience of growing up in Northern Maine that prepared you for this next experience?]]`

## Frames

- `frames/card.png` at 1.40 s
- `frames/caption.png` at 23.34 s
- `frames/zoom_mid.png` at 37.30 s
- `frames/end.png` at 135.70 s

What the frames show (looked at each PNG):

- **card.png (1.40 s):** full-frame dark blue (#0B1F3A). "Jessica Meir" in bold white on the left, the one-line subtitle below it in lighter type. On the right, a 340 px portrait still from raw at 40 s, with the NASA patch and name tag visible. No caption on this frame.
- **caption.png (23.34 s):** the speaker, full frame, with the white caption "previous career as a" in the lower third, outlined in black, centred. This is inside the cut content, after the first 2.8 s card. No punch-in is active here (the first starts at 32.80 s).
- **zoom_mid.png (37.30 s):** the middle of punch-in 1's top plateau (35.80 to 38.80 s). The caption "as a foodie. So" is the same size as in the other frames, so captions are not zoomed. The picture is slightly tighter than in caption.png, but the magnification is small (about 5%). I did not measure the zoom on the render itself; see Checks.
- **end.png (135.70 s):** the last video frame. Full frame, no zoom (punch-in 4 ends at 133.30 s), and no caption (the last caption ends at 132.91 s, "space.").

## Checks run

- `ffprobe` on render.mp4: container 135.801 s; video stream 2037 frames at 15 fps (135.799 s); audio 135.801 s. Output is 960x540 H.264 with AAC mono.
- `ffmpeg ebur128` on render.mp4 (the tool's `loudness_summary`): -24.00 LUFS integrated, -8.50 dBFS true peak, 8.00 LU loudness range.
- This ffmpeg has no `eval=frame` option on `crop`, so the first zoom attempt failed. The zoom is `zoompan` now. I checked that zoompan's frame counter `on` starts at 0 (framemd5 on a test clip: only frame 0 changed when the zoom was set for it only at on=0).
- The first full render failed with ffmpeg exit 228 (-28, ENOSPC). the disk had 65 MB free, and my partial v1 files from the failed runs took 47 MB of that. I removed those partial files (not the other folders), and the tool now deletes each intermediate once the next step has used it.
- The first `end` frame was not written: a seek to 135.75 s is past the last video frame (135.733 s). The end pick is now 1.5 frames before the end.
- Not done: I did not measure the zoom magnification on the rendered frames, and I did not check caption words against audio by ear.
