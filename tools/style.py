#!/usr/bin/env python3
"""Measure a set of reference videos and build a named editing style.

Usage (run from the work folder; -I keeps local files from shadowing the stdlib):

    python3 -I tools/style.py measure   # -> analysis/measurements.json + contact sheets
    python3 -I tools/style.py build     # -> styles/live-shot-plain.json and .md

Only the Python standard library is used; ffmpeg and ffprobe do the media work.

Tags used in the style:
  MEASURED  - computed from refs/ref*.mp4 or words/ref*.json by `measure`
  CHOSEN    - my decision; the references cannot settle it. Where a chosen value was
              informed by a measurement, that measurement is quoted next to it.
"""

import array
import json
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REFS = ["ref1", "ref2", "ref3", "ref4", "ref5", "ref6"]
ANALYSIS = ROOT / "analysis"
STYLES = ROOT / "styles"
STYLE_NAME = "Live Shot Plain"
STYLE_SLUG = "live-shot-plain"

# Scene cuts: ffmpeg lavfi.scene_score threshold. Counts at 0.2 and 0.4 are stored too.
CUT_THRESHOLD = 0.3
CUT_THRESHOLDS = [0.2, 0.3, 0.4]

# Silences (pauses): audio below NOISE_DB for at least MIN_PAUSE_S. Two thresholds stored
# for sensitivity; the primary one is used everywhere else.
SILENCE_DB = -35.0
SILENCE_DB_ALT = -30.0
MIN_PAUSE_S = 0.25
LONG_BREAK_S = 3.0  # silences this long inside the speaking span are graphics/B-roll, not pauses
PHRASE_GAPS = [0.3, 0.5, 0.8]  # pauses at least this long end a caption phrase

# Zoom estimator: frames compared at 96x54 grey, whole image, about the centre.
ZW, ZH = 96, 54
ZOOM_SCALES = [0.85 + 0.005 * k for k in range(61)]  # 0.85 .. 1.15
ZOOM_SHIFT = 2  # +/- pixels of translation allowed
ZOOM_MIN_SHOT_S = 1.0
PUNCH_IN_MIN = 1.02  # fitted scale at or above this counts as a punch-in
PUNCH_OUT_MAX = 0.98

FILLERS = {"um", "uh", "uhm", "erm", "ah", "hmm", "mm", "er"}
DISCOURSE = {"like", "so", "yeah", "well", "actually"}  # counted and reported, never dropped


def run(args):
    return subprocess.run(args, capture_output=True, check=True)


def ref_path(name):
    return ROOT / "refs" / f"{name}.mp4"


def words_path(name):
    return ROOT / "words" / f"{name}.json"


def pct(vals, p):
    if not vals:
        return None
    v = sorted(vals)
    k = (len(v) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 3)


# ---------------------------------------------------------------- media

def probe(path):
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
               "-show_entries", "stream=width,height,r_frame_rate",
               "-show_entries", "format=duration", "-of", "json", str(path)])
    j = json.loads(out.stdout)
    s = j["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return {
        "width": int(s["width"]),
        "height": int(s["height"]),
        "fps": round(int(num) / int(den), 3),
        "duration_s": round(float(j["format"]["duration"]), 3),
    }


def loudness(path):
    """EBU R128 over the whole clip (ffmpeg ebur128 filter, summary block)."""
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path),
                        "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, check=True)
    summary = p.stderr.split("Summary:")[-1]
    m_i = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    m_lra = re.search(r"LRA:\s+([\d.]+) LU", summary)
    m_tp = re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)
    return {
        "integrated_lufs": float(m_i.group(1)),
        "loudness_range_lu": float(m_lra.group(1)),
        "true_peak_dbfs": float(m_tp.group(1)),
    }


def audio_samples(path, rate=16000):
    out = run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path),
               "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"])
    a = array.array("h")
    a.frombytes(out.stdout)
    return a, rate


def rms_dbfs(samples, t0, t1, rate):
    i0, i1 = max(0, int(t0 * rate)), min(len(samples), int(t1 * rate))
    if i1 - i0 < rate // 20:
        return None
    acc = 0
    for v in samples[i0:i1]:
        acc += v * v
    rms = math.sqrt(acc / (i1 - i0)) / 32768.0
    return round(20 * math.log10(rms), 2) if rms > 0 else -120.0


def silences(path, noise_db):
    """(start, end) of silent runs, merged when separated by under 50 ms."""
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-vn", "-af",
                        f"silencedetect=noise={noise_db}dB:d={MIN_PAUSE_S}", "-f", "null", "-"],
                       capture_output=True, text=True, check=True)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", p.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", p.stderr)]
    out = []
    for s, e in zip(starts, ends[: len(starts)]):
        s = max(0.0, s)
        if out and s - out[-1][1] < 0.05:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


# ---------------------------------------------------------------- scene cuts

def scene_scores(path, workdir):
    tmp = workdir / (path.stem + "_scores.txt")
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path), "-an",
         "-vf", f"select='gte(scene,0)',metadata=print:file={tmp}", "-f", "null", "-"])
    times, scores = [], []
    for line in tmp.read_text().splitlines():
        if line.startswith("frame:"):
            times.append(float(re.search(r"pts_time:([\d.]+)", line).group(1)))
        elif line.startswith("lavfi.scene_score="):
            scores.append(float(line.split("=", 1)[1]))
    return list(zip(times, scores))


def cut_times(scores, threshold):
    """Times of frames whose scene score crosses the threshold; one per run of frames."""
    cuts, last_idx = [], -10
    for i, (t, s) in enumerate(scores):
        if i == 0:
            continue
        if s >= threshold and i - last_idx > 2:
            cuts.append(t)
        if s >= threshold:
            last_idx = i
    return cuts


def gray_frames(path, width=ZW, height=ZH):
    out = run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path), "-an",
               "-vf", f"scale={width}:{height},format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"])
    n = width * height
    data = out.stdout
    return [data[i * n:(i + 1) * n] for i in range(len(data) // n)]


# ---------------------------------------------------------------- zoom (within shot)

def fit_zoom(fa, fb, w=ZW, h=ZH):
    """Magnification s with fb ~= fa magnified by s about the centre (s > 1: punch-in).

    Returns (s, gain). gain is the fractional drop in mean absolute difference against
    'no zoom, no shift'. Whole-image estimate: includes camera drift and speaker movement.
    """
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    pts = [(x, y) for y in range(6, h - 6, 2) for x in range(12, w - 12, 2)]

    def mad(s, dx, dy):
        tot, n = 0, 0
        for x, y in pts:
            sx = int(round(cx + (x - cx) / s + dx))
            sy = int(round(cy + (y - cy) / s + dy))
            if 0 <= sx < w and 0 <= sy < h:
                tot += abs(fb[y * w + x] - fa[sy * w + sx])
                n += 1
        return tot / n if n > 20 else float("inf")

    base = mad(1.0, 0, 0)
    best = (base, 1.0)
    for s in ZOOM_SCALES:
        for dx in range(-ZOOM_SHIFT, ZOOM_SHIFT + 1):
            for dy in range(-ZOOM_SHIFT, ZOOM_SHIFT + 1):
                v = mad(s, dx, dy)
                if v < best[0]:
                    best = (v, s)
    gain = (base - best[0]) / base if base > 0 else 0.0
    return round(best[1], 3), round(gain, 3)


def shot_zooms(frames, fps, bounds):
    out = []
    for t0, t1 in zip(bounds[:-1], bounds[1:]):
        if t1 - t0 < ZOOM_MIN_SHOT_S:
            out.append({"t0": round(t0, 3), "t1": round(t1, 3), "skipped": "shot shorter than 1 s"})
            continue
        i0 = min(len(frames) - 1, int(round(t0 * fps)))
        i1 = min(len(frames) - 1, max(i0 + 1, int(round(t1 * fps)) - 1))
        s, gain = fit_zoom(frames[i0], frames[i1])
        out.append({"t0": round(t0, 3), "t1": round(t1, 3), "scale": s, "fit_gain": gain})
    return out


# ---------------------------------------------------------------- words and pauses

def flat_words(doc):
    ws = []
    for seg in doc["segments"]:
        for w in seg.get("words", []):
            tok = w["w"].strip()
            if tok:
                ws.append({"w": tok, "start": float(w["start"]), "end": float(w["end"])})
    return ws


def clean(tok):
    return re.sub(r"[^a-z']", "", tok.lower())


def speaking_span(ws):
    return ws[0]["start"], ws[-1]["end"]


def pauses_in_span(sil, first, last):
    """Silences inside the speaking span. Returns (pauses, long_breaks) as lists of (s, e)."""
    inside = [(s, e) for s, e in sil if s >= first - 0.05 and e <= last + 0.05 and e > s]
    pauses = [(s, e) for s, e in inside if e - s < LONG_BREAK_S]
    longs = [(s, e) for s, e in inside if e - s >= LONG_BREAK_S]
    return pauses, longs


def phrase_breaks(ws, pauses, gap_s):
    """Word indices i where a pause of at least gap_s sits between word i and word i+1."""
    breaks = []
    for i in range(len(ws) - 1):
        a_end, b_start = ws[i]["end"], ws[i + 1]["start"]
        for s, e in pauses:
            if e - s >= gap_s and s >= a_end - 0.1 and e <= b_start + 0.1:
                breaks.append(i)
                break
    return breaks


def word_metrics(doc, duration, sil):
    ws = flat_words(doc)
    first, last = speaking_span(ws)
    pauses, longs = pauses_in_span(sil, first, last)
    pl = [e - s for s, e in pauses]
    span = last - first
    speech_s = span - sum(pl)
    # Word-timestamp gaps, kept for transparency: Whisper timings are mostly contiguous.
    wgaps = [max(0.0, ws[i + 1]["start"] - ws[i]["end"]) for i in range(len(ws) - 1)]
    toks = [clean(w["w"]) for w in ws]
    fillers, disc = {}, {}
    for t in toks:
        if t in FILLERS:
            fillers[t] = fillers.get(t, 0) + 1
        if t in DISCOURSE:
            disc[t] = disc.get(t, 0) + 1
    minutes = duration / 60.0
    m = {
        "words": len(ws),
        "first_word_start_s": round(first, 3),
        "last_word_end_s": round(last, 3),
        "tail_after_speech_s": round(duration - last, 3),
        "speaking_span_s": round(span, 2),
        "speech_time_s": round(speech_s, 2),
        "words_per_min_speech": round(len(ws) / (speech_s / 60.0), 1),
        "words_per_min_span": round(len(ws) / (span / 60.0), 1),
        "pause_count": len(pl),
        "pause_per_min": round(len(pl) / (span / 60.0), 2),
        "pause_median_s": pct(pl, 0.5),
        "pause_p75_s": pct(pl, 0.75),
        "pause_p90_s": pct(pl, 0.9),
        "pause_max_s": round(max(pl), 3) if pl else None,
        "pause_count_over": {str(b): sum(1 for x in pl if x >= b) for b in PHRASE_GAPS},
        "long_breaks": [{"start_s": round(s, 2), "dur_s": round(e - s, 2)} for s, e in longs],
        "word_timestamp_gap_zero_share": round(sum(1 for g in wgaps if g == 0.0) / len(wgaps), 3),
        "phrases": {},
        "fillers_found": fillers,
        "filler_per_min": round(sum(fillers.values()) / minutes, 2),
        "discourse_found": disc,
    }
    for g in PHRASE_GAPS:
        brk = set(phrase_breaks(ws, pauses, g))
        sizes, cur = [], 0
        for i in range(len(ws)):
            cur += 1
            if i in brk or i == len(ws) - 1:
                sizes.append(cur)
                cur = 0
        m["phrases"][str(g)] = {
            "count": len(sizes),
            "words_median": statistics.median(sizes),
            "words_mean": round(statistics.mean(sizes), 2),
            "words_p90": pct(sizes, 0.9),
            "words_max": max(sizes),
        }
    return m, ws, pauses


def audio_levels(samples, rate, ws, pauses, duration):
    """Level in pauses (room tone), speech, and the quiet floor across the whole clip."""
    pause_db = []
    for s, e in pauses:
        pad = 0.15 * (e - s)
        v = rms_dbfs(samples, s + pad, e - pad, rate)
        if v is not None:
            pause_db.append(v)
    speech_db = []
    for w in ws:
        pad = 0.2 * (w["end"] - w["start"])
        v = rms_dbfs(samples, w["start"] + pad, w["end"] - pad, rate)
        if v is not None:
            speech_db.append(v)
    win = []
    step = int(0.5 * rate)
    for i0 in range(0, len(samples) - step, step):
        v = rms_dbfs(samples, i0 / rate, (i0 + step) / rate, rate)
        if v is not None:
            win.append(v)
    return {
        "pause_rms_median_dbfs": pct(pause_db, 0.5),
        "pause_rms_p90_dbfs": pct(pause_db, 0.9),
        "pause_count_measured": len(pause_db),
        "speech_word_rms_median_dbfs": pct(speech_db, 0.5),
        "floor_p5_0p5s_dbfs": pct(win, 0.05),
        "floor_p50_0p5s_dbfs": pct(win, 0.5),
    }


# ---------------------------------------------------------------- measure

def contact_sheet(name, workdir):
    out = workdir / f"dense_{name}.png"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(ref_path(name)),
         "-an", "-vf", "fps=1/5,scale=240:135,tile=6x3", "-frames:v", "1", str(out)])
    return str(out.relative_to(ROOT))


def cmd_measure():
    ANALYSIS.mkdir(exist_ok=True)
    sheets = ANALYSIS / "sheets"
    sheets.mkdir(exist_ok=True)
    result = {"cut_threshold": CUT_THRESHOLD, "silence_db": SILENCE_DB, "refs": {}, "contact_sheets": {}}
    for name in REFS:
        print(f"measuring {name} ...", file=sys.stderr)
        path = ref_path(name)
        doc = json.loads(words_path(name).read_text())
        vid = probe(path)
        dur = vid["duration_s"]
        scores = scene_scores(path, sheets)
        cuts = cut_times(scores, CUT_THRESHOLD)
        bounds = [0.0] + cuts + [dur]
        shot_lengths = [b - a for a, b in zip(bounds[:-1], bounds[1:])]
        frames = gray_frames(path)
        zooms = shot_zooms(frames, vid["fps"], bounds)
        scaled = [z for z in zooms if "scale" in z]
        sil = silences(path, SILENCE_DB)
        sil_alt = silences(path, SILENCE_DB_ALT)
        wm, ws, pauses = word_metrics(doc, dur, sil)
        samples, rate = audio_samples(path)
        r = {
            "video": vid,
            "loudness": loudness(path),
            "audio": audio_levels(samples, rate, ws, pauses, dur),
            "cuts": {
                "count": len(cuts),
                "per_min": round(len(cuts) / (dur / 60.0), 2),
                "times_s": [round(c, 2) for c in cuts],
                "count_by_threshold": {str(t): len(cut_times(scores, t)) for t in CUT_THRESHOLDS},
            },
            "shots": {
                "count": len(shot_lengths),
                "lengths_s": [round(x, 2) for x in shot_lengths],
            },
            "zoom_within_shot": {
                "shots_fitted": len(scaled),
                "punch_in_count": sum(1 for z in scaled if z["scale"] >= PUNCH_IN_MIN),
                "punch_out_count": sum(1 for z in scaled if z["scale"] <= PUNCH_OUT_MAX),
                "scales": [z["scale"] for z in scaled],
                "per_shot": zooms,
            },
            "pauses_check": {
                "alt_threshold_db": SILENCE_DB_ALT,
                "primary_threshold_db": SILENCE_DB,
                "count_at_primary": len(pauses),
                "count_at_alt": len(word_metrics(doc, dur, sil_alt)[2]),
                "median_at_primary_s": wm["pause_median_s"],
                "median_at_alt_s": word_metrics(doc, dur, sil_alt)[0]["pause_median_s"],
                "p90_at_alt_s": word_metrics(doc, dur, sil_alt)[0]["pause_p90_s"],
            },
            "words": wm,
        }
        result["refs"][name] = r
        result["contact_sheets"][name] = contact_sheet(name, sheets)
    out = ANALYSIS / "measurements.json"
    out.write_text(json.dumps(result, indent=1))
    print(f"wrote {out.relative_to(ROOT)}", file=sys.stderr)


# ---------------------------------------------------------------- build

# Values I chose. The references cannot settle these. Edit here, then re-run `build`.
CHOSEN = {
    "chunk_seconds": 2.0,             # how long one caption sits on screen
    "chunk_phrase_gap_s": 0.5,        # a pause at least this long always starts a new caption
    "caption_max_words": 7,           # hard cap per caption
    "caption_position": "lower third, centred, bottom margin 8% of frame height",
    "caption_font_px": 36,            # 960x540 frame: about 6.7% of height
    "caption_colour": "#FFFFFF text, 3 px #000000 outline",
    "punch_in_enabled": False,        # no punch-ins in any reference; "Plain" means none
    "punch_in_scale": 1.05,           # if enabled later: applied size
    "punch_in_hold_s": 3.0,
    "card_text_placeholder": "[SERIES / EVENT]  -  [NAME]  -  [DATE]  -  [WILL CONTINUE MOMENTARILY]",
    "filler_drop": sorted(FILLERS),
    "loudness_target_lufs": -24.0,    # equal to the median of the six refs' integrated loudness
    "true_peak_ceiling_dbfs": -1.0,
    "music": "none",
}


def med(vals):
    vals = [v for v in vals if v is not None]
    return round(statistics.median(vals), 3) if vals else None


def block_item(value, status, unit="", source=None, note=None, **extra):
    d = {"value": value, "status": status}
    if unit:
        d["unit"] = unit
    if source is not None:
        d["from"] = source
    if note:
        d["note"] = note
    d.update(extra)
    return d


def build_style(meas):
    refs = meas["refs"]
    names = list(refs.keys())
    V = lambda n: refs[n]
    per = lambda f: {n: f(refs[n]) for n in names}

    # Speaking pace (words per second of speech time), median of the six refs.
    wps = {n: refs[n]["words"]["words_per_min_speech"] / 60.0 for n in names}
    pace_med = round(statistics.median(wps.values()), 3)
    chunk_words = max(2, min(CHOSEN["caption_max_words"], round(pace_med * CHOSEN["chunk_seconds"])))
    pk = str(CHOSEN["chunk_phrase_gap_s"])
    phrase_words_med = med([refs[n]["words"]["phrases"][pk]["words_median"] for n in names])

    pause_med = med([refs[n]["words"]["pause_median_s"] for n in names])
    pause_p75 = med([refs[n]["words"]["pause_p75_s"] for n in names])
    pause_max = max(refs[n]["words"]["pause_max_s"] or 0 for n in names)
    pause_p90 = med([refs[n]["words"]["pause_p90_s"] for n in names])

    # Pause to keep: the refs' median pause, rounded to 0.05 s (chosen to be that).
    pause_keep = round(round(pause_med / 0.05) * 0.05, 2)
    # Longest allowed gap: the refs' p90 pause (long pauses above it are trimmed).
    gap_max = round(round(pause_p90 / 0.05) * 0.05, 2)

    cut_per_min = med([refs[n]["cuts"]["per_min"] for n in names])
    filler_total = sum(sum(refs[n]["words"]["fillers_found"].values()) for n in names)
    lengths = [x for n in names for x in refs[n]["shots"]["lengths_s"]]
    all_scales = [s for n in names for s in refs[n]["zoom_within_shot"]["scales"]]

    # Opening card: a scene cut in the first 10 s (automatic). Closing card: checked by eye on the
    # contact sheets, because a cut near the end can also be a graphic ending mid-clip (ref6).
    card_refs = {}
    for n in names:
        cuts = refs[n]["cuts"]["times_s"]
        if cuts and cuts[0] < 10:
            card_refs[n] = {"opening_card_ends_s": cuts[0]}
    CLOSING_CARD_REFS = ["ref4", "ref5"]

    style = {
        "name": STYLE_NAME,
        "slug": STYLE_SLUG,
        "built_from": {
            "references": [f"refs/{n}.mp4" for n in names],
            "word_timings": [f"words/{n}.json" for n in names],
            "measured_by": "tools/style.py measure",
            "tags": "MEASURED = computed from the references; CHOSEN = my decision (see the .md)",
        },
        "frame": {
            "width": block_item(V(names[0])["video"]["width"], "MEASURED", "px", names, note="same in all six refs"),
            "height": block_item(V(names[0])["video"]["height"], "MEASURED", "px", names, note="same in all six refs"),
            "fps": block_item(V(names[0])["video"]["fps"], "MEASURED", "fps", names, note="same in all six refs"),
        },
        "caption": {
            "words_per_chunk": block_item(
                chunk_words, "CHOSEN", "words", names,
                note=(f"MEASURED speaking pace {pace_med} words/s (median of refs) x CHOSEN "
                      f"{CHOSEN['chunk_seconds']} s on screen = {pace_med * CHOSEN['chunk_seconds']:.1f}, "
                      f"capped at {CHOSEN['caption_max_words']}")),
            "chunk_seconds": block_item(CHOSEN["chunk_seconds"], "CHOSEN", "s",
                                        note="how long one caption sits on screen"),
            "chunk_breaks_at_pause_s": block_item(
                CHOSEN["chunk_phrase_gap_s"], "CHOSEN", "s", names,
                note=(f"MEASURED: at this pause length the refs go a median of {phrase_words_med} words "
                      f"between pauses, so the word cap, not the pause, usually ends a caption")),
            "speaking_pace_wps": block_item(pace_med, "MEASURED", "words/s", names,
                                            per_ref={n: round(wps[n], 3) for n in names}),
            "position": block_item(CHOSEN["caption_position"], "CHOSEN",
                                   note="none of the six refs carries captions (contact sheets)"),
            "font_px": block_item(CHOSEN["caption_font_px"], "CHOSEN", "px",
                                  note="about 6.7% of frame height; nothing measured"),
            "colour": block_item(CHOSEN["caption_colour"], "CHOSEN", note="nothing measured"),
            "max_words": block_item(CHOSEN["caption_max_words"], "CHOSEN", "words"),
        },
        "zoom": {
            "cut_times_s": block_item(
                {n: refs[n]["cuts"]["times_s"] for n in names}, "MEASURED", "s", names,
                note=("scene cuts; each one was checked against the contact sheets: all are graphic "
                      "boundaries (title card, bumper, lower-third), none join two speaker shots (visual check)")),
            "cut_rate_per_min_all": block_item(cut_per_min, "MEASURED", "cuts/min", names,
                                               per_ref={n: refs[n]["cuts"]["per_min"] for n in names},
                                               note=f"ffmpeg scene score > {CUT_THRESHOLD}; includes graphic cuts"),
            "shot_length_median_s": block_item(round(statistics.median(lengths), 2), "MEASURED", "s", names),
            "fitted_scale_per_shot": block_item(
                [round(s, 3) for s in all_scales], "MEASURED", "ratio", names,
                note="whole-image zoom between first and last frame of each shot; 1.0 = none"),
            "punch_in_count": block_item(sum(refs[n]["zoom_within_shot"]["punch_in_count"] for n in names),
                                         "MEASURED", "punch-ins", names,
                                         note=f"shots fitted at scale >= {PUNCH_IN_MIN}"),
            "punch_in_enabled": block_item(CHOSEN["punch_in_enabled"], "CHOSEN",
                                           note="0 punch-ins measured, so 'Plain' keeps them off"),
            "punch_in_scale": block_item(CHOSEN["punch_in_scale"], "CHOSEN", "ratio",
                                         note="only used if punch_in_enabled is switched on"),
            "punch_in_hold_s": block_item(CHOSEN["punch_in_hold_s"], "CHOSEN", "s",
                                          note="only used if punch_in_enabled is switched on"),
        },
        "cut": {
            "pause_keep_s": block_item(
                pause_keep, "CHOSEN", "s", names,
                note=(f"MEASURED pause median {pause_med} s (p75 {pause_p75} s) across the six refs; "
                      f"rounded to 0.05 s")),
            "gap_max_s": block_item(
                gap_max, "CHOSEN", "s", names,
                note=(f"MEASURED pause p90 median {pause_p90} s; largest pause in any ref {round(pause_max, 2)} s")),
            "long_break_min_s": block_item(LONG_BREAK_S, "CHOSEN", "s",
                                           note="silences this long are treated as graphics or B-roll, not pauses"),
            "filler_drop": block_item(CHOSEN["filler_drop"], "CHOSEN",
                                      note=(f"MEASURED filler tokens in the transcripts: "
                                            f"{filler_total} across all six refs")),
            "discourse_words_kept": block_item(sorted(DISCOURSE), "CHOSEN",
                                               note="not dropped; counted for the report only"),
        },
        "card": {
            "opening_card_seen_in": block_item(
                [n for n in names if "opening_card_ends_s" in card_refs.get(n, {})], "MEASURED",
                note="1 of 6 refs (ref1), found by a scene cut in the first 10 s"),
            "duration_s": block_item(
                card_refs.get("ref1", {}).get("opening_card_ends_s"), "MEASURED", "s", ["ref1"],
                note="ref1 opening card ends at the first scene cut, 2.8 s"),
            "closing_cards_seen_in": block_item(
                CLOSING_CARD_REFS, "MEASURED", source=CLOSING_CARD_REFS,
                note=("visual check of the contact sheets: ref4 and ref5 end on a bumper card. ref6's cut at "
                      "84.7 s ends its mid-clip lower-third; it is not a closing card")),
            "text": block_item(CHOSEN["card_text_placeholder"], "CHOSEN",
                               note=("ref1's card has four lines: series and event, a name, a date, and "
                                     "'will continue momentarily'. Structure is measured; the words are a placeholder")),
            "position": block_item("full frame: text on the left, portrait on the right, on dark blue", "MEASURED",
                                   source=["ref1"], note="from the ref1 card frame (visual check)"),
        },
        "sound": {
            "loudness_target_lufs": block_item(
                CHOSEN["loudness_target_lufs"], "CHOSEN", "LUFS", names,
                note=(f"MEASURED integrated loudness, median of refs {med([refs[n]['loudness']['integrated_lufs'] for n in names])} LUFS; "
                      "target set at that median")),
            "loudness_range_lu": block_item(med([refs[n]["loudness"]["loudness_range_lu"] for n in names]),
                                            "MEASURED", "LU", names,
                                            per_ref={n: refs[n]["loudness"]["loudness_range_lu"] for n in names}),
            "true_peak_ceiling_dbfs": block_item(CHOSEN["true_peak_ceiling_dbfs"], "CHOSEN", "dBFS",
                                                 note=(f"MEASURED ref true-peak median "
                                                       f"{med([refs[n]['loudness']['true_peak_dbfs'] for n in names])} dBFS")),
            "pause_room_tone_median_dbfs": block_item(
                med([refs[n]["audio"]["pause_rms_median_dbfs"] for n in names]), "MEASURED", "dBFS", names,
                per_ref={n: refs[n]["audio"]["pause_rms_median_dbfs"] for n in names}),
            "speech_median_dbfs": block_item(med([refs[n]["audio"]["speech_word_rms_median_dbfs"] for n in names]),
                                             "MEASURED", "dBFS", names),
            "quiet_floor_p5_dbfs": block_item(med([refs[n]["audio"]["floor_p5_0p5s_dbfs"] for n in names]),
                                              "MEASURED", "dBFS", names,
                                              note="5th percentile of 0.5 s windows; a music bed raises this"),
            "music": block_item(CHOSEN["music"], "CHOSEN", note="your instruction: no music"),
        },
    }
    return style


def style_md(style, meas):
    refs = meas["refs"]
    names = list(refs.keys())
    lines = []
    w = lines.append
    w(f"# {style['name']}\n")
    w("Built by `tools/style.py build` from the six references in `refs/` and their word timings in `words/`. "
      "Each value is tagged **MEASURED** (computed from the references) or **CHOSEN** (my decision). "
      "Where a chosen value was informed by a measurement, the measurement is quoted next to it. "
      "The raw numbers are in `analysis/measurements.json`.\n")

    w("## Measured per reference\n")
    w("| ref | frame | duration | words | speech words/min | pauses (count, median, p90, max s) | cuts (count, times s) | integrated LUFS | LRA LU | true peak dBFS |")
    w("|---|---|---|---|---|---|---|---|---|---|")
    for n in names:
        r = refs[n]
        v, wd, lo, c = r["video"], r["words"], r["loudness"], r["cuts"]
        w(f"| {n} | {v['width']}x{v['height']} {v['fps']} fps | {v['duration_s']} s | {wd['words']} | "
          f"{wd['words_per_min_speech']} | {wd['pause_count']}, {wd['pause_median_s']}, {wd['pause_p90_s']}, {wd['pause_max_s']} | "
          f"{c['count']}, {c['times_s']} | {lo['integrated_lufs']} | {lo['loudness_range_lu']} | {lo['true_peak_dbfs']} |")
    w("")
    w("Cut counts at scene-score thresholds 0.2 / 0.3 / 0.4: " + "; ".join(
        f"{n} {refs[n]['cuts']['count_by_threshold']['0.2']} / {refs[n]['cuts']['count_by_threshold']['0.3']} / "
        f"{refs[n]['cuts']['count_by_threshold']['0.4']}" for n in names) + ".")
    w("")
    w("Pauses at -35 dBFS / -30 dBFS silence threshold (count; median s): " + "; ".join(
        f"{n} {refs[n]['pauses_check']['count_at_primary']}; {refs[n]['pauses_check']['median_at_primary_s']} / "
        f"{refs[n]['pauses_check']['count_at_alt']}; {refs[n]['pauses_check']['median_at_alt_s']}"
        for n in names) + ". The count moves a lot with the threshold, so pause values are a range, not a point.\n")

    w("## Style blocks\n")

    def block(title, key, explain):
        w(f"### `{key}`: {title}\n")
        w(explain + "\n")
        w("| parameter | value | tag | number and source |")
        w("|---|---|---|---|")
        for pname, p in style[key].items():
            if not isinstance(p, dict) or "status" not in p:
                continue
            val = p["value"]
            if isinstance(val, list):
                val = ", ".join(map(str, val)) if val else "none"
            if isinstance(val, dict):
                val = json.dumps(val)
            src = p.get("note", "")
            if p.get("per_ref"):
                src = (src + " " if src else "") + "per ref: " + ", ".join(f"{k} {v}" for k, v in p["per_ref"].items())
            unit = (" " + p["unit"]) if p.get("unit") else ""
            w(f"| {pname} | {val}{unit} | {p['status']} | {src} |")
        w("")

    block("Frame", "frame", "Taken straight from the references. Nothing here is a choice.")
    block("Caption", "caption",
          "Chunking is derived from measured speaking pace: words per second of speech, times the on-screen time I chose. "
          "Position, size and colour are my choices, because none of the six references carries captions.")
    block("Zoom", "zoom",
          "The references are locked-off, one framing per speaker. Every cut is a graphic boundary, so the "
          "measured cut rate and shot sizes describe the bumpers, not the speaker. The zoom fit is a whole-image "
          "estimate and finds no punch-ins, so the Plain style keeps them off.")
    block("Cut", "cut",
          "Pauses are silences from ffmpeg silencedetect, not word-timestamp gaps: Whisper gives most word gaps as "
          "0.0 s, so they cannot size a pause. Filler words are counted from the transcripts, which may drop them.")
    block("Card", "card",
          "Graphic cards in the refs were found from the scene cut nearest the start or end, then checked on the "
          "contact sheets. Only ref1 has an opening card.")
    block("Sound", "sound",
          "Loudness, range and true peak are measured over each full reference. The target is set at the "
          "measured median. Room tone is measured in the silences between words.")

    w("## Limits\n")
    w("- Six short clips (90 s each), all NASA interviews at 960x540, 15 fps. The style is only as wide as those clips.")
    w("- The references do not contain the thing the style is named for: no speaker-to-speaker cuts, no zoom, "
      "no captions. Those parameters are CHOSEN, and this file marks them CHOSEN.")
    w("- `raw/meir.mp4` is also 960x540 at 15 fps (checked with ffprobe), so the frame values apply to it directly.")
    w("- `CREDITS.md` does not match the reference contents for ref4 to ref6. Checked one sheet at a time: "
      "ref4 is Randy Bresnik, ref5 is Reid Wiseman, ref6 is Jessica Meir (the same interview as the raw clip). "
      "CREDITS.md lists Wheelock, Bresnik and Wiseman for those three. The measurements use the files as they are.")
    w("- Shot size between cuts is not measured: there are no speaker-to-speaker cuts to measure it on.")
    w("- The zoom fit is a whole-image estimate. It includes camera drift and the speaker moving.")
    w("- Pauses come from silence detection at -35 dBFS. The -30 dBFS count is shown for comparison.")
    w("")
    return "\n".join(lines)


def cmd_build():
    meas_path = ANALYSIS / "measurements.json"
    if not meas_path.exists():
        sys.exit("run `measure` first")
    meas = json.loads(meas_path.read_text())
    style = build_style(meas)
    STYLES.mkdir(exist_ok=True)
    existing = STYLES / f"{STYLE_SLUG}.json"
    if existing.exists() and json.loads(existing.read_text()).get("version", 1) >= 2:
        # Version 2 carries the rules and the feedback changes, which build() does not know about.
        # Writing over it would silently drop them. Edit the file by hand instead.
        sys.exit(f"styles/{STYLE_SLUG}.json is version 2 (rules block); build would overwrite it. Not written.")
    (STYLES / f"{STYLE_SLUG}.json").write_text(json.dumps(style, indent=2, ensure_ascii=False) + "\n")
    (STYLES / f"{STYLE_SLUG}.md").write_text(style_md(style, meas))
    print(f"wrote styles/{STYLE_SLUG}.json and .md")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("measure", "build"):
        sys.exit(__doc__)
    if sys.argv[1] == "measure":
        cmd_measure()
    else:
        cmd_build()
