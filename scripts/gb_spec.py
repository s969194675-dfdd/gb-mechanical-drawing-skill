"""Shared drafting symbols, line conventions and paper dimensions. No CAD imports."""
from types import MappingProxyType

GB_DIAM = "{\\fgdt;n}"   # True round ISO/GB/T 4458.4 diameter symbol (⌀) via gdt TTF (for TTF_FANGSONG mode)
GB_CBORE = "{\\fgdt;v}"  # GB/T 16675.2-2012 cylindrical counterbore / spotface symbol (⌴)
GB_CSINK = "{\\fgdt;w}"  # GB/T 16675.2-2012 conical countersink symbol (⌵)
GB_DEPTH = "{\\fgdt;x}"  # GB/T 16675.2-2012 depth symbol (↧)

# Standard GB/T 4457.4 layer schema (lineweights in 1/100 mm; strictly 2:1 = 50 / 25)
LAYERS = [
    ("01_粗实线_轮廓", "Continuous", 50, 7),
    ("02_细实线_一般", "Continuous", 25, 7),
    ("03_细虚线_不可见", "HIDDEN2", 25, 7),
    ("04_细点画线_中心", "CENTER2", 25, 7),
    ("05_细双点画线_假想", "PHANTOM2", 25, 7),
    ("06_剖面线", "Continuous", 25, 7),
    ("07_尺寸标注", "Continuous", 25, 7),
    ("08_几何公差与基准", "Continuous", 25, 7),
    ("09_表面结构", "Continuous", 25, 7),
    ("10_文字与技术要求", "Continuous", 25, 7),
    ("11_图框与标题栏_粗", "Continuous", 50, 7),
    ("12_图框与标题栏_细", "Continuous", 25, 7),
    ("13_装配序号", "Continuous", 25, 7),
]

PAPER_SPECS = {
    "A4": {
        "w": 297.0,
        "h": 210.0,
        "a": 25.0,
        "c": 5.0,
        "media": "ISO_full_bleed_A4_(297.00_x_210.00_MM)",
        "alt_media": "ISO_full_bleed_A4_(210.00_x_297.00_MM)",
        "ltscale": 1.0,
    },
    "A4V": {
        "w": 210.0,
        "h": 297.0,
        "a": 25.0,
        "c": 5.0,
        "media": "ISO_full_bleed_A4_(210.00_x_297.00_MM)",
        "alt_media": "ISO_full_bleed_A4_(297.00_x_210.00_MM)",
        "ltscale": 1.0,
    },
    "A3": {
        "w": 420.0,
        "h": 297.0,
        "a": 25.0,
        "c": 5.0,
        "media": "ISO_full_bleed_A3_(420.00_x_297.00_MM)",
        "alt_media": "ISO_full_bleed_A3_(297.00_x_420.00_MM)",
        "ltscale": 1.0,
    },
    "A2": {
        "w": 594.0,
        "h": 420.0,
        "a": 25.0,
        "c": 10.0,
        "media": "ISO_full_bleed_A2_(594.00_x_420.00_MM)",
        "alt_media": "ISO_full_bleed_A2_(420.00_x_594.00_MM)",
        "ltscale": 1.0,
    },
    "A1": {
        "w": 841.0,
        "h": 594.0,
        "a": 25.0,
        "c": 10.0,
        "media": "ISO_full_bleed_A1_(841.00_x_594.00_MM)",
        "alt_media": "ISO_full_bleed_A1_(594.00_x_841.00_MM)",
        "ltscale": 1.0,
    },
    "A0": {
        "w": 1189.0,
        "h": 841.0,
        "a": 25.0,
        "c": 10.0,
        "media": "ISO_full_bleed_A0_(1189.00_x_841.00_MM)",
        "alt_media": "ISO_full_bleed_A0_(841.00_x_1189.00_MM)",
        "ltscale": 1.0,
    },
}

PAPER_DIMS = MappingProxyType({name: (s["w"], s["h"], s["a"], s["c"])
                               for name, s in PAPER_SPECS.items()})
