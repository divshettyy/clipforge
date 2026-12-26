"""CapCut draft export guard (C5): experimental, version-checked, off.

CapCut desktop has no public API. Its draft folder is undocumented JSON
that changes between versions, so a guessed writer would produce files
that may not open -- a fake feature. This module is therefore only a
guard, not a writer:

- ``assess_capcut(requested_version, fixture)`` reports whether a future
  writer may run. It is enabled ONLY when a sanitised sample draft
  fixture from the exact same CapCut version is supplied AND that fixture
  records a successful open-test of a generated draft on Windows.
- ``write_capcut_draft(...)`` always refuses in this release, with the
  assessment attached, so no caller can claim CapCut export works.

Unblocking needs, from the owner: CapCut version, one sanitised sample
draft folder from that exact version, and a Windows open-test. Until
then the supported editor routes are the rendered MP4 plus MLT/EDL/
FCPXML (pipeline/editor_export.py). Never write into CapCut's own draft
directory; a future writer emits into the export pack only.
"""

EXPERIMENTAL_LABEL = "EXPERIMENTAL - CapCut draft format is undocumented"


class CapCutDisabled(RuntimeError):
    """Raised when CapCut draft writing is requested while disabled."""

    def __init__(self, assessment):
        self.assessment = assessment
        super().__init__(
            "CapCut draft export is disabled: %s" % assessment["reason"])


def _norm_version(value):
    return str(value or "").strip().lstrip("vV")


def assess_capcut(requested_version=None, fixture=None):
    """-> {enabled, experimental, version, reason, needs[]}. Pure check.

    `fixture` is a dict describing a sanitised sample draft, e.g.
    {"capcut_version": "x.y.z", "sanitised": True,
     "windows_open_test": True, "files": ["draft_content.json", ...]}.
    Anything missing or mismatched keeps the export disabled; versions
    must match exactly (no "close enough" across undocumented formats).
    """
    needs = []
    version = _norm_version(requested_version)
    if not version:
        needs.append("owner's CapCut version")
    if not isinstance(fixture, dict) or not fixture:
        needs.append("sanitised sample draft from that exact version")
        fixture = {}
    fixture_version = _norm_version(fixture.get("capcut_version"))
    if fixture and version and fixture_version != version:
        needs.append("fixture from CapCut %s (have %s)"
                     % (version, fixture_version or "unknown"))
    if fixture and fixture.get("sanitised") is not True:
        needs.append("fixture confirmed sanitised (no personal media/paths)")
    if fixture and not fixture.get("files"):
        needs.append("fixture file list (draft_content.json etc.)")
    if fixture and fixture.get("windows_open_test") is not True:
        needs.append("Windows open-test of a generated draft")
    enabled = not needs
    return {
        "enabled": enabled,
        "experimental": True,
        "label": EXPERIMENTAL_LABEL,
        "version": version or None,
        "fixture_version": fixture_version or None,
        "needs": needs,
        "reason": ("version-matched fixture with Windows proof present; "
                   "writer still experimental" if enabled else
                   "missing: " + "; ".join(needs)),
        "supported_alternative": "rendered MP4 + MLT/EDL/FCPXML export",
    }


def write_capcut_draft(*_args, requested_version=None, fixture=None, **_kw):
    """Refuse to write a CapCut draft. Always, in this release.

    Even with a perfect fixture there is no writer yet, and pretending
    otherwise is exactly the fake claim this guard exists to prevent.
    """
    raise CapCutDisabled(assess_capcut(requested_version, fixture))
