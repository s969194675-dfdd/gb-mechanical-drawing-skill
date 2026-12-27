"""Nominal dimension checks shared by strict, specialist and batch review."""
import math
import re

NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"
SIGNED = rf"[+-]?{NUM}"
PREFIX = r"(?:%%c|R)?"
FORM = re.compile(rf"{PREFIX}<>(?:\s*(?:±{NUM}|\{{\\H{NUM}x;\\S{SIGNED}\^\s*{SIGNED};\}}))?", re.I)
LITERAL = re.compile(rf"{PREFIX}({NUM})", re.I)
THREAD = re.compile(rf"M({NUM})(?:[x×]{NUM})?-\d+[A-Za-z](?:\d+[A-Za-z])?", re.I)


def diameter_text(value):
    # Decode only forms emitted by the drawing engine. Keep arbitrary
    # font switches and literal replacements visible to the caller.
    return (value.replace(r"{\fgdt;n}", "%%c").replace("%%C", "%%c")
            .replace(r"\U+00D7", "×").removeprefix(r"\A1;"))


def override_problem(row):
    """Check the main nominal without interpreting tolerances as measurements."""
    measured = row["meas"]
    derived = row["linear_from_endpoints"]
    if measured is None or not math.isfinite(measured) or measured < 0:
        return "MEASUREMENT_UNAVAILABLE"
    if derived is not None and (not math.isfinite(derived) or
                                not math.isclose(measured, derived, abs_tol=1e-5, rel_tol=0)):
        return "DXF_MEASUREMENT_ENDPOINT_MISMATCH"
    text = diameter_text(row["ovr"] or "")
    if row.get("kind") == 3 or (row.get("kind") in (0, 1) and "%%c" in text):
        text = re.sub(r"^[1-9]\d*×(?=%%c|<>)", "", text)
        text = re.sub(r"(?<=[\d>])(?:[A-HJ-NP-Za-hj-np-z]\d{1,2}|±" + NUM + r")$", "", text)
    if text and not text.strip():
        return "DIMENSION_TEXT_SUPPRESSED"
    if not text or FORM.fullmatch(text.strip()):
        return None
    raw = text.strip()
    reference = raw.startswith("(") and raw.endswith(")")
    if reference:
        raw = raw[1:-1].strip()
    literal, thread = LITERAL.fullmatch(raw), THREAD.fullmatch(raw)
    if not (literal or thread):
        return "DIMENSION_OVERRIDE_REVIEW"
    token = (literal or thread).group(1)
    tolerance = 0.5 * 10 ** -len(token.partition(".")[2]) + 1e-8 if reference and not thread else 1e-6
    if not math.isclose(float(token), measured, abs_tol=tolerance, rel_tol=0):
        return "DIMENSION_OVERRIDE_VALUE_MISMATCH"
    return None


def endpoint_measurement(tags, kind, style):
    """Return the source-space length, never the paper-space chord."""
    from drawing_io import get_tag
    try:
        factor = float(get_tag(style, 144, 1))
        for (code, var), (code2, val) in zip(tags, tags[1:]):
            if code == 1070 and var.strip() == "144" and code2 == 1040:
                factor = float(val)
        if factor < 0:
            factor = -factor if int(get_tag(tags, 67, 0)) == 1 else 1.
        start, end = (13, 14) if kind in (0, 1) else (10, 15)
        if any(abs(float(get_tag(tags, k, 0))) > 1e-9 for k in (210, 220, start+20, end+20)):
            return None
        dx, dy = (float(get_tag(tags, end+i)) - float(get_tag(tags, start+i)) for i in (0, 10))
        angle = math.radians(float(get_tag(tags, 50, 0)))
        raw = abs(dx*math.cos(angle) + dy*math.sin(angle)) if kind == 0 else math.hypot(dx, dy)
        value = factor * raw
        return value if factor > 0 and math.isfinite(value) else None
    except (ValueError, TypeError, OverflowError):
        return None
