# Edit v2

Rendered by `tools/transcript_edit.py render v2 styles/live-shot-plain-v2.json` from the same `transcripts/meir.edit.txt` as v1. No cut changed: the captions, zooms and removed spans in `edl.json` match v1 exactly, and the duration is the same (135.801 s). `edits/v1` is untouched (checksums match before and after).

Checked by `tools/check_v2.py` (stdlib pixel scans plus ffmpeg frames and volumedetect). All numbers are in `checks.json`; side-by-side frames are in `fixes/`.

Tags: MEASURED = from the v1 render, the raw clip or a frame; CHOSEN = my decision.

## Feedback 00:00 to 00:03: opening card, name and subtitle too small

**Changed.** Name 72 px to 115.2 px (1.6x, CHOSEN from the request). Subtitle 26 px to 36.4 px (1.4x, CHOSEN). The text is left of x=580, wrapping before the portrait (which starts at x=620). The subtitle now wraps to two lines: "NASA astronaut, live / interview, September 2019". Name and subtitle are one block centred vertically.

**Checked.** `fixes/item1_card.png` at 1.40 s, v1 left and v2 right. Name ink height 46 px to 75 px (ratio 1.63), width 282 px to 453 px (ratio 1.61). Text right edge is x=506 in v2, clear of the portrait at x=620.

**Sure?** Yes on size and clearance (measured). The subtitle's exact size ratio is not a clean number because the wrap changed its line count. Visually the wrap is clean.

## Feedback 00:05 to 00:35, and 01:04 to 01:08: captions small, thin, on the name patch

**Changed.**
- Caption font 36 px to 50.4 px (1.4x, CHOSEN).
- Semi-transparent dark box: black at 60% opacity, 6 px padding (CHOSEN).
- Captions moved below the NASA name tag. The tag ends at y=496 on the raw clip (MEASURED), and at y=507 at the 1.05 punch-in. A 50 px caption with a box does not fit below that at full frame size. So the picture is scaled to 88% and placed at the top, with a navy band below (`#0B1F3A`, the card colour). **This is a change you did not ask for, made to satisfy "below the patch". Say if you would rather keep the full picture and accept the overlap, or reduce the font.** The setting is `frame.picture_scale_for_captions` in the style file; 1.0 restores the full picture.
- Band colour: my first try used black. The box was then black on black and invisible, so I changed the band to navy.
- Bottom margin 12 px. My first try at 6 px put the box bottom at y=539, touching the frame edge.

**Checked.**
- Caption size: the same caption ("previous career as a", 23.34 s) rendered alone. Text width 218 px to 306 px, ratio 1.404. Text ink height 22 px to 32 px, ratio 1.46 (threshold noise is ±1–2 px, so the width ratio is the reliable one).
- The longest caption in v2 is 460 px wide, so nothing wraps or clips.
- Position: v2 caption box at y 471–534 (bottom 6 px above the frame edge).
- Overlap with the name tag, per frame (`fixes/item2_captions.png`, rows at 6.30, 23.34 and 66.60 s). In v1 the caption text overlaps the tag in all three. In v2 there is no overlap, with 28–38 px of clear space between the predicted tag bottom and the box top. The tag position is predicted from the raw box, the zoom and the picture scale; a check on the v2 frame at 30 s (no caption, no zoom) measured the tag within 2–3 px of the prediction.
- Box visibility: box region mean RGB (4, 10, 22) against the band beside it (11, 31, 58). The box is a visibly darker panel.
- Zoom plateau (66.60 s, scale 1.05): tag measured at y 395–444, predicted 393–443.

**Sure?** Fairly sure on size, position and overlap (measured). I did not check the box by eye at full size beyond the composite. The 88% picture size is a judgement call (above).

## Feedback 02:13 to the end: last seconds silent, then stops dead

**Changed.** 1-second fade of picture to black and sound to silence over the last second (134.80 s to 135.80 s), using `fade_out_s` in the style file.

**Checked.**
- Picture: mean luma of the whole frame, v1 stays at 33.4 to the end. v2 is 32.3 at 134.8 s, 18.8 at 135.2 s and 1.1 at 135.7 s (fade working).
- Audio: the last second is already digital silence in v1. Over 134.80 to 135.80 s, mean -91.0 dB in both, max -84.3 dB in v1 and -90.3 dB in v2. The fade is applied (the 134.80 s window changes), but there was no audible sound left to fade, so the audio fade changes nothing you can hear. Integrated loudness is still -24.00 LUFS, true peak -8.50 dBFS (same as v1).
- Frames at 133.50, 134.80, 135.30 and 135.70 s in `fixes/item3_ending.png`.

**Sure?** Yes that the picture fades and that the sound fade is applied. The audio point is a measured fact, and it means the fade does not change the sound. If you want the speaker's last audible words to fade, the audio fade would need to start earlier.

## Also in this version (not asked, but part of the render)

- The picture scale (item 2) is the only visible geometry change. Cuts, captions timing, zoom timing and loudness are unchanged.
- The card is now one text block (name, line break, subtitle). This changed the card layout code in `tools/transcript_edit.py`. If you re-render v1 with the new tool, its card will differ from the v1 file; its captions do not (checked: the v1 style rebuilds `captions.ass` byte for byte).
- Not measured: face-centre position through the zoom. None of the feedback concerns the zoom, and the zoom is unchanged apart from the picture scale.

## Files

- `render.mp4`, `edl.json`, `report.md` (generated), `captions.ass`, `frames/`
- `checks.json`: all measurements and how each was made
- `fixes/item1_card.png`, `fixes/item2_captions.png`, `fixes/item3_ending.png`: v1 left, v2 right
- Style: `styles/live-shot-plain-v2.json` (new file; `styles/live-shot-plain.json` unchanged)
- Tools: `tools/transcript_edit.py` (new optional style keys, with v1 defaults), `tools/check_v2.py` (new)
