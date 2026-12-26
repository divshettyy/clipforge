"""Sentence-aware clip boundaries (C1). Pure stdlib: no ffmpeg, no LLM.

The highlight picker reads a mm:ss transcript, so its picks land mid-sentence
and sometimes mid-word. Word timestamps already exist in transcript.json
(segments[].words[] = {w, s, e}); this module snaps a pick out to complete
sentences instead of merely to transcript segment edges:

- start moves back to the start of the sentence containing the pick,
- end moves forward to the end of the sentence containing the pick,
- 120-250 ms of audio padding is added, clamped so it never eats the
  neighbouring sentence's first/last word and never crosses 0/duration,
- if that breaks the length cap, whole trailing sentences are dropped
  (never a hard mid-sentence cut) and the trim is flagged; a single
  sentence longer than the cap is kept whole and flagged, not cut.

Sentence signal, in order: terminal punctuation (.?!…) with guards for
abbreviations/decimals/initials; else silence gaps >= 0.6 s between words;
else (no words at all -- old transcripts) the previous segment-edge snap,
marked confidence="low" so callers never over-claim a clean cut.
"""
import re

SILENCE_GAP = 0.6          # seconds between words = sentence-ish break
DEFAULT_PAD = (0.12, 0.25)  # (before first word, after last word)
_ABBREV = {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc",
           "e.g", "i.e", "approx", "dept", "fig", "no", "u.s", "u.k"}
_CLOSERS = "\"'”’)]»"
_CONTEXT_OPENERS = {
    "he", "she", "it", "they", "him", "her", "them", "his", "hers", "its",
    "their", "this", "that", "these", "those", "so", "but", "and", "then",
    "because", "which", "who",
}


def _words(transcript):
    """Flat [{w,s,e}] from segments[].words[]; [] when unavailable."""
    out = []
    for seg in (transcript or {}).get("segments", []) or []:
        for w in seg.get("words") or []:
            try:
                s = float(w.get("s", w.get("start")))
                e = float(w.get("e", w.get("end")))
            except (TypeError, ValueError, AttributeError):
                continue
            text = str(w.get("w", w.get("word", ""))).strip()
            if text and e >= s:
                out.append({"w": text, "s": s, "e": e})
    out.sort(key=lambda x: x["s"])
    return out


def _is_terminal(word):
    """True if this word ends a sentence (punctuation, with guards)."""
    w = word.strip().rstrip(_CLOSERS)
    if not w:
        return False
    if w.endswith("…") or w.endswith("..."):
        return True
    if w[-1] not in ".?!":
        return False
    if w[-1] in "?!":
        return True
    core = w[:-1].strip(_CLOSERS)
    if core.lower() in _ABBREV:
        return False
    if len(core) == 1 and core.isalpha():      # initial: "J. Smith"
        return False
    if re.fullmatch(r"\d+(?:\.\d+)?", core) and "." not in w[:-1]:
        return True                             # "in 2024." ends a sentence
    if re.search(r"\d\.\d$", w):                # decimal, no terminal dot
        return False
    return True


def segment_sentences(transcript):
    """[{start,end,text,first,last}] over word indices, plus signal kind.

    Returns (sentences, signal) where signal is "punctuation", "silence"
    or "none" (no usable words / no break signal at all).
    """
    words = _words(transcript)
    if not words:
        return [], "none"
    punctuated = any(_is_terminal(w["w"]) for w in words)
    sentences, first = [], 0
    for i, w in enumerate(words):
        last = i == len(words) - 1
        if punctuated:
            brk = _is_terminal(w["w"])
        else:
            brk = (not last
                   and words[i + 1]["s"] - w["e"] >= SILENCE_GAP)
        if brk or last:
            sentences.append({
                "start": words[first]["s"], "end": w["e"],
                "text": " ".join(x["w"] for x in words[first:i + 1]),
                "first": first, "last": i,
            })
            first = i + 1
    if not punctuated and len(sentences) == 1:
        return sentences, "none"
    return sentences, ("punctuation" if punctuated else "silence")


def _segment_snap(start, end, transcript, window=2.5):
    """Old behaviour for word-less transcripts: nearest segment edge."""
    segs = (transcript or {}).get("segments", []) or []
    starts = [float(s.get("start", 0.0)) for s in segs]
    ends = [float(s.get("end", s.get("start", 0.0))) for s in segs]

    def nearest(t, edges):
        best = min(edges, key=lambda e: abs(e - t), default=None)
        return best if best is not None and abs(best - t) <= window else t

    ns, ne = nearest(start, starts), nearest(end, ends)
    return (ns, ne) if ne > ns else (start, end)


def snap_sentence(start, end, transcript, max_len=60.0, pad=DEFAULT_PAD,
                  duration=None):
    """Snap [start, end] to complete sentences. Returns (start, end, meta).

    meta is JSON-serialisable and additive in clips.json: render still reads
    plain start/end. Never cuts inside a word when word timestamps exist.
    """
    start, end = float(start), float(end)
    if duration is None:
        duration = (transcript or {}).get("duration") or None
    duration = float(duration) if duration else None
    sentences, signal = segment_sentences(transcript)
    meta = {"clean_start": False, "clean_end": False, "needs_context": False,
            "confidence": "low", "signal": signal, "pad_start": 0.0,
            "pad_end": 0.0, "truncated_to_sentence": False,
            "over_max_len": False, "reasons": []}

    if not sentences or signal == "none":
        ns, ne = _segment_snap(start, end, transcript)
        meta["reasons"].append(
            "no word/sentence signal; segment-edge snap only")
        return round(ns, 3), round(ne, 3), meta

    words = _words(transcript)
    # Sentence containing the pick start (or the next one, if the pick
    # starts in a silence gap); sentence containing the pick end (or the
    # previous one). A pick wholly inside a gap expands to the next
    # sentence rather than inverting.
    si = next((i for i, s in enumerate(sentences) if s["end"] > start),
              len(sentences) - 1)
    ei = next((i for i in range(len(sentences) - 1, -1, -1)
               if sentences[i]["start"] < end), si)
    ei = max(ei, si)

    # Pronoun/conjunction opener: flag, and pull one sentence of context
    # in when that still fits the cap (C2's verifier makes the final call).
    first_word = re.sub(r"[^a-z']", "", words[sentences[si]["first"]]["w"].lower())
    if first_word in _CONTEXT_OPENERS:
        meta["needs_context"] = True
        meta["reasons"].append("opens with %r; may need prior context"
                               % first_word)
        if si > 0 and sentences[ei]["end"] - sentences[si - 1]["start"] <= max_len:
            si -= 1
            meta["reasons"].append("extended one sentence back for context")

    # Length cap: drop whole trailing sentences, never hard-cut.
    while ei > si and sentences[ei]["end"] - sentences[si]["start"] > max_len:
        ei -= 1
        meta["truncated_to_sentence"] = True
    if meta["truncated_to_sentence"]:
        meta["reasons"].append("trimmed to last complete sentence in cap")
    if sentences[ei]["end"] - sentences[si]["start"] > max_len:
        meta["over_max_len"] = True
        meta["reasons"].append("single sentence exceeds cap; kept whole")

    raw_start, raw_end = sentences[si]["start"], sentences[ei]["end"]

    # Padding, clamped to neighbouring words and [0, duration].
    lo = 0.0
    if si > 0:
        lo = max(lo, words[sentences[si - 1]["last"]]["e"])
    hi = duration if duration is not None else float("inf")
    if ei < len(sentences) - 1:
        hi = min(hi, words[sentences[ei + 1]["first"]]["s"])
    ns = max(lo, raw_start - float(pad[0]))
    ne = min(hi, raw_end + float(pad[1]))
    # Overlapping word timestamps must not invert the clip.
    ns, ne = min(ns, raw_start), max(ne, raw_end)
    if duration is not None:
        ns, ne = max(0.0, ns), min(duration, ne)

    meta.update({
        "clean_start": True, "clean_end": True,
        "confidence": "high" if signal == "punctuation" else "medium",
        "pad_start": round(raw_start - ns, 3),
        "pad_end": round(ne - raw_end, 3),
    })
    if ns < start:
        meta["reasons"].append("start moved back to sentence start")
    if ne > end:
        meta["reasons"].append("end moved forward to sentence end")
    return round(ns, 3), round(ne, 3), meta
