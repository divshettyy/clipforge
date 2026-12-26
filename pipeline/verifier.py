"""LLM boundary verifier (C2). Pure stdlib; the model call is injected.

C1 (pipeline/boundaries.py) snaps picks to complete sentences
deterministically. This pass asks a model that reads ONLY the clip's own
transcript whether the clip stands alone: does it start abruptly, end
abruptly, or need outside context? Failing clips are demoted in score and
labelled with the reason -- never silently dropped, because the picker may
still be right and the owner decides.

The model is a callable ``complete(prompt, system=..., max_tokens=...) -> str``
(the shape of llm.complete), injected so tests mock it and CI never calls a
live model. Live-model judgement quality is therefore NOT proven by tests;
only parsing, demotion and failure handling are. Any verifier failure
(model error, unparseable reply, empty transcript) leaves the clip
unchanged apart from a ``boundary.verifier`` note saying it did not run --
a broken verifier must never sink a job or fake a pass.
"""
import json
import re

# Score points deducted per failing flag. Bounded and visible in the clip
# spec (verifier.demotion), so ranking changes are explainable, not magic.
DEMOTIONS = {"starts_abruptly": 8, "ends_abruptly": 8, "needs_context": 10}

_SYSTEM = (
    "You check whether a short video clip stands alone. You see only the "
    "clip's own transcript, nothing before or after it. Judge only whether "
    "the opening and closing feel complete and whether a first-time viewer "
    "needs outside context to understand it."
)

_PROMPT = (
    "Clip transcript (only what is inside the clip):\n"
    "\"\"\"\n%s\n\"\"\"\n\n"
    "Return ONLY a strict JSON object, no prose, with exactly these fields:\n"
    '{"starts_abruptly": <true|false>, "ends_abruptly": <true|false>, '
    '"needs_context": <true|false>, '
    '"suggested_extend": <"start"|"end"|"both"|"none">, '
    '"reason": "<one short line>"}\n'
    "starts_abruptly: first sentence feels cut in or assumes prior talk. "
    "ends_abruptly: last sentence is unfinished or the payoff is missing. "
    "needs_context: pronouns/references a new viewer cannot resolve."
)


def clip_transcript(transcript, start, end):
    """Text spoken inside [start, end] only -- nothing outside the clip.

    Word timestamps are preferred (exact window); segment text prorated by
    overlap is the fallback for word-less transcripts. Returns "" when the
    window has no speech, so callers can skip verification honestly.
    """
    start, end = float(start), float(end)
    words = []
    for seg in (transcript or {}).get("segments", []) or []:
        for w in seg.get("words") or []:
            try:
                s = float(w.get("s", w.get("start")))
                e = float(w.get("e", w.get("end")))
            except (TypeError, ValueError, AttributeError):
                continue
            text = str(w.get("w", w.get("word", ""))).strip()
            if text and e > start and s < end:
                words.append((s, text))
    if words:
        return " ".join(t for _s, t in sorted(words))
    parts = []
    for seg in (transcript or {}).get("segments", []) or []:
        s0 = float(seg.get("start", 0.0))
        e0 = float(seg.get("end", s0))
        text = (seg.get("text") or "").strip()
        if text and e0 > start and s0 < end:
            parts.append(text)
    return " ".join(parts)


def parse_verdict(text):
    """Parse the model's JSON verdict. Raises ValueError on anything else.

    Strict on purpose: a verdict we cannot parse exactly is recorded as
    "verifier did not run", never guessed into a pass or a fail.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty verifier reply")
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    lo, hi = text.find("{"), text.rfind("}")
    if lo == -1 or hi <= lo:
        raise ValueError("no JSON object in verifier reply")
    try:
        data = json.loads(text[lo:hi + 1])
    except ValueError as exc:
        raise ValueError("unparseable verifier reply: %s" % exc)
    if not isinstance(data, dict):
        raise ValueError("verifier reply is not a JSON object")
    verdict = {}
    for key in DEMOTIONS:
        if not isinstance(data.get(key), bool):
            raise ValueError("verifier field %r missing or not boolean" % key)
        verdict[key] = data[key]
    extend = str(data.get("suggested_extend") or "none").strip().lower()
    verdict["suggested_extend"] = extend if extend in (
        "start", "end", "both", "none") else "none"
    verdict["reason"] = str(data.get("reason") or "").strip()[:200]
    return verdict


def demotion_for(verdict):
    """Total score points a verdict deducts (0 for a clean clip)."""
    return sum(points for key, points in DEMOTIONS.items() if verdict.get(key))


def verify_clip(clip, transcript, complete):
    """Verify one clip in place; returns the verifier record stored on it.

    Stores ``clip["boundary"]["verifier"]`` and, on failure flags, deducts
    from ``clip["score"]`` (clamped 0..100, original kept in
    ``verifier.score_before``). Never raises for model/parse problems.
    """
    boundary = clip.setdefault("boundary", {})
    text = clip_transcript(transcript, clip.get("start", 0), clip.get("end", 0))
    if not text:
        record = {"ran": False, "reason": "no speech in clip window"}
        boundary["verifier"] = record
        return record
    try:
        reply = complete(_PROMPT % text, system=_SYSTEM, max_tokens=512)
        verdict = parse_verdict(reply)
    except Exception as exc:  # model down / bad reply: label, don't fake
        record = {"ran": False, "reason": "verifier unavailable: %s" % exc}
        boundary["verifier"] = record
        return record
    demotion = demotion_for(verdict)
    record = dict(verdict, ran=True, demotion=demotion,
                  score_before=clip.get("score"))
    if demotion and isinstance(clip.get("score"), (int, float)):
        clip["score"] = max(0, min(100, clip["score"] - demotion))
    if verdict["needs_context"]:
        boundary["needs_context"] = True
    boundary["verifier"] = record
    return record


def verify_clips(clips, transcript, complete):
    """Verify every clip, then re-rank best-first. Returns the same list."""
    for clip in clips:
        verify_clip(clip, transcript, complete)
    clips.sort(key=lambda c: c.get("score", 0), reverse=True)
    return clips
