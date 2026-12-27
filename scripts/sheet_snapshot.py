"""One read-only review scope. No global cache or reuse in release checks."""
from dataclasses import dataclass
from functools import cached_property
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType

from _common import require, sha
import drawing_profile as dp
import sheet_normalize as sn


@dataclass(frozen=True)
class SheetSnapshot:
    """The normalized records belong to this review; consumers must not edit them."""
    sources: MappingProxyType
    fingerprints: MappingProxyType
    normalized: sn.NormalizedDXF
    profile: dp.DrawingProfile
    layers: dict

    @classmethod
    def capture(cls, files, profile, layout):
        paths = {k: Path(f).absolute() for k, f in files.items() if f is not None}
        dxf = paths["dxf"]
        payload = dxf.read_bytes()
        fingerprints = {k: sha(f) for k, f in paths.items() if k != "dxf" and f.is_file()}
        fingerprints["dxf"] = sha256(payload).hexdigest()
        norm = sn.prepare_dxf(dxf, layout_name=layout, content=payload)
        require(norm.entities, "empty DXF")
        bound = dp.bind_profile(profile, norm.tables, norm.entities, map_path=paths.get("mapping"))
        return cls(MappingProxyType(paths), MappingProxyType(fingerprints),
                   norm, bound, dp.parse_layer_table(norm.tables))

    def verify(self):
        # A second fingerprint is intentional. File size and mtime alone
        # cannot catch a same-length in-place edit during the review.
        current = {k: sha(f) for k, f in self.sources.items() if f.is_file()}
        require(current == self.fingerprints, "input changed during review")

    def digest(self, key, path):
        require(key in self.fingerprints and Path(path).resolve() == self.sources[key].resolve(),
                "wrong snapshot source")
        return self.fingerprints[key]

    @cached_property
    def body(self):
        from ocp_core import shape
        return shape(self.sources["step"])
