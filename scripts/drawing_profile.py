"""Semantic layer/profile mapping and lightweight Normalized Sheet IR for GB/T drawing tools.

Provides a thin, profile-driven adapter so audit, scan, projection, direct-diameter,
hole/pattern/leader, and release-gate checkers operate on canonical semantic roles rather
than hardcoded layer names, while preserving 100% backward compatibility under the default
``gb_skill`` preset.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import math
from pathlib import Path
import re
from typing import Any, Iterable

from _common import strict_json as _read_json
from drawing_io import get_tag, pdf_paths

ROLES: tuple[str, ...] = (
    "contour",
    "thin",
    "hidden",
    "center",
    "phantom",
    "hatch",
    "dimension",
    "gdt_datum",
    "roughness",
    "text_notes",
    "frame_thick",
    "frame_thin",
    "balloon",
)

CORE_PART_ROLES: tuple[str, ...] = (
    "contour",
    "hidden",
    "center",
    "dimension",
    "gdt_datum",
    "roughness",
    "text_notes",
    "frame_thick",
    "frame_thin",
)

DEFAULT_DRAWING_NO_PATTERN = r"(?=.*\d)[A-Z][A-Z0-9]{0,15}(?:-[A-Z0-9]{1,16})+"
DEFAULT_PREFIX_STRIP = r"^(?:图号|代号)\s*[:：]?\s*"

PRESETS: dict[str, dict[str, Any]] = {
    "gb_skill": {
        "name": "gb_skill",
        "case_sensitive": True,
        "layers": {
            "contour": ["01_粗实线_轮廓"],
            "thin": ["02_细实线_一般"],
            "hidden": ["03_细虚线_不可见"],
            "center": ["04_细点画线_中心"],
            "phantom": ["05_细双点画线_假想"],
            "hatch": ["06_剖面线"],
            "dimension": ["07_尺寸标注"],
            "gdt_datum": ["08_几何公差与基准"],
            "roughness": ["09_表面结构"],
            "text_notes": ["10_文字与技术要求"],
            "frame_thick": ["11_图框与标题栏_粗"],
            "frame_thin": ["12_图框与标题栏_细"],
            "balloon": ["13_装配序号"],
        },
        "paper_edge_layers": ["12_图框与标题栏_细"],
        "exempt_layers": [],
        "drawing_no_pattern": DEFAULT_DRAWING_NO_PATTERN,
        "drawing_no_prefix_strip": "",
        "allowed_text_styles": ["GB_FS"],
        "strict_gb_style": True,
        "strict_2to1_lineweight": True,
        "allowed_lineweights": [50, 25, -3],
        "paper_edge_exempt": True,
        "titleblock": {
            "mode": "gb_standard",
            "width_mm": 180.0,
            "height_mm": 56.0,
            "a4_height_mm": 32.0,
            "drawing_no_box": None,
        },
        "dxf_contour_lineweights": [50],
        "pdf_contour_width_mm": [0.465, 0.535],
    },
    "solidworks": {
        "name": "solidworks",
        "case_sensitive": False,
        "layers": {
            "contour": ["re:^(?:01_.*轮廓|轮廓线|粗实线|VISIBLE|MODEL|OUTLINE|SOLID)$"],
            "thin": ["re:^(?:02_.*细实线|细实线|THIN|COSMETIC|THREAD)$"],
            "hidden": ["re:^(?:03_.*虚线|虚线|HIDDEN.*)$"],
            "center": ["re:^(?:04_.*中心|中心线|CENTER.*)$"],
            "phantom": ["re:^(?:05_.*双点画|假想线|PHANTOM.*)$"],
            "hatch": ["re:^(?:06_.*剖面|剖面线|HATCH|SECTION_HATCH)$"],
            "dimension": ["re:^(?:07_.*尺寸|尺寸线|尺寸|DIM|DIMENSIONS?)$"],
            "gdt_datum": ["re:^(?:08_.*公差|形位公差|几何公差|基准|GDT|GTOL|DATUM.*)$"],
            "roughness": ["re:^(?:09_.*粗糙度|表面结构|粗糙度|ROUGH.*|SFSYMBOL)$"],
            "text_notes": ["re:^(?:10_.*文字|技术要求|注释|文字|NOTES?|TEXT|ANNOTATION)$"],
            "frame_thick": ["re:^(?:11_.*图框.*粗|图框粗|FORMAT|BORDER_THICK|FRAME_THICK|TITLE_THICK)$"],
            "frame_thin": ["re:^(?:12_.*图框.*细|图框细|标题栏|FORMAT_THIN|BORDER|FRAME_THIN|TITLE.*)$"],
            "balloon": ["re:^(?:13_.*序号|序号|明细序号|BALLOONS?|ITEM_NO)$"],
        },
        "paper_edge_layers": ["re:^(?:FRAME_OUTER|PAPER_EDGE|SHEET_OUTLINE|12_.*细)$"],
        "exempt_layers": ["Defpoints"],
        "drawing_no_pattern": DEFAULT_DRAWING_NO_PATTERN,
        "drawing_no_prefix_strip": DEFAULT_PREFIX_STRIP,
        "allowed_text_styles": None,
        "strict_gb_style": False,
        "strict_2to1_lineweight": False,
        "allowed_lineweights": [50, 35, 25, 18, -3],
        "paper_edge_exempt": True,
        "titleblock": {
            "mode": "geom",
            "width_mm": 180.0,
            "height_mm": 56.0,
            "a4_height_mm": 32.0,
            "drawing_no_box": "any_in_titleblock",
        },
        "dxf_contour_lineweights": [50, 35, -3],
        "pdf_contour_width_mm": [0.30, 0.60],
    },
    "caxa": {
        "name": "caxa",
        "case_sensitive": False,
        "layers": {
            "contour": ["re:^(?:01_.*轮廓|粗实线层?|轮廓线层?)$"],
            "thin": ["re:^(?:02_.*细实线|细实线层?)$"],
            "hidden": ["re:^(?:03_.*虚线|虚线层?)$"],
            "center": ["re:^(?:04_.*中心|中心线层?|点画线层?)$"],
            "phantom": ["re:^(?:05_.*双点画|双点画线层?|假想线层?)$"],
            "hatch": ["re:^(?:06_.*剖面|剖面线层?)$"],
            "dimension": ["re:^(?:07_.*尺寸|尺寸层?|标注层?)$"],
            "gdt_datum": ["re:^(?:08_.*公差|公差层?|形位公差层?|基准层?)$"],
            "roughness": ["re:^(?:09_.*表面|粗糙度层?|表面结构层?)$"],
            "text_notes": ["re:^(?:10_.*文字|文字层?|技术要求层?|注释层?)$"],
            "frame_thick": ["re:^(?:11_.*图框.*粗|图框层?|标题栏粗)$"],
            "frame_thin": ["re:^(?:12_.*图框.*细|标题栏层?|明细表层?)$"],
            "balloon": ["re:^(?:13_.*序号|序号层?)$"],
        },
        "paper_edge_layers": ["re:^(?:外图框|纸边|FRAME_OUTER|12_.*细)$"],
        "exempt_layers": ["Defpoints"],
        "drawing_no_pattern": DEFAULT_DRAWING_NO_PATTERN,
        "drawing_no_prefix_strip": DEFAULT_PREFIX_STRIP,
        "allowed_text_styles": None,
        "strict_gb_style": False,
        "strict_2to1_lineweight": True,
        "allowed_lineweights": [50, 25, -3],
        "paper_edge_exempt": True,
        "titleblock": {
            "mode": "geom",
            "width_mm": 180.0,
            "height_mm": 56.0,
            "a4_height_mm": 32.0,
            "drawing_no_box": "any_in_titleblock",
        },
        "dxf_contour_lineweights": [50, -3],
        "pdf_contour_width_mm": [0.42, 0.58],
    },
    "autocad_iso": {
        "name": "autocad_iso",
        "case_sensitive": False,
        "layers": {
            "contour": ["re:^(?:VISIBLE|OUTLINE|OBJ(?:ECT)?|CONTOUR|AM_0|ISO_OUTLINE|01_.*)$"],
            "thin": ["re:^(?:THIN|DETAIL|AM_1|ISO_THIN|02_.*)$"],
            "hidden": ["re:^(?:HIDDEN.*|AM_3|ISO_HIDDEN|03_.*)$"],
            "center": ["re:^(?:CENTER.*|CL|AM_7|ISO_CENTER|04_.*)$"],
            "phantom": ["re:^(?:PHANTOM.*|AM_9|05_.*)$"],
            "hatch": ["re:^(?:HATCH.*|SECTION_HATCH|AM_8|06_.*)$"],
            "dimension": ["re:^(?:DIM.*|AM_5|07_.*)$"],
            "gdt_datum": ["re:^(?:GDT.*|GTOL.*|DATUM.*|08_.*)$"],
            "roughness": ["re:^(?:ROUGH.*|SURFACE.*|SURF_TEX.*|09_.*)$"],
            "text_notes": ["re:^(?:TEXT.*|NOTES?.*|AM_6|10_.*)$"],
            "frame_thick": ["re:^(?:FRAME_THICK|BORDER_THICK|TITLE_THICK|FRAME|BORDER|11_.*)$"],
            "frame_thin": ["re:^(?:FRAME_THIN|TITLE_THIN|FRAME_OUTER|TITLEBLOCK|12_.*)$"],
            "balloon": ["re:^(?:BALLOON.*|ITEM.*|PARTS_LIST.*|13_.*)$"],
        },
        "paper_edge_layers": ["re:^(?:FRAME_OUTER|PAPER_EDGE|SHEET_OUTLINE|12_.*)$"],
        "exempt_layers": ["Defpoints"],
        "drawing_no_pattern": DEFAULT_DRAWING_NO_PATTERN,
        "drawing_no_prefix_strip": DEFAULT_PREFIX_STRIP,
        "allowed_text_styles": None,
        "strict_gb_style": False,
        "strict_2to1_lineweight": False,
        "allowed_lineweights": [50, 35, 25, 18, -3],
        "paper_edge_exempt": True,
        "titleblock": {
            "mode": "geom",
            "width_mm": 180.0,
            "height_mm": 56.0,
            "a4_height_mm": 32.0,
            "drawing_no_box": "any_in_titleblock",
        },
        "dxf_contour_lineweights": [50, 35, -3],
        "pdf_contour_width_mm": [0.35, 0.60],
    },
}

_ALLOWED_MAP_KEYS = frozenset(
    {
        "schema",
        "name",
        "extends",
        "case_sensitive",
        "layers",
        "paper_edge_layers",
        "exempt_layers",
        "drawing_no_pattern",
        "drawing_no_prefix_strip",
        "allowed_text_styles",
        "strict_gb_style",
        "strict_2to1_lineweight",
        "allowed_lineweights",
        "paper_edge_exempt",
        "titleblock",
        "dxf_contour_lineweights",
        "pdf_contour_width_mm",
    }
)


@dataclass(frozen=True)
class _LayerMatcher:
    exact: frozenset[str]
    exact_folded: frozenset[str]
    patterns: tuple[re.Pattern[str], ...]
    case_sensitive: bool

    def matches(self, layer_name: str) -> bool:
        if not layer_name:
            return False
        if self.case_sensitive:
            if layer_name in self.exact:
                return True
        else:
            if layer_name.casefold() in self.exact_folded:
                return True
        return any(p.search(layer_name) is not None for p in self.patterns)


def _compile_matcher(entries: Iterable[str] | str | None, case_sensitive: bool) -> _LayerMatcher:
    if entries is None:
        raw_list: list[str] = []
    elif isinstance(entries, str):
        raw_list = [entries]
    elif isinstance(entries, (list, tuple)):
        raw_list = list(entries)
    else:
        raise ValueError(f"layer matcher must be a string or list of strings, got {type(entries).__name__}")
    exact: set[str] = set()
    patterns: list[re.Pattern[str]] = []
    flags = 0 if case_sensitive else re.IGNORECASE
    for item in raw_list:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"invalid layer matcher item: {item!r}")
        if item.startswith("re:"):
            expr = item[3:]
            if not expr:
                raise ValueError("empty regex in layer matcher 're:'")
            try:
                patterns.append(re.compile(expr, flags))
            except re.error as exc:
                raise ValueError(f"invalid regex in layer matcher {item!r}: {exc}") from exc
        else:
            exact.add(item)
    return _LayerMatcher(
        exact=frozenset(exact),
        exact_folded=frozenset(s.casefold() for s in exact),
        patterns=tuple(patterns),
        case_sensitive=case_sensitive,
    )


@dataclass(frozen=True)
class DrawingProfile:
    name: str
    mode: str  # "preset" | "custom_map" | "auto_inferred"
    preset_base: str | None
    case_sensitive: bool
    role_matchers: dict[str, _LayerMatcher]
    paper_edge_matcher: _LayerMatcher
    exempt_matcher: _LayerMatcher
    drawing_no_re: re.Pattern[str]
    drawing_no_pattern: str
    drawing_no_prefix_re: re.Pattern[str] | None
    allowed_text_styles: frozenset[str] | None
    strict_gb_style: bool
    strict_2to1_lineweight: bool
    allowed_lineweights: frozenset[int]
    paper_edge_exempt: bool
    titleblock: dict[str, Any]
    dxf_contour_lineweights: frozenset[int]
    pdf_contour_width_mm: tuple[float, float]
    raw_layers: dict[str, list[str]]
    confidence: float = 1.0
    is_partial: bool = False
    entity_role_rules: dict[str, Any] | None = None
    inferred_notes: tuple[str, ...] = ()
    mixed_layers: frozenset[str] = frozenset()
    pdf_style_roles: frozenset[tuple[str, str]] = frozenset()
    pdf_style_layers: frozenset[str] = frozenset()

    @property
    def is_default_gb_skill(self) -> bool:
        return self.mode == "preset" and self.name == "gb_skill"

    @property
    def profile_status(self) -> str:
        if self.is_partial:
            return "PARTIAL_AUTO_PROFILE"
        if self.mode == "auto_inferred":
            return "AUTO_INFERRED"
        return "EXPLICIT"

    def layer_has_role(self, layer_name: str, role: str) -> bool:
        m = self.role_matchers.get(role)
        return m.matches(layer_name) if m is not None else False

    def roles_of(self, layer_name: str) -> tuple[str, ...]:
        return tuple(r for r in ROLES if self.role_matchers[r].matches(layer_name))

    def entity_has_role(
        self,
        entity: dict[str, Any],
        role: str,
        *,
        layer_table: dict[str, dict[str, Any]] | None = None,
    ) -> bool:
        """Entity-level semantic role check (supports both ByLayer and ByEntity rules)."""
        tags = entity.get("tags", ())
        ly = get_tag(tags, 8, "")
        if self.layer_has_role(ly, role):
            return True
        if self.entity_role_rules:
            rule = self.entity_role_rules.get(role)
            if callable(rule):
                return bool(rule(entity, layer_table))
        return False

    def entity_roles(
        self,
        entity: dict[str, Any],
        *,
        layer_table: dict[str, dict[str, Any]] | None = None,
    ) -> tuple[str, ...]:
        return tuple(r for r in ROLES if self.entity_has_role(entity, r, layer_table=layer_table))

    def is_frame_entity(
        self,
        entity: dict[str, Any],
        *,
        layer_table: dict[str, dict[str, Any]] | None = None,
    ) -> bool:
        if self.entity_role_rules:
            return (
                self.entity_has_role(entity, "frame_thick", layer_table=layer_table)
                or self.entity_has_role(entity, "frame_thin", layer_table=layer_table)
                or self.entity_has_role(entity, "paper_edge", layer_table=layer_table)
            )
        ly = get_tag(entity.get("tags", ()), 8, "")
        return self.is_frame_layer(ly)

    def layers_for_role(self, table_layers: Iterable[str], role: str) -> list[str]:
        m = self.role_matchers[role]
        return [nm for nm in table_layers if m.matches(nm)]

    def is_paper_edge_layer(self, layer_name: str) -> bool:
        return self.paper_edge_matcher.matches(layer_name)

    def is_frame_layer(self, layer_name: str) -> bool:
        return (
            self.layer_has_role(layer_name, "frame_thick")
            or self.layer_has_role(layer_name, "frame_thin")
            or self.is_paper_edge_layer(layer_name)
        )

    def is_exempt_layer(self, layer_name: str) -> bool:
        return self.exempt_matcher.matches(layer_name)

    def normalize_drawing_no_text(self, raw_text: str) -> str:
        txt = raw_text.strip()
        if self.drawing_no_prefix_re is not None:
            txt = self.drawing_no_prefix_re.sub("", txt).strip()
        return txt

    def match_drawing_no(self, raw_text: str, *, search: bool = False) -> str | None:
        txt = self.normalize_drawing_no_text(raw_text).upper()
        if not txt:
            return None
        m = self.drawing_no_re.fullmatch(txt)
        if m:
            return m.group(0)
        if search:
            m2 = self.drawing_no_re.search(txt)
            if m2:
                return m2.group(0)
        return None

    def unaudited_roles(
        self,
        entities: Iterable[dict[str, Any]],
        *,
        mode: str = "part",
        roles: Iterable[str] | None = None,
        layer_table: dict[str, dict[str, Any]] | None = None,
    ) -> list[str]:
        target_roles = (
            tuple(roles)
            if roles is not None
            else (CORE_PART_ROLES + (("balloon",) if mode == "assembly" else ()))
        )
        seen: set[str] = set()
        for e in entities:
            tags = e.get("tags", ())
            if _flag_nonzero(tags, 60) or _flag_nonzero(tags, 67):
                continue
            for r in target_roles:
                if r not in seen and self.entity_has_role(e, r, layer_table=layer_table):
                    seen.add(r)
        return [r for r in target_roles if r not in seen]

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "profile_name": self.name,
            "profile_mode": self.mode,
            "preset_base": self.preset_base,
            "case_sensitive": self.case_sensitive,
            "strict_gb_style": self.strict_gb_style,
            "strict_2to1_lineweight": self.strict_2to1_lineweight,
            "drawing_no_pattern": self.drawing_no_pattern,
            "mapped_roles": {r: self.raw_layers.get(r, []) for r in ROLES if self.raw_layers.get(r)},
        }
        if self.mode == "auto_inferred" or self.is_partial:
            out["profile_status"] = self.profile_status
            out["confidence"] = round(self.confidence, 3)
            out["partial_profile"] = self.is_partial
            out["by_entity_mode"] = bool(self.entity_role_rules)
            if self.inferred_notes:
                out["inferred_notes"] = list(self.inferred_notes)
        return out


def _flag_nonzero(tags, code: int) -> bool:
    raw = get_tag(tags, code, "0")
    try:
        return int(str(raw).strip()) != 0
    except (ValueError, TypeError):
        return False


def _merge_profile_spec(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in base.items()}
    for k, v in override.items():
        if k in ("schema", "extends"):
            continue
        if k == "layers":
            if not isinstance(v, dict):
                raise ValueError("profile 'layers' must be an object")
            bad_roles = sorted(set(v) - set(ROLES) - {"paper_edge"})
            if bad_roles:
                raise ValueError(f"unknown semantic role(s) in profile layers: {bad_roles}")
            layers_out = dict(merged.get("layers", {}))
            for role, spec in v.items():
                if role == "paper_edge":
                    merged["paper_edge_layers"] = [spec] if isinstance(spec, str) else list(spec)
                else:
                    layers_out[role] = [spec] if isinstance(spec, str) else list(spec)
            merged["layers"] = layers_out
        elif k == "titleblock":
            if not isinstance(v, dict):
                raise ValueError("profile 'titleblock' must be an object")
            tb = dict(merged.get("titleblock", {}))
            tb.update(v)
            merged["titleblock"] = tb
        else:
            merged[k] = v
    return merged


def _build_profile(spec: dict[str, Any], *, mode: str, preset_base: str | None) -> DrawingProfile:
    name = str(spec.get("name") or preset_base or "custom")
    case_sensitive = bool(spec.get("case_sensitive", True))
    raw_layers_in = spec.get("layers") or {}
    raw_layers: dict[str, list[str]] = {}
    role_matchers: dict[str, _LayerMatcher] = {}
    for role in ROLES:
        val = raw_layers_in.get(role, [])
        val_list = [val] if isinstance(val, str) else list(val or [])
        raw_layers[role] = val_list
        role_matchers[role] = _compile_matcher(val_list, case_sensitive)

    paper_edge_matcher = _compile_matcher(spec.get("paper_edge_layers", []), case_sensitive)
    exempt_matcher = _compile_matcher(spec.get("exempt_layers", []), case_sensitive)

    dn_pat = str(spec.get("drawing_no_pattern") or DEFAULT_DRAWING_NO_PATTERN)
    try:
        dn_re = re.compile(dn_pat)
    except re.error as exc:
        raise ValueError(f"invalid drawing_no_pattern {dn_pat!r}: {exc}") from exc

    prefix_pat = str(spec.get("drawing_no_prefix_strip") or "")
    prefix_re = re.compile(prefix_pat, re.IGNORECASE) if prefix_pat else None

    raw_styles = spec.get("allowed_text_styles")
    if raw_styles is None or raw_styles == ["*"]:
        allowed_styles: frozenset[str] | None = None
    elif isinstance(raw_styles, (list, tuple)):
        allowed_styles = frozenset(str(s) for s in raw_styles if str(s).strip())
    else:
        raise ValueError("allowed_text_styles must be null or a list of style names")

    strict_gb_style = bool(spec.get("strict_gb_style", False))
    strict_2to1 = bool(spec.get("strict_2to1_lineweight", False))
    allowed_lws = frozenset(int(x) for x in spec.get("allowed_lineweights", [50, 25, -3]))
    dxf_contour_lws = frozenset(int(x) for x in spec.get("dxf_contour_lineweights", [50]))
    pdf_w = spec.get("pdf_contour_width_mm", [0.465, 0.535])
    if not isinstance(pdf_w, (list, tuple)) or len(pdf_w) != 2:
        raise ValueError("pdf_contour_width_mm must be [min_mm, max_mm]")
    pdf_lo, pdf_hi = float(pdf_w[0]), float(pdf_w[1])
    if not (math.isfinite(pdf_lo) and math.isfinite(pdf_hi) and 0 < pdf_lo <= pdf_hi):
        raise ValueError("pdf_contour_width_mm must satisfy 0 < min <= max")

    return DrawingProfile(
        name=name,
        mode=mode,
        preset_base=preset_base,
        case_sensitive=case_sensitive,
        role_matchers=role_matchers,
        paper_edge_matcher=paper_edge_matcher,
        exempt_matcher=exempt_matcher,
        drawing_no_re=dn_re,
        drawing_no_pattern=dn_pat,
        drawing_no_prefix_re=prefix_re,
        allowed_text_styles=allowed_styles,
        strict_gb_style=strict_gb_style,
        strict_2to1_lineweight=strict_2to1,
        allowed_lineweights=allowed_lws,
        paper_edge_exempt=bool(spec.get("paper_edge_exempt", True)),
        titleblock=dict(spec.get("titleblock") or {}),
        dxf_contour_lineweights=dxf_contour_lws,
        pdf_contour_width_mm=(pdf_lo, pdf_hi),
        raw_layers=raw_layers,
    )


def load_profile_map(map_path: Path | str, *, base_preset: str | None = None) -> DrawingProfile:
    return profile_from_spec(_read_json(Path(map_path)), Path(map_path).stem, base_preset=base_preset)


def profile_from_spec(raw, name="custom", *, base_preset=None) -> DrawingProfile:
    """Compile a plain map. Draft envelopes are never accepted by review tools."""
    if isinstance(raw, dict) and "approval" in raw:
        raise ValueError("DRAFT profile: validate and export a reviewed map with profile_setup.py")
    if not isinstance(raw, dict):
        raise ValueError("profile map JSON must be an object")
    unknown = sorted(set(raw) - _ALLOWED_MAP_KEYS)
    if unknown:
        raise ValueError(f"unsupported keys in profile map JSON: {unknown}")
    if "schema" in raw and (type(raw["schema"]) is not int or raw["schema"] != 1):
        raise ValueError(f"unsupported profile map schema: {raw['schema']!r} (expected 1)")

    ext = raw.get("extends") if "extends" in raw else base_preset
    if ext is None:
        base_spec: dict[str, Any] = {
            "name": raw.get("name") or name,
            "case_sensitive": bool(raw.get("case_sensitive", False)),
            "layers": {r: [] for r in ROLES},
            "paper_edge_layers": [],
            "exempt_layers": ["Defpoints"],
            "drawing_no_pattern": DEFAULT_DRAWING_NO_PATTERN,
            "drawing_no_prefix_strip": DEFAULT_PREFIX_STRIP,
            "allowed_text_styles": None,
            "strict_gb_style": False,
            "strict_2to1_lineweight": False,
            "allowed_lineweights": [50, 35, 25, 18, -3],
            "paper_edge_exempt": True,
            "titleblock": {
                "mode": "geom",
                "width_mm": 180.0,
                "height_mm": 56.0,
                "a4_height_mm": 32.0,
                "drawing_no_box": "any_in_titleblock",
            },
            "dxf_contour_lineweights": [50, 35, -3],
            "pdf_contour_width_mm": [0.35, 0.60],
        }
        preset_base = None
    else:
        if ext not in PRESETS:
            raise ValueError(f"unknown base preset in extends: {ext!r} (choose from {sorted(PRESETS)})")
        base_spec = PRESETS[ext]
        preset_base = ext

    merged = _merge_profile_spec(base_spec, raw)
    if "name" not in raw:
        merged["name"] = name
    return _build_profile(merged, mode="custom_map", preset_base=preset_base)


_PRESET_CACHE: dict[str, DrawingProfile] = {}


def resolve_profile(
    profile: str | DrawingProfile | None = None,
    map_path: Path | str | None = None,
) -> DrawingProfile:
    if isinstance(profile, DrawingProfile):
        if map_path is not None:
            raise ValueError("pass either DrawingProfile or map_path, not both")
        return profile
    if map_path is not None:
        base = None if profile in (None, "gb_skill", "auto") else str(profile)
        return load_profile_map(map_path, base_preset=base)
    key = "gb_skill" if profile is None else str(profile)
    if key == "auto":
        raise ValueError("profile 'auto' requires parsed DXF tables/entities; call bind_profile('auto', tables, entities)")
    if key not in PRESETS:
        raise ValueError(f"unknown drawing profile {key!r}; choose from {sorted(PRESETS) + ['auto']}")
    if key not in _PRESET_CACHE:
        _PRESET_CACHE[key] = _build_profile(PRESETS[key], mode="preset", preset_base=key)
    return _PRESET_CACHE[key]


def add_profile_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--layout-name", help="DXF paper layout (group 410) for multi-layout inputs")
    parser.add_argument(
        "--profile",
        default="gb_skill",
        choices=sorted(PRESETS) + ["auto"],
        help="Semantic layer/style profile preset or 'auto' for heuristic inference (default: gb_skill)",
    )
    parser.add_argument(
        "--map",
        dest="profile_map",
        type=Path,
        default=None,
        help="Custom JSON layer/rule mapping file (overrides/extends --profile)",
    )


def profile_from_args(args: argparse.Namespace) -> DrawingProfile | str:
    prof = getattr(args, "profile", "gb_skill")
    pmap = getattr(args, "profile_map", None)
    if pmap is not None:
        return resolve_profile(prof, pmap)
    if prof == "auto":
        return "auto"
    return resolve_profile(prof, None)


def parse_layer_table(tables: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Build ``{layer_name: {lw, ltype, color, printable}}`` from parsed DXF tables."""
    out: dict[str, dict[str, Any]] = {}
    if not tables:
        return out
    for obj in tables.get("LAYER", ()):
        t = obj.get("tags", ())
        nm = str(get_tag(t, 2, "") or "")
        if not nm:
            continue
        lw = _safe_int(get_tag(t, 370, "-3"), -3)
        if lw is None:
            lw = -3
        lt = str(get_tag(t, 6, "CONTINUOUS") or "CONTINUOUS").strip().upper()
        col = _safe_int(get_tag(t, 62, "7"), 7)
        flags = _safe_int(get_tag(t, 70, "0"), 0) or 0
        plot = _safe_int(get_tag(t, 290, "1"), 1)
        out[nm] = {
            "lw": lw,
            "ltype": lt,
            "color": col if col is not None else 7,
            "printable": nm.casefold() != "defpoints" and col > 0 and not (flags & 1) and plot == 1,
        }
    return out


_ISO_PAPERS: dict[str, tuple[float, float, float, float]] = {
    "A4": (297.0, 210.0, 25.0, 5.0),
    "A4V": (210.0, 297.0, 25.0, 5.0),
    "A3": (420.0, 297.0, 25.0, 5.0),
    "A2": (594.0, 420.0, 25.0, 10.0),
    "A1": (841.0, 594.0, 25.0, 10.0),
    "A0": (1189.0, 841.0, 25.0, 10.0),
}

_LT_HIDDEN_RE = re.compile(r"^(?:HIDDEN|DASHED|ACAD_ISO02|ISO02|JIS_02|DOT)", re.IGNORECASE)
_LT_CENTER_RE = re.compile(r"^(?:CENTER|ACAD_ISO04|ACAD_ISO08|ISO04|ISO08|JIS_08|DASHDOT)", re.IGNORECASE)
_LT_PHANTOM_RE = re.compile(r"^(?:PHANTOM|ACAD_ISO05|ACAD_ISO09|ISO05|ISO09|DIVIDE)", re.IGNORECASE)
_ROUGH_TXT_RE = re.compile(r"^(?:R[azm]\s*\d|其余$)", re.IGNORECASE)


def _classify_linetype(ltype: str) -> str:
    s = (ltype or "").strip().upper()
    if not s or s in ("CONTINUOUS", "BYLAYER", "BYBLOCK"):
        return "continuous"
    if _LT_PHANTOM_RE.match(s):
        return "phantom"
    if _LT_CENTER_RE.match(s):
        return "center"
    if _LT_HIDDEN_RE.match(s):
        return "hidden"
    return "continuous"


def _effective_entity_style(
    entity: dict[str, Any],
    ltab: dict[str, dict[str, Any]],
) -> tuple[str, int]:
    """Return ``(ltype_class, effective_lineweight_100mm)`` honoring ByEntity over ByLayer."""
    tags = entity.get("tags", ())
    ly = str(get_tag(tags, 8, "0") or "0")
    linfo = ltab.get(ly, {})
    raw_lt = str(get_tag(tags, 6, "") or "").strip().upper()
    if not raw_lt or raw_lt in ("BYLAYER", "BYBLOCK"):
        raw_lt = str(linfo.get("ltype", "CONTINUOUS")).upper()
    lt_cls = _classify_linetype(raw_lt)
    raw_lw = _safe_int(get_tag(tags, 370), None)
    if raw_lw is None or raw_lw in (-1, -2):
        lw = int(linfo.get("lw", -3))
    else:
        lw = int(raw_lw)
    return lt_cls, lw


def _axis_aligned_rect_from_poly(tags) -> tuple[float, float, float, float] | None:
    xs = [_safe_float(v) for k, v in tags if k == 10]
    ys = [_safe_float(v) for k, v in tags if k == 20]
    if len(xs) != len(ys) or any(v is None for v in xs + ys):
        return None
    if any((_safe_float(v) or 0.0) != 0.0 for k, v in tags if k == 42):
        return None
    pts = list(zip(xs, ys))
    closed = bool((_safe_int(get_tag(tags, 70, "0"), 0) or 0) & 1)
    if len(pts) == 5 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-4:
        pts = pts[:4]
        closed = True
    if len(pts) != 4 or not closed:
        return None
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    if x1 - x0 < 1.0 or y1 - y0 < 1.0:
        return None
    # Verify every vertex lies on one of the 4 bounding corners
    corners = {(round(x0, 2), round(y0, 2)), (round(x1, 2), round(y0, 2)),
               (round(x1, 2), round(y1, 2)), (round(x0, 2), round(y1, 2))}
    seen = set()
    for px, py in pts:
        matched = next((c for c in corners if math.hypot(px - c[0], py - c[1]) <= 0.15), None)
        if matched is None:
            return None
        seen.add(matched)
    return (x0, y0, x1, y1) if len(seen) == 4 else None


def _entity_bbox_fast(entity: dict[str, Any]) -> tuple[float, float, float, float] | None:
    kind = entity.get("kind", "")
    t = entity.get("tags", ())
    if kind == "LINE":
        x0, y0 = _safe_float(get_tag(t, 10)), _safe_float(get_tag(t, 20))
        x1, y1 = _safe_float(get_tag(t, 11)), _safe_float(get_tag(t, 21))
        if None in (x0, y0, x1, y1):
            return None
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    if kind == "LWPOLYLINE":
        xs = [_safe_float(v) for k, v in t if k == 10]
        ys = [_safe_float(v) for k, v in t if k == 20]
        if not xs or len(xs) != len(ys) or any(v is None for v in xs + ys):
            return None
        return (min(xs), min(ys), max(xs), max(ys))
    if kind in ("CIRCLE", "ARC"):
        cx, cy, r = _safe_float(get_tag(t, 10)), _safe_float(get_tag(t, 20)), _safe_float(get_tag(t, 40))
        if None in (cx, cy, r) or r <= 0:
            return None
        return (cx - r, cy - r, cx + r, cy + r)
    if kind in ("MTEXT", "TEXT"):
        align = kind == "TEXT" and bool((_safe_int(get_tag(t, 72, "0"), 0) or 0) or (_safe_int(get_tag(t, 73, "0"), 0) or 0))
        x = _safe_float(get_tag(t, 11 if align else 10))
        y = _safe_float(get_tag(t, 21 if align else 20))
        if align and (x is None or y is None):
            x, y = _safe_float(get_tag(t, 10)), _safe_float(get_tag(t, 20))
        if None in (x, y):
            return None
        return (x, y, x, y)
    if kind == "SOLID":
        xs = [_safe_float(get_tag(t, c)) for c in (10, 11, 12)]
        ys = [_safe_float(get_tag(t, c)) for c in (20, 21, 22)]
        if any(v is None for v in xs + ys):
            return None
        return (min(xs), min(ys), max(xs), max(ys))
    return None


def _has_line_roughness_vhook(segs: list[tuple[tuple[float, float], tuple[float, float]]]) -> bool:
    cand = []
    for a, b in segs:
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if 1.2 <= L <= 18.0:
            cand.append((a, b, L))
    if len(cand) < 2 or len(cand) > 300:
        return False

    def _close(p, q) -> bool:
        return math.hypot(p[0] - q[0], p[1] - q[1]) <= 0.18

    for i in range(len(cand)):
        a1, a2, la = cand[i]
        for j in range(i + 1, len(cand)):
            b1, b2, lb = cand[j]
            tip = oa = ob = None
            if _close(a1, b1):
                tip, oa, ob = a1, a2, b2
            elif _close(a1, b2):
                tip, oa, ob = a1, a2, b1
            elif _close(a2, b1):
                tip, oa, ob = a2, a1, b2
            elif _close(a2, b2):
                tip, oa, ob = a2, a1, b1
            if tip is None:
                continue
            lo_l, hi_l = (la, lb) if la <= lb else (lb, la)
            ps, pl = (oa, ob) if la <= lb else (ob, oa)
            if not (1.4 <= lo_l <= 7.0 and 1.6 <= hi_l / lo_l <= 3.1):
                continue
            vs = (ps[0] - tip[0], ps[1] - tip[1])
            vl = (pl[0] - tip[0], pl[1] - tip[1])
            cos_a = max(-1.0, min(1.0, (vs[0] * vl[0] + vs[1] * vl[1]) / (lo_l * hi_l)))
            if 50.0 <= math.degrees(math.acos(cos_a)) <= 70.0:
                return True
    return False


def _is_poly_vhook(tags) -> bool:
    xs = [_safe_float(v) for k, v in tags if k == 10]
    ys = [_safe_float(v) for k, v in tags if k == 20]
    if len(xs) != 3 or len(ys) != 3 or any(v is None for v in xs + ys):
        return False
    l1 = math.hypot(xs[0] - xs[1], ys[0] - ys[1])
    l2 = math.hypot(xs[2] - xs[1], ys[2] - ys[1])
    if min(l1, l2) < 1.2 or max(l1, l2) > 18.0:
        return False
    lo_l, hi_l = (l1, l2) if l1 <= l2 else (l2, l1)
    if not (1.6 <= hi_l / lo_l <= 3.1):
        return False
    v1 = (xs[0] - xs[1], ys[0] - ys[1])
    v2 = (xs[2] - xs[1], ys[2] - ys[1])
    cos_a = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
    return 50.0 <= math.degrees(math.acos(cos_a)) <= 70.0


def infer_auto_profile(
    tables: dict[str, Any] | None,
    entities: Iterable[dict[str, Any]] | None,
) -> DrawingProfile:
    """Heuristically infer a DrawingProfile without relying on layer names.

    Uses entity kinds (HATCH/DIMENSION/MTEXT/TEXT/SOLID), linetypes (ByLayer & ByEntity),
    lineweight clustering, and geometric paper/frame/titleblock detection. Automatically
    downgrades to ``PARTIAL_AUTO_PROFILE`` (``is_partial=True``) whenever confidence is low
    or core semantics are ambiguous so an uncertain inference can never silently pass.
    """
    ltab = parse_layer_table(tables)
    vis_ents = [
        e for e in (entities or ())
        if not (_flag_nonzero(e.get("tags", ()), 60) or _flag_nonzero(e.get("tags", ()), 67))
    ]
    notes: list[str] = []
    if not vis_ents:
        spec = _merge_profile_spec(PRESETS["autocad_iso"], {"name": "auto", "layers": {r: [] for r in ROLES}})
        prof = _build_profile(spec, mode="auto_inferred", preset_base=None)
        return DrawingProfile(
            **{**prof.__dict__, "confidence": 0.0, "is_partial": True, "inferred_notes": ("no_visible_entities",)}
        )

    # 1. Geometric paper / inner-frame / titleblock / BOM detection (100% name-independent)
    rects: list[tuple[str, tuple[float, float, float, float], int, dict[str, Any]]] = []
    for e in vis_ents:
        if e.get("kind") == "LWPOLYLINE":
            rb = _axis_aligned_rect_from_poly(e.get("tags", ()))
            if rb is not None:
                ly = str(get_tag(e["tags"], 8, "0") or "0")
                _, lw = _effective_entity_style(e, ltab)
                rects.append((ly, rb, lw, e))

    detected_paper: str | None = None
    paper_box: tuple[float, float, float, float] | None = None
    frame_box: tuple[float, float, float, float] | None = None
    tb_box: tuple[float, float, float, float] | None = None
    paper_edge_layers: set[str] = set()
    frame_thick_layers: set[str] = set()
    frame_rect_handles: set[int] = set()
    paper_rect_handles: set[int] = set()

    for pname, (pw, ph, ma, mc) in _ISO_PAPERS.items():
        # Match outer paper trim (0,0)-(pw,ph) or inner border (ma,mc)-(pw-mc,ph-mc)
        outer_hits = [
            (ly, rb, lw, e) for ly, rb, lw, e in rects
            if abs(rb[0]) <= 1.5 and abs(rb[1]) <= 1.5
            and abs(rb[2] - pw) <= 1.5 and abs(rb[3] - ph) <= 1.5
        ]
        inner_hits = [
            (ly, rb, lw, e) for ly, rb, lw, e in rects
            if abs(rb[0] - ma) <= 2.0 and abs(rb[1] - mc) <= 2.0
            and abs(rb[2] - (pw - mc)) <= 2.0 and abs(rb[3] - (ph - mc)) <= 2.0
        ]
        if outer_hits or inner_hits:
            detected_paper = pname
            paper_box = (0.0, 0.0, pw, ph)
            frame_box = (ma, mc, pw - mc, ph - mc)
            for ly, _, _, e in outer_hits:
                paper_edge_layers.add(ly)
                paper_rect_handles.add(id(e))
            for ly, _, _, e in inner_hits:
                frame_thick_layers.add(ly)
                frame_rect_handles.add(id(e))
            # Detect bottom-right titleblock box anchored at inner frame's bottom-right corner
            tb_cands = [
                (ly, rb, lw, e) for ly, rb, lw, e in rects
                if abs(rb[2] - (pw - mc)) <= 2.0 and abs(rb[1] - mc) <= 2.0
                and 80.0 <= (rb[2] - rb[0]) <= 220.0 and 20.0 <= (rb[3] - rb[1]) <= 80.0
            ]
            if tb_cands:
                # Prefer largest bottom-right box (outer titleblock perimeter)
                tb_cands.sort(key=lambda x: (x[1][2] - x[1][0]) * (x[1][3] - x[1][1]), reverse=True)
                tb_ly, tb_box, _, tb_e = tb_cands[0]
                frame_thick_layers.add(tb_ly)
                frame_rect_handles.add(id(tb_e))
            break

    # Detect BOM extension above title block (vertical thick line along tb_box[0])
    bom_top_y = tb_box[3] if tb_box is not None else 0.0
    if tb_box is not None:
        for e in vis_ents:
            if e.get("kind") == "LINE":
                bb = _entity_bbox_fast(e)
                if bb is not None and abs(bb[0] - tb_box[0]) < 1.0 and abs(bb[2] - tb_box[0]) < 1.0 and bb[3] > tb_box[3] + 5.0:
                    bom_top_y = max(bom_top_y, bb[3])
    has_bom = tb_box is not None and bom_top_y > tb_box[3] + 5.0

    def _in_tb_or_frame_margin(bb: tuple[float, float, float, float] | None) -> bool:
        if bb is None:
            return False
        cx, cy = 0.5 * (bb[0] + bb[2]), 0.5 * (bb[1] + bb[3])
        if tb_box is not None and (tb_box[0] - 1.5 <= cx <= tb_box[2] + 1.5 and tb_box[1] - 1.5 <= cy <= bom_top_y + 1.5):
            return True
        if frame_box is not None and paper_box is not None:
            fx0, fy0, fx1, fy1 = frame_box
            # Entities lying on or outside the inner border (trim marks, zone borders, centering marks)
            if bb[2] <= fx0 + 1.5 or bb[0] >= fx1 - 1.5 or bb[3] <= fy0 + 1.5 or bb[1] >= fy1 - 1.5:
                return True
        return False

    # 2. Per-layer physical feature profiling
    stats: dict[str, dict[str, Any]] = {}
    for e in vis_ents:
        t = e.get("tags", ())
        ly = str(get_tag(t, 8, "0") or "0")
        st = stats.setdefault(
            ly,
            {
                "count": 0,
                "kinds": Counter(),
                "lt_curve": Counter(),
                "lw_curve": Counter(),
                "curve_count": 0,
                "curve_len": 0.0,
                "max_seg": 0.0,
                "has_arc_or_circle": False,
                "has_closed_loop": False,
                "curve_xs": [],
                "curve_ys": [],
                "in_frame_or_tb": 0,
                "tb_ortho_grid": 0,
                "geom_count": 0,
                "has_gdt_rect": False,
                "has_solid_tri": False,
                "has_rough_text": False,
                "has_poly_vhook": False,
                "short_lines": [],
                "int_texts_outside": 0,
                "oblique_lines": 0,
                "short_datum_txt": False,
            },
        )
        k = e.get("kind", "")
        st["count"] += 1
        st["kinds"][k] += 1
        lt_cls, lw = _effective_entity_style(e, ltab)
        bb = _entity_bbox_fast(e)
        in_ftb = _in_tb_or_frame_margin(bb)
        if k in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC", "SPLINE", "SOLID"):
            st["geom_count"] += 1
            if in_ftb:
                st["in_frame_or_tb"] += 1

        if k in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC", "SPLINE"):
            st["curve_count"] += 1
            st["lt_curve"][lt_cls] += 1
            st["lw_curve"][lw] += 1
            if bb is not None and id(e) not in frame_rect_handles and id(e) not in paper_rect_handles:
                st["curve_xs"].extend((bb[0], bb[2]))
                st["curve_ys"].extend((bb[1], bb[3]))
            if k == "LINE" and bb is not None:
                x0, y0 = _safe_float(get_tag(t, 10), 0.0) or 0.0, _safe_float(get_tag(t, 20), 0.0) or 0.0
                x1, y1 = _safe_float(get_tag(t, 11), 0.0) or 0.0, _safe_float(get_tag(t, 21), 0.0) or 0.0
                L = math.hypot(x1 - x0, y1 - y0)
                st["curve_len"] += L
                st["max_seg"] = max(st["max_seg"], L)
                if (
                    tb_box is not None
                    and L >= 4.0
                    and (abs(x1 - x0) < 0.2 or abs(y1 - y0) < 0.2)
                    and tb_box[0] - 0.5 <= min(x0, x1) and max(x0, x1) <= tb_box[2] + 0.5
                    and tb_box[1] - 0.5 <= min(y0, y1) and max(y0, y1) <= tb_box[3] + 0.5
                ):
                    st["tb_ortho_grid"] += 1
                if 1.2 <= L <= 18.0 and not in_ftb:
                    st["short_lines"].append(((x0, y0), (x1, y1)))
                if abs(x1 - x0) > 0.5 and abs(y1 - y0) > 0.5 and not in_ftb:
                    st["oblique_lines"] += 1
            elif k == "LWPOLYLINE":
                if _is_poly_vhook(t):
                    st["has_poly_vhook"] = True
                rb = _axis_aligned_rect_from_poly(t)
                if rb is not None and not in_ftb and id(e) not in frame_rect_handles and id(e) not in paper_rect_handles:
                    bw, bh = rb[2] - rb[0], rb[3] - rb[1]
                    if 3.5 <= bh <= 9.0 and bw >= 3.5 and bw <= 40.0:
                        st["has_gdt_rect"] = True
                xs = [_safe_float(v) for c, v in t if c == 10]
                ys = [_safe_float(v) for c, v in t if c == 20]
                if len(xs) == len(ys) and len(xs) >= 2 and all(v is not None for v in xs + ys):
                    pts = list(zip(xs, ys))
                    flg = _safe_int(get_tag(t, 70, "0"), 0) or 0
                    if flg & 1 or (len(pts) >= 4 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-4):
                        st["has_closed_loop"] = True
                    for pa, pb in zip(pts, pts[1:]):
                        L = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
                        st["curve_len"] += L
                        st["max_seg"] = max(st["max_seg"], L)
            elif k in ("CIRCLE", "ARC"):
                st["has_arc_or_circle"] = True
                r = _safe_float(get_tag(t, 40), 0.0) or 0.0
                if r > 0:
                    st["curve_len"] += (math.tau if k == "CIRCLE" else math.pi) * r
                    st["max_seg"] = max(st["max_seg"], 2.0 * r)
                    if k == "CIRCLE":
                        st["has_closed_loop"] = True
        elif k == "SOLID" and not in_ftb:
            st["has_solid_tri"] = True
        elif k in ("MTEXT", "TEXT"):
            lbl = clean_mtext_label(t)
            if _ROUGH_TXT_RE.match(lbl):
                st["has_rough_text"] = True
            if not in_ftb:
                if len(lbl) == 1 and lbl in "ABCDEFGH":
                    st["short_datum_txt"] = True
                if lbl.isdecimal() and len(lbl) <= 2 and 1 <= int(lbl) <= 99:
                    st["int_texts_outside"] += 1

    # 3. Check whether drawing is mixed single-layer ByEntity vs multi-layer ByLayer
    non_frame_layers = [ly for ly in stats if ly not in frame_thick_layers and ly not in paper_edge_layers]
    mixed_layers: list[str] = []
    for ly, st in stats.items():
        has_cont = st["lt_curve"]["continuous"] > 0
        has_noncont = (st["lt_curve"]["hidden"] + st["lt_curve"]["center"] + st["lt_curve"]["phantom"]) > 0
        has_thick = any(lw >= 35 for lw in st["lw_curve"])
        has_thin = any(0 < lw <= 25 for lw in st["lw_curve"])
        mix_kinds = (
            (st["kinds"]["DIMENSION"] > 0 or st["kinds"]["HATCH"] > 0)
            and (st["has_closed_loop"] or st["has_arc_or_circle"] or st["curve_count"] >= 10 or has_thick)
        )
        if (has_cont and has_noncont) or (has_thick and has_thin and st["curve_count"] >= 4) or mix_kinds:
            mixed_layers.append(ly)

    is_by_entity = bool(mixed_layers) and (
        len(non_frame_layers) <= 2
        or len(stats) == 1
        or any(
            stats[ly]["curve_count"] >= 4
            and stats[ly]["lt_curve"]["continuous"] > 0
            and (stats[ly]["lt_curve"]["hidden"] + stats[ly]["lt_curve"]["center"]) > 0
            for ly in mixed_layers
        )
    )

    role_layers: dict[str, list[str]] = {r: [] for r in ROLES}
    entity_rules: dict[str, Any] | None = None
    observed_contour_lws: set[int] = set()
    has_lw_separation = False

    if is_by_entity:
        notes.append(f"by_entity_mixed_layers:{','.join(sorted(mixed_layers))}")
        all_curve_lws = Counter()
        for st in stats.values():
            all_curve_lws.update(st["lw_curve"])
        has_thick_ent = any(lw >= 35 for lw in all_curve_lws)
        has_thin_ent = any(0 < lw <= 25 for lw in all_curve_lws)
        has_lw_separation = has_thick_ent and has_thin_ent
        if has_thick_ent:
            observed_contour_lws = {lw for lw in all_curve_lws if lw >= 35}
        else:
            observed_contour_lws = {50, 35, -3}
            notes.append("by_entity_no_lineweight_separation")

        def _make_by_entity_rules():
            def _is_paper(e, lt):
                return id(e) in paper_rect_handles

            def _is_fthick(e, lt):
                if id(e) in frame_rect_handles:
                    return True
                # Short centering ticks crossing the frame at sheet midpoints.
                if e.get("kind") == "LINE" and frame_box and paper_box:
                    bb = _entity_bbox_fast(e)
                    if bb:
                        x, y, X, Y = bb
                        w, h = paper_box[2:]
                        l, b, r, top = frame_box
                        return ((abs(x-w/2) < .1 and abs(X-x) < .1 and Y-y <= 16
                                 and (y <= b <= Y or y <= top <= Y)) or
                                (abs(y-h/2) < .1 and abs(Y-y) < .1 and X-x <= 16
                                 and (x <= l <= X or x <= r <= X)))
                return False

            def _is_fthin(e, lt):
                if id(e) in paper_rect_handles or id(e) in frame_rect_handles:
                    return False
                if e.get("kind") not in ("LINE", "LWPOLYLINE", "CIRCLE"):
                    return False
                lt_c, lw = _effective_entity_style(e, lt or ltab)
                return lt_c == "continuous" and lw <= 30 and _in_tb_or_frame_margin(_entity_bbox_fast(e))

            def _is_rough(e, lt):
                k = e.get("kind", "")
                if k in ("MTEXT", "TEXT"):
                    return _ROUGH_TXT_RE.match(clean_mtext_label(e.get("tags", ()))) is not None
                if k == "LWPOLYLINE":
                    return _is_poly_vhook(e.get("tags", ()))
                return False

            def _is_gdt(e, lt):
                k = e.get("kind", "")
                if k == "SOLID" and not _in_tb_or_frame_margin(_entity_bbox_fast(e)):
                    return True
                if k == "LWPOLYLINE" and id(e) not in frame_rect_handles and id(e) not in paper_rect_handles:
                    rb = _axis_aligned_rect_from_poly(e.get("tags", ()))
                    if rb is not None and not _in_tb_or_frame_margin(rb):
                        bw, bh = rb[2] - rb[0], rb[3] - rb[1]
                        return (_effective_entity_style(e, lt or ltab)[1] <= 30
                                and 3.5 <= bh <= 9.0 and 3.5 <= bw <= 40.0)
                return False

            def _is_contour(e, lt):
                if e.get("kind") not in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC", "SPLINE"):
                    return False
                if id(e) in frame_rect_handles or id(e) in paper_rect_handles:
                    return False
                if _is_fthick(e, lt) or _is_fthin(e, lt) or _is_rough(e, lt) or _is_gdt(e, lt):
                    return False
                lt_c, lw = _effective_entity_style(e, lt or ltab)
                if lt_c != "continuous":
                    return False
                if has_lw_separation:
                    return lw >= 35
                return False

            def _is_thin(e, lt):
                if e.get("kind") not in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC", "SPLINE"):
                    return False
                if id(e) in frame_rect_handles or id(e) in paper_rect_handles or _is_fthin(e, lt):
                    return False
                lt_c, lw = _effective_entity_style(e, lt or ltab)
                return lt_c == "continuous" and not _is_contour(e, lt)

            return {
                "paper_edge": _is_paper,
                "frame_thick": _is_fthick,
                "frame_thin": _is_fthin,
                "hatch": lambda e, lt: e.get("kind") == "HATCH",
                "dimension": lambda e, lt: e.get("kind") == "DIMENSION",
                "hidden": lambda e, lt: e.get("kind") in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC", "SPLINE") and _effective_entity_style(e, lt or ltab)[0] == "hidden",
                "center": lambda e, lt: e.get("kind") in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC", "SPLINE") and _effective_entity_style(e, lt or ltab)[0] == "center",
                "phantom": lambda e, lt: e.get("kind") in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC", "SPLINE") and _effective_entity_style(e, lt or ltab)[0] == "phantom",
                "roughness": _is_rough,
                "gdt_datum": _is_gdt,
                "text_notes": lambda e, lt: e.get("kind") in ("MTEXT", "TEXT") and not _is_rough(e, lt),
                "contour": _is_contour,
                "thin": _is_thin,
            }

        entity_rules = _make_by_entity_rules()
        # Keep non-mixed layers (e.g. separate frame layers) mapped normally too
        for ly in sorted(frame_thick_layers):
            if ly not in mixed_layers:
                role_layers["frame_thick"].append(ly)
        for ly in sorted(paper_edge_layers):
            if ly not in mixed_layers:
                role_layers["frame_thin"].append(ly)
    else:
        # 4. Multi-layer pure-physics classification
        for ly in sorted(frame_thick_layers):
            role_layers["frame_thick"].append(ly)

        # Entity-kind driven roles
        for ly, st in sorted(stats.items()):
            if st["kinds"]["HATCH"] > 0:
                role_layers["hatch"].append(ly)
            if st["kinds"]["DIMENSION"] > 0:
                role_layers["dimension"].append(ly)

        # Linetype driven roles (table linetype OR >=70% of curves on layer)
        for ly, st in sorted(stats.items()):
            tab_lt = _classify_linetype(ltab.get(ly, {}).get("ltype", "CONTINUOUS"))
            cc = st["curve_count"]
            for lt_role in ("hidden", "center", "phantom"):
                if tab_lt == lt_role or (cc > 0 and st["lt_curve"][lt_role] / cc >= 0.70):
                    role_layers[lt_role].append(ly)

        # Frame-thin layers: paper_edge layers + thin non-text/non-dim layers predominantly inside TB/BOM/margins
        reserved_special = set(
            role_layers["hatch"] + role_layers["dimension"]
            + role_layers["hidden"] + role_layers["center"] + role_layers["phantom"]
            + role_layers["frame_thick"]
        )
        for ly in sorted(paper_edge_layers):
            if ly not in role_layers["frame_thin"]:
                role_layers["frame_thin"].append(ly)
        for ly, st in sorted(stats.items()):
            if ly in reserved_special or ly in role_layers["frame_thin"]:
                continue
            dom_lw = ltab.get(ly, {}).get("lw", -3)
            text_cnt = st["kinds"]["MTEXT"] + st["kinds"]["TEXT"]
            if st["geom_count"] >= 3 and text_cnt == 0 and dom_lw <= 30:
                if (st["in_frame_or_tb"] / st["geom_count"] >= 0.75) or st["tb_ortho_grid"] >= 6:
                    role_layers["frame_thin"].append(ly)

        # Text-dominant layers -> text_notes
        frame_all = set(role_layers["frame_thick"]) | set(role_layers["frame_thin"]) | paper_edge_layers
        for ly, st in sorted(stats.items()):
            if ly in reserved_special or ly in frame_all:
                continue
            text_cnt = st["kinds"]["MTEXT"] + st["kinds"]["TEXT"]
            if text_cnt > 0 and text_cnt / st["count"] >= 0.70:
                role_layers["text_notes"].append(ly)

        # Roughness & GD&T/Datum layers (supports multi-role layer like combined GDT+Ra!)
        for ly, st in sorted(stats.items()):
            if ly in reserved_special or ly in frame_all or ly in role_layers["text_notes"]:
                continue
            dom_lw = ltab.get(ly, {}).get("lw", -3)
            if dom_lw >= 35:
                continue
            text_cnt = st["kinds"]["MTEXT"] + st["kinds"]["TEXT"]
            has_vhook = st["has_poly_vhook"] or (
                (st["has_rough_text"] or text_cnt > 0) and _has_line_roughness_vhook(st["short_lines"])
            )
            if st["has_rough_text"] or has_vhook:
                role_layers["roughness"].append(ly)
            if st["has_gdt_rect"] or (st["has_solid_tri"] and (st["short_datum_txt"] or st["kinds"]["LWPOLYLINE"] > 0)):
                role_layers["gdt_datum"].append(ly)
            if has_bom and st["int_texts_outside"] >= 2 and st["oblique_lines"] >= 2:
                role_layers["balloon"].append(ly)

        # Contour vs Thin among remaining continuous geometric layers
        already_assigned = (
            reserved_special | frame_all
            | set(role_layers["text_notes"])
            | set(role_layers["roughness"])
            | set(role_layers["gdt_datum"])
            | set(role_layers["balloon"])
        )
        curve_cands: list[tuple[str, int, float, float, bool]] = []
        for ly, st in sorted(stats.items()):
            if ly in already_assigned or st["curve_count"] == 0:
                continue
            # Exclude standalone cutting-plane arrow layers (few short thick lines + SOLID arrows, no loops/arcs)
            is_cutting_mark = (
                st["kinds"]["SOLID"] >= 2
                and st["curve_count"] <= 4
                and st["max_seg"] <= 18.0
                and st["curve_len"] < 80.0
                and not st["has_arc_or_circle"]
                and not st["has_closed_loop"]
            )
            if is_cutting_mark:
                role_layers["thin"].append(ly)
                notes.append(f"excluded_cutting_mark_layer:{ly}")
                continue
            # Dominant explicit lineweight on this layer
            explicit_lws = Counter({lw: cnt for lw, cnt in st["lw_curve"].items() if lw > 0})
            dom_lw = explicit_lws.most_common(1)[0][0] if explicit_lws else ltab.get(ly, {}).get("lw", -3)
            span = 0.0
            if st["curve_xs"] and st["curve_ys"]:
                span = max(max(st["curve_xs"]) - min(st["curve_xs"]), max(st["curve_ys"]) - min(st["curve_ys"]))
            curve_cands.append((ly, dom_lw, st["curve_len"], span, st["has_closed_loop"] or st["has_arc_or_circle"]))

        thick_cands = [c for c in curve_cands if c[1] >= 35 and (c[3] >= 10.0 or c[4])]
        thin_lws_exist = any(
            0 < ltab.get(ly, {}).get("lw", -3) <= 25 for ly in stats
        ) or any(0 < c[1] <= 25 for c in curve_cands)

        if thick_cands and thin_lws_exist:
            has_lw_separation = True
            for ly, dom_lw, _, _, _ in thick_cands:
                role_layers["contour"].append(ly)
                observed_contour_lws.add(dom_lw)
            for ly, _, _, _, _ in curve_cands:
                if ly not in role_layers["contour"]:
                    role_layers["thin"].append(ly)
        elif thick_cands:
            for ly, dom_lw, _, _, _ in thick_cands:
                role_layers["contour"].append(ly)
                observed_contour_lws.add(dom_lw)
            notes.append("contour_thick_without_thin_reference")
        elif curve_cands:
            # No explicit lineweights (>=35): pick dominant view-forming candidate & warn via lower confidence
            curve_cands.sort(key=lambda c: (c[4], c[2], c[3]), reverse=True)
            if len(curve_cands) == 1 and (curve_cands[0][3] >= 20.0 or curve_cands[0][4]):
                role_layers["contour"].append(curve_cands[0][0])
                observed_contour_lws.add(curve_cands[0][1])
                notes.append("contour_inferred_without_lineweight_separation")
            else:
                # Multiple undifferentiated default-lineweight curve layers: do not guess silently!
                notes.append("ambiguous_unweighted_contour_layers:" + ",".join(c[0] for c in curve_cands))

    # 5. Confidence scoring & honest PARTIAL_AUTO_PROFILE degradation
    conf = 0.0
    if detected_paper is not None and tb_box is not None:
        conf += 0.25
    elif detected_paper is not None:
        conf += 0.12
        notes.append("titleblock_box_not_detected")
    else:
        notes.append("sheet_frame_not_detected")

    has_contour = bool(role_layers["contour"]) or (is_by_entity and has_lw_separation)
    if has_contour and has_lw_separation:
        conf += 0.30
    elif has_contour:
        conf += 0.15
    else:
        notes.append("contour_role_unresolved")

    has_dim = bool(role_layers["dimension"]) or (is_by_entity and any(e.get("kind") == "DIMENSION" for e in vis_ents))
    if has_dim:
        conf += 0.15
    has_txt = bool(role_layers["text_notes"]) or (is_by_entity and any(e.get("kind") in ("MTEXT", "TEXT") for e in vis_ents))
    if has_txt:
        conf += 0.10
    has_lt_roles = bool(role_layers["hidden"] or role_layers["center"]) or (
        is_by_entity and any(_effective_entity_style(e, ltab)[0] in ("hidden", "center") for e in vis_ents)
    )
    if has_lt_roles:
        conf += 0.10
    has_extra = bool(role_layers["gdt_datum"] or role_layers["roughness"] or role_layers["hatch"]) or (
        is_by_entity and any(e.get("kind") == "HATCH" for e in vis_ents)
    )
    if has_extra:
        conf += 0.10

    conf = min(1.0, round(conf, 3))
    is_partial = (not has_contour) or (detected_paper is None) or (conf < 0.65)
    if is_partial and "partial_auto_profile_downgrade" not in notes:
        notes.append("partial_auto_profile_downgrade")

    # Derive PDF contour stroke band from observed DXF contour lineweights
    valid_pos_lws = [w for w in observed_contour_lws if w > 0]
    if valid_pos_lws:
        lo_w = min(valid_pos_lws) / 100.0
        hi_w = max(valid_pos_lws) / 100.0
        pdf_band = [round(max(0.28, lo_w - 0.08), 3), round(hi_w + 0.08, 3)]
    else:
        pdf_band = [0.30, 0.60]

    tb_cfg: dict[str, Any] = {
        "mode": "geom",
        "width_mm": round(tb_box[2] - tb_box[0], 2) if tb_box is not None else 180.0,
        "height_mm": round(tb_box[3] - tb_box[1], 2) if tb_box is not None else 56.0,
        "a4_height_mm": round(tb_box[3] - tb_box[1], 2) if (tb_box is not None and detected_paper in ("A4", "A4V")) else 32.0,
        "drawing_no_box": "any_in_titleblock",
    }

    exempt_layers = ["Defpoints"]
    if is_by_entity and "0" in mixed_layers:
        exempt_layers.append("0")

    spec: dict[str, Any] = {
        "name": "auto",
        "case_sensitive": True,
        "layers": role_layers,
        "paper_edge_layers": sorted(paper_edge_layers),
        "exempt_layers": exempt_layers,
        "drawing_no_pattern": DEFAULT_DRAWING_NO_PATTERN,
        "drawing_no_prefix_strip": DEFAULT_PREFIX_STRIP,
        "allowed_text_styles": None,
        "strict_gb_style": False,
        "strict_2to1_lineweight": False,
        "allowed_lineweights": [70, 50, 35, 25, 18, -3],
        "paper_edge_exempt": True,
        "titleblock": tb_cfg,
        "dxf_contour_lineweights": sorted(observed_contour_lws | {50, 35, -3}),
        "pdf_contour_width_mm": pdf_band,
    }
    base_prof = _build_profile(spec, mode="auto_inferred", preset_base=None)
    # ByEntity applies to pure companion layers too. Constrain PDF fallback to
    # roles actually observed in the DXF, never to arbitrary renamed OCGs.
    style_roles = set()
    if entity_rules:
        for e in vis_ents:
            layer = get_tag(e.get("tags", ()), 8, "0") or "0"
            if (base_prof.roles_of(layer) or layer.casefold() == "defpoints"
                    or not ltab.get(layer, {}).get("printable", True)):
                continue
            for role in ("contour", "thin", "hidden", "hatch"):
                if entity_rules[role](e, ltab):
                    style_roles.add((layer, role))
    return DrawingProfile(
        **{
            **base_prof.__dict__,
            "confidence": conf,
            "is_partial": is_partial,
            "entity_role_rules": entity_rules,
            "mixed_layers": frozenset(mixed_layers) if is_by_entity else frozenset(),
            "pdf_style_roles": frozenset(style_roles),
            "pdf_style_layers": frozenset(ly for ly, _ in style_roles),
            "inferred_notes": tuple(notes),
        }
    )


def bind_profile(
    profile: str | DrawingProfile | None,
    tables: dict[str, Any] | None = None,
    entities: Iterable[dict[str, Any]] | None = None,
    *,
    map_path: Path | str | None = None,
) -> DrawingProfile:
    """Resolve a profile against parsed DXF tables/entities (runs heuristic inference for ``'auto'``)."""
    if map_path is not None:
        return resolve_profile(profile, map_path)
    if profile == "auto":
        return infer_auto_profile(tables, entities)
    return resolve_profile(profile, None)


# Common GB/ISO material & standard codes that appear inside title blocks and must not
# shadow the drawing number when scanning free-form title blocks without an explicit box.
_NON_DRAWING_NO_RE = re.compile(
    r"^(?:Q\d{3}|QT\d{3}|ZG\d{3}|HT\d{3}|KTH\d{3}|KTB\d{3}|SUS\d{3}|"
    r"GB|JB|HG|YB|HB|QJ|DIN|ASTM|ISO\d+|JIS|ANSI)-",
    re.IGNORECASE,
)


def is_standard_material_or_code(token: str) -> bool:
    return _NON_DRAWING_NO_RE.match(token.strip()) is not None


def extract_drawing_no_matches(
    profile: DrawingProfile,
    raw_text: str,
    *,
    search: bool = False,
) -> list[tuple[str, bool]]:
    """Return list of ``(matched_code, has_explicit_prefix)`` from one text cell."""
    cleaned = re.sub(r"\\[WTQHAFCf][^;]*;", "", raw_text)
    cleaned = cleaned.replace("{", "").replace("}", "").strip()
    if not cleaned:
        return []
    hits: list[tuple[str, bool]] = []
    if profile.drawing_no_prefix_re is not None:
        inline_pat = profile.drawing_no_prefix_re.pattern.lstrip("^")
        inline_re = re.compile(inline_pat, re.IGNORECASE) if inline_pat else profile.drawing_no_prefix_re
        for m_pre in inline_re.finditer(cleaned):
            tail = cleaned[m_pre.end() :].strip().upper()
            m_dn = profile.drawing_no_re.match(tail)
            if m_dn:
                hits.append((m_dn.group(0), True))
    norm = profile.normalize_drawing_no_text(cleaned).upper()
    if not norm:
        return hits
    m_full = profile.drawing_no_re.fullmatch(norm)
    if m_full:
        has_pref = bool(
            profile.drawing_no_prefix_re is not None
            and profile.drawing_no_prefix_re.search(cleaned)
        )
        code = m_full.group(0)
        if not any(c == code and p for c, p in hits):
            hits.append((code, has_pref))
        return hits
    if search:
        for m2 in profile.drawing_no_re.finditer(norm):
            code = m2.group(0)
            if not any(c == code for c, _ in hits):
                hits.append((code, False))
    return hits


def select_drawing_no_candidates(
    entries: Iterable[tuple[str, bool, bool]],
) -> list[str]:
    """Disambiguate title-block drawing-no candidates ``(code, has_explicit_prefix, in_dn_col)``.

    Priority:
      1. Explicit ``图号/代号`` prefixed matches (never filtered by material-grade heuristic).
      2. Non-material/non-standard tokens; if multiple remain and at least one sits in the
         standard right-hand drawing-number column, prefer the right-hand column matches.
    """
    items = list(entries)
    if not items:
        return []
    prefixed = sorted({code for code, is_pref, _ in items if is_pref})
    if prefixed:
        return prefixed
    filtered = [(code, in_col) for code, _, in_col in items if not is_standard_material_or_code(code)]
    if not filtered:
        return sorted({code for code, _, _ in items})
    all_codes = sorted({code for code, _ in filtered})
    if len(all_codes) == 1:
        return all_codes
    in_col_codes = sorted({code for code, in_col in filtered if in_col})
    return in_col_codes if in_col_codes else all_codes


_PDF_PT_TO_MM = 25.4 / 72.0
_DASH_RE = re.compile(r"\[([^\]]*)\]\s*([+-]?\d+(?:\.\d+)?)?")


def probe_coverage(profile, findings, entities, roles, layer_table=None):
    """Specialized probes must carry uncertainty through their CLI exit codes."""
    if profile.is_partial:
        findings.append(f"PARTIAL_AUTO_PROFILE: confidence={profile.confidence:.2f}; supply --map")
    usable = [e for e in entities if isinstance(e, dict) and isinstance(e.get("tags"), (list, tuple))
              and all(isinstance(pair, (list, tuple)) and len(pair) == 2 for pair in e["tags"])]
    missing = profile.unaudited_roles(usable, roles=roles, layer_table=layer_table)
    return {"profile_status": profile.profile_status, "confidence": profile.confidence,
            "unaudited_roles": missing}


def pdf_has_ocg_layers(page) -> bool:
    """Return True if a PyMuPDF page carries OCG layer tags on its vector drawings."""
    for path in pdf_paths(page):
        if path.get("layer"):
            return True
    return False


def _vector_mode(paths):
    layers = {bool(p.get("layer")) for p in paths if p.get("type") in ("s", "fs")}
    if len(layers) == 2:
        return "mixed_ocg"
    return "ocg_layers" if True in layers else "stroke_style_fallback"


def pdf_inspect_mode(page) -> str:
    return _vector_mode(pdf_paths(page))


def pdf_uses_layer_mapping(path, profile):
    """Unknown tags stay on the exact lookup path and match no role."""
    layer = path.get("layer")
    return bool(layer) and layer not in profile.pdf_style_layers


def pdf_vectors(page, profile, *, unknown_indices=None):
    paths = pdf_paths(page)
    mode = _vector_mode(paths)
    bands = (None if mode == "ocg_layers" and not profile.pdf_style_layers
             else pdf_stroke_width_bands(page, profile, paths=paths))
    unmatched = 0
    for index, p in enumerate(paths):
        if p.get("type") not in ("s", "fs"):
            continue
        if pdf_uses_layer_mapping(p, profile):
            matched = profile.roles_of(p["layer"])
        else:
            matched = any(pdf_path_matches_role(p, profile, role, has_ocg=False, stroke_bands=bands)
                          for role in ("contour", "hidden", "thin"))
        if not matched:
            unmatched += 1
            if unknown_indices is not None:
                unknown_indices.append(index)
    return paths, mode, bands, unmatched


def pdf_parse_dash_array(dashes: str | None) -> tuple[list[float], float] | None:
    """Parse PyMuPDF ``path['dashes']`` into ``(pattern_pt, phase_pt)``; None if continuous."""
    if not dashes:
        return None
    s = str(dashes).strip()
    if not s or s.replace(" ", "") in ("[]0", "[]"):
        return None
    m = _DASH_RE.match(s)
    if not m:
        return None
    nums = [float(tok) for tok in m.group(1).split() if tok.strip()]
    if not nums or all(v <= 0.0 for v in nums):
        return None
    if len(nums) % 2 == 1:
        nums = nums + nums
    phase = float(m.group(2)) if m.group(2) is not None else 0.0
    return nums, phase


def pdf_expand_dashed_segment(
    p0_mm: tuple[float, float],
    p1_mm: tuple[float, float],
    pattern_pt: list[float],
    phase_pt: float = 0.0,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Expand a single dashed PDF vector segment into its printed on-dash sub-segments (mm)."""
    dx, dy = p1_mm[0] - p0_mm[0], p1_mm[1] - p0_mm[1]
    total_len = math.hypot(dx, dy)
    if total_len <= 1e-6:
        return []
    pat_mm = [max(1e-4, v * _PDF_PT_TO_MM) for v in pattern_pt]
    cycle = sum(pat_mm)
    if cycle <= 1e-6:
        return [(p0_mm, p1_mm)]
    ux, uy = dx / total_len, dy / total_len
    phase_mm = (phase_pt * _PDF_PT_TO_MM) % cycle
    # Advance into pattern by phase_mm
    idx = 0
    rem = phase_mm
    while rem >= pat_mm[idx]:
        rem -= pat_mm[idx]
        idx = (idx + 1) % len(pat_mm)
    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    pos = 0.0
    first_rem = pat_mm[idx] - rem
    while pos < total_len - 1e-6:
        step = min(first_rem, total_len - pos)
        if idx % 2 == 0 and step > 1e-4:
            a = (p0_mm[0] + ux * pos, p0_mm[1] + uy * pos)
            b = (p0_mm[0] + ux * (pos + step), p0_mm[1] + uy * (pos + step))
            segs.append((a, b))
        pos += step
        idx = (idx + 1) % len(pat_mm)
        first_rem = pat_mm[idx]
        if len(segs) > 4096:
            break
    return segs


def pdf_stroke_width_bands(
    page,
    profile: DrawingProfile,
    *, paths=None,
) -> dict[str, tuple[float, float]]:
    """Estimate ``contour`` and ``thin`` stroke-width bands (mm) for stroke-based fallback."""
    c_lo, c_hi = profile.pdf_contour_width_mm
    hist: Counter[float] = Counter()
    for path in (pdf_paths(page) if paths is None else paths):
        if pdf_uses_layer_mapping(path, profile) or path.get("type") not in ("s", "fs"):
            continue
        col = path.get("color")
        if not col or max(col) > 0.6 or (path.get("stroke_opacity") or 0.0) <= 0.0:
            continue
        w = path.get("width")
        if w is None or w <= 0.0:
            continue
        w_mm = w * _PDF_PT_TO_MM
        if 0.08 <= w_mm <= 1.2:
            hist[round(w_mm / 0.02) * 0.02] += 1
    # Merge adjacent histogram bins (within 0.04 mm) into clusters
    clusters: list[tuple[float, int]] = []
    for w_bin, cnt in sorted(hist.items()):
        if clusters and abs(w_bin - clusters[-1][0]) <= 0.05:
            prev_w, prev_c = clusters[-1]
            clusters[-1] = ((prev_w * prev_c + w_bin * cnt) / (prev_c + cnt), prev_c + cnt)
        else:
            clusters.append((w_bin, cnt))
    prominent = [w for w, cnt in clusters if cnt >= 2]
    if len(prominent) >= 2:
        w_thin, w_thick = prominent[0], prominent[-1]
        if w_thick >= 0.30 and w_thick / max(w_thin, 0.05) >= 1.45:
            c_lo = max(0.28, w_thick * 0.85)
            c_hi = w_thick * 1.15
            t_lo = max(0.05, w_thin * 0.65)
            t_hi = min(c_lo - 0.02, w_thin * 1.35)
            return {"contour": (c_lo, c_hi), "thin": (t_lo, max(t_lo + 0.02, t_hi))}
    t_hi = min(0.32, max(0.20, c_lo - 0.03))
    return {"contour": (c_lo, c_hi), "thin": (0.05, t_hi)}


def pdf_path_matches_role(
    path: dict[str, Any],
    profile: DrawingProfile,
    role: str,
    *,
    has_ocg: bool = True,
    stroke_bands: dict[str, tuple[float, float]] | None = None,
) -> bool:
    """Check whether a PyMuPDF vector path belongs to a semantic role.

    Mapped tags use exact lookup. ByEntity and untagged paths use
    stroke width and dash patterns, even on a partially tagged page.
    """
    layer = path.get("layer") or ""
    if pdf_uses_layer_mapping(path, profile):
        return profile.layer_has_role(layer, role)
    if layer and (layer, role) not in profile.pdf_style_roles:
        return False
    if path.get("type") not in ("s", "fs"):
        return False
    col = path.get("color")
    if not col or max(col) > 0.6 or (path.get("stroke_opacity") or 0.0) <= 0.0:
        return False
    w_raw = path.get("width")
    if w_raw is None or w_raw <= 0.0:
        return False
    w_mm = float(w_raw) * _PDF_PT_TO_MM
    dash_info = pdf_parse_dash_array(path.get("dashes"))
    if stroke_bands is not None:
        c_lo, c_hi = stroke_bands["contour"]
        t_lo, t_hi = stroke_bands["thin"]
    else:
        c_lo, c_hi = profile.pdf_contour_width_mm
        t_lo, t_hi = (0.05, min(0.32, max(0.20, c_lo - 0.03)))

    if role == "contour":
        return dash_info is None and (c_lo <= w_mm <= c_hi)
    if role == "hidden":
        if not (t_lo <= w_mm <= t_hi):
            return False
        if dash_info is not None:
            return True
        # AutoCAD-tessellated HIDDEN2 paths are short straight segments (typically 1..4.5 mm)
        items = path.get("items") or ()
        if not items:
            return False
        line_lens = [
            math.hypot(it[2].x - it[1].x, it[2].y - it[1].y) * _PDF_PT_TO_MM
            for it in items if it[0] == "l"
        ]
        return bool(line_lens) and len(line_lens) == len(items) and max(line_lens) <= 5.5
    if role in ("hatch", "thin"):
        return dash_info is None and (t_lo <= w_mm <= t_hi)
    return False


# ---------------------------------------------------------------------------
# Lightweight Normalized Sheet IR & Unified Text-vs-Geometry Collision Engine
# ---------------------------------------------------------------------------

def clean_mtext_label(tags) -> str:
    text = "".join(v for k, v in tags if k in (3, 1))
    text = re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m[1], 16)), text)
    text = re.sub(r"\\[WTQHAFCf][^;]*;", "", text)
    text = re.sub(r"%%[cC]", "Ø", text)
    text = re.sub(r"%%[dD]", "°", text)
    text = re.sub(r"%%[pP]", "±", text)
    return text.replace("{", "").replace("}", "").strip()


def _safe_int(raw: Any, default: int | None = None) -> int | None:
    if raw is None or isinstance(raw, bool):
        return default
    try:
        return int(float(str(raw).strip()))
    except (ValueError, TypeError):
        return default


def _safe_float(raw: Any, default: float | None = None) -> float | None:
    if raw is None or isinstance(raw, bool):
        return default
    try:
        val = float(str(raw).strip())
    except (ValueError, TypeError):
        return default
    return val if math.isfinite(val) else default


def text_envelope(tags, *, kind: str = "MTEXT"):
    """Estimate a paper-mm Polygon bounding box for DXF MTEXT or TEXT (calibrated to GB SHX)."""
    from shapely import affinity
    from shapely.geometry import box

    txt = clean_mtext_label(tags)
    if not txt:
        return None
    h = _safe_float(get_tag(tags, 40, ""))
    if h is None or h <= 0.0:
        return None

    def _xy(k: int = 10) -> tuple[float, float] | None:
        fx = _safe_float(get_tag(tags, k))
        fy = _safe_float(get_tag(tags, k + 10))
        return (fx, fy) if (fx is not None and fy is not None) else None

    rows = txt.split("\\P")

    def _row_width(row: str) -> float:
        def plain(s: str) -> float:
            # Calibrated to AutoCAD gbenor.shx (WidthFactor=0.70) + gbcbig.shx printed ink.
            total_w = 0.0
            for ch in s:
                if ch in ".:,;。，“”":
                    total_w += 0.22
                elif ch.isspace():
                    total_w += 0.30
                elif ch == "1":
                    total_w += 0.36
                elif ch in "023456789":
                    total_w += 0.47
                elif ch in "×∅Ø⌀Φφ±°":
                    total_w += 0.54
                elif ord(ch) > 255:
                    total_w += 0.54
                else:
                    total_w += 0.43
            return total_w

        total = 0.0
        end = 0
        for m in re.finditer(r"\\S([^;]*);", row):
            parts = [s.strip() for s in re.split(r"[\^/#]", m[1])]
            total += plain(row[end : m.start()]) + 0.714 * max((plain(p) for p in parts), default=0.0)
            end = m.end()
        return total + plain(row[end:])

    w = max(max(_row_width(r) for r in rows) * h, 0.3 * h)
    height = h * ((1.52 if "\\S" in txt else 1.0) + 1.55 * (len(rows) - 1))

    if kind == "TEXT":
        halign = _safe_int(get_tag(tags, 72, "0"), 0)
        valign = _safe_int(get_tag(tags, 73, "0"), 0)
        if halign is None or valign is None:
            return None
        p10 = _xy(10)
        p11 = _xy(11)
        if halign in (3, 5) and p10 is not None and p11 is not None:
            # Aligned / Fit: baseline spans from p10 to p11
            x, y = p10
            span = math.hypot(p11[0] - p10[0], p11[1] - p10[1])
            if span > 1e-6:
                w = span
                angle = math.degrees(math.atan2(p11[1] - p10[1], p11[0] - p10[0]))
            else:
                angle = _safe_float(get_tag(tags, 50, "0"), 0.0) or 0.0
            left = x
            low = y
        else:
            pt = p11 if (halign or valign) and p11 is not None else p10
            if pt is None:
                return None
            x, y = pt
            # Horizontal: 0=left, 1=center, 2=right, 4=middle
            if halign in (1, 4):
                left = x - w * 0.5
            elif halign == 2:
                left = x - w
            else:
                left = x
            # Vertical: 0/1=bottom/baseline, 2=middle, 3=top
            if valign == 2 or halign == 4:
                low = y - height * 0.5
            elif valign == 3:
                low = y - height
            else:
                low = y
            angle = _safe_float(get_tag(tags, 50, "0"), 0.0)
            if angle is None:
                return None
    else:
        pt = _xy(10)
        if pt is None:
            return None
        x, y = pt
        pos_raw = _safe_int(get_tag(tags, 71, "5"), None)
        if pos_raw is None or not (1 <= pos_raw <= 9):
            return None
        pos = pos_raw - 1
        left = x - (pos % 3) * w * 0.5
        low = y - (2 - pos // 3) * height * 0.5
        dpt = _xy(11)
        if dpt is not None and (abs(dpt[0]) > 1e-12 or abs(dpt[1]) > 1e-12):
            angle = math.degrees(math.atan2(dpt[1], dpt[0]))
        else:
            angle = _safe_float(get_tag(tags, 50, "0"), 0.0)
            if angle is None:
                return None

    shape = box(left, low, left + w, low + height)
    return affinity.rotate(shape, angle, origin=(x, y)) if abs(angle) > 1e-9 else shape


def entity_curve(kind: str, tags, *, strict: bool = False):
    """Convert a DXF LINE/LWPOLYLINE/CIRCLE/ARC/SPLINE entity to a Shapely LineString.

    When ``strict=True``, invalid arc radius/sweep/sampling budget raises ``ValueError``
    (matching ``sheet_scan.curve`` contract); when ``strict=False``, returns ``None``.
    """
    from shapely.geometry import LineString

    def _xy(k: int = 10) -> tuple[float, float] | None:
        fx = _safe_float(get_tag(tags, k))
        fy = _safe_float(get_tag(tags, k + 10))
        return (fx, fy) if (fx is not None and fy is not None) else None

    if kind == "LINE":
        p0, p1 = _xy(10), _xy(11)
        if p0 is None or p1 is None:
            return None
        if not strict and p0 == p1:
            return None
        return LineString([p0, p1])
    if kind == "LWPOLYLINE":
        for k, v in tags:
            if k == 42:
                bv = _safe_float(v)
                if bv is None or abs(bv) > 1e-9:
                    return None
        xs = [_safe_float(v) for k, v in tags if k == 10]
        ys = [_safe_float(v) for k, v in tags if k == 20]
        if len(xs) != len(ys) or len(xs) < 2 or any(v is None for v in xs + ys):
            return None
        pts = list(zip(xs, ys))
        flg = _safe_int(get_tag(tags, 70, "0"), 0) or 0
        if flg & 1 and pts[-1] != pts[0]:
            pts.append(pts[0])
        g = LineString(pts)
        return g if (strict or g.length > 0) else None
    if kind == "SPLINE":
        try:
            from scipy.interpolate import BSpline
            import numpy as np
        except ImportError:
            return None
        d = _safe_int(get_tag(tags, 71), None)
        knots_raw = [_safe_float(v) for k, v in tags if k == 40]
        xs = [_safe_float(v) for k, v in tags if k == 10]
        ys = [_safe_float(v) for k, v in tags if k == 20]
        if (
            d is None
            or not (1 <= d <= 5)
            or len(xs) != len(ys)
            or any(v is None for v in knots_raw + xs + ys)
            or len(knots_raw) != len(xs) + d + 1
            or any(k == 41 for k, _ in tags)
            or len(xs) > 4096
        ):
            return None
        try:
            pts = list(zip(xs, ys))
            spline = BSpline(knots_raw, pts, d, extrapolate=False)
            q = np.unique(knots_raw[d:-d])
            if len(q) < 2:
                return None
            param = np.unique(np.concatenate([np.linspace(a, b, 17) for a, b in zip(q, q[1:])]))
            g = LineString(spline(param))
            return g if (strict or g.length > 0) else None
        except (ValueError, RuntimeError):
            return None
    if kind in ("CIRCLE", "ARC"):
        c = _xy(10)
        r = _safe_float(get_tag(tags, 40))
        if c is None or r is None or r <= 0.0:
            if strict:
                raise ValueError("invalid arc radius")
            return None
        if kind == "CIRCLE":
            a, b = 0.0, 360.0
        else:
            a = _safe_float(get_tag(tags, 50))
            b = _safe_float(get_tag(tags, 51))
            if a is None or b is None:
                if strict:
                    raise ValueError("invalid arc sweep")
                return None
            if b <= a:
                b += 360.0
        if not (0.0 < b - a <= 360.0):
            if strict:
                raise ValueError("invalid arc sweep")
            return None
        n = max(8, math.ceil(math.radians(b - a) * math.sqrt(r / 0.08)))
        if n > 20000:
            if strict:
                raise ValueError("curve sampling budget")
            return None
        cx, cy = c
        return LineString(
            [
                (cx + r * math.cos(p), cy + r * math.sin(p))
                for i in range(n + 1)
                for p in (math.radians(a + (b - a) * i / n),)
            ]
        )
    return None


@dataclass(frozen=True)
class NormalizedSheet:
    profile: DrawingProfile
    role_counts: dict[str, int]
    unaudited_roles: list[str]
    visible_count: int
    space_mode: str = "model_1to1"
    coord_scale: float = 1.0


def normalize_sheet(
    entities: Iterable[dict[str, Any]],
    profile: DrawingProfile,
    *,
    mode: str = "part",
    layer_table: dict[str, dict[str, Any]] | None = None,
) -> NormalizedSheet:
    counts: Counter[str] = Counter()
    vis = 0
    ent_list = list(entities)
    for e in ent_list:
        tags = e.get("tags", ())
        if _flag_nonzero(tags, 60) or _flag_nonzero(tags, 67):
            continue
        vis += 1
        for role in profile.entity_roles(e, layer_table=layer_table):
            counts[role] += 1
    un = profile.unaudited_roles(ent_list, mode=mode, layer_table=layer_table)
    return NormalizedSheet(
        profile=profile,
        role_counts={r: counts[r] for r in ROLES if counts[r]},
        unaudited_roles=un,
        visible_count=vis,
    )


def extract_text_geometry_collisions(
    entities: Iterable[dict[str, Any]],
    definitions: dict[str, list[dict[str, Any]]] | None,
    profile: DrawingProfile,
    *,
    obstacle_roles: tuple[str, ...] = ("contour", "hidden"),
    exclude_zones: Iterable[tuple[float, float, float, float]] = (),
    inset: float = 0.15,
    only_dim_handles: set[str] | None = None,
    layer_table: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Detect DXF text/dimension-text boxes intersected by contour or hidden geometry.

    Shared by ``audit_gb_drawing.py`` and ``direct_diameter.py`` so rotated SHX dimension
    text (which AutoCAD PDF export may omit from PDF text/annot metadata) is reliably
    checked against thick lines, arcs, circles, polylines, splines, simple INSERT views,
    and hidden walls.
    """
    from shapely import STRtree, affinity
    from shapely.geometry import box as sbox

    excl = [sbox(*z) for z in exclude_zones if z[0] < z[2] and z[1] < z[3]]
    defs = definitions or {}

    obstacles: list[tuple[str, str, str, str, Any]] = []  # (handle, layer, role, kind, geom)
    text_items: list[tuple[str, str, str, Any, Any]] = []  # (handle, label, source_kind, raw_poly, shrunk_poly)

    def _shrink(poly):
        s = poly.buffer(-inset) if inset > 0.0 else poly
        return poly if (s.is_empty or not s.is_valid or s.area <= 0.0) else s

    def _is_excluded(poly) -> bool:
        return any(z.covers(poly) or z.contains(poly.representative_point()) for z in excl)

    def _match_obs_role(ent: dict[str, Any]) -> str | None:
        for r in obstacle_roles:
            if profile.entity_has_role(ent, r, layer_table=layer_table):
                return r
        return None

    for e in entities:
        tags = e.get("tags", ())
        if _flag_nonzero(tags, 60) or _flag_nonzero(tags, 67):
            continue
        kind = e.get("kind", "")
        ly = get_tag(tags, 8, "")
        h = str(get_tag(tags, 5, "") or "")

        matched_role = _match_obs_role(e)
        if matched_role is not None and kind in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC", "SPLINE"):
            geom = entity_curve(kind, tags)
            if geom is not None and geom.is_valid and not geom.is_empty:
                obstacles.append((h, ly, matched_role, kind, geom))
            continue

        if matched_role is not None and kind == "INSERT":
            bname = get_tag(tags, 2, "")
            parts = defs.get(bname, ())
            rot = _safe_float(get_tag(tags, 50, "0"), 0.0) or 0.0
            sx = _safe_float(get_tag(tags, 41, "1"), 1.0)
            sy = _safe_float(get_tag(tags, 42, "1"), 1.0)
            dx = _safe_float(get_tag(tags, 10, "0"), 0.0)
            dy = _safe_float(get_tag(tags, 20, "0"), 0.0)
            if parts and None not in (sx, sy, dx, dy) and abs(sx) > 1e-9 and abs(sy) > 1e-9:
                for pi, part in enumerate(parts):
                    ptags = part.get("tags", ())
                    if _flag_nonzero(ptags, 60):
                        continue
                    pkind = part.get("kind", "")
                    if pkind not in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC", "SPLINE"):
                        continue
                    ply = get_tag(ptags, 8, "0")
                    eff_role = matched_role if ply == "0" else (_match_obs_role(part) or matched_role)
                    geom = entity_curve(pkind, ptags)
                    if geom is None or not geom.is_valid or geom.is_empty:
                        continue
                    geom = affinity.scale(geom, sx, sy, origin=(0.0, 0.0))
                    if abs(rot) > 1e-9:
                        geom = affinity.rotate(geom, rot, origin=(0.0, 0.0))
                    geom = affinity.translate(geom, dx, dy)
                    ph = f"{h}/{get_tag(ptags, 5, pi)}"
                    obstacles.append((ph, ly if ply == "0" else ply, eff_role, pkind, geom))
            continue

        if kind == "DIMENSION":
            if only_dim_handles is not None and h not in only_dim_handles:
                continue
            bname = get_tag(tags, 2, "")
            for part in defs.get(bname, ()):
                if part.get("kind") == "MTEXT" and not _flag_nonzero(part.get("tags", ()), 60):
                    ptags = part["tags"]
                    poly = text_envelope(ptags, kind="MTEXT")
                    if poly is None or not poly.is_valid or poly.is_empty or _is_excluded(poly):
                        continue
                    lbl = clean_mtext_label(ptags)
                    if not lbl:
                        continue
                    ph = f"{h}/{get_tag(ptags, 5, '')}"
                    text_items.append((ph, lbl, "DIMENSION_MTEXT", poly, _shrink(poly)))
            continue

        if only_dim_handles is not None:
            continue

        if kind in ("MTEXT", "TEXT") and not profile.is_frame_layer(ly):
            # Only audit numeric/annotation text (avoid prose notes that are already excluded)
            lbl = clean_mtext_label(tags)
            if not lbl:
                continue
            if not (any(ch.isdigit() for ch in lbl) or (len(lbl) == 1 and lbl in "ABCDEFGH")):
                continue
            poly = text_envelope(tags, kind=kind)
            if poly is None or not poly.is_valid or poly.is_empty or _is_excluded(poly):
                continue
            text_items.append((h, lbl, kind, poly, _shrink(poly)))

    if not text_items or not obstacles:
        return []

    t_shrunk = [t[4] for t in text_items]
    tree = STRtree(t_shrunk)
    obs_geoms = [o[4] for o in obstacles]
    hits: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for oi, ti in zip(*tree.query(obs_geoms, predicate="intersects").tolist()):
        obs_h, obs_ly, obs_role, obs_kind, obs_geom = obstacles[oi]
        t_h, t_lbl, t_src, t_poly, t_in = text_items[ti]
        if not obs_geom.relate_pattern(t_in, "1********"):
            continue
        key = (t_h, obs_h or f"{obs_ly}:{oi}")
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        inter = obs_geom.intersection(t_in)
        pt = inter.representative_point() if not inter.is_empty else t_poly.representative_point()
        hits.append(
            {
                "text_handle": t_h,
                "text": t_lbl,
                "text_source": t_src,
                "text_bounds": [round(v, 2) for v in t_poly.bounds],
                "obstacle_handle": obs_h,
                "obstacle_layer": obs_ly,
                "obstacle_role": obs_role,
                "obstacle_kind": obs_kind,
                "xy_mm": [round(pt.x, 2), round(pt.y, 2)],
            }
        )
    return hits
