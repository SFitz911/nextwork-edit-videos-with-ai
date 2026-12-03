# Live Shot Plain

**This file describes version 1 only.** The current style is `styles/live-shot-plain.json` (version 2): the same MEASURED values, plus the CHOSEN and DERIVED values changed by the feedback, and a `rules` block with the generic rules. `tools/style.py build` will not overwrite the version 2 JSON.

Built by `tools/style.py build` from the six references in `refs/` and their word timings in `words/`. Each value is tagged **MEASURED** (computed from the references) or **CHOSEN** (my decision). Where a chosen value was informed by a measurement, the measurement is quoted next to it. The raw numbers are in `analysis/measurements.json`.

## Measured per reference

| ref | frame | duration | words | speech words/min | pauses (count, median, p90, max s) | cuts (count, times s) | integrated LUFS | LRA LU | true peak dBFS |
|---|---|---|---|---|---|---|---|---|---|
| ref1 | 960x540 15.0 fps | 90.0 s | 232 | 184.5 | 2, 0.279, 0.3, 0.305 | 1, [2.8] | -24.5 | 3.5 | -0.4 |
| ref2 | 960x540 15.0 fps | 90.0 s | 183 | 129.9 | 9, 0.459, 1.127, 1.266 | 0, [] | -24.3 | 3.3 | -3.9 |
| ref3 | 960x540 15.0 fps | 90.0 s | 172 | 122.2 | 13, 0.383, 0.571, 0.87 | 0, [] | -22.3 | 3.3 | -0.7 |
| ref4 | 960x540 15.0 fps | 90.0 s | 193 | 165.2 | 16, 0.368, 0.892, 1.211 | 1, [86.47] | -27.2 | 4.3 | -3.6 |
| ref5 | 960x540 15.0 fps | 90.0 s | 103 | 133.1 | 12, 0.47, 2.778, 2.904 | 1, [80.13] | -23.7 | 10.2 | -1.5 |
| ref6 | 960x540 15.0 fps | 90.0 s | 106 | 96.3 | 4, 0.52, 0.676, 0.722 | 2, [39.67, 84.73] | -16.9 | 10.3 | -1.3 |

Cut counts at scene-score thresholds 0.2 / 0.3 / 0.4: ref1 1 / 1 / 1; ref2 0 / 0 / 0; ref3 0 / 0 / 0; ref4 1 / 1 / 1; ref5 1 / 1 / 1; ref6 2 / 2 / 2.

Pauses at -35 dBFS / -30 dBFS silence threshold (count; median s): ref1 2; 0.279 / 16; 0.436; ref2 9; 0.459 / 18; 0.405; ref3 13; 0.383 / 19; 0.401; ref4 16; 0.368 / 26; 0.376; ref5 12; 0.47 / 11; 0.512; ref6 4; 0.52 / 5; 0.62. The count moves a lot with the threshold, so pause values are a range, not a point.

## Style blocks

### `frame`: Frame

Taken straight from the references. Nothing here is a choice.

| parameter | value | tag | number and source |
|---|---|---|---|
| width | 960 px | MEASURED | same in all six refs |
| height | 540 px | MEASURED | same in all six refs |
| fps | 15.0 fps | MEASURED | same in all six refs |

### `caption`: Caption

Chunking is derived from measured speaking pace: words per second of speech, times the on-screen time I chose. Position, size and colour are my choices, because none of the six references carries captions.

| parameter | value | tag | number and source |
|---|---|---|---|
| words_per_chunk | 4 words | CHOSEN | MEASURED speaking pace 2.192 words/s (median of refs) x CHOSEN 2.0 s on screen = 4.4, capped at 7 |
| chunk_seconds | 2.0 s | CHOSEN | how long one caption sits on screen |
| chunk_breaks_at_pause_s | 0.5 s | CHOSEN | MEASURED: at this pause length the refs go a median of 68.75 words between pauses, so the word cap, not the pause, usually ends a caption |
| speaking_pace_wps | 2.192 words/s | MEASURED | per ref: ref1 3.075, ref2 2.165, ref3 2.037, ref4 2.753, ref5 2.218, ref6 1.605 |
| position | lower third, centred, bottom margin 8% of frame height | CHOSEN | none of the six refs carries captions (contact sheets) |
| font_px | 36 px | CHOSEN | about 6.7% of frame height; nothing measured |
| colour | #FFFFFF text, 3 px #000000 outline | CHOSEN | nothing measured |
| max_words | 7 words | CHOSEN |  |

### `zoom`: Zoom

The references are locked-off, one framing per speaker. Every cut is a graphic boundary, so the measured cut rate and shot sizes describe the bumpers, not the speaker. The zoom fit is a whole-image estimate and finds no punch-ins, so the Plain style keeps them off.

| parameter | value | tag | number and source |
|---|---|---|---|
| cut_times_s | {"ref1": [2.8], "ref2": [], "ref3": [], "ref4": [86.47], "ref5": [80.13], "ref6": [39.67, 84.73]} s | MEASURED | scene cuts; each one was checked against the contact sheets: all are graphic boundaries (title card, bumper, lower-third), none join two speaker shots (visual check) |
| cut_rate_per_min_all | 0.67 cuts/min | MEASURED | ffmpeg scene score > 0.3; includes graphic cuts per ref: ref1 0.67, ref2 0.0, ref3 0.0, ref4 0.67, ref5 0.67, ref6 1.33 |
| shot_length_median_s | 45.07 s | MEASURED |  |
| fitted_scale_per_shot | 1.0, 1.0, 1.015, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0 ratio | MEASURED | whole-image zoom between first and last frame of each shot; 1.0 = none |
| punch_in_count | 0 punch-ins | MEASURED | shots fitted at scale >= 1.02 |
| punch_in_enabled | False | CHOSEN | 0 punch-ins measured, so 'Plain' keeps them off |
| punch_in_scale | 1.05 ratio | CHOSEN | only used if punch_in_enabled is switched on |
| punch_in_hold_s | 3.0 s | CHOSEN | only used if punch_in_enabled is switched on |

### `cut`: Cut

Pauses are silences from ffmpeg silencedetect, not word-timestamp gaps: Whisper gives most word gaps as 0.0 s, so they cannot size a pause. Filler words are counted from the transcripts, which may drop them.

| parameter | value | tag | number and source |
|---|---|---|---|
| pause_keep_s | 0.4 s | CHOSEN | MEASURED pause median 0.421 s (p75 0.505 s) across the six refs; rounded to 0.05 s |
| gap_max_s | 0.8 s | CHOSEN | MEASURED pause p90 median 0.784 s; largest pause in any ref 2.9 s |
| long_break_min_s | 3.0 s | CHOSEN | silences this long are treated as graphics or B-roll, not pauses |
| filler_drop | ah, er, erm, hmm, mm, uh, uhm, um | CHOSEN | MEASURED filler tokens in the transcripts: 0 across all six refs |
| discourse_words_kept | actually, like, so, well, yeah | CHOSEN | not dropped; counted for the report only |

### `card`: Card

Graphic cards in the refs were found from the scene cut nearest the start or end, then checked on the contact sheets. Only ref1 has an opening card.

| parameter | value | tag | number and source |
|---|---|---|---|
| opening_card_seen_in | ref1 | MEASURED | 1 of 6 refs (ref1), found by a scene cut in the first 10 s |
| duration_s | 2.8 s | MEASURED | ref1 opening card ends at the first scene cut, 2.8 s |
| closing_cards_seen_in | ref4, ref5 | MEASURED | visual check of the contact sheets: ref4 and ref5 end on a bumper card. ref6's cut at 84.7 s ends its mid-clip lower-third; it is not a closing card |
| text | [SERIES / EVENT]  -  [NAME]  -  [DATE]  -  [WILL CONTINUE MOMENTARILY] | CHOSEN | ref1's card has four lines: series and event, a name, a date, and 'will continue momentarily'. Structure is measured; the words are a placeholder |
| position | full frame: text on the left, portrait on the right, on dark blue | MEASURED | from the ref1 card frame (visual check) |

### `sound`: Sound

Loudness, range and true peak are measured over each full reference. The target is set at the measured median. Room tone is measured in the silences between words.

| parameter | value | tag | number and source |
|---|---|---|---|
| loudness_target_lufs | -24.0 LUFS | CHOSEN | MEASURED integrated loudness, median of refs -24.0 LUFS; target set at that median |
| loudness_range_lu | 3.9 LU | MEASURED | per ref: ref1 3.5, ref2 3.3, ref3 3.3, ref4 4.3, ref5 10.2, ref6 10.3 |
| true_peak_ceiling_dbfs | -1.0 dBFS | CHOSEN | MEASURED ref true-peak median -1.4 dBFS |
| pause_room_tone_median_dbfs | -47.675 dBFS | MEASURED | per ref: ref1 -44.29, ref2 -47.9, ref3 -47.06, ref4 -52.135, ref5 -54.82, ref6 -47.45 |
| speech_median_dbfs | -25.02 dBFS | MEASURED |  |
| quiet_floor_p5_dbfs | -50.827 dBFS | MEASURED | 5th percentile of 0.5 s windows; a music bed raises this |
| music | none | CHOSEN | your instruction: no music |

## Limits

- Six short clips (90 s each), all NASA interviews at 960x540, 15 fps. The style is only as wide as those clips.
- The references do not contain the thing the style is named for: no speaker-to-speaker cuts, no zoom, no captions. Those parameters are CHOSEN, and this file marks them CHOSEN.
- `raw/meir.mp4` is also 960x540 at 15 fps (checked with ffprobe), so the frame values apply to it directly.
- `CREDITS.md` does not match the reference contents for ref4 to ref6. Checked one sheet at a time: ref4 is Randy Bresnik, ref5 is Reid Wiseman, ref6 is Jessica Meir (the same interview as the raw clip). CREDITS.md lists Wheelock, Bresnik and Wiseman for those three. The measurements use the files as they are.
- Shot size between cuts is not measured: there are no speaker-to-speaker cuts to measure it on.
- The zoom fit is a whole-image estimate. It includes camera drift and the speaker moving.
- Pauses come from silence detection at -35 dBFS. The -30 dBFS count is shown for comparison.
