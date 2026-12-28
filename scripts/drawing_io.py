"""Shared read-only DXF records and explicitly scoped PDF handles. No path cache."""

from contextlib import contextmanager
from pathlib import Path
import fitz
from io import BytesIO
import math
import re


@contextmanager
def open_pdf(path, document=None):
    if document is None:
        with fitz.open(str(path)) as doc:
            # Bind the requested source on the initial open. Memory streams have no filesystem name.
            if doc.name and Path(doc.name).resolve() != Path(path).resolve():
                raise ValueError("wrong PDF source")
            doc._drawing_source = Path(path).resolve()
            yield doc
        return
    if document.is_closed or getattr(document, "_drawing_source", None) != Path(path).resolve():
        raise ValueError("wrong PDF identity")
    yield document


def pdf_paths(page):
    """Cache read-only paths only for an explicitly owned review document."""
    cache = getattr(getattr(page, "parent", None), "_drawing_paths", None)
    if cache is None:
        return page.get_drawings()
    if page.number not in cache:
        cache[page.number] = page.get_drawings()
    return cache[page.number]


def iter_pairs(path: Path | str, *, content=None):
    """Read text DXF without resynchronizing damaged records or guessing units."""
    with (Path(path).open("rb") if content is None else BytesIO(content)) as f:
        # Old exports may carry long 999 comments before HEADER.
        header = bytearray()
        while True:
            code = f.readline()
            if not code:
                break
            value = f.readline()
            if code.strip() == b"999":
                continue
            header.extend(code + value)
            if code.strip() == b"0" and value.strip() in (b"ENDSEC", b"EOF"):
                break
            if len(header) > 1_048_576:
                break
        f.seek(0)
        legacy = re.search(rb"\$ACADVER\s+1\s+AC(\d+)", header, re.I)
        cp = re.search(rb"\$DWGCODEPAGE\s+3\s+ANSI_(\d+)", header, re.I)
        encoding = "utf-8"
        if legacy and int(legacy[1]) < 1021 and cp:
            encoding = "cp" + cp[1].decode("ascii")
            try:
                b"test".decode(encoding)
            except LookupError as exc:
                raise ValueError("unsupported DXF code page") from exc
        line = 0
        unit_pending = False
        units = None
        seen = set()
        kind = ""
        section = False
        ended = False
        while True:
            c = f.readline()
            if not c:
                break
            line += 2
            if ended and not c.strip():
                continue
            c = c.decode("utf-8-sig" if line == 2 else "ascii")
            v = f.readline().decode(encoding)
            if not v or not c.strip().isdigit() or ended:
                raise ValueError(f"invalid DXF pair at line {line - 1}")
            k, v = int(c), v.rstrip("\r\n")
            if k == 999:
                yield k, v
                continue
            if unit_pending:
                if k != 70 or units is not None or int(v) not in (0, 4):
                    raise ValueError(f"ambiguous or non-mm $INSUNITS at line {line}")
                units = int(v)
            unit_pending = k == 9 and v.strip() == "$INSUNITS"
            if k == 0:
                seen.clear()
                kind = v
                if v == "SECTION":
                    if section:
                        raise ValueError(f"nested DXF section at line {line}")
                    section = True
                elif v == "ENDSEC":
                    section = False
                elif v == "EOF":
                    ended = True
            # Only single-valued geometry fields. Polyline vertices, MTEXT
            # fragments, reactors and dimension style XDATA legitimately repeat.
            elif kind in ("LINE", "CIRCLE", "ARC", "DIMENSION", "INSERT", "LAYER"):
                if k in (5, 8, 10, 20, 60, 62, 67, 370) or (
                    kind == "DIMENSION" and k in (1, 2, 3, 13, 14, 15, 23, 24, 25, 42, 70)
                ) or (kind == "LAYER" and k in (2, 70, 290)) or (
                    kind in ("CIRCLE", "ARC") and k == 40
                ) or (kind == "LINE" and k in (11, 21)):
                    if k in seen:
                        raise ValueError(f"duplicate {kind} group {k} at line {line}")
                    seen.add(k)
            yield k, v
        if not ended:
            raise ValueError("truncated DXF: missing EOF")
        if section or unit_pending or not line:
            raise ValueError("incomplete DXF section or header")


def get_tag(tags, code, default=None):
    for c, v in tags:
        if c == code:
            return v
    return default


def _parse(pairs):
    tables = {"LAYER": [], "STYLE": [], "DIMSTYLE": [], "BLOCK_RECORD": []}
    entities = []
    section = None
    cur_table = None
    cur_obj = None
    for code, val in pairs:
        if code == 0 and val == "SECTION":
            section = "PENDING"
            continue
        if section == "PENDING" and code == 2:
            section = val
            continue
        if code == 0 and val == "ENDSEC":
            if section == "TABLES" and cur_table in tables and cur_obj:
                tables[cur_table].append(cur_obj)
            elif section == "ENTITIES" and cur_obj:
                entities.append(cur_obj)
            section = None
            cur_table = None
            cur_obj = None
            continue
        if section == "TABLES":
            if code == 0 and val == "TABLE":
                cur_table = "PENDING"
                cur_obj = None
            elif cur_table == "PENDING" and code == 2:
                cur_table = val
            elif code == 0 and val == "ENDTAB":
                if cur_table in tables and cur_obj:
                    tables[cur_table].append(cur_obj)
                cur_table = None
                cur_obj = None
            elif cur_table in tables:
                if code == 0:
                    if cur_obj:
                        tables[cur_table].append(cur_obj)
                    cur_obj = {"kind": val, "tags": []}
                elif cur_obj is not None:
                    cur_obj["tags"].append((code, val))
        elif section == "ENTITIES":
            if code == 0:
                if cur_obj:
                    entities.append(cur_obj)
                cur_obj = {"kind": val, "tags": []}
            elif cur_obj is not None:
                cur_obj["tags"].append((code, val))
    return tables, entities


class _BlockCollector:
    """Parse the DXF BLOCKS section incrementally using one shared recognition rule."""

    def __init__(self):
        self.parts = {}
        self.bases = {}
        self._base = {}
        self._pending_section = False
        self._in_blocks = False
        self._seen_blocks = False
        self._state = None  # "idle", "header", "entity", "after_endblk"
        self._name = None
        self._part = None

    def feed(self, k, v):
        if self._in_blocks:
            if k == 999:  # DXF comment, including between BLOCK records.
                return
            self._feed_blocks(k, v)
            return
        if self._pending_section:
            if k == 2 and v == "BLOCKS":
                if self._seen_blocks:
                    raise ValueError("duplicate BLOCKS section")
                self._pending_section = False
                self._in_blocks = True
                self._seen_blocks = True
                self._state = "idle"
                return
            self._pending_section = k == 0 and v == "SECTION"
            return
        if k == 0 and v == "SECTION":
            self._pending_section = True

    def _feed_blocks(self, k, v):
        if k == 0:
            if self._state == "header" and self._name is not None:
                self.bases[self._name] = (self._base.get(10, 0.), self._base.get(20, 0.))
            self._base = {}
            if v == "ENDSEC":
                if self._state in ("header", "entity"):
                    raise ValueError("malformed BLOCKS section: unclosed BLOCK")
                self._in_blocks = False
                self._state = None
                return
            if v in ("SECTION", "EOF", "TABLE", "ENDTAB"):
                raise ValueError(f"malformed BLOCKS section: unexpected {v}")
            if v == "BLOCK":
                if self._state in ("header", "entity"):
                    raise ValueError("malformed BLOCKS section: unclosed BLOCK")
                self._state = "header"
                self._name = None
                self._part = None
                return
            if v == "ENDBLK":
                if self._state not in ("header", "entity"):
                    raise ValueError("malformed BLOCKS section: unexpected ENDBLK")
                if self._name is None:
                    raise ValueError("malformed BLOCKS section: unnamed BLOCK")
                if self._part is not None:
                    self.parts[self._name].append(self._part)
                self._name = None
                self._part = None
                self._state = "after_endblk"
                return
            if self._state == "header":
                if self._name is None:
                    raise ValueError("malformed BLOCKS section: entity before block name")
                self._part = {"kind": v, "tags": []}
                self._state = "entity"
                return
            if self._state == "entity":
                self.parts[self._name].append(self._part)
                self._part = {"kind": v, "tags": []}
                return
            raise ValueError("malformed BLOCKS section: entity outside BLOCK")

        if self._state == "header":
            if k in (10,20):
                if k in self._base or not math.isfinite(float(v)):
                    raise ValueError("ambiguous or invalid block base")
                self._base[k] = float(v)
            if k == 70 and int(v) & 12:
                raise ValueError(f"UNRESOLVED_XREF: {self._name or 'BLOCK'}")
            if k == 2:
                if self._name is None:
                    if not v:
                        raise ValueError("malformed BLOCKS section: empty block name")
                    if v in self.parts:
                        raise ValueError("duplicate block name")
                    self._name = v
                    self.parts[v] = []
                elif v != self._name:
                    raise ValueError("malformed BLOCKS section: conflicting block name")
        elif self._state == "entity":
            self._part["tags"].append((k, v))
        elif self._state == "after_endblk":
            pass
        else:
            raise ValueError("malformed BLOCKS section: stray tag outside BLOCK")

    def finish(self):
        if self._in_blocks:
            raise ValueError("malformed BLOCKS section: missing ENDSEC")
        return self.parts


def _blocks(pairs):
    """Read graphics, not BLOCK_RECORD. Never execute a drawing or a linked application."""
    collector = _BlockCollector()
    for k, v in pairs:
        collector.feed(k, v)
    return collector.finish()


def parse_dxf(path):
    return _parse(iter_pairs(path))


def blocks(path):
    return _blocks(iter_pairs(path))


def read_sheet(path, *, content=None):
    # Keep one file traversal, feeding the shared block collector alongside _parse.
    collector = _BlockCollector()

    def records():
        pairs = iter_pairs(path) if content is None else iter_pairs(path, content=content)
        for k, v in pairs:
            collector.feed(k, v)
            yield k, v

    parsed = _parse(records())
    return parsed, collector.finish(), collector.bases


def with_blocks(path):
    return read_sheet(path)[:2]
