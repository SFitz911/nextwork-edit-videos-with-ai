"""One-off migration: styles/live-shot-plain.json v1 -> v2 (rules block added).

Keeps every MEASURED node unchanged (checked before writing).
Run from the work folder: python3 -I analysis/second-clip/bump_style.py
"""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "styles" / "live-shot-plain.json"
st = json.loads(PATH.read_text(encoding="utf-8"))
before = copy.deepcopy(st)


def measured_nodes(node, path=""):
    out = {}
    if isinstance(node, dict):
        if node.get("status") == "MEASURED":
            out[path] = json.dumps(node, sort_keys=True)
        for k, v in node.items():
            out.update(measured_nodes(v, f"{path}/{k}"))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out.update(measured_nodes(v, f"{path}[{i}]"))
    return out


m_before = measured_nodes(before)

# top level: version and what changed
new = {"version": 2,
       "version_note": ("v2: the feedback.md notes from edits/v1 and the v2 changes (edits/v2/report.md) are now "
                        "the generic `rules` block. Measured blocks are unchanged. DERIVED = computed per clip by "
                        "tools/transcript_edit.py at render time from MEASURED and CHOSEN values.")}
for k, v in st.items():
    if k == "built_from":
        v["tags"] = ("MEASURED = computed from the references; CHOSEN = my decision; "
                     "DERIVED = computed per clip at render time by the tool (see rules)")
    new[k] = v
st = new

f = st["frame"]
f["picture_band_colour"] = {"value": "0B1F3A", "status": "CHOSEN",
                            "note": ("colour of the band below the picture; the card background, so the caption box "
                                     "reads as a darker panel (black on black was invisible in v2)")}
f["picture_scale_for_captions"] = {"value": None, "status": "DERIVED", "unit": "ratio",
                                   "note": ("set per clip by rule caption-clear-of-name-patch. The raw clip gives "
                                            "0.88, the value chosen by hand in v2")}

c = st["caption"]
c["font_px"]["value"] = 50.4
c["font_px"]["note"] = ("v1 was 36 px (6.7% of frame height). Feedback 00:05 asked for 1.4 times bigger. "
                        "Rule caption-min-size sets the floor")
c["font_px"].pop("from", None)
c["position"]["value"] = "lower third, centred; bottom edge set by bottom_margin_px"
c["position"]["note"] = "feedback 00:05: below the NASA name patch (rule caption-clear-of-name-patch)"
c["bottom_margin_px"] = {"value": 12, "status": "CHOSEN", "unit": "px",
                         "note": ("MarginV. libass draws the box padding (6 px) outside this margin, so the box "
                                  "bottom lands 6 px above the frame bottom. A 6 px margin touched the frame edge "
                                  "in the v2 first try (rule caption-inside-frame)")}
for key in ("box_colour", "box_opacity", "box_padding_px"):  # now in rule caption-backing-box
    c.pop(key, None)

cd = st["card"]
cd["name_px"] = {"value": 115.2, "status": "CHOSEN", "unit": "px",
                 "note": "v2: 1.6 x the v1 name size (72 px), feedback 00:00"}
cd["subtitle_px"] = {"value": 36.4, "status": "CHOSEN", "unit": "px",
                     "note": "v2: 1.4 x the v1 subtitle size (26 px), feedback 00:00"}
cd["text_margin_right_px"] = {"value": None, "status": "DERIVED", "unit": "px",
                              "note": "set by rule card-text-clear-of-portrait: portrait width 340 px + 40 px gap = 380 px"}
cd["wrap"] = {"value": 0, "status": "CHOSEN",
              "note": "smart wrap (WrapStyle 0) so long lines break before the portrait; v1 used no wrap (2)"}

st.pop("end", None)  # fade_out_s is now in rule fade-out-last-second

st["rules"] = [
    {"id": "caption-min-size",
     "rule": "Captions are at least 9% of the frame height, so they stay readable on a small screen.",
     "parameters": {
         "min_font_frac_of_height": {"value": 0.09, "status": "CHOSEN",
                                     "note": "v1 captions were 6.7% of height; feedback asked for 1.4 times that (9.3%)"}},
     "feedback": "feedback.md line 4 (00:05 to 00:35): captions small and thin; make them about 1.4 times bigger."},
    {"id": "caption-backing-box",
     "rule": ("Every caption sits on a semi-transparent dark box, so it reads over whatever picture or text is "
              "behind it. The tool always draws the box; it does not measure how busy the background is. "
              "The box colour must differ from the band colour, or the box is invisible."),
     "parameters": {
         "colour": {"value": "000000", "status": "CHOSEN", "note": "black box"},
         "opacity": {"value": 0.6, "status": "CHOSEN", "unit": "ratio", "note": "60% opaque"},
         "padding_px": {"value": 6, "status": "CHOSEN", "unit": "px", "note": "padding around the caption text"}},
     "feedback": ("feedback.md line 4 (00:05): put a semi-transparent dark box behind them. edits/v2/report.md: "
                  "a black box on a black band was invisible, so the band was changed to navy.")},
    {"id": "caption-clear-of-name-patch",
     "rule": ("Captions stay clear of the subject's name patch and other bright on-screen text. The tool finds the "
              "patch in the speaker's shots (bright pixels in a search window, median over sampled caption times), "
              "then shrinks the picture, top-aligned with a band below, until the caption box is at least "
              "clearance_px below the patch at the peak punch-in. The check is vertical only, which is conservative."),
     "parameters": {
         "search_x0": {"value": 0.46, "status": "CHOSEN", "unit": "fraction of width",
                       "note": "lower-middle of the chest, where the name tag sits in the raw clip and in ref6"},
         "search_y0": {"value": 0.75, "status": "CHOSEN", "unit": "fraction of height"},
         "search_x1": {"value": 0.65, "status": "CHOSEN", "unit": "fraction of width"},
         "search_y1": {"value": 0.95, "status": "CHOSEN", "unit": "fraction of height"},
         "luma_threshold": {"value": 150, "status": "CHOSEN", "unit": "0-255",
                            "note": "same threshold as tools/check_v2.py"},
         "samples": {"value": 12, "status": "CHOSEN", "unit": "caption times",
                     "note": "spread evenly over the captions"},
         "clearance_px": {"value": 25, "status": "CHOSEN", "unit": "px",
                          "note": "v2 had about 25 px between the patch and the caption box at 88%"},
         "min_picture_scale": {"value": 0.75, "status": "CHOSEN", "unit": "ratio",
                               "note": "below this the tool stops with an error"}},
     "feedback": ("feedback.md line 4 (00:05): captions sit right on top of the NASA name patch; move them below "
                  "the name patch. v2 scaled the picture to 88% to make room.")},
    {"id": "caption-inside-frame",
     "rule": "The caption box stays at least min_clearance_px inside the bottom edge of the frame.",
     "parameters": {
         "min_clearance_px": {"value": 6, "status": "CHOSEN", "unit": "px",
                              "note": "a 6 px margin in v2's first try put the box bottom at y=539 of 540; checked by the tool"}},
     "feedback": "edits/v2/report.md: the first try at a 6 px margin put the box bottom at y=539 of 540."},
    {"id": "fade-out-last-second",
     "rule": "Fade the picture to black and the sound to silence over the last second of the content.",
     "parameters": {
         "fade_out_s": {"value": 1.0, "status": "CHOSEN", "unit": "s"}},
     "feedback": ("feedback.md line 5 (02:13 to the end): the last couple of seconds are a silent held smile, then "
                  "the video stops dead. Add a 1 second fade of picture and sound.")},
    {"id": "card-text-size",
     "rule": "The opening-card name is at least 20% of the frame height, and the subtitle at least 6.5%.",
     "parameters": {
         "name_min_frac_of_height": {"value": 0.2, "status": "CHOSEN"},
         "subtitle_min_frac_of_height": {"value": 0.065, "status": "CHOSEN"}},
     "feedback": ("feedback.md line 3 (00:00 to 00:03): name and subtitle too small for the frame; make the name "
                  "about 1.6 times bigger and the subtitle about 1.4 times.")},
    {"id": "card-text-clear-of-portrait",
     "rule": ("Card text stays left of the portrait with a gap, and long lines wrap rather than run under it. "
              "The text right margin is the portrait width plus the gap."),
     "parameters": {
         "portrait_width_px": {"value": 340, "status": "CHOSEN", "unit": "px", "note": "same width as the v1 card"},
         "gap_px": {"value": 40, "status": "CHOSEN", "unit": "px"},
         "wrap": {"value": 0, "status": "CHOSEN", "note": "smart wrap (WrapStyle 0)"}},
     "feedback": ("feedback.md line 3 (00:00 to 00:03): keep the text on the left, wrapping onto more lines if "
                  "needed so nothing runs under the portrait.")},
]

m_after = measured_nodes(st)
assert m_before.keys() == m_after.keys(), set(m_before) ^ set(m_after)
changed = [k for k in m_before if m_before[k] != m_after[k]]
assert not changed, changed
assert st["built_from"]["references"] == before["built_from"]["references"]
print(f"measured nodes checked: {len(m_before)}; changed: {len(changed)}")

PATH.write_text(json.dumps(st, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("wrote", PATH.relative_to(ROOT))
