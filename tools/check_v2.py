#!/usr/bin/env python3
"""Measures the v2 feedback fixes against v1. Reads edits/v1 and edits/v2 (never writes v1).

Run from the work folder; standard library only, ffmpeg/ffprobe do the media work:

    python3 -I tools/check_v2.py

Writes:
    edits/v2/checks.json      every number below, with how it was measured
    edits/v2/fixes/*.png      v1 (left) | v2 (right), one row per timestamp
Scratch frames go to analysis/v2/tmp and are removed at the end.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W, H = 960, 540
CARD_S = 2.8
DIRS = {"v1": ROOT / "edits" / "v1", "v2": ROOT / "edits" / "v2"}
RAW = ROOT / "raw" / "meir.mp4"
TMP = ROOT / "analysis" / "v2" / "tmp"
FIXES = DIRS["v2"] / "fixes"
FF = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]

# Name tag ("JESSICA MEIR" patch) bounding box in raw pixels, measured below by measure_tag().
TAG = None

# Timestamps on the final timeline (output seconds), one row each in the side-by-side PNGs.
ITEMS = {
    "item1_card": [("card", 1.40)],
    "item2_captions": [("00:06", 6.30), ("00:23", 23.34), ("01:06", 66.60)],
    "item3_ending": [("02:13", 133.50), ("02:14", 134.80), ("02:15", 135.30), ("02:15", 135.70)],
}


def lum(r, g, b):
    return (299 * r + 587 * g + 114 * b) // 1000


def grab_rgb(path, t):
    p = subprocess.run(FF + ["-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, check=True)
    if len(p.stdout) != W * H * 3:
        sys.exit(f"check_v2: frame at {t} s from {path} has {len(p.stdout)} bytes")
    return p.stdout


def caption_canvas(version, t_out):
    """The captions alone, on mid grey, at output time t_out (captions.ass is content-timed)."""
    tc = t_out - CARD_S
    p = subprocess.run(FF + ["-f", "lavfi", "-i", f"color=c=0x808080:s={W}x{H}:r=15:d={tc + 1:.3f}",
                             "-vf", "subtitles=captions.ass", "-ss", f"{tc:.3f}", "-frames:v", "1",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       cwd=str(DIRS[version]), capture_output=True, check=True)
    return p.stdout


def scan(buf, x0, y0, x1, y1, pred):
    """Bounding box (x0, y0, x1, y1) of pixels matching pred inside the region, or None."""
    xs, ys = [], []
    for y in range(y0, y1):
        row = y * W * 3
        for x in range(x0, x1):
            i = row + x * 3
            if pred(buf[i], buf[i + 1], buf[i + 2]):
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


def row_bands(buf, x0, y0, x1, y1, pred):
    """Groups of consecutive rows that contain matching pixels: [(ytop, ybot, xleft, xright)]."""
    rows = {}
    for y in range(y0, y1):
        row = y * W * 3
        xs = [x for x in range(x0, x1) if pred(buf[row + x * 3], buf[row + x * 3 + 1],
                                                buf[row + x * 3 + 2])]
        if xs:
            rows[y] = (min(xs), max(xs))
    bands, cur = [], []
    for y in sorted(rows):
        if cur and y - cur[-1] > 1:
            bands.append(cur)
            cur = []
        cur.append(y)
    if cur:
        bands.append(cur)
    out = []
    for b in bands:
        xl = min(rows[y][0] for y in b)
        xr = max(rows[y][1] for y in b)
        out.append([b[0], b[-1], xl, xr])
    return out


def size(box):
    return {"x0": box[0], "y0": box[1], "x1": box[2], "y1": box[3],
            "w": box[2] - box[0] + 1, "h": box[3] - box[1] + 1}


def is_white(r, g, b):
    return min(r, g, b) >= 235


def is_dark(r, g, b):
    return lum(r, g, b) <= 110


def is_bright(r, g, b):
    return lum(r, g, b) >= 150


def measure_caption(version, t_out):
    buf = caption_canvas(version, t_out)
    text = scan(buf, 0, 380, W, H, is_white)
    dark = scan(buf, 0, 380, W, H, is_dark)
    return {"t_out_s": t_out,
            "text": size(text) if text else None,
            "dark_box_or_outline": size(dark) if dark else None}


def measure_card(version):
    buf = grab_rgb(DIRS[version] / "render.mp4", 1.40)
    bands = row_bands(buf, 0, 0, 620, H, is_bright)
    right = max(b[3] for b in bands) if bands else None
    return {"bands": [size([b[2], b[0], b[3], b[1]]) for b in bands],
            "text_right_edge_x": right,
            "portrait_left_x": 620,
            "clear_of_portrait": right is not None and right < 620}


def measure_tag_on_frame(version, t, y1=520):
    """Bright tag outline in a frame: its box, for the position check. y1 stops the scan above
    any caption, so the caption's white text is not read as tag."""
    buf = grab_rgb(DIRS[version] / "render.mp4", t)
    return size(scan(buf, 468, 380, 600, y1, is_bright))


def zoom_at(t, zooms, ramp):
    env = 0.0
    for z in zooms:
        s, e = z["start_output_s"], z["end_output_s"]
        a = min(1.0, max(0.0, (t - s) / ramp))
        b = min(1.0, max(0.0, (e - t) / ramp))
        env += a * b
    return 1.0 + (z_scale_delta(zooms)) * env


def z_scale_delta(zooms):
    return (zooms[0]["scale_at_top"] - 1.0) if zooms else 0.0


def predict_tag(version, t, zooms, ramp, tag):
    """Where the name tag is at output time t: punch-in about the frame centre, then (v2 only)
    the picture scaled to picture_scale and placed at the top with black below."""
    z = zoom_at(t, zooms, ramp)
    x0, y0, x1, y1 = tag
    u0, u1 = (x0 - W / 2) * z + W / 2, (x1 - W / 2) * z + W / 2
    v0, v1 = (y0 - H / 2) * z + H / 2, (y1 - H / 2) * z + H / 2
    if version == "v2":
        sw, sh = PICTURE_SW, PICTURE_SH
        ox = (W - sw) // 2
        u0, u1 = ox + u0 * sw / W, ox + u1 * sw / W
        v0, v1 = v0 * sh / H, v1 * sh / H
    return [round(u0, 1), round(v0, 1), round(u1, 1), round(v1, 1)]


def overlap(a, b):
    """True when two boxes [x0, y0, x1, y1] share any area."""
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def volume(path, t0, dur):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-ss", f"{t0:.3f}",
                        "-t", f"{dur:.3f}", "-i", str(path), "-map", "0:a:0",
                        "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True, check=True)
    mean = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", p.stderr)
    peak = re.search(r"max_volume: (-?[\d.]+|-inf) dB", p.stderr)
    f = lambda m: float(m.group(1)) if m and m.group(1) != "-inf" else float("-inf")
    return {"t0_s": t0, "dur_s": dur, "mean_db": f(mean), "max_db": f(peak)}


def mean_luma(path, t):
    buf = grab_rgb(path, t)
    s = 0
    for i in range(0, len(buf), 3):
        s += lum(buf[i], buf[i + 1], buf[i + 2])
    return round(s / (W * H), 2)


def save_png(path, t, out):
    subprocess.run(FF + ["-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", str(out)],
                   check=True)


def composite(rows, out_png):
    """rows: [(label, png_v1, png_v2)] -> one PNG, v1 left, v2 right, one row per timestamp."""
    inputs, chains = [], []
    for i, (_, a, b) in enumerate(rows):
        inputs += ["-i", str(a), "-i", str(b)]
        chains.append(f"[{2 * i}:v][{2 * i + 1}:v]hstack=inputs=2[h{i}]")
    n = len(rows)
    if n == 1:
        stack = "[h0]null[s]"  # vstack needs two or more inputs
    else:
        stack = "".join(f"[h{i}]" for i in range(n)) + f"vstack=inputs={n}[s]"
    labels = []
    for i, (label, _, _) in enumerate(rows):
        y = 540 * i + 8
        labels.append(f"drawtext=text='v1 {label}':x=8:y={y}:fontsize=22:fontcolor=white:"
                      f"box=1:boxcolor=black@0.6:boxborderw=6")
        labels.append(f"drawtext=text='v2 {label}':x=968:y={y}:fontsize=22:fontcolor=white:"
                      f"box=1:boxcolor=black@0.6:boxborderw=6")
    fc_labels = ";[s]" + ",".join(labels) + "[out]"
    for with_labels in (True, False):
        fc = ";".join(chains) + ";" + stack + (fc_labels if with_labels else "")
        last = "[out]" if with_labels else "[s]"
        p = subprocess.run(FF + inputs + ["-filter_complex", fc, "-map", last, "-frames:v", "1",
                                          str(out_png)], capture_output=True, text=True)
        if p.returncode == 0:
            return with_labels
    sys.exit(f"check_v2: composite failed: {p.stderr}")


def main():
    global TAG, PICTURE_SW, PICTURE_SH
    st = json.loads((ROOT / "styles" / "live-shot-plain-v2.json").read_text(encoding="utf-8"))
    scale = st["frame"]["picture_scale_for_captions"]["value"]
    PICTURE_SW = 2 * round(W * scale / 2)
    PICTURE_SH = 2 * round(H * scale / 2)
    edl = {v: json.loads((DIRS[v] / "edl.json").read_text(encoding="utf-8")) for v in DIRS}
    zooms = edl["v2"]["zooms"]
    ramp = st["zoom"]["punch_in_ramp_s"]["value"]

    out = {"how": "check_v2.py: ffmpeg frames and audio; stdlib pixel scans. Thresholds: "
                  "text = min(R,G,B) >= 235; dark = luma <= 110; bright (tag, card text) = "
                  "luma >= 150 (card text >= 160)."}

    # Tag (name patch) on the raw clip: no captions there, no zoom.
    raw_buf = grab_rgb(RAW, 10.0)
    TAG = scan(raw_buf, 468, 420, 600, 506, is_bright)
    out["name_patch_raw"] = {"box": size(TAG),
                             "how": "bright pixels (luma>=150) in raw/meir.mp4 at 10 s, x 468..600, "
                                    "y 420..506; the tag is static across the clip (contact sheet)"}

    # Tag position with no captions and no zoom (30.0 s is in a caption gap, zoom starts 32.8 s).
    out["tag_position_check_30s"] = {
        "v1_measured": measure_tag_on_frame("v1", 30.0),
        "v2_measured": measure_tag_on_frame("v2", 30.0),
        "v1_predicted": predict_tag("v1", 30.0, zooms, ramp, TAG),
        "v2_predicted": predict_tag("v2", 30.0, zooms, ramp, TAG),
        "how": "measured: bright pixels in the frame; predicted: raw box through the zoom and "
               "(v2) the picture scale",
    }
    out["tag_position_check_66s_zoom_top"] = {
        "v2_measured": measure_tag_on_frame("v2", 66.60, y1=470),
        "v2_predicted": predict_tag("v2", 66.60, zooms, ramp, TAG),
        "how": "66.60 s is on the 1.05 punch-in plateau (66.08 to 69.08 s in output time); the "
               "scan stops at y=470, above the caption box; v1 has a caption over the tag "
               "there, so only v2 is measured",
    }

    # Card (item 1): text size, position, clearance of the portrait.
    card = {v: measure_card(v) for v in DIRS}
    out["item1_card"] = {"v1": card["v1"], "v2": card["v2"],
                         "name_ratio_height": round(card["v2"]["bands"][0]["h"]
                                                    / card["v1"]["bands"][0]["h"], 3),
                         "name_ratio_width": round(card["v2"]["bands"][0]["w"]
                                                   / card["v1"]["bands"][0]["w"], 3),
                         "how": "card frame at 1.40 s; text = luma >= 160 left of x=620; "
                                "bands = rows of text; band 0 is the name"}

    # Captions (item 2).
    cap = {}
    for t, label in [(6.30, "00:06"), (23.34, "00:23"), (66.60, "01:06")]:
        cap[label] = {v: measure_caption(v, t) for v in DIRS}
        cap[label]["t_out_s"] = t
    v1w = cap["00:23"]["v1"]["text"]["w"]
    v2w = cap["00:23"]["v2"]["text"]["w"]
    out["item2_captions"] = {
        "frames": cap,
        "width_ratio_same_caption_00_23": round(v2w / v1w, 3),
        "height_ratio_same_caption_00_23": round(cap["00:23"]["v2"]["text"]["h"]
                                                 / cap["00:23"]["v1"]["text"]["h"], 3),
        "how": "captions.ass rendered alone over mid grey at the same moment; text box from white "
               "pixels, box/outline from dark pixels",
    }
    # Is the box visible? Mean RGB inside the box (left of the text, 23.34 s) vs the band beside it.
    buf = grab_rgb(DIRS["v2"] / "render.mp4", 23.34)

    def mean_rgb(x0, y0, x1, y1):
        s = [0, 0, 0]
        n = 0
        for y in range(y0, y1):
            for x in range(x0, x1):
                i = (y * W + x) * 3
                s[0] += buf[i]
                s[1] += buf[i + 1]
                s[2] += buf[i + 2]
                n += 1
        return [round(v / n, 1) for v in s]

    out["item2_captions"]["box_vs_band_mean_rgb_23_34s"] = {
        "band_below_picture_x100_200_y490_530": mean_rgb(100, 490, 200, 530),
        "box_left_of_text_x319_325_y480_530": mean_rgb(319, 480, 325, 530),
        "how": "v2 frame at 23.34 s; the box region is left of the caption text, inside the box",
    }
    longest = sorted(edl["v2"]["captions"], key=lambda c: -len(c["text"]))[:3]
    out["item2_captions"]["longest_three_v2"] = [
        {"text": c["text"],
         "text_w": measure_caption("v2", (c["start_s"] + c["end_s"]) / 2)["text"]["w"]}
        for c in longest]

    # Overlap with the name patch, per frame, using the box geometry above.
    overl = {}
    for t, label in [(6.30, "00:06"), (23.34, "00:23"), (66.60, "01:06")]:
        p1 = predict_tag("v1", t, zooms, ramp, TAG)
        p2 = predict_tag("v2", t, zooms, ramp, TAG)
        t1 = cap[label]["v1"]["text"]
        d2 = cap[label]["v2"]["dark_box_or_outline"]
        box1 = [t1["x0"], t1["y0"], t1["x1"], t1["y1"]]
        box2 = [d2["x0"], d2["y0"], d2["x1"], d2["y1"]]
        overl[label] = {
            "v1_caption_text_box": box1, "v1_tag_box": p1,
            "v1_overlap": overlap(box1, p1),
            "v2_caption_box": box2, "v2_tag_box": p2,
            "v2_overlap": overlap(box2, p2),
            "v2_gap_px_between_tag_bottom_and_box_top": round(box2[1] - p2[3], 1),
        }
    out["item2_patch_overlap"] = {"frames": overl,
                                  "how": "predicted tag box (raw box, zoom, v2 scale) vs the "
                                         "caption text box (v1) or dark box (v2)"}

    # Ending (item 3): audio and picture over the last second.
    windows = [132.80, 133.30, 133.80, 134.30, 134.80, 135.30, 135.55]
    aud = {v: [volume(DIRS[v] / "render.mp4", t, 0.25) for t in windows] for v in DIRS}
    last1 = {v: volume(DIRS[v] / "render.mp4", 134.80, 1.0) for v in DIRS}
    lum_t = [133.50, 134.50, 134.80, 135.20, 135.70]
    vid = {v: [{"t_s": t, "mean_luma": mean_luma(DIRS[v] / "render.mp4", t)} for t in lum_t]
           for v in DIRS}
    out["item3_ending"] = {"audio_0p25s_windows": aud, "audio_last_1s_134_80_to_135_80": last1,
                           "picture_mean_luma": vid,
                           "how": "ffmpeg volumedetect on 0.25 s windows and on the last 1.0 s; "
                                  "mean luma (0..255) over all pixels of the decoded frame"}

    # Side-by-side PNGs.
    FIXES.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    shots = {}
    for item, times in ITEMS.items():
        rows = []
        for k, (label, t) in enumerate(times):
            a = TMP / f"{item}_{k}_v1.png"
            b = TMP / f"{item}_{k}_v2.png"
            save_png(DIRS["v1"] / "render.mp4", t, a)
            save_png(DIRS["v2"] / "render.mp4", t, b)
            rows.append((f"{label} ({t:.2f} s)", a, b))
        labelled = composite(rows, FIXES / f"{item}.png")
        shots[item] = {"file": f"fixes/{item}.png", "labels_drawn": labelled,
                       "rows": [{"v1_v2_at_s": t, "label": lab} for lab, t in times]}
    out["fix_pngs"] = shots
    shutil.rmtree(TMP)

    (DIRS["v2"] / "checks.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("wrote edits/v2/checks.json and fixes/*.png")


if __name__ == "__main__":
    main()
