# Working rules (transcript-driven video editing)
- Work only inside this folder. Local tools only: python3 (standard library), ffmpeg, ffprobe.
- `raw/meir.mp4` is the talking-head clip to edit. `refs/ref1..ref6.mp4` are six reference videos for the style I want. `words/*.json` hold word-level speech-to-text for each (already done; do not try to run speech-to-text yourself).
- Never modify raw/, refs/ or words/. Edits go to `edits/<version>/` (render.mp4 plus a short report.md). Reusable code goes in `tools/`; saved styles in `styles/`.
- Say plainly what you ran and measured; do not claim anything you did not run. Mark each style parameter as MEASURED (from the references) or CHOSEN (my own decision).
- Footage is NASA public-domain media; see CREDITS.md.
