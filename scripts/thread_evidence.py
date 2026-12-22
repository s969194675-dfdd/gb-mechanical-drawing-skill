"""Validate simple-cylinder thread geometry against explicit design evidence."""

from _common import finite as _num

_EVIDENCE_KEYS = frozenset({"kind", "major", "minor", "pitch", "start", "end", "source"})
_MEASURED_KEYS = frozenset({"surface", "diameter", "start", "end"})
_KIND_TO_SURFACE = {"internal": "bore", "external": "shaft"}


def _check_dict(obj, expected, name):
    if not isinstance(obj, dict) or set(obj) != expected:
        raise ValueError(f"{name} must be a dict with exact keys {sorted(expected)}")



def validate_envelope(evidence, measured, *, tol=0.01):
    """Validate explicit thread evidence against measured cylinder geometry."""
    _check_dict(evidence, _EVIDENCE_KEYS, "evidence")
    _check_dict(measured, _MEASURED_KEYS, "measured")
    tol_val = _num(tol, "tol")
    if tol_val <= 0:
        raise ValueError("tol must be positive")

    kind, source = evidence["kind"], evidence["source"]
    if not isinstance(kind, str) or kind not in _KIND_TO_SURFACE:
        raise ValueError(f"invalid evidence.kind: {kind!r}")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("evidence.source must be a non-whitespace string")

    major = _num(evidence["major"], "evidence.major")
    minor = _num(evidence["minor"], "evidence.minor")
    pitch = _num(evidence["pitch"], "evidence.pitch")
    ev_start = _num(evidence["start"], "evidence.start")
    ev_end = _num(evidence["end"], "evidence.end")
    if major <= 0 or minor <= 0 or pitch <= 0 or major <= minor or pitch >= major:
        raise ValueError("invalid thread dimensions (require 0 < minor < major and 0 < pitch < major)")
    if ev_start >= ev_end or ev_end - ev_start < pitch:
        raise ValueError("invalid evidence range (require start < end and length >= pitch)")

    surface = measured["surface"]
    if not isinstance(surface, str) or surface not in ("bore", "shaft"):
        raise ValueError(f"invalid measured.surface: {surface!r}")
    diameter = _num(measured["diameter"], "measured.diameter")
    m_start = _num(measured["start"], "measured.start")
    m_end = _num(measured["end"], "measured.end")
    if diameter <= 0 or m_start >= m_end:
        raise ValueError("invalid measured cylinder (require diameter > 0 and start < end)")
    if surface != _KIND_TO_SURFACE[kind]:
        raise ValueError(f"{kind} thread requires {_KIND_TO_SURFACE[kind]!r} surface, got {surface!r}")

    expected_d = minor if kind == "internal" else major
    if abs(diameter - expected_d) > tol_val:
        raise ValueError(f"diameter mismatch: measured {diameter:g}, expected {expected_d:g}")
    if abs(m_start - ev_start) > tol_val or abs(m_end - ev_end) > tol_val:
        raise ValueError(f"range mismatch: measured [{m_start:g}, {m_end:g}], expected [{ev_start:g}, {ev_end:g}]")
    return f"M{major:g}×{pitch:g}"

# Verified subset of ordinary metric pairs used by the training templates.
# No tolerance class or tapping drill can be inferred from a bare cylinder.
_PAIRS = {(16, 1.5), (16, 2), (18, 1.5), (18, 2), (18, 2.5)}


def basic_bore(major, pitch):
    """Basic internal D1 for the 60 degree profile, rounded to 0.001 mm."""
    import math

    major = _num(major, "major")
    pitch = _num(pitch, "pitch")
    if (major, pitch) not in _PAIRS:
        raise ValueError("unsupported diameter/pitch pair: verify the series")
    return round(major - 5 * math.sqrt(3) * pitch / 8, 3)


def metric_check(evidence, measured, *, tol=0.01):
    """Keep nominal consistency separate from envelope validation and actual fit acceptance."""
    label = validate_envelope(evidence, measured, tol=tol)
    major, pitch = evidence["major"], evidence["pitch"]
    report = dict(label=label, issues=[])
    if (major, pitch) not in _PAIRS:
        report["issues"].append("UNVERIFIED_METRIC_PAIR")
    elif evidence["kind"] == "internal":
        nominal = basic_bore(major, pitch)
        report.update(basic_D1=nominal, declared=evidence["minor"], actual=measured["diameter"])
        # Compare basic-dimension models at the tabulated precision only.
        if any(abs(x - nominal) > .0005 for x in (evidence["minor"], measured["diameter"])):
            report["issues"].append("BASIC_D1_REVIEW")
    else:
        report["scope"] = "external pair and major envelope only"
    return report


def validate(evidence, measured, *, tol=0.01):
    report = metric_check(evidence, measured, tol=tol)
    if report["issues"]:
        raise ValueError(report["label"] + " " + ", ".join(report["issues"]))
    return report["label"]
