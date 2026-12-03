#!/usr/bin/env python3
"""Transcript-controlled cut of a talking-head clip, styled by a style file with rules.

Run from the work folder (-I keeps local files from shadowing the standard library):

    python3 -I tools/transcript_edit.py init [--clip FILE] [--force]
        Writes the clip's edit file (default transcripts/meir.edit.txt) from its word timings:
        one sentence per line, "MM:SS.cc | text". Wrap words in [[double brackets]] to CUT them;
        remove the brackets to restore them. Do not add, delete or reword lines.

    python3 -I tools/transcript_edit.py render <version> [style.json] [--clip FILE]
        Cuts the clip's source to the unbracketed words, then applies the style: its measured
        and chosen values, and every rule in its `rules` block. Writes edits/<version>/
        render.mp4, edl.json, report.md, captions.ass and frames/*.png.

--clip FILE is a JSON file: {"name", "source", "words", "edit", "subject"} with paths relative
to the work folder. "subject" (optional) gives the opening card's {"name", "subtitle",
"portrait_source_s"}; without it the style's card block is used. Without --clip the clip is
raw/meir.mp4 with words/meir.json and transcripts/meir.edit.txt.

Every value comes from the style file; a rule's parameters are the only place its numbers live.
Only the Python standard library is used; ffmpeg and ffprobe do the media work.
"""

import json
import math
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EDITS = ROOT / "edits"
STYLE = ROOT / "styles" / "live-shot-plain.json"
DEFAULT_CLIP = {"name": "meir", "source": "raw/meir.mp4", "words": "words/meir.json",
                "edit": "transcripts/meir.edit.txt", "subject": None}

# Silence detection: same primary settings as tools/style.py (SILENCE_DB, MIN_PAUSE_S).
SILENCE_DB = -35.0
MIN_SILENCE_S = 0.25
MERGE_GAP_S = 0.05
# CHOSEN: how far a Whisper word edge may be moved to the silence it falls inside.
SNAP_MAX_S = 0.5
# CHOSEN: safety margin kept on the speech side of a cut, where no silence is available.
MARGIN_S = 0.05
# CHOSEN: short fade at each join so a cut does not click.
FADE_S = 0.008
# CHOSEN: loudnorm range. The style gives a measured range but no target, so use the default.
LOUDNORM_LRA = 11.0
# CHOSEN: a caption stays on screen at least this long (never past the next caption's start).
CAPTION_MIN_S = 0.6
# CHOSEN (tool): a frame with fewer bright pixels than this in the search window has no patch.
PATCH_MIN_PIXELS = 20
# v1 card values, used only when the style has no card.name_px / card.subtitle_px.
CARD_NAME_PX_V1 = 72
CARD_SUB_PX_V1 = 26
CARD_PORTRAIT_W_V1 = 340

LINE_RE = re.compile(r"^(\d{2}:\d{2}\.\d{2}) \| (.*)$")
TOKEN_RE = re.compile(r"\[\[|\]\]|[^\s\[\]]+|\S")
SENTENCE_END_RE = re.compile(r"[.?!][\"')\]]*$")

RULE_IDS = ["caption-min-size", "caption-backing-box", "caption-clear-of-name-patch",
            "caption-inside-frame", "fade-out-last-second", "card-text-size",
            "card-text-clear-of-portrait"]


def die(msg):
    sys.exit(f"transcript_edit: {msg}")


def run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, check=True, **kw)


def rel(p):
    try:
        return str(Path(p).relative_to(ROOT))
    except ValueError:
        return str(p)


def fmt_time(t):
    m = int(t // 60)
    return f"{m:02d}:{t - 60 * m:05.2f}"


def pct(vals, p):
    v = sorted(vals)
    k = (len(v) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


# ---------------------------------------------------------------- inputs

def load_clip(arg):
    spec = dict(DEFAULT_CLIP)
    if arg:
        p = Path(arg) if Path(arg).is_absolute() else ROOT / arg
        spec = json.loads(p.read_text(encoding="utf-8"))
        for k in ("name", "source", "words", "edit"):
            if k not in spec:
                die(f"clip file {rel(p)} has no '{k}'")
    clip = {"name": spec["name"], "source": ROOT / spec["source"], "words": ROOT / spec["words"],
            "edit": ROOT / spec["edit"], "subject": spec.get("subject")}
    for k in ("source", "words"):
        if not clip[k].exists():
            die(f"{rel(clip[k])} not found")
    return clip


def load_style(path=STYLE):
    """Flat settings for the renderer, with tags. Rule parameters win; the old block keys are read
    only when the style has no rule (so the version 2 file, which has no rules, still renders)."""
    st = json.loads(path.read_text(encoding="utf-8"))
    out, tags = {"_path": rel(path), "version": st.get("version", 1)}, {}
    rules = {}
    for r in st.get("rules", []):
        rules[r["id"]] = {k: (v["value"], v["status"]) for k, v in r["parameters"].items()}
    out["rule_params"] = {rid: {k: v for k, (v, _) in p.items()} for rid, p in rules.items()}
    out["rules_applied"] = []

    def put(flat, value, tag):
        out[flat] = value
        tags[flat] = tag

    def block(b, k):
        node = st.get(b, {}).get(k)
        return node if node is not None else None

    def pick(rid, key, legacy=None, default=None):
        """(value, tag) from the rule parameter, else from the legacy block node, else default."""
        if rid in rules and key in rules[rid]:
            v, s = rules[rid][key]
            return v, f"{s} (rule {rid})"
        if legacy is not None and legacy.get("value") is not None:
            return legacy["value"], legacy["status"]
        return default, "default (not in style)"

    # measured and chosen settings used by the renderer (unchanged keys from v1)
    wanted = [
        ("cut", "pause_keep_s", "pause_keep_s"),
        ("cut", "gap_max_s", "gap_max_s"),
        ("cut", "long_break_min_s", "long_break_min_s"),
        ("sound", "loudness_target_lufs", "loudness_target_lufs"),
        ("sound", "true_peak_ceiling_dbfs", "true_peak_ceiling_dbfs"),
        ("caption", "words_per_chunk", "words_per_chunk"),
        ("caption", "chunk_seconds", "chunk_seconds"),
        ("caption", "chunk_breaks_at_pause_s", "chunk_breaks_at_pause_s"),
        ("caption", "font_px", "font_px"),
        ("zoom", "punch_in_enabled", "punch_in_enabled"),
        ("zoom", "punch_in_scale", "punch_in_scale"),
        ("zoom", "punch_in_hold_s", "punch_in_hold_s"),
        ("zoom", "punch_in_ramp_s", "punch_in_ramp_s"),
        ("zoom", "punch_in_every_s", "punch_in_every_s"),
        ("card", "duration_s", "card_duration_s"),
        ("card", "name", "card_name"),
        ("card", "subtitle", "card_subtitle"),
        ("card", "background", "card_background"),
        ("card", "portrait_source_s", "card_portrait_source_s"),
    ]
    for b, k, flat in wanted:
        put(flat, st[b][k]["value"], st[b][k]["status"])

    pos = st["caption"]["position"]
    m = re.search(r"bottom margin (\d+)%", pos["value"])
    if m:  # v1 style: margin as a share of the frame height (used only without bottom_margin_px)
        put("caption_margin_frac", int(m.group(1)) / 100, pos["status"])
    bottom = block("caption", "bottom_margin_px")
    put("caption_bottom_px", bottom["value"] if bottom else None, bottom["status"] if bottom else "absent")

    col = st["caption"]["colour"]
    m = re.search(r"#([0-9A-Fa-f]{6}) text, (\d+) px #([0-9A-Fa-f]{6}) outline", col["value"])
    if not m:
        die("caption.colour is not '#RRGGBB text, N px #RRGGBB outline'")
    put("caption_colour", m.group(1), col["status"])
    put("caption_outline_px", int(m.group(2)), col["status"])
    put("caption_outline_colour", m.group(3), col["status"])

    # box behind captions (rule caption-backing-box; v2 file: caption.box_* keys)
    legacy_box = lambda k: block("caption", "box_" + k)
    v, t = pick("caption-backing-box", "colour", legacy_box("colour"), None)
    put("caption_box_colour", v, t)
    v, t = pick("caption-backing-box", "opacity", legacy_box("opacity"), None)
    put("caption_box_opacity", v, t)
    v, t = pick("caption-backing-box", "padding_px", legacy_box("padding_px"), None)
    put("caption_box_padding_px", v, t)

    # picture (rule caption-clear-of-name-patch derives the scale per clip; v2 file: a value)
    band = block("frame", "picture_band_colour")
    put("picture_band_colour", band["value"] if band else "000000", band["status"] if band else "default")
    if "caption-clear-of-name-patch" in rules:
        put("picture_scale", 1.0, "DERIVED (rule caption-clear-of-name-patch; set per clip)")
    else:
        sc = block("frame", "picture_scale_for_captions")
        put("picture_scale", sc["value"] if sc and sc["value"] is not None else 1.0,
            sc["status"] if sc else "default")

    # fade (rule fade-out-last-second; v2 file: end.fade_out_s)
    v, t = pick("fade-out-last-second", "fade_out_s", block("end", "fade_out_s"), 0.0)
    put("fade_out_s", v, t)

    # card text (rule card-text-clear-of-portrait; v2 file: card.text_margin_right_px, card.wrap)
    pw, pwt = pick("card-text-clear-of-portrait", "portrait_width_px", None, CARD_PORTRAIT_W_V1)
    put("card_portrait_w_px", pw, pwt)
    if "card-text-clear-of-portrait" in rules:
        gap, _ = pick("card-text-clear-of-portrait", "gap_px", None, 40)
        put("card_text_margin_r_px", pw + gap, f"CHOSEN (rule card-text-clear-of-portrait: portrait width + gap)")
    else:
        mr = block("card", "text_margin_right_px")
        put("card_text_margin_r_px", mr["value"] if mr and mr["value"] is not None else 0,
            mr["status"] if mr else "default")
    v, t = pick("card-text-clear-of-portrait", "wrap", block("card", "wrap"), 2)
    put("card_wrap", v, t)

    nm, sb = block("card", "name_px"), block("card", "subtitle_px")
    put("card_name_px", nm["value"] if nm else CARD_NAME_PX_V1, nm["status"] if nm else "v1 default")
    put("card_sub_px", sb["value"] if sb else CARD_SUB_PX_V1, sb["status"] if sb else "v1 default")

    out["tags"] = tags
    return out


def resolve_static(st, W, H):
    """Rules that depend on the frame size or on the other settings. Runs before captions are built.
    Returns a copy of the style values with the results; each applied rule is listed in rules_applied."""
    st = dict(st)
    rp = st["rule_params"]
    applied = []

    def note(rid, effect):
        applied.append({"id": rid, "effect": effect})

    if "caption-min-size" in rp:
        floor = rp["caption-min-size"]["min_font_frac_of_height"] * H
        before = st["font_px"]
        st["font_px"] = max(before, round(floor, 2))
        note("caption-min-size", f"font {st['font_px']:g} px; floor {floor:.1f} px "
             f"({rp['caption-min-size']['min_font_frac_of_height']} x {H}); "
             + ("raised from %g px" % before if st["font_px"] > before else "style value kept"))

    if "card-text-size" in rp:
        p = rp["card-text-size"]
        nfloor = p["name_min_frac_of_height"] * H
        sfloor = p["subtitle_min_frac_of_height"] * H
        nb, sb = st["card_name_px"], st["card_sub_px"]
        st["card_name_px"] = max(nb, round(nfloor, 2))
        st["card_sub_px"] = max(sb, round(sfloor, 2))
        note("card-text-size", f"name {st['card_name_px']:g} px (floor {nfloor:.1f}); "
             f"subtitle {st['card_sub_px']:g} px (floor {sfloor:.1f})")

    if "caption-backing-box" in rp:
        if st["caption_box_colour"] is None:
            die("caption-backing-box has no colour")
        if st["caption_box_colour"].upper() == st["picture_band_colour"].upper():
            die(f"box colour {st['caption_box_colour']} equals the band colour: the box would be invisible")
        note("caption-backing-box", f"box #{st['caption_box_colour']} at opacity {st['caption_box_opacity']}, "
             f"padding {st['caption_box_padding_px']} px on every caption; band #{st['picture_band_colour']} "
             "differs from the box")

    if "caption-inside-frame" in rp and st["caption_bottom_px"] is not None and st["caption_box_padding_px"] is not None:
        need = rp["caption-inside-frame"]["min_clearance_px"]
        bottom_gap = st["caption_bottom_px"] - st["caption_box_padding_px"]
        if bottom_gap < need:
            die(f"caption box would be {bottom_gap:g} px from the frame bottom; rule needs {need} px")
        note("caption-inside-frame", f"box bottom {bottom_gap:g} px above the frame bottom (minimum {need})")

    if st["fade_out_s"] > 0:
        note("fade-out-last-second", f"{st['fade_out_s']:g} s fade of picture and sound at the end")

    if "card-text-clear-of-portrait" in rp:
        note("card-text-clear-of-portrait", f"text right margin {st['card_text_margin_r_px']:g} px "
             f"(portrait {st['card_portrait_w_px']} px + gap)")

    st["rules_applied"] = applied
    return st


def apply_subject(st, clip):
    """Card name, subtitle and portrait time from the clip file, when it gives a subject."""
    subj = clip["subject"]
    if not subj:
        return st
    st = dict(st)
    st["tags"] = dict(st["tags"])
    for key, flat in [("name", "card_name"), ("subtitle", "card_subtitle"),
                      ("portrait_source_s", "card_portrait_source_s")]:
        if key in subj:
            st[flat] = subj[key]
            st["tags"][flat] = f"CHOSEN (clip file {rel(clip['source'])} subject)"
    return st


def load_words(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    words = []
    for seg in doc["segments"]:
        for w in seg.get("words", []):
            tok = w["w"].strip()
            if tok:
                words.append({"w": tok, "start": float(w["start"]), "end": float(w["end"])})
    return words


def sentences(words):
    """Groups of word indices, one group per sentence (split after . ? or !)."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        if SENTENCE_END_RE.search(w["w"]):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def parse_brackets(text, lineno):
    """Tokens of one transcript line as (word, cut) pairs."""
    out, cut = [], False
    for m in TOKEN_RE.finditer(text):
        t = m.group(0)
        if t == "[[":
            if cut or (m.start() and not text[m.start() - 1].isspace()):
                die(f"line {lineno}: '[[' must start a word and cannot nest")
            cut = True
        elif t == "]]":
            if not cut or (m.end() < len(text) and not text[m.end()].isspace()):
                die(f"line {lineno}: ']]' must close a bracket after a whole word")
            cut = False
        elif t in ("[", "]"):
            die(f"line {lineno}: stray '{t}'; brackets must be doubled: [[ ]]")
        else:
            out.append((t, cut))
    if cut:
        die(f"line {lineno}: '[[' is not closed on this line")
    return out


def read_edit(words, clip):
    """Returns (cut flag per word, list of bracketed lines)."""
    edit = clip["edit"]
    if not edit.exists():
        die(f"{rel(edit)} not found; run 'init' first")
    lines = []
    for lineno, raw in enumerate(edit.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip() or raw.startswith("#"):
            continue
        m = LINE_RE.match(raw)
        if not m:
            die(f"line {lineno}: expected 'MM:SS.cc | text'")
        lines.append((lineno, m.group(1), m.group(2)))
    sents = sentences(words)
    if len(lines) != len(sents):
        die(f"{len(lines)} sentence lines in {rel(edit)} but {len(sents)} sentences in "
            f"{rel(clip['words'])}; only brackets may change")
    cut = [False] * len(words)
    bracketed = []
    for (lineno, stamp, text), idxs in zip(lines, sents):
        toks = parse_brackets(text, lineno)
        expected = [words[i]["w"] for i in idxs]
        found = [t for t, _ in toks]
        if found != expected:
            die(f"line {lineno}: words differ from {rel(clip['words'])}; only [[ ]] may change.\n"
                f"  expected: {' '.join(expected)}\n  found:    {' '.join(found)}")
        if stamp != fmt_time(words[idxs[0]]["start"]):
            die(f"line {lineno}: time {stamp} does not match {rel(clip['words'])} "
                f"({fmt_time(words[idxs[0]]['start'])})")
        for (_, c), i in zip(toks, idxs):
            cut[i] = c
        if any(c for _, c in toks):
            bracketed.append({"line": lineno, "time": stamp, "text": text,
                              "cut_words": sum(c for _, c in toks), "words": len(toks)})
    return cut, bracketed


# ---------------------------------------------------------------- media

def probe(path):
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
               "-show_entries", "stream=width,height,r_frame_rate",
               "-show_entries", "format=duration", "-of", "json", str(path)])
    j = json.loads(out.stdout)
    s = j["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return {"width": int(s["width"]), "height": int(s["height"]),
            "fps": int(num) / int(den), "duration": float(j["format"]["duration"])}


def detect_silences(path, duration):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-vn", "-af",
                        f"silencedetect=noise={SILENCE_DB}dB:d={MIN_SILENCE_S}",
                        "-f", "null", "-"], capture_output=True, text=True, check=True)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", p.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", p.stderr)]
    if len(starts) > len(ends):  # silence that runs to the end of the file
        ends.append(duration)
    out = []
    for s, e in zip(starts, ends):
        s = max(0.0, s)
        if out and s - out[-1][1] < MERGE_GAP_S:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


def silence_span(sil, lo, hi):
    """First silence start and last silence end inside [lo, hi], clipped to the window."""
    hits = []
    for s, e in sil:
        a, b = max(s, lo), min(e, hi)
        if b - a > 0.02:
            hits.append((a, b))
    if not hits:
        return None
    return hits[0][0], hits[-1][1]


def gap_span(sil, lo, hi):
    """The pause in a gap between two words: the silence found in it, or, when the audio
    shows no silence there, the gap Whisper left between the words (no word is in it)."""
    span = silence_span(sil, lo, hi)
    if span is None and hi - lo > 0.02:
        return lo, hi
    return span


def onset(t, sil):
    """A word's start: if Whisper put it inside silence, speech starts at the silence end."""
    for s, e in sil:
        if s <= t < e and e - t <= SNAP_MAX_S:
            return e
    return t


def offset(t, sil):
    """A word's end: if Whisper put it inside silence, speech ends at the silence start."""
    for s, e in sil:
        if s < t <= e and t - s <= SNAP_MAX_S:
            return s
    return t


# ---------------------------------------------------------------- plan

def plan_cuts(words, cut, sil, duration, st):
    keep, gmax, lbreak = st["pause_keep_s"], st["gap_max_s"], st["long_break_min_s"]
    runs = []  # (kept, first index, last index)
    i = 0
    while i < len(words):
        j = i
        while j + 1 < len(words) and cut[j + 1] == cut[i]:
            j += 1
        runs.append((not cut[i], i, j))
        i = j + 1
    if not any(k for k, _, _ in runs):
        die("every word is bracketed; nothing would be left to render")

    on = [onset(w["start"], sil) for w in words]
    off = [offset(w["end"], sil) for w in words]
    removed, pauses, long_breaks = [], [], []
    left_short = 0

    # 1. Pauses between two kept words.
    for kept, i0, i1 in runs:
        if not kept:
            continue
        for k in range(i0, i1):
            span = gap_span(sil, off[k], on[k + 1])
            if not span:
                continue
            s, e = span
            length = e - s
            if length >= lbreak:
                long_breaks.append({"where": "inside a kept run", "start": s, "end": e,
                                    "measured_s": length, "action": "left as is"})
            elif length > gmax:
                removed.append((s + keep / 2, e - keep / 2, "pause"))
                pauses.append({"where": "inside a kept run", "start": s, "end": e,
                               "measured_s": length, "kept_s": keep, "action": "shortened"})
            else:
                left_short += 1

    # 2. Cut blocks: removed between kept runs, or at the head or tail of the clip.
    for idx, (kept, i0, i1) in enumerate(runs):
        if kept:
            continue
        has_l, has_r = idx > 0, idx + 1 < len(runs)
        t0, t1 = on[i0], off[i1]
        a_end = off[runs[idx - 1][2]] if has_l else None
        b_start = on[runs[idx + 1][1]] if has_r else None
        mid = ((a_end if has_l else t0) + (b_start if has_r else t1)) / 2
        ls = gap_span(sil, a_end, t0) if has_l else None
        rs = gap_span(sil, t1, b_start) if has_r else None
        pl = ls[1] - ls[0] if ls else 0.0
        pr = rs[1] - rs[0] if rs else 0.0
        total = pl + pr
        where = "join" if (has_l and has_r) else ("head" if has_r else "tail")
        cut_words = " ".join(w["w"] for w in words[i0:i1 + 1])
        if total >= lbreak:
            # Long break: the style says it is not a pause, so the silence stays.
            long_breaks.append({"where": where, "start": t0, "end": t1, "measured_s": total,
                                "action": "left as is", "cut_text": cut_words})
            x = ls[1] if ls else None
            y = rs[0] if rs else None
        elif total <= gmax:
            # Short enough: keep the silence that is there.
            x = ls[1] if ls else None
            y = rs[0] if rs else None
        else:
            # Shorten to pause_keep_s in total, split between the two sides of the cut.
            if ls and rs:
                a = min(pl, keep / 2)
                b = min(pr, keep - a)
                a = min(pl, keep - b)
            elif ls:
                a, b = min(pl, keep), 0.0
            else:
                a, b = 0.0, min(pr, keep)
            x = ls[0] + a if ls else None
            y = rs[1] - b if rs else None
            pauses.append({"where": where, "start": t0, "end": t1, "measured_s": total,
                           "kept_s": a + b, "action": "shortened"})
        # Margin: on the speech side of a cut, only where no silence was kept.
        if x is None:
            x = min(a_end + MARGIN_S, mid) if has_l else 0.0
        if y is None:
            y = max(b_start - MARGIN_S, mid) if has_r else duration
        if x < y:
            removed.append((x, y, "cut"))

    return {"removed": removed, "pauses": pauses, "long_breaks": long_breaks,
            "pauses_left_alone": left_short}


def keep_frames(removed, duration, fps):
    """Kept pieces as (first frame, end frame), snapped to the frame grid."""
    rs = sorted((max(0.0, a), min(duration, b)) for a, b, _ in removed if b > a)
    merged = []
    for a, b in rs:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    pieces, cur = [], 0.0
    for a, b in merged:
        if a > cur:
            pieces.append((cur, a))
        cur = max(cur, b)
    if cur < duration:
        pieces.append((cur, duration))
    frames = []
    for a, b in pieces:
        f0, f1 = round(a * fps), round(b * fps)
        if f1 - f0 >= 2:
            frames.append((f0, f1))
    return frames


# ---------------------------------------------------------------- style: captions, zoom, card

def ass_colour(hex6, alpha=0):
    """'FFFFFF' -> ASS '&H00FFFFFF' (ASS stores alpha, blue, green, red; alpha 00 = opaque)."""
    r, g, b = hex6[0:2], hex6[2:4], hex6[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def ass_time(t):
    cs = int(round(t * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def ass_text(s):
    # Braces start ASS override tags and backslashes are escapes; the words should have neither.
    return s.replace("{", "(").replace("}", ")").replace("\\", "/")


def output_pieces(frames, fps):
    """Kept pieces as (source start s, source end s, output start s), and the total length."""
    pieces, cum = [], 0.0
    for f0, f1 in frames:
        a, b = f0 / fps, f1 / fps
        pieces.append((a, b, cum))
        cum += b - a
    return pieces, cum


def to_output(t, pieces):
    """Maps a source time to the content timeline (before the card is added)."""
    for a, b, cum in pieces:
        if a <= t <= b:
            return cum + (t - a)
    # Outside every kept piece (a snapped edge): clamp to the nearest piece edge.
    a, b, cum = min(pieces, key=lambda p: min(abs(t - p[0]), abs(t - p[1])))
    return cum if t < a else cum + (b - a)


def output_to_source(t, pieces):
    """Inverse of to_output: a content-timeline time to a time in the source clip."""
    for a, b, cum in pieces:
        if cum <= t <= cum + (b - a):
            return a + (t - cum)
    return pieces[-1][1]


def caption_chunks(words, cut, sil, pieces, st):
    """Kept words grouped into captions, timed on the content timeline.

    A caption closes when it has words_per_chunk words, when the output pause before the
    next word is chunk_breaks_at_pause_s or more, or when it would span more than
    chunk_seconds. Each caption shows from its first word to its last word.
    """
    n_max = int(st["words_per_chunk"])
    span_max = float(st["chunk_seconds"])
    brk = float(st["chunk_breaks_at_pause_s"])
    on = [onset(w["start"], sil) for w in words]
    off = [offset(w["end"], sil) for w in words]
    items = [{"i": i, "a": to_output(on[i], pieces), "b": to_output(off[i], pieces),
              "w": words[i]["w"]}
             for i in range(len(words)) if not cut[i]]
    groups, cur = [], []
    for it in items:
        if cur:
            gap = it["a"] - cur[-1]["b"]
            span = it["b"] - cur[0]["a"]
            if len(cur) >= n_max or gap >= brk or span > span_max:
                groups.append(cur)
                cur = []
        cur.append(it)
    if cur:
        groups.append(cur)
    caps = [{"start": g[0]["a"], "end": g[-1]["b"], "text": " ".join(x["w"] for x in g),
             "words": len(g), "first_word": words[g[0]["i"]]["w"],
             "last_word": words[g[-1]["i"]]["w"]} for g in groups]
    for k, c in enumerate(caps):
        end = max(c["end"], c["start"] + CAPTION_MIN_S)
        if k + 1 < len(caps):
            end = min(end, caps[k + 1]["start"])
        c["end"] = end
        c["on_screen_s"] = end - c["start"]
    return caps


def ass_document(caps, st, W, H):
    if st["caption_bottom_px"] is not None:
        margin_v = round(st["caption_bottom_px"])
    else:
        margin_v = round(H * st["caption_margin_frac"])  # v1 style only
    colour = ass_colour(st["caption_colour"])
    if st["caption_box_colour"] is None:
        # No box: black outline around the text.
        border, back = 1, "&H80000000"
        outline, outline_px = ass_colour(st["caption_outline_colour"]), st["caption_outline_px"]
    else:
        # BorderStyle 3 draws an opaque-style box in OutlineColour, padded by Outline px.
        # ASS alpha 00 = opaque, FF = transparent; opacity 0.6 -> alpha 0.4 * 255 = 102 (66).
        alpha = round((1 - float(st["caption_box_opacity"])) * 255)
        border, back = 3, "&H00000000"
        outline = ass_colour(st["caption_box_colour"], alpha)
        outline_px = st["caption_box_padding_px"]
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
             "WrapStyle: 2", "ScaledBorderAndShadow: no", "", "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
             "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
             "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
             f"Style: Caption,Sans,{st['font_px']},{colour},{colour},{outline},{back},"
             f"0,0,0,0,100,100,0,0,{border},{outline_px},0,2,40,40,{margin_v},1",
             "", "[Events]",
             "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for c in caps:
        lines.append(f"Dialogue: 0,{ass_time(c['start'])},{ass_time(c['end'])},Caption,,"
                     f"0,0,0,,{ass_text(c['text'])}")
    return "\n".join(lines) + "\n"


def card_ass(st, W, H):
    """Name and subtitle on the left of the card, one block centred vertically: the name, then
    the subtitle on the next line in the Sub style. Text right margin and wrap keep the lines
    clear of the portrait (the portrait is an overlay, not in this file)."""
    dur = float(st["card_duration_s"])
    mr, wrap = int(st["card_text_margin_r_px"]), int(st["card_wrap"])
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
             f"WrapStyle: {wrap}", "ScaledBorderAndShadow: no", "", "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
             "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
             "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
             f"Style: Name,Sans,{st['card_name_px']:g},&H00FFFFFF,&H00FFFFFF,&H00000000,"
             f"&H00000000,-1,0,0,0,100,100,0,0,1,0,0,4,60,{mr},0,1",
             f"Style: Sub,Sans,{st['card_sub_px']:g},&H00D8E4F0,&H00D8E4F0,&H00000000,"
             f"&H00000000,0,0,0,0,100,100,0,0,1,0,0,4,60,{mr},0,1",
             "", "[Events]",
             "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    end = ass_time(dur)
    text = ass_text(st["card_name"]) + r"\N{\rSub}" + ass_text(st["card_subtitle"])
    lines.append(f"Dialogue: 0,0:00:00.00,{end},Name,,0,0,0,,"
                 + r"{\an4\pos(60," + str(H // 2) + r")}" + text)
    return "\n".join(lines) + "\n"


def punch_in_starts(caps, content_len, st):
    """Start time of each punch-in on the content timeline.

    A punch-in starts at the first caption start at or after each multiple of
    punch_in_every_s, and only if its whole ramp-hold-ramp fits in the content.
    """
    if not st["punch_in_enabled"]:
        return []
    every = float(st["punch_in_every_s"])
    total = 2 * float(st["punch_in_ramp_s"]) + float(st["punch_in_hold_s"])
    starts, target = [], every
    while True:
        ok = [c["start"] for c in caps
              if c["start"] >= target and c["start"] + total <= content_len]
        if not ok:
            break
        starts.append(ok[0])
        target = ok[0] + every
    return starts


def zoom_filter(starts, st, W, H, fps):
    """ffmpeg zoompan filter for slow punch-ins. Each punch-in: scale rises 1 -> punch_in_scale
    over punch_in_ramp_s, holds for punch_in_hold_s, falls back over punch_in_ramp_s (linear).
    The zoom is a function of the frame number: t = on / fps (on starts at 0 in zoompan,
    checked with framemd5). Captions are added after this filter, so they are not zoomed."""
    ramp = float(st["punch_in_ramp_s"])
    hold = float(st["punch_in_hold_s"])
    total = 2 * ramp + hold
    delta = float(st["punch_in_scale"]) - 1.0
    tt = f"(on/{fps:g})"
    terms = [f"min(1,max(0,({tt}-{s:.3f})/{ramp:g}))*min(1,max(0,({s + total:.3f}-{tt})/{ramp:g}))"
             for s in starts]
    env = "+".join(terms) if terms else "0"
    return (f"zoompan=z='1+{delta:g}*({env})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d=1:s={W}x{H}:fps={fps:g}")


def card_cmd(st, W, H, fps, portrait, out):
    """Opening card: colour field, portrait on the right, text on the left, silent audio."""
    dur = float(st["card_duration_s"])
    pw = int(st["card_portrait_w_px"])
    x = W - pw
    px = (W - pw) // 2
    fc = (f"[1:v]crop={pw}:{H}:{px}:0[p];"
          f"[0:v][p]overlay={x}:0,subtitles=card.ass[v]")
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-f", "lavfi", "-i", f"color=c={st['card_background']}:s={W}x{H}:r={fps:g}",
            "-loop", "1", "-i", str(portrait),
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-filter_complex", fc, "-map", "[v]", "-map", "2:a",
            "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
            "-pix_fmt", "yuv420p", "-r", f"{fps:g}",
            "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "1", str(out)]


def body_cmd(vf, fps, src, out):
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src),
            "-map", "0:v:0", "-map", "0:a:0", "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
            "-r", f"{fps:g}", "-c:a", "copy", str(out)]


# ---------------------------------------------------------------- name patch (rule caption-clear-of-name-patch)

def frame_rgb(path, t, W, H):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{t:.3f}",
                        "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, check=True)
    if len(p.stdout) != W * H * 3:
        die(f"frame at {t:.3f} s in {rel(path)} has {len(p.stdout)} bytes")
    return p.stdout


def bright_box(buf, W, win, thr):
    """Bounding box [x0, y0, x1, y1] of pixels with luma >= thr inside win, or None if too few."""
    x0, y0, x1, y1 = win
    xs, ys = [], []
    for y in range(y0, y1):
        row = y * W * 3
        for x in range(x0, x1):
            i = row + x * 3
            if (299 * buf[i] + 587 * buf[i + 1] + 114 * buf[i + 2]) // 1000 >= thr:
                xs.append(x)
                ys.append(y)
    if len(xs) < PATCH_MIN_PIXELS:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


def tag_sized(box, W, H, pr):
    """True when a found box is about the size of a name tag (rule parameters tag_*_frac)."""
    w = (box[2] - box[0] + 1) / W
    h = (box[3] - box[1] + 1) / H
    return (pr["tag_min_width_frac"] <= w <= pr["tag_max_width_frac"]
            and pr["tag_min_height_frac"] <= h <= pr["tag_max_height_frac"])


def find_patch_and_scale(clip_path, caps, pieces, W, H, st, zoom_peak):
    """Finds the name patch in the speaker's frames at sampled caption times, then returns the
    largest picture scale (top-aligned, 0.01 steps) that keeps the caption box clearance_px below
    the patch at the peak punch-in. None when the rule is absent."""
    pr = st["rule_params"].get("caption-clear-of-name-patch")
    if pr is None:
        return None
    win = (round(pr["search_x0"] * W), round(pr["search_y0"] * H),
           round(pr["search_x1"] * W), round(pr["search_y1"] * H))
    n = int(pr["samples"])
    k = min(n, len(caps))
    idx = sorted({round(i * (len(caps) - 1) / max(1, k - 1)) for i in range(k)}) if caps else []
    srcs = [output_to_source((caps[i]["start"] + caps[i]["end"]) / 2, pieces) for i in idx]
    found = []
    for t in srcs:
        box = bright_box(frame_rgb(clip_path, t, W, H), W, win, pr["luma_threshold"])
        ok = box is not None and tag_sized(box, W, H, pr)
        found.append({"source_s": round(t, 3), "box": box if ok else None,
                      "rejected_not_tag_sized": None if ok or box is None else box})
    good = [f["box"] for f in found if f["box"]]
    info = {"window_px": list(win), "luma_threshold": pr["luma_threshold"], "samples": found,
            "found_in": len(good), "sampled": len(found), "clearance_px": pr["clearance_px"]}
    if len(good) < max(3, len(found) // 2):
        info.update(picture_scale=1.0, note=f"patch found in {len(good)} of {len(found)} samples; "
                                            "picture left at full size, captions not checked against it")
        return info
    med = [statistics.median(b[j] for b in good) for j in range(4)]
    bottom = pct([b[3] for b in good], 0.9)
    peak = (bottom - H / 2) * zoom_peak + H / 2  # patch bottom at the peak punch-in
    pad = st["caption_box_padding_px"] if st["caption_box_colour"] is not None else st["caption_outline_px"]
    margin = st["caption_bottom_px"] if st["caption_bottom_px"] is not None else H * st["caption_margin_frac"]
    box_top = H - margin - pad - st["font_px"]  # box top: frame bottom - margin - padding - font size
    clear = pr["clearance_px"]
    if box_top - peak >= clear:
        scale = 1.0
    else:
        scale = math.floor((box_top - clear) / peak * 100) / 100
    if scale < pr["min_picture_scale"]:
        die(f"name patch at y={bottom:.1f} leaves no room: picture scale would be {scale} "
            f"(minimum {pr['min_picture_scale']}). Lower the caption font or the clearance.")
    scale = min(scale, 1.0)
    info.update(median_box=med, bottom_p90=round(bottom, 2), zoom_peak=zoom_peak,
                patch_bottom_at_peak_zoom=round(peak, 2), caption_box_top=round(box_top, 2),
                picture_scale=scale, gap_px_after_scale=round(box_top - scale * peak, 2))
    return info


# ---------------------------------------------------------------- render

def loudness_summary(path):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path),
                        "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, check=True)
    summary = p.stderr.split("Summary:")[-1]
    m_i = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    m_tp = re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)
    m_lra = re.search(r"LRA:\s+(-?[\d.]+) LU", summary)
    return {"integrated_lufs": float(m_i.group(1)), "true_peak_dbfs": float(m_tp.group(1)),
            "loudness_range_lu": float(m_lra.group(1))}


def part_cmd(src, f0, f1, fps, out):
    s, e = f0 / fps, f1 / fps
    d = e - s
    af = (f"afade=t=in:st=0:d={FADE_S},"
          f"afade=t=out:st={d - FADE_S:.6f}:d={FADE_S}")
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-ss", f"{s:.6f}", "-i", str(src), "-t", f"{d:.6f}",
            "-map", "0:v:0", "-map", "0:a:0",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
            "-r", f"{fps:g}", "-af", af, "-c:a", "pcm_s16le", "-ar", "44100", str(out)]


def frame_shots(caps, zoom_starts, st, content_len, fps):
    """Picks for the report: card, a caption, the middle of the first punch-in, and the end.
    Times are on the final timeline (the card comes first). The end pick is 1.5 frames before
    the end: a seek past the last video frame writes nothing."""
    card_s = float(st["card_duration_s"])
    total = card_s + content_len
    shots = [("card", card_s / 2)]
    if caps:
        c = min(caps, key=lambda c: abs((c["start"] + c["end"]) / 2 - 20.0))
        shots.append(("caption", card_s + (c["start"] + c["end"]) / 2))
    if zoom_starts:
        s0 = zoom_starts[0]
        shots.append(("zoom_mid", card_s + s0 + float(st["punch_in_ramp_s"])
                      + float(st["punch_in_hold_s"]) / 2))
    shots.append(("end", total - 1.5 / fps))
    return shots


def render(version, st, clip):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", version):
        die("version must use letters, digits, dot, dash or underscore")
    words = load_words(clip["words"])
    cut, bracketed = read_edit(words, clip)
    src = clip["source"]
    info = probe(src)
    fps = info["fps"]
    W, H = info["width"], info["height"]
    st = resolve_static(apply_subject(st, clip), W, H)
    sil = detect_silences(src, info["duration"])
    plan = plan_cuts(words, cut, sil, info["duration"], st)
    frames = keep_frames(plan["removed"], info["duration"], fps)
    if not frames:
        die("nothing left after cutting")

    outdir = EDITS / version
    parts_dir = outdir / "_parts"
    if parts_dir.exists():
        shutil.rmtree(parts_dir)
    parts_dir.mkdir(parents=True)

    # One lossless-audio part per kept piece, then a stream-copy join.
    part_files = []
    for n, (f0, f1) in enumerate(frames):
        out = parts_dir / f"part{n:04d}.mkv"
        run(part_cmd(src, f0, f1, fps, out))
        part_files.append(out)
    listing = parts_dir / "list.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in part_files), encoding="utf-8")
    joined = parts_dir / "joined.mkv"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "concat",
         "-safe", "0", "-i", str(listing), "-c", "copy", str(joined)], cwd=str(parts_dir))
    for p in part_files:  # the pieces are in joined.mkv now; free the space (the disk can be full)
        p.unlink()

    # Style visual pass. Captions and zooms are timed on the content timeline; the card goes
    # in front of it, so the content starts at card_duration_s on the final timeline.
    card_s = float(st["card_duration_s"])
    content_len = sum((f1 - f0) / fps for f0, f1 in frames)
    pieces, _ = output_pieces(frames, fps)
    caps = caption_chunks(words, cut, sil, pieces, st)
    zoom_starts = punch_in_starts(caps, content_len, st)
    zoom_peak = float(st["punch_in_scale"]) if zoom_starts else 1.0
    patch = find_patch_and_scale(src, caps, pieces, W, H, st, zoom_peak)
    if patch is not None:
        st["picture_scale"] = patch["picture_scale"]
        st["tags"]["picture_scale"] = "DERIVED (rule caption-clear-of-name-patch, this clip)"
        st["rules_applied"].append({"id": "caption-clear-of-name-patch", "effect": patch.get("note") or
            f"patch median box {patch['median_box']}, bottom (90th percentile) y={patch['bottom_p90']}, "
            f"found in {patch['found_in']} of {patch['sampled']} samples; at peak zoom {zoom_peak} the bottom "
            f"is at y={patch['patch_bottom_at_peak_zoom']}; caption box top at y={patch['caption_box_top']}; "
            f"picture scale {patch['picture_scale']} leaves a {patch['gap_px_after_scale']} px gap "
            f"(clearance {patch['clearance_px']} px)"})
    else:
        st["rules_applied"].append({"id": "caption-clear-of-name-patch", "effect": "rule not in style"})
    (parts_dir / "captions.ass").write_text(ass_document(caps, st, W, H), encoding="utf-8")
    (parts_dir / "card.ass").write_text(card_ass(st, W, H), encoding="utf-8")
    portrait = parts_dir / "portrait.png"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
         "-ss", f"{float(st['card_portrait_source_s']):.3f}", "-i", str(src),
         "-frames:v", "1", str(portrait)])
    body = parts_dir / "body.mkv"
    fade = float(st["fade_out_s"])
    vf = zoom_filter(zoom_starts, st, W, H, fps)
    if st["picture_scale"] < 1:
        # Picture shrunk and top-aligned, band below, so the captions sit under the name patch.
        # Done after the zoom, so the zoom is unchanged.
        sw = 2 * round(W * st["picture_scale"] / 2)
        sh = 2 * round(H * st["picture_scale"] / 2)
        vf += f",scale={sw}:{sh},pad={W}:{H}:{(W - sw) // 2}:0:0x{st['picture_band_colour']}"
    vf += ",subtitles=captions.ass"
    if fade > 0:
        # Video fade to black over the last fade_out_s of the content (body timeline).
        vf += f",fade=t=out:st={content_len - fade:.3f}:d={fade:g}"
    run(body_cmd(vf, fps, joined, body), cwd=str(parts_dir))
    joined.unlink()
    card = parts_dir / "card.mkv"
    run(card_cmd(st, W, H, fps, portrait.name, card), cwd=str(parts_dir))
    show_list = parts_dir / "show_list.txt"
    show_list.write_text(f"file '{card.name}'\nfile '{body.name}'\n", encoding="utf-8")
    show = parts_dir / "show.mkv"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "concat",
         "-safe", "0", "-i", str(show_list), "-c", "copy", str(show)], cwd=str(parts_dir))
    body.unlink()
    card.unlink()

    # Loudness: measure the card-plus-body audio (pass 1), then apply linear gain with the
    # measured values (pass 2).
    target = f"I={st['loudness_target_lufs']}:TP={st['true_peak_ceiling_dbfs']}:LRA={LOUDNORM_LRA}"
    p1 = run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(show), "-vn",
              "-af", f"loudnorm={target}:print_format=json", "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p1.stderr)
    if not m:
        die("loudnorm pass 1 printed no measurements")
    lm = json.loads(m.group(0))
    lin = (f"loudnorm={target}:measured_I={lm['input_i']}:measured_TP={lm['input_tp']}"
           f":measured_LRA={lm['input_lra']}:measured_thresh={lm['input_thresh']}"
           f":offset={lm['target_offset']}:linear=true")
    if fade > 0:
        # Audio fade to silence over the same last second as the picture fade.
        lin += f",afade=t=out:st={card_s + content_len - fade:.3f}:d={fade:g}"
    render_path = outdir / "render.mp4"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(show),
         "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", lin,
         "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "1",
         "-movflags", "+faststart", str(render_path)])
    (outdir / "captions.ass").write_text(ass_document(caps, st, W, H), encoding="utf-8")
    frames_dir = outdir / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True)
    shots = frame_shots(caps, zoom_starts, st, content_len, fps)
    for name, t in shots:
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
             "-ss", f"{t:.3f}", "-i", str(render_path), "-frames:v", "1",
             str(frames_dir / f"{name}.png")])
    shutil.rmtree(parts_dir)

    out_info = probe(render_path)
    out_loud = loudness_summary(render_path)
    kept_words = sum(1 for c in cut if not c)
    expected = card_s + content_len  # the card plus the content
    removed_s = info["duration"] - content_len

    zooms = []
    for s in zoom_starts:
        ramp, hold = float(st["punch_in_ramp_s"]), float(st["punch_in_hold_s"])
        zooms.append({"start_output_s": round(card_s + s, 3),
                      "ramp_in_end_output_s": round(card_s + s + ramp, 3),
                      "hold_end_output_s": round(card_s + s + ramp + hold, 3),
                      "end_output_s": round(card_s + s + 2 * ramp + hold, 3),
                      "scale_at_top": st["punch_in_scale"],
                      "start_content_s": round(s, 3)})
    edl = {
        "version": version,
        "clip": {"name": clip["name"], "source": rel(src), "words": rel(clip["words"]),
                 "edit": rel(clip["edit"])},
        "style": st["_path"],
        "style_version": st["version"],
        "frame": {"width": out_info["width"], "height": out_info["height"], "fps": fps,
                  "note": "landscape, same as source; no crop or scale"},
        "words": {"total": len(words), "kept": kept_words, "cut": len(words) - kept_words},
        "bracketed_lines": bracketed,
        "rules_applied": st["rules_applied"],
        "name_patch": patch,
        "params": {
            **{k: {"value": st[k], "status": st["tags"][k]} for k in st["tags"]},
            "silence_db": {"value": SILENCE_DB, "status": "CHOSEN in tools/style.py, reused"},
            "min_silence_s": {"value": MIN_SILENCE_S, "status": "CHOSEN in tools/style.py"},
            "snap_max_s": {"value": SNAP_MAX_S, "status": "CHOSEN"},
            "margin_s": {"value": MARGIN_S, "status": "CHOSEN"},
            "fade_s": {"value": FADE_S, "status": "CHOSEN"},
            "loudnorm_lra": {"value": LOUDNORM_LRA, "status": "CHOSEN (default; style has no target)"},
            "caption_min_s": {"value": CAPTION_MIN_S, "status": "CHOSEN"},
            "patch_min_pixels": {"value": PATCH_MIN_PIXELS, "status": "CHOSEN (tool)"},
        },
        "captions": [{"n": k + 1, "start_s": round(c["start"] + card_s, 3),
                      "end_s": round(c["end"] + card_s, 3), "words": c["words"],
                      "on_screen_s": round(c["on_screen_s"], 3), "text": c["text"]}
                     for k, c in enumerate(caps)],
        "zooms": zooms,
        "card": {"duration_s": card_s, "name": st["card_name"],
                 "subtitle": st["card_subtitle"], "background": st["card_background"],
                 "portrait_from_source_s": st["card_portrait_source_s"]},
        "frames": [{"name": n, "time_s": round(t, 3), "file": f"frames/{n}.png"}
                   for n, t in shots],
        "removed": [{"start": round(a, 3), "end": round(b, 3), "reason": r}
                    for a, b, r in sorted(plan["removed"])],
        "pauses": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in p.items()}
                   for p in plan["pauses"]],
        "long_breaks_left": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in p.items()}
                             for p in plan["long_breaks"]],
        "pauses_left_alone_at_or_under_gap_max": plan["pauses_left_alone"],
        "pieces": [{"start_frame": f0, "end_frame": f1,
                    "start_s": round(f0 / fps, 4), "end_s": round(f1 / fps, 4),
                    "duration_s": round((f1 - f0) / fps, 4)} for f0, f1 in frames],
        "expected_duration_s": round(expected, 3),
        "source_duration_s": round(info["duration"], 3),
        "removed_s": round(removed_s, 3),
        "output": {"path": "render.mp4",
                   "duration_s": round(out_info["duration"], 3),
                   "integrated_lufs": out_loud["integrated_lufs"],
                   "true_peak_dbfs": out_loud["true_peak_dbfs"],
                   "loudness_range_lu": out_loud["loudness_range_lu"],
                   "loudnorm_measured": lm},
    }
    (outdir / "edl.json").write_text(json.dumps(edl, indent=2) + "\n", encoding="utf-8")

    def tm(t):
        return f"{t:.2f} s ({fmt_time(t)})"

    lines = [f"# Edit {version}", "",
             f"Built by `tools/transcript_edit.py render` from `{rel(clip['words'])}` and `{rel(src)}` "
             f"(clip `{clip['name']}`), styled from `{st['_path']}` (version {st['version']}).", "",
             "## Duration", "",
             f"- Source {info['duration']:.3f} s; cut content {content_len:.3f} s; "
             f"card {card_s:.3f} s; expected {expected:.3f} s.",
             f"- Render (ffprobe): {out_info['duration']:.3f} s, "
             f"{out_info['width']}x{out_info['height']} at {fps:g} fps.",
             f"- Words kept {kept_words} of {len(words)}; bracketed lines {len(bracketed)}; "
             f"pauses shortened {len(plan['pauses'])}; long breaks left as is {len(plan['long_breaks'])}.",
             "", "## Loudness (measured on render.mp4 with ebur128)", "",
             f"- Integrated {out_loud['integrated_lufs']:.2f} LUFS "
             f"(target {st['loudness_target_lufs']} LUFS).",
             f"- True peak {out_loud['true_peak_dbfs']:.2f} dBFS "
             f"(ceiling {st['true_peak_ceiling_dbfs']} dBFS).",
             f"- Loudness range {out_loud['loudness_range_lu']:.2f} LU.",
             "", "## Rules applied", ""]
    lines += [f"- `{r['id']}`: {r['effect']}" for r in st["rules_applied"]] or ["- none"]
    lines += ["", "## Captions", "",
              f"- {len(caps)} captions, {sum(c['words'] for c in caps)} words "
              f"(every kept word is in one caption). Max {int(st['words_per_chunk'])} words, "
              f"max {st['chunk_seconds']} s on screen; a pause of {st['chunk_breaks_at_pause_s']} s "
              "or more on the output timeline starts a new caption.",
              "- Timing: each caption shows from its first word's start to its last word's end "
              "(word edges snapped to silence where Whisper put them inside one).",
              "- Full list with times: `captions.ass` and `edl.json` (`captions`).",
              "", "## Zooms (slow punch-ins)", ""]
    if zooms:
        lines.append(f"- {len(zooms)} punch-ins, scale 1.00 -> {st['punch_in_scale']} over "
                     f"{st['punch_in_ramp_s']} s, hold {st['punch_in_hold_s']} s, back over "
                     f"{st['punch_in_ramp_s']} s (linear). Captions are not zoomed.")
        for k, z in enumerate(zooms, 1):
            lines.append(f"  - {k}: starts {tm(z['start_output_s'])}, top of ramp at "
                         f"{tm(z['ramp_in_end_output_s'])}, ends {tm(z['end_output_s'])}")
    else:
        lines.append("- none (punch-ins off, or the content is too short)")
    lines += ["", "## Card", "",
              f"- Opening card {card_s:.1f} s at 0.0 s: name `{st['card_name']}`, subtitle "
              f"`{st['card_subtitle']}`, background `{st['card_background']}`, portrait is a "
              f"still from the clip at {st['card_portrait_source_s']} s on the right. "
              "Card audio is silent; the speech starts after it.",
              "", "## Style parameters used", "",
              "Tags: MEASURED = from the references or the transcript; CHOSEN = my decision; "
              "DERIVED = computed for this clip at render time.",
              "", "| parameter | value | tag |", "|---|---|---|"]
    for k in sorted(st["tags"]):
        lines.append(f"| {k} | {st[k]} | {st['tags'][k]} |")
    if patch is not None and patch.get("samples"):
        lines += ["", "## Name patch search", "",
                  f"- window x {patch['window_px'][0]}..{patch['window_px'][2]}, "
                  f"y {patch['window_px'][1]}..{patch['window_px'][3]} px; luma >= {patch['luma_threshold']}; "
                  f"found in {patch['found_in']} of {patch['sampled']} sampled caption frames.",
                  "- Per sample (source time s: box x0,y0,x1,y1):"]
        lines += [f"  - {s['source_s']:.2f}: {s['box'] if s['box'] else 'none'}" for s in patch["samples"]]
    lines += ["", "## Bracketed lines", ""]
    lines += [f"- line {b['line']} at {b['time']}: `{b['text']}`" for b in bracketed] or ["- none"]
    lines += ["", "## Frames", ""]
    lines += [f"- `frames/{n}.png` at {t:.2f} s" for n, t in shots]
    (outdir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"{version} ({clip['name']}): kept {kept_words}/{len(words)} words, {len(bracketed)} bracketed lines")
    print(f"  content {content_len:.3f} s + card {card_s:.3f} s -> expected {expected:.3f} s, "
          f"ffprobe {out_info['duration']:.3f} s")
    print(f"  captions {len(caps)}, zooms {len(zooms)}, pauses shortened {len(plan['pauses'])}")
    print(f"  picture scale {st['picture_scale']}, font {st['font_px']:g} px, fade {fade:g} s")
    print(f"  loudness {out_loud['integrated_lufs']:.2f} LUFS, TP {out_loud['true_peak_dbfs']:.2f} dBFS, "
          f"LRA {out_loud['loudness_range_lu']:.2f} LU")
    print(f"  wrote {rel(render_path)}, edl.json, report.md, captions.ass, frames/")


# ---------------------------------------------------------------- init

def init(force, clip):
    edit = clip["edit"]
    if edit.exists() and not force:
        die(f"{rel(edit)} exists; it holds your bracket choices. Use 'init --force' to overwrite it.")
    words = load_words(clip["words"])
    lines = [f"# {rel(edit)}: written by tools/transcript_edit.py init",
             f"# from {rel(clip['words'])}. One sentence per line: time, then the speech.",
             "# Wrap words in [[double brackets]] to CUT them. Remove the brackets to restore them.",
             "# Do not add, delete, reorder or retype words; render checks the text.", ""]
    for idxs in sentences(words):
        text = " ".join(words[i]["w"] for i in idxs)
        lines.append(f"{fmt_time(words[idxs[0]]['start'])} | {text}")
    edit.parent.mkdir(parents=True, exist_ok=True)
    edit.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {rel(edit)}: {len(sentences(words))} sentences, {len(words)} words")


def parse_args(argv):
    opts = {"clip": None, "force": False}
    pos = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--clip":
            if i + 1 >= len(argv):
                die("--clip needs a file")
            opts["clip"] = argv[i + 1]
            i += 2
            continue
        if a == "--force":
            opts["force"] = True
        else:
            pos.append(a)
        i += 1
    return pos, opts


def main(argv):
    usage = ("usage: transcript_edit.py init [--clip FILE] [--force] | "
             "render <version> [style.json] [--clip FILE]")
    pos, opts = parse_args(argv)
    if not pos or pos[0] not in ("init", "render"):
        die(usage)
    clip = load_clip(opts["clip"])
    if pos[0] == "init":
        init(force=opts["force"], clip=clip)
    else:
        if len(pos) not in (2, 3):
            die(usage)
        style_path = (ROOT / pos[2]) if len(pos) == 3 else STYLE
        render(pos[1], load_style(style_path), clip)


if __name__ == "__main__":
    main(sys.argv[1:])
