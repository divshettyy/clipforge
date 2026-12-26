"""Clip trim / nudge operations (C2). Pure stdlib, no ffmpeg, no LLM.

Backs POST /api/jobs/{id}/clips/{slug}/trim. A trim only moves the clip's
start/end in clips.json and marks it pending re-render; rendering stays the
existing render path. Sentence data is injected (the server passes
``boundaries.segment_sentences(transcript)[0]``) so this module stays
independently testable and never re-implements sentence segmentation.

Operations (exactly one per request):
  {"start": s, "end": e}                          explicit window
  {"action": "nudge_start"|"nudge_end", "delta": d}   d in seconds, +-2 max
  {"action": "extend_to_sentence_end"}            end -> end of its sentence
  {"action": "extend_to_sentence_start"}          start -> start of its sentence

Validation is strict: finite numbers, 0 <= start < end <= duration (when
known), minimum length, bounded nudge. Bad input raises ValueError with a
plain message the API returns as HTTP 400 -- a trim must never write a
window ffmpeg would render as an empty or inverted clip.
"""
import math

MIN_CLIP_LEN = 1.0     # seconds; below this a trim is a mistake, not a clip
MAX_NUDGE = 2.0        # seconds per nudge; UI offers +-0.1 / +-0.5
ACTIONS = ("nudge_start", "nudge_end",
           "extend_to_sentence_end", "extend_to_sentence_start")


def _num(value, name):
    if isinstance(value, bool) or value is None:
        raise ValueError("%s must be a number" % name)
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number" % name)
    if not math.isfinite(out):
        raise ValueError("%s must be finite" % name)
    return out


def words_in_window(transcript, start, end):
    """[{w, s, e}] for words overlapping [start, end], time-ordered.

    Feeds the trim UI's transcript view. Only the clip window is returned,
    so the UI cannot accidentally show (or leak) the whole transcript.
    """
    start, end = float(start), float(end)
    out = []
    for seg in (transcript or {}).get("segments", []) or []:
        for w in seg.get("words") or []:
            try:
                s = float(w.get("s", w.get("start")))
                e = float(w.get("e", w.get("end")))
            except (TypeError, ValueError, AttributeError):
                continue
            text = str(w.get("w", w.get("word", ""))).strip()
            if text and e > start and s < end:
                out.append({"w": text, "s": round(s, 3), "e": round(e, 3)})
    out.sort(key=lambda x: x["s"])
    return out


def _sentence_at(sentences, t, *, from_end):
    """Sentence containing time t (or nearest in the extend direction)."""
    if not sentences:
        raise ValueError("no sentence data for this transcript; "
                         "extend-to-sentence unavailable")
    if from_end:
        cands = [s for s in sentences if float(s["start"]) < t]
        return cands[-1] if cands else sentences[0]
    cands = [s for s in sentences if float(s["end"]) > t]
    return cands[0] if cands else sentences[-1]


def apply_trim(clip, body, *, duration=None, sentences=None):
    """Apply one trim operation to `clip` in place; returns the clip.

    Sets status="pending" (needs re-render) and records the previous
    window in boundary.trim_history so a bad nudge is visible/undoable by
    hand. Raises ValueError on any invalid request, leaving clip unchanged.
    """
    if not isinstance(body, dict) or not body:
        raise ValueError("trim body must be a JSON object")
    try:
        start = _num(clip.get("start"), "clip start")
        end = _num(clip.get("end"), "clip end")
    except ValueError:
        raise ValueError("clip has no valid start/end to trim")
    new_start, new_end = start, end
    action = body.get("action")
    if action is not None:
        if action not in ACTIONS:
            raise ValueError("action must be one of: %s" % ", ".join(ACTIONS))
        if action in ("nudge_start", "nudge_end"):
            delta = _num(body.get("delta"), "delta")
            if delta == 0 or abs(delta) > MAX_NUDGE:
                raise ValueError("delta must be non-zero and within +/-%ss"
                                 % MAX_NUDGE)
            if action == "nudge_start":
                new_start = start + delta
            else:
                new_end = end + delta
        elif action == "extend_to_sentence_end":
            sent = _sentence_at(sentences, end, from_end=True)
            new_end = max(end, float(sent["end"]))
        else:  # extend_to_sentence_start
            sent = _sentence_at(sentences, start, from_end=False)
            new_start = min(start, float(sent["start"]))
    elif "start" in body or "end" in body:
        if "start" in body:
            new_start = _num(body.get("start"), "start")
        if "end" in body:
            new_end = _num(body.get("end"), "end")
    else:
        raise ValueError("give start/end or an action")

    if new_start < 0:
        raise ValueError("start must be >= 0")
    if duration is not None:
        duration = _num(duration, "duration")
        if new_end > duration:
            raise ValueError("end must be <= duration (%ss)" % duration)
    if new_end - new_start < MIN_CLIP_LEN:
        raise ValueError("clip must stay at least %ss long" % MIN_CLIP_LEN)

    boundary = clip.setdefault("boundary", {})
    history = boundary.setdefault("trim_history", [])
    history.append({"from": [round(start, 3), round(end, 3)],
                    "to": [round(new_start, 3), round(new_end, 3)],
                    "action": action or "explicit"})
    del history[:-20]  # keep the last 20; clips.json is not an audit log
    clip["start"] = round(new_start, 3)
    clip["end"] = round(new_end, 3)
    clip["status"] = "pending"
    return clip
