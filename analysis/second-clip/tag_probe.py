import subprocess, sys, statistics
W, H = 960, 540
def frame(path, t):
    return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", str(t), "-i", path,
                           "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          capture_output=True, check=True).stdout
def white_box(buf, x0, y0, x1, y1, thr):
    xs, ys = [], []
    for y in range(y0, y1):
        row = y * W * 3
        for x in range(x0, x1):
            i = row + x * 3
            if (299 * buf[i] + 587 * buf[i + 1] + 114 * buf[i + 2]) // 1000 >= thr:
                xs.append(x); ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys), len(xs)) if xs else None
region = (int(0.46 * W), int(0.60 * H), int(0.65 * W), int(0.95 * H))
for path, times in [("raw/meir.mp4", [5, 10, 15, 25, 35]), ("refs/ref6.mp4", [3, 8, 12, 20, 28, 35])]:
    for t in times:
        b = white_box(frame(path, t), *region, 170)
        print(path, t, b)
