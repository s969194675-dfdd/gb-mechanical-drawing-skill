"""Dependency-free primitives shared by the drawing and auditing CLIs."""

import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

DRAWING_PREFIX = os.environ.get("GB_DRAWING_PREFIX", "GB").strip() or "GB"
DRAWING_NO_RE = re.compile(r"[A-Z][A-Z0-9]{0,15}-[A-Z]\d+")


def require_ocp_cli():
    """Report an absent optional CAD kernel without an import traceback."""
    import sys
    try:
        from OCP import TopAbs
    except (ImportError, OSError) as exc:
        print(json.dumps(dict(status="UNVERIFIED", reason="OCP_UNAVAILABLE",
                              detail=str(exc), next_step="Check cadquery-ocp and PYTHONPATH")),
              file=sys.stderr)
        raise SystemExit(2) from None


def drawing_no(code):
    """Build a drawing number using the configurable GB_DRAWING_PREFIX (default 'GB')."""
    prefix = os.environ.get("GB_DRAWING_PREFIX", DRAWING_PREFIX).strip() or "GB"
    return f"{prefix}-{code}"


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path, **options):
    return json.loads(Path(path).read_text("utf-8-sig"), **options)


def require(ok, message, error=ValueError):
    if not ok:
        raise error(message)


def pinned(root, rel, digest):
    """Resolve a relative path inside root and verify its SHA-256 fingerprint."""
    root_path = Path(root).resolve()
    path = (root_path / rel).resolve()
    require(path.is_relative_to(root_path) and path.is_file(), f"missing evidence {rel}")
    require(sha(path) == digest, f"changed evidence {rel}")
    return path


def finite(
    value, name="value", *, types=(int, float), reject=bool, wrong_type=ValueError, preserve=False
):
    if isinstance(value, reject) or not isinstance(value, types):
        raise wrong_type(f"{name} must be a finite number")
    if preserve and isinstance(value, int):
        return value
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be finite") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return value if preserve else number


def strict_json(path):
    """Reject ambiguous keys and non-finite literals in review configurations."""
    def unique(items):
        obj = {}
        for k, v in items:
            require(k not in obj, f"duplicate JSON key: {k}")
            obj[k] = v
        return obj

    def invalid(value):
        raise ValueError(f"invalid JSON number: {value}")

    return read_json(path, object_pairs_hook=unique, parse_constant=invalid,
                     parse_float=lambda value: finite(float(value)))

def print_json(data, *, stream=None):
    """Write parseable JSON even when a redirected stream uses a legacy codec."""
    stream = sys.stdout if stream is None else stream
    encoding = getattr(stream, "encoding", None) or "utf-8"
    ascii_only = encoding.lower().replace("-", "") != "utf8"
    print(json.dumps(data, ensure_ascii=ascii_only, allow_nan=False, indent=2), file=stream)
