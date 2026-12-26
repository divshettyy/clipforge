"""ClipForge pipeline: free-editor export core (MLT / EDL / FCPXML).

One timeline model is built from a clip spec (the ``clips.json`` shape:
``slug/title/start/end/score/hook/render{aspect,mode,trim_silence,...}``)
plus the silence keep-segments the render used, and three writers emit:

  - MLT XML (.mlt)  -- Kdenlive and Shotcut project file (same open format;
                       ``melt`` can render it headlessly)
  - EDL (CMX3600)   -- universal cut list (drop-frame for 29.97)
  - FCPXML (1.9)    -- Final Cut / Resolve / Premiere interchange

Honest limits (also stated in docs/editor-export.md): cuts, order, source
in/out and a caption-sidecar reference round-trip. Face-track reframe,
blur-pad/centre-crop framing, LUT grade, caption styling, music ducking and
title cards do NOT round-trip -- they are recorded as metadata only, and the
rendered MP4 remains the finished product. No CapCut writer: CapCut desktop
has no public API and its draft format is undocumented/versioned.

Rules enforced here, not by convention:
  - fps is never assumed. Pass it explicitly or probe the source with
    ``probe_fps()`` (ffprobe); writers raise without it, and the fps used is
    recorded in every export.
  - media paths must be relative, so an export pack stays portable.
  - output is deterministic (no timestamps), so golden-fixture tests work.
Pure stdlib. Only process videos you have rights to.
"""
import json
import os
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from fractions import Fraction

# Mirrors pipeline.render.ASPECTS (duplicated so this module stays importable
# without the render stack; a test pins the two tables together when render
# is importable).
ASPECTS = {
    "9:16": (1080, 1920),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
}

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(text):
    return _SLUG_RE.sub("-", str(text or "clip").lower()).strip("-") or "clip"


def _check_relative(path, what):
    p = str(path or "").strip()
    if not p:
        raise ValueError("%s path is empty" % what)
    if os.path.isabs(p) or re.match(r"^[A-Za-z]:[\\/]", p) or p.startswith("\\\\"):
        raise ValueError(
            "%s path must be relative for a portable export pack, got %r" % (what, p))
    return p.replace(os.sep, "/")


def _fps_fraction(fps):
    """Normalise fps (int/float/str/Fraction) to an exact Fraction.

    Floats that are really NTSC rates (29.97, 59.94, 23.976) map to their
    exact 1000/1001 forms so timecode math does not drift."""
    if fps is None:
        raise ValueError(
            "fps is required and is never assumed: pass fps=... or probe the "
            "source with probe_fps()")
    if isinstance(fps, Fraction):
        f = fps
    elif isinstance(fps, str):
        f = Fraction(fps.strip())
    elif isinstance(fps, float):
        for exact in (Fraction(24000, 1001), Fraction(30000, 1001),
                      Fraction(60000, 1001)):
            if abs(float(exact) - fps) < 0.01:
                f = exact
                break
        else:
            f = Fraction(fps).limit_denominator(1001)
    else:
        f = Fraction(fps)
    if f <= 0:
        raise ValueError("fps must be positive, got %r" % (fps,))
    return f


def probe_fps(source_path):
    """Return the source video frame rate as a Fraction via ffprobe.

    Raises RuntimeError if ffprobe is missing or reports no usable rate --
    callers must then supply fps explicitly rather than guess."""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=r_frame_rate,avg_frame_rate",
           "-of", "json", str(source_path)]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("ffprobe unavailable for fps probe: %s" % exc)
    if proc.returncode != 0:
        raise RuntimeError("ffprobe failed for %r: %s" % (
            source_path, proc.stderr.decode("utf-8", "replace")[-300:]))
    try:
        streams = json.loads(proc.stdout.decode("utf-8", "replace"))["streams"]
        for key in ("r_frame_rate", "avg_frame_rate"):
            rate = Fraction(str(streams[0].get(key) or "0/1"))
            if rate > 0:
                return rate
    except Exception as exc:
        raise RuntimeError("could not parse ffprobe fps for %r: %s"
                           % (source_path, exc))
    raise RuntimeError("ffprobe reported no frame rate for %r" % (source_path,))


@dataclass
class Segment:
    """One kept piece of the source, in source seconds."""
    source_in: float
    source_out: float

    @property
    def duration(self):
        return self.source_out - self.source_in


@dataclass
class Timeline:
    slug: str
    title: str
    source: str                      # relative media path
    fps: Fraction
    width: int
    height: int
    segments: list                   # [Segment], in timeline order
    caption_srt: str = None          # relative sidecar path, if any
    score: object = None
    hook: str = ""
    aspect: str = "9:16"
    mode: str = ""
    source_duration: float = None    # full source length, if known
    warnings: list = field(default_factory=list)

    @property
    def duration(self):
        return sum(s.duration for s in self.segments)

    def record_offsets(self):
        """[(segment, record_start_seconds)] with record time from 0."""
        out, acc = [], 0.0
        for seg in self.segments:
            out.append((seg, acc))
            acc += seg.duration
        return out


def build_timeline(clip, *, fps=None, source="source.mp4", caption_srt=None,
                   keep_segments=None, source_duration=None):
    """Build a Timeline from a clips.json clip dict.

    ``keep_segments`` is the clip-relative [(a, b), ...] shape returned by
    ``pipeline.silence.keep_segments``; when given, the export carries the
    same silence jump-cuts as the render. If the clip was rendered with
    ``trim_silence`` but no keep-segments are supplied, the timeline is a
    single untrimmed segment and a warning says so -- it never silently
    claims to match the render."""
    start, end = float(clip["start"]), float(clip["end"])
    if end <= start or start < 0:
        raise ValueError("clip start/end must satisfy 0 <= start < end, "
                         "got %r..%r" % (start, end))
    render = clip.get("render") or {}
    aspect = str(render.get("aspect") or "9:16").strip()
    width, height = ASPECTS.get(aspect, ASPECTS["9:16"])
    warnings = []
    if aspect not in ASPECTS:
        warnings.append("unknown aspect %r; exported as 9:16 profile" % aspect)
        aspect = "9:16"

    dur = end - start
    if keep_segments:
        segs, prev_end = [], 0.0
        for a, b in keep_segments:
            a, b = float(a), float(b)
            if not (0.0 <= a < b <= dur + 1e-6):
                raise ValueError(
                    "keep segment (%r, %r) outside clip duration %.3f" % (a, b, dur))
            if a < prev_end - 1e-6:
                raise ValueError("keep segments must be sorted and non-overlapping")
            prev_end = b
            segs.append(Segment(start + a, start + min(b, dur)))
    else:
        segs = [Segment(start, end)]
        if render.get("trim_silence"):
            warnings.append(
                "clip was rendered with trim_silence but no keep_segments were "
                "supplied; export is the untrimmed clip and will not match "
                "the rendered jump-cuts")

    return Timeline(
        slug=_slugify(clip.get("slug") or clip.get("title")),
        title=str(clip.get("title") or clip.get("slug") or "ClipForge clip"),
        source=_check_relative(source, "source"),
        fps=_fps_fraction(fps),
        width=width, height=height, segments=segs,
        caption_srt=_check_relative(caption_srt, "caption") if caption_srt else None,
        score=clip.get("score"), hook=str(clip.get("hook") or ""),
        aspect=aspect, mode=str(render.get("mode") or ""),
        source_duration=float(source_duration) if source_duration else None,
        warnings=warnings,
    )


# --------------------------------------------------------------------------- #
# Time helpers
# --------------------------------------------------------------------------- #
def _frames(seconds, fps):
    return int(round(float(seconds) * float(fps)))


def _is_drop_frame(fps):
    return fps in (Fraction(30000, 1001), Fraction(60000, 1001))


def timecode(seconds, fps):
    """HH:MM:SS:FF (or HH:MM:SS;FF drop-frame for 29.97/59.94)."""
    fps = _fps_fraction(fps)
    nominal = int(round(float(fps)))
    frames = _frames(seconds, fps)
    if _is_drop_frame(fps):
        drop = 2 if nominal == 30 else 4
        per_10min = nominal * 600 - drop * 9
        per_min = nominal * 60 - drop
        d, rem = divmod(frames, per_10min)
        if rem >= drop:
            frames += drop * 9 * d + drop * ((rem - drop) // per_min)
        else:
            frames += drop * 9 * d
        sep = ";"
    else:
        sep = ":"
    ff = frames % nominal
    total_s = frames // nominal
    return "%02d:%02d:%02d%s%02d" % (
        total_s // 3600, (total_s // 60) % 60, total_s % 60, sep, ff)


def _rational_seconds(seconds, fps):
    """FCPXML rational time on a frame boundary, e.g. '3001/100s' style kept
    unreduced as frames*den/num so it always lands on the frame grid."""
    frames = _frames(seconds, fps)
    return "%d/%ds" % (frames * fps.denominator, fps.numerator)


def _meta_lines(tl):
    lines = [
        "ClipForge export: %s (slug %s)" % (tl.title, tl.slug),
        "fps %s (%s), aspect %s, profile %dx%d"
        % (tl.fps, float(tl.fps), tl.aspect, tl.width, tl.height),
    ]
    if tl.score is not None:
        lines.append("virality score %s" % (tl.score,))
    if tl.hook:
        lines.append("hook: %s" % tl.hook)
    if tl.mode:
        lines.append("render mode %s (framing does not round-trip; "
                     "rendered MP4 is the finished product)" % tl.mode)
    if tl.caption_srt:
        lines.append("captions sidecar: %s" % tl.caption_srt)
    lines.extend("warning: %s" % w for w in tl.warnings)
    return lines


# --------------------------------------------------------------------------- #
# MLT (Kdenlive / Shotcut)
# --------------------------------------------------------------------------- #
def to_mlt(tl):
    """MLT XML string. Playlist entries use MLT frame in/out (out inclusive).
    The caption SRT rides in the bin as a producer, not on the rendered
    tractor, so melt never tries to decode it as video."""
    root = ET.Element("mlt", {
        "LC_NUMERIC": "C", "version": "7.0.0", "title": tl.title,
        "producer": "timeline_tractor",
    })
    ET.SubElement(root, "profile", {
        "width": str(tl.width), "height": str(tl.height),
        "display_aspect_num": str(tl.width), "display_aspect_den": str(tl.height),
        "sample_aspect_num": "1", "sample_aspect_den": "1",
        "colorspace": "709", "progressive": "1",
        "frame_rate_num": str(tl.fps.numerator),
        "frame_rate_den": str(tl.fps.denominator),
    })

    def producer(pid, resource, service="avformat-novalidate"):
        p = ET.SubElement(root, "producer", {"id": pid})
        for name, value in (("resource", resource), ("mlt_service", service)):
            prop = ET.SubElement(p, "property", {"name": name})
            prop.text = value
        return p

    producer("source", tl.source)
    if tl.caption_srt:
        producer("caption_srt", tl.caption_srt)

    bin_playlist = ET.SubElement(root, "playlist", {"id": "main_bin"})
    ET.SubElement(bin_playlist, "entry", {"producer": "source"})
    if tl.caption_srt:
        ET.SubElement(bin_playlist, "entry", {"producer": "caption_srt"})

    playlist = ET.SubElement(root, "playlist", {"id": "timeline"})
    for seg in tl.segments:
        ET.SubElement(playlist, "entry", {
            "producer": "source",
            "in": str(_frames(seg.source_in, tl.fps)),
            # MLT out is inclusive: last frame of the segment.
            "out": str(max(_frames(seg.source_in, tl.fps),
                           _frames(seg.source_out, tl.fps) - 1)),
        })

    tractor = ET.SubElement(root, "tractor", {
        "id": "timeline_tractor", "title": tl.title,
        "in": "0", "out": str(max(0, _frames(tl.duration, tl.fps) - 1)),
    })
    for name, value in (
            ("shotcut", "1"), ("shotcut:version", "clipforge-export"),
            ("clipforge:slug", tl.slug),
            ("clipforge:fps", str(tl.fps)),
            ("clipforge:aspect", tl.aspect),
            ("clipforge:caption_srt", tl.caption_srt or ""),
            ("clipforge:notes", " | ".join(_meta_lines(tl)))):
        prop = ET.SubElement(tractor, "property", {"name": name})
        prop.text = value
    ET.SubElement(tractor, "track", {"producer": "timeline"})
    for tid, service, extra in (
            ("transition0", "mix", (("a_track", "0"), ("b_track", "0"),
                                    ("mlt_service", "mix"),
                                    ("always_active", "1"), ("sum", "1"))),):
        tr = ET.SubElement(tractor, "transition", {"id": tid})
        for name, value in extra:
            prop = ET.SubElement(tr, "property", {"name": name})
            prop.text = value
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n"


def mlt_duration(xml_text, fps):
    """Total timeline duration (seconds) summed from MLT playlist entries.
    The melt round-trip check compares this against the rendered file."""
    fps = _fps_fraction(fps)
    root = ET.fromstring(xml_text)
    total_frames = 0
    for playlist in root.iter("playlist"):
        if playlist.get("id") != "timeline":
            continue
        for entry in playlist.iter("entry"):
            total_frames += int(entry.get("out")) - int(entry.get("in")) + 1
    return total_frames / float(fps)


# --------------------------------------------------------------------------- #
# EDL (CMX3600)
# --------------------------------------------------------------------------- #
def to_edl(tl):
    lines = ["TITLE: %s" % tl.title.replace("\n", " ")[:70],
             "FCM: %s" % ("DROP FRAME" if _is_drop_frame(tl.fps)
                          else "NON-DROP FRAME"), ""]
    reel = (re.sub(r"[^A-Za-z0-9]", "", tl.slug).upper()[:8] or "CLIPFRGE")
    for i, (seg, rec_in) in enumerate(tl.record_offsets(), start=1):
        rec_out = rec_in + seg.duration
        for track in ("V", "A"):
            lines.append(
                "%03d  %-8s %s     C        %s %s %s %s" % (
                    i, reel, track,
                    timecode(seg.source_in, tl.fps),
                    timecode(seg.source_out, tl.fps),
                    timecode(rec_in, tl.fps), timecode(rec_out, tl.fps)))
        lines.append("* FROM CLIP NAME: %s" % tl.source)
    lines.append("")
    lines.extend("* COMMENT: %s" % line for line in _meta_lines(tl))
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# FCPXML
# --------------------------------------------------------------------------- #
def to_fcpxml(tl):
    root = ET.Element("fcpxml", {"version": "1.9"})
    resources = ET.SubElement(root, "resources")
    ET.SubElement(resources, "format", {
        "id": "r1", "name": "ClipForge %s %s" % (tl.aspect, float(tl.fps)),
        "frameDuration": "%d/%ds" % (tl.fps.denominator, tl.fps.numerator),
        "width": str(tl.width), "height": str(tl.height),
        "colorSpace": "1-1-1 (Rec. 709)",
    })
    asset_dur = tl.source_duration or max(s.source_out for s in tl.segments)
    asset = ET.SubElement(resources, "asset", {
        "id": "r2", "name": tl.source, "start": "0s",
        "duration": _rational_seconds(asset_dur, tl.fps),
        "hasVideo": "1", "hasAudio": "1", "format": "r1",
    })
    ET.SubElement(asset, "media-rep", {
        "kind": "original-media", "src": tl.source})
    if not tl.source_duration:
        note = ET.SubElement(asset, "note")
        note.text = ("asset duration is the last used source out-point; "
                     "full source duration was not supplied")

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", {"name": "ClipForge"})
    project = ET.SubElement(event, "project", {"name": tl.title})
    sequence = ET.SubElement(project, "sequence", {
        "format": "r1", "duration": _rational_seconds(tl.duration, tl.fps),
        "tcStart": "0s", "tcFormat": "DF" if _is_drop_frame(tl.fps) else "NDF",
        "audioLayout": "stereo", "audioRate": "48k",
    })
    spine = ET.SubElement(sequence, "spine")
    for i, (seg, rec_in) in enumerate(tl.record_offsets()):
        clip_el = ET.SubElement(spine, "asset-clip", {
            "ref": "r2", "offset": _rational_seconds(rec_in, tl.fps),
            "name": "%s %d" % (tl.title, i + 1),
            "start": _rational_seconds(seg.source_in, tl.fps),
            "duration": _rational_seconds(seg.duration, tl.fps),
            "tcFormat": "DF" if _is_drop_frame(tl.fps) else "NDF",
        })
        if i == 0:
            note = ET.SubElement(clip_el, "note")
            note.text = "\n".join(_meta_lines(tl))
            if tl.caption_srt:
                # Placeholder caption lane referencing the SRT sidecar; cues
                # are not embedded (import the .srt in the editor).
                cap = ET.SubElement(clip_el, "caption", {
                    "lane": "1", "offset": "0s",
                    "duration": _rational_seconds(tl.duration, tl.fps),
                    "name": "Captions (SRT sidecar)", "role": "captions.en",
                })
                cap_note = ET.SubElement(cap, "note")
                cap_note.text = "Import caption sidecar: %s" % tl.caption_srt
    ET.indent(root, space="  ")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE fcpxml>\n'
            + ET.tostring(root, encoding="unicode") + "\n")


# --------------------------------------------------------------------------- #
# Write all three
# --------------------------------------------------------------------------- #
def write_editor_exports(tl, out_dir, basename=None):
    """Write <basename>.mlt/.edl/.fcpxml into out_dir; return {kind: path}.
    Basename is slugified, so a hostile clip title cannot traverse paths."""
    base = _slugify(basename or tl.slug)
    os.makedirs(out_dir, exist_ok=True)
    written = {}
    for kind, text in (("mlt", to_mlt(tl)), ("edl", to_edl(tl)),
                       ("fcpxml", to_fcpxml(tl))):
        path = os.path.join(out_dir, "%s.%s" % (base, kind))
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        written[kind] = path
    return written
