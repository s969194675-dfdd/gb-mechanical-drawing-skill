"""Validated, drawing-local lettering settings. No font installation or CAD import."""
from dataclasses import dataclass
from pathlib import PureWindowsPath
import re
import json

from _common import require
from gb_spec import GB_DIAM, GB_CBORE, GB_CSINK, GB_DEPTH

SHX = "gbt_shx"
TTF = "ttf_fangsong"
PITCH_OFFSET = {SHX: 2.75, TTF: 3.5727183191}
HEIGHTS = (2.5, 3.5, 5, 7, 10, 14, 20)
ROLE_STYLES = {"notes":"GB_NOTES", "title":"GB_TITLE"}


@dataclass(frozen=True)
class Lettering:
    name: str
    primary: str
    big: str
    family: str
    width: float
    dimension: float | None = None
    note: float = 3.5

    @property
    def diameter(self):
        return "%%c" if self.big else GB_DIAM


BUILTINS = {
    SHX: Lettering(SHX, "gbenor.shx", "gbcbig.shx", "", .70),
    TTF: Lettering(TTF, "simfang.ttf", "", "FangSong", .707),
}


def _file(value, ext):
    require(isinstance(value, str) and re.fullmatch(r"[\w-][\w -]{0,100}\."+ext, value, re.I)
            and not PureWindowsPath(value).is_reserved(), "expected plain font filename")
    return value.lower()


def parse_profile(value):
    """Accept a built-in or a single unambiguous CLI JSON object."""
    if not isinstance(value, str) or not value.lstrip().startswith("{"):
        return value
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "duplicate font field")
        return dict(pairs)
    return json.loads(value, object_pairs_hook=unique)


def resolve(value=SHX):
    """A built-in name or a JSON object. Custom styles never inherit template approval."""
    if isinstance(value, str):
        require(value in BUILTINS, f"Unsupported font_profile '{value}'")
        return BUILTINS[value]
    require(isinstance(value, dict), "expected font profile name or dict")
    keys = set(value)
    require({"primary","width"} <= keys and
            keys <= {"primary","big","family","width","dimension","note"}
            and len(keys & {"big","family"}) == 1, "ambiguous font profile")
    width = value["width"]
    dimension, note = value.get("dimension"), value.get("note", 3.5)
    require(type(width) in (int,float) and .5 <= width <= 1.5, "invalid font width")
    require(("dimension" not in value or dimension in HEIGHTS) and note in HEIGHTS and note >= 3.5,
            "invalid paper height")
    if "big" in value:
        primary = _file(value["primary"], "shx")
        big = _file(value["big"], "shx")
        require(primary != big, "identical SHX files")
        family = ""
    else:
        primary = _file(value["primary"], "ttf")
        family, big = value["family"], ""
        require(isinstance(family,str) and family == family.strip() and
                re.fullmatch(r"[\w -]{1,64}",family), "invalid font family")
    return Lettering("custom",primary,big,family,float(width),dimension,note)


def configure(style, spec):
    """Read back the resolved file, not just the name of the requested style."""
    if spec.big:
        style.FontFile = spec.primary
        style.BigFontFile = spec.big
    else:
        style.SetFont(spec.family, False, False, 134, 49)
    style.Width = spec.width
    style.Height = 0.0
    verify_style(style,spec)


def roles(value):
    if value is None:
        return {}
    require(isinstance(value,dict) and set(value)<=ROLE_STYLES.keys(), "invalid lettering role")
    result = {}
    for role,profile in value.items():
        spec = resolve(profile)
        require(spec.dimension is None, "set dimension height on the main profile")
        require(role!="title" or not isinstance(profile,dict) or "note" not in profile,
                "the title block controls its own heights")
        result[role] = spec
    return result


def verify_document(draw):
    doc = draw.doc
    verify_style(doc.TextStyles.Item("GB_FS"),draw.lettering)
    for role,spec in draw.font_roles.items():
        verify_style(doc.TextStyles.Item(ROLE_STYLES[role]),spec)
    require(doc.GetVariable("DIMTXSTY")=="GB_FS"
            and abs(float(doc.GetVariable("DIMTXT"))-draw.dim_txt)<1e-6,
            "dimension text style or height changed")


def verify_style(style,spec):
    def leaf(field):
        return PureWindowsPath(str(field or "")).name.lower()
    require(leaf(style.FontFile)==spec.primary and leaf(style.BigFontFile)==spec.big
            and abs(float(style.Width)-spec.width)<1e-6 and float(style.Height)==0,
            "CAD font substitution or style mismatch")


def symbols(text, spec):
    out = text.replace("−","-")
    for token in (GB_DIAM, "%%c","%%C",r"\U+2205",r"\U+2300","∅","Ø","Φ","φ","⌀"):
        out = out.replace(token,spec.diameter)
    out = out.replace("⌴",GB_CBORE).replace("⌵",GB_CSINK).replace("↧",GB_DEPTH)
    return out.replace("%%P","±").replace("%%p","±").replace("%%D","°").replace("%%d","°")


def dynamic_override(value, spec):
    """A native diameter already has a dynamic prefix. Keep exactly one."""
    token = spec.diameter
    result = symbols(value,spec).replace(token+"<>","<>")
    require(result.count("<>")==1 and token not in result, "invalid native diameter override")
    return result
