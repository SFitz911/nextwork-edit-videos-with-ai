"""Scratch: measure the name tag and caption box in a rendered frame (no zoom at that time).

Run: python3 -I analysis/second-clip/measure_frame.py edits/second-clip/render.mp4 21.93
Tag: bright (luma >= 150) pixels in x 440..625, y 380..470 of the scaled picture.
Caption text: near-white (min RGB >= 235) pixels in y 466..540.
Box: dark (luma <= 40) pixels in y 460..540.
"""
import subprocess
import sys

W, H = 960, 540
path, t = sys.argv[1], float(sys.argv[2])
buf = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", path,
                      "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                     capture_output=True, check=True).stdout


def box(x0, y0, x1, y1, pred):
    xs, ys = [], []
    for y in range(y0, y1):
        for x in range(x0, x1):
            i = (y * W + x) * 3
            if pred(buf[i], buf[i + 1], buf[i + 2]):
                xs.append(x)
                ys.append(y)
    return [min(xs), min(ys), max(xs), max(ys)] if xs else None


def lum(r, g, b):
    return (299 * r + 587 * g + 114 * b) // 1000


tag = box(440, 380, 625, 470, lambda r, g, b: lum(r, g, b) >= 150)
text = box(0, 466, W, 540, lambda r, g, b: min(r, g, b) >= 235)
dark = box(0, 460, W, 540, lambda r, g, b: lum(r, g, b) <= 40)
gap = (dark[1] - tag[3]) if (tag and dark) else None
print({"t": t, "tag_box_scaled": tag, "caption_text": text, "caption_dark_box": dark,
       "gap_tag_bottom_to_box_top_px": gap})
