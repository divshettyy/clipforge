"""ClipForge pipeline: export subtitle files (.srt / .ass) for a clip from the
already-computed transcript.json. No extra deps — reuses the word-timing logic
in pipeline.render. Timestamps are rebased so the clip starts at 00:00.

    write_srt(job_dir, clip) -> absolute path to clips/<slug>.srt
    write_ass(job_dir, clip, index) -> absolute path to the burn-in ASS
"""
import os
import sys
import json

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from pipeline import render as _render  # noqa: E402


def _srt_time(t: float) -> str:
    if t < 0:
        t = 0.0
    ms = int(round(t * 1000))
    h = ms // 3600000; ms -= h * 3600000
    m = ms // 60000;   ms -= m * 60000
    s = ms // 1000;    ms -= s * 1000
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def _load_transcript(job_dir):
    tpath = os.path.join(job_dir, "transcript.json")
    if not os.path.isfile(tpath):
        raise RuntimeError("transcript.json not found in %s" % job_dir)
    with open(tpath, "r", encoding="utf-8") as f:
        return json.load(f)


_SENT_END = (".", "!", "?", "…", "。", "！", "？", "।")


def group_words(words, max_words=7, max_dur=3.5, max_gap=0.7):
    """Split [(start, end, text), ...] into readable caption cues.

    Breaks on sentence-ending punctuation, on pauses longer than ``max_gap``
    seconds, when a cue would exceed ``max_dur`` seconds, or at ``max_words``.
    Avoids captions that straddle two sentences or hang on screen over silence.
    """
    groups, cur = [], []
    for w in words:
        if cur:
            gap = w[0] - cur[-1][1]
            too_long = (w[1] - cur[0][0]) > max_dur
            if len(cur) >= max_words or gap > max_gap or too_long:
                groups.append(cur)
                cur = []
        cur.append(w)
        if w[2].rstrip().endswith(_SENT_END):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def _srt_cues(job_dir, clip, words_per_line):
    """Use identical timing and grouping for quality review and export."""
    start = float(clip["start"]); end = float(clip["end"])
    duration_ms = round((end - start) * 1000)
    if duration_ms < 1:
        raise ValueError("clip is too short for a millisecond subtitle")
    transcript = _load_transcript(job_dir)
    words = _render._collect_words(transcript, start, end)  # [(rs, re, text), ...] rebased

    groups = []
    for cue in group_words(words, words_per_line):
        # A simultaneous cue has no distinct display window. Keep both texts.
        if groups and cue[0][0] - groups[-1][0][0] < 0.05:
            groups[-1].extend(cue)
        else:
            groups.append(cue)
    for gi, group in enumerate(groups):
        ls = group[0][0]
        le = max(g[1] for g in group)
        if le <= ls:
            le = ls + 0.4
        # never overlap the next cue (players flicker/stack overlapping cues)
        if gi + 1 < len(groups):
            nxt = groups[gi + 1][0][0]
            if le > nxt:
                le = nxt
        # A blank line ends an SRT cue. Treat line breaks inside a
        # transcript token as word separators, including Windows CRLF.
        text = " ".join(part for _, _, token in group for part in token.split())
        # Quantize once, reserving a final millisecond for a late word.
        first = max(0, min(round(ls * 1000), duration_ms - 1))
        last = min(duration_ms, max(round(le * 1000), first + 1))
        yield first, last, text


def caption_review(job_dir, clip, min_ms=700, max_cps=20, max_chars=42):
    """Flag potentially difficult cues, keeping the source and sidecar untouched."""
    count = 0
    flagged = []
    for count, (first, last, text) in enumerate(_srt_cues(job_dir, clip, 7), 1):
        duration = last - first
        reasons = []
        if duration < min_ms:
            reasons.append("short")
        if len(text) * 1000 > duration * max_cps:
            reasons.append("fast")
        if len(text) > max_chars:
            reasons.append("long")
        if reasons:
            flagged.append({"cue": count, "at": _srt_time(first / 1000), "duration_ms": duration,
                            "characters": len(text), "cps": round(1000 * len(text) / duration, 1),
                            "reasons": reasons})
    return {"total": count, "flagged": flagged,
            "limits": {"min_ms": min_ms, "max_cps": max_cps, "max_chars": max_chars}}


def write_srt(job_dir: str, clip: dict, words_per_line: int = 7) -> str:
    """Write a .srt for the clip window, grouping words into short lines."""
    lines = [
        f"{index}\n{_srt_time(first / 1000)} --> {_srt_time(last / 1000)}\n{text}\n"
        for index, (first, last, text) in enumerate(_srt_cues(job_dir, clip, words_per_line), 1)
    ]
    clips_dir = os.path.join(job_dir, "clips")
    os.makedirs(clips_dir, exist_ok=True)
    slug = clip.get("slug") or "clip"
    out_path = os.path.join(clips_dir, "%s.srt" % slug)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return out_path


def write_ass(job_dir: str, clip: dict, index: int = 1) -> str:
    """Write the burn-in ASS (honoring clip['render'] caption options)."""
    start = float(clip["start"]); end = float(clip["end"])
    transcript = _load_transcript(job_dir)
    clips_dir = os.path.join(job_dir, "clips")
    os.makedirs(clips_dir, exist_ok=True)
    slug = clip.get("slug") or ("clip%02d" % index)
    out_path = os.path.join(clips_dir, "%s.ass" % slug)
    render = clip.get("render") or {}
    style = (render.get("caption_style") or "word-pop").strip()
    emphasis = bool(render.get("caption_emphasis", False))
    emoji = bool(render.get("caption_emoji", False))
    aspect = (render.get("aspect") or "9:16").strip()
    w, h = _render.aspect_dims(aspect)
    _render._build_ass(transcript, start, end, out_path,
                       style=style, w=w, h=h,
                       emphasis=emphasis, emoji=emoji)
    return out_path
