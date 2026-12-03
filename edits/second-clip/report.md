# Edit second-clip: ref6 rendered with the rules-based style

Clip: `refs/ref6.mp4` with `words/ref6.json` (the second reference interview, Jessica Meir, 90 s). Style: `styles/live-shot-plain.json`, version 2. Command: `tools/transcript_edit.py render second-clip styles/live-shot-plain.json --clip clips/ref6.json`. No style value was changed for this clip. `clips/ref6.json` holds only inputs: the paths, the subject shown on the card (name "Jessica Meir", read from the on-screen tag), and a speaker frame for the card portrait (20.0 s). `transcripts/ref6.edit.txt` was made by `init --clip` with no brackets, so every word is kept.

Output: 91.8 s, 960x540 at 15 fps (ffprobe). Loudness -24.00 LUFS, true peak -8.40 dBFS, loudness range 11.10 LU (ebur128 on render.mp4). 106 of 106 words kept, 28 captions, 2 punch-ins.

Tags: MEASURED = from the clip or a frame; CHOSEN = my decision; DERIVED = computed for this clip by the tool.

## Rules applied

All seven rules in the style's `rules` block ran on this clip. Effects are from `edl.json` (`rules_applied`):

1. **caption-min-size** (9% of frame height). Font 50.4 px, floor 48.6 px. The style value was already above the floor, so it was kept.
2. **caption-backing-box**. Black box at 60% opacity, 6 px padding, on every caption. The band (#0B1F3A) differs from the box, so the box is visible (frame 1 below).
3. **caption-clear-of-name-patch**. The tool found the name tag in 11 of 12 sampled caption frames. Median box x 483–594, y 438–493; 90th-percentile bottom y = 495. At the 1.05 peak zoom the bottom is at y = 506.25. The caption box top is at y = 471.6. The picture was scaled to 0.88 (top-aligned, band below), which leaves a 26.1 px gap (rule clearance: 25 px). The scale is DERIVED.
4. **caption-inside-frame**. Box bottom 6 px above the frame bottom (minimum 6).
5. **fade-out-last-second**. 1 s fade of picture and sound at the end.
6. **card-text-size**. Name 115.2 px (floor 108 px), subtitle 36.4 px (floor 35.1 px).
7. **card-text-clear-of-portrait**. Text right margin 380 px (portrait 340 px + gap 40 px), wrap on.

The same rules also render the raw clip correctly. With the bumped style, `tools/transcript_edit.py render` on `raw/meir.mp4` gives a `captions.ass` byte-identical to `edits/v2`, and the rule derives the same 0.88 picture scale. That was a scratch run, deleted afterwards.

## Frames I looked at

1. **`frames/caption.png`, 21.93 s.** No zoom at this time. The caption "those." sits on its dark box below the name tag, with the picture scaled above it and the navy band below. Measured on the frame: tag bottom at y = 435, box top at y = 471 (down one column the luma steps from 27 to 9, so the box edge is there), a gap of 36 px. The box is visible against the band.
2. **`frames/zoom_mid.png`, 38.31 s.** On the 1.05 punch-in plateau, no caption on screen. Measured tag bottom y = 444; the prediction was 445.4. A caption here would have its box top at y = 471.6, so the clearance at peak zoom is about 27 px.
3. **`analysis/second-clip/ref6_render_69.6.png`, 69.6 s.** The caption "Thank you." on the graphic card, not on the speaker. See "did not carry over".

I checked the end fade by luma rather than by eye: picture mean luma 32.6 at 90.8 s, 14.0 at 91.3 s, 1.1 at 91.7 s. The audio over the last second is near silence (mean -90.3 dB, max -72.2 dB), so the audio fade changes nothing you can hear. The same happened in the raw clip.

## What did not carry over

- **The graphic card (about 40 s to 85 s in the clip).** The rules assume speaker shots. The graphic has no speaker. One speech line, "Thank you." at 67.5 to 68.1 s in the clip, is captioned over the graphic. Its caption box, at y 471, also touches the bottom edge of the graphic. No rule covers this.
- **A punch-in on the graphic.** The second punch-in (69.4 to 78.4 s on the final timeline) starts at that caption and zooms the graphic. Punch-ins start at the first caption after each 30 s, whatever is on screen.
- **The 31 s silent graphic is kept as it is.** The long-break rule leaves silences of 3 s or more alone, so about 31 s of still card sits in the output with no speech.
- **The name-patch search is for a name tag on the chest.** Its window (lower-middle of the frame) is a CHOSEN parameter, so a tag or caption placed elsewhere would not be found. The rule then leaves the picture at full size and says so in the report.
- **The caption background is not measured for busyness.** The box is always drawn, as the feedback asked for captions over the picture. The rule text says so.
- **Source labels.** `words/ref6.json` names its source as `refs/ref7.mp4`, which is not in `refs/`. `CREDITS.md` lists ref6 as a Reid Wiseman interview, but the on-screen name is Jessica Meir (as in the raw clip). I used the on-screen name. I checked that the word timings match ref6's own audio: 88% of word time is above -35 dBFS, and 2 of 106 words fall wholly in silence. That shows the timings line up with the audio. It does not check the transcript text, which I cannot verify here.

## Change made during this run

The first ref6 render had a bad patch sample: a caption over the graphic gave a 182 px box, which is not a name tag. The median absorbed it, but I added a size check to the rule (a box must be 8 to 16% of frame width and 6 to 14% of frame height, the measured tag size) and re-rendered. The change is to the generic rule, found on this clip; it is not a ref6 setting. All 12 raw-clip samples pass it.

## Files

- `render.mp4`, `captions.ass`, `edl.json` (includes `rules_applied` and `name_patch` with every sample box), `frames/` (card, caption, zoom_mid, end)
- `analysis/second-clip/` holds my scratch checks (alignment, patch detection, frame measurements, the style bump script). It is not part of the render.
- The tool writes `report.md` on every render. This file replaces that generated report; re-rendering overwrites it.
