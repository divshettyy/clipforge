# Free-editor export (MLT / EDL / FCPXML)

ClipForge is standalone: the rendered MP4 is the finished product and no
external editor is required. If you do want to tweak a clip in a free
editor, `pipeline/editor_export.py` generates project/interchange files
from the same clip spec the render used:

| File | Opens in | Carries |
|---|---|---|
| `<slug>.mlt` | Kdenlive, Shotcut (same MLT XML format); renderable headlessly with `melt` | timeline cuts incl. silence jump-cuts, profile (aspect/fps), caption SRT in the bin, score/hook metadata |
| `<slug>.edl` | Any editor with CMX3600 EDL import | V+A cut events, source/record timecode (drop-frame at 29.97/59.94), comments with fps/aspect/caption sidecar |
| `<slug>.fcpxml` | Final Cut Pro, DaVinci Resolve, Premiere (via import) | sequence/spine clips at rational frame times, caption lane placeholder referencing the SRT sidecar |

```python
from pipeline.editor_export import build_timeline, probe_fps, write_editor_exports

tl = build_timeline(
    clip,                                   # one clips.json entry
    fps=probe_fps("data/jobs/<id>/source.mp4"),   # never assumed
    source="source.mp4",                    # relative: pack stays portable
    caption_srt="<slug>.srt",
    keep_segments=keep,                     # silence.keep_segments(...) result,
)                                           # so jump-cuts match the render
write_editor_exports(tl, "data/jobs/<id>/clips")
```

## What does not round-trip (honest limits)

Cuts, order, source in/out and the caption-sidecar reference round-trip.
Face-track reframe, blur-pad/centre-crop framing, LUT grade, caption
styling, music ducking and title cards do **not** — they are recorded as
metadata/notes in the export, and the rendered MP4 remains the finished
product. Caption cues are not embedded; import the `.srt` sidecar in the
editor. There is no CapCut export: CapCut desktop has no public API and
its draft format is undocumented and versioned, so a guessed writer would
be a fake feature. Only process videos you have rights to.
