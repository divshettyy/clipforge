# Boundary verifier, trim/nudge, and the CapCut guard

## Verifier (C2, opt-in)

C1 snaps picks to complete sentences deterministically. The verifier is a
second, optional pass: a model reads **only the clip's own transcript**
and flags `starts_abruptly` / `ends_abruptly` / `needs_context`. Failing
clips are demoted in score (8/8/10 points, recorded in
`boundary.verifier`) and re-ranked — never silently dropped. A model or
parse failure is recorded as `verifier.ran = false` with the reason; it
never fakes a pass and never sinks the job.

Enable during highlight picking with `CLIPFORGE_BOUNDARY_VERIFIER=1`
(one extra model call per clip, so it is off by default), or verify a
single clip on demand:

```
POST /api/jobs/{id}/clips/{slug}/verify
```

Tests mock the model; live-model judgement quality is not proven by CI.

## Trim / nudge (C2)

```
POST /api/jobs/{id}/clips/{slug}/trim
{"action": "nudge_start"|"nudge_end", "delta": -0.5..0.5}
{"action": "extend_to_sentence_end"|"extend_to_sentence_start"}
{"start": 12.0, "end": 34.5}
GET  /api/jobs/{id}/clips/{slug}/words
```

Validated (finite, in-range, minimum length, bounded nudge); invalid
trims return HTTP 400 and leave the clip unchanged. A successful trim
marks the clip `pending` for re-render and keeps the last 20 windows in
`boundary.trim_history`. The clip card's Trim section offers ±0.1s/±0.5s
nudge buttons, extend-to-sentence, the clip-window transcript, and
loop-preview of the first/last 2 seconds of the rendered clip.
Waveform peaks are **not** implemented — transcript + nudge + loop
preview ship first rather than faking a waveform.

## CapCut (C5, experimental, disabled)

CapCut desktop has no public API and its draft format is undocumented
and versioned. `pipeline/capcut_guard.py` therefore only assesses
whether a future writer may run: enabled solely with a sanitised sample
draft fixture from the exact same CapCut version **and** a recorded
Windows open-test. `write_capcut_draft` always refuses in this release,
and `POST /api/jobs/{id}/clips/{slug}/capcut-export` returns HTTP 501
with the assessment and what is missing. No CapCut export is claimed.
Supported editor routes remain the rendered MP4 plus MLT/EDL/FCPXML
(see `docs/editor-export.md`). Only process videos you have rights to.
