"""Shared read-only DXF records and explicitly scoped PDF handles. No path cache."""

from contextlib import contextmanager
from pathlib import Path
import fitz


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


def iter_pairs(path: Path | str):
    with Path(path).open("r", encoding="utf-8-sig", errors="replace") as f:
        while True:
            c = f.readline()
            if not c:
                break
            v = f.readline()
            if not v:
                break
            c = c.strip()
            if not c:
                continue
            try:
                yield int(c), v.rstrip("\r\n")
            except ValueError:
                continue


def get_tag(tags, code, default=None):
    for c, v in tags:
        if c == code:
            return v
    return default


def _parse(pairs):
    tables = {"LAYER": [], "STYLE": [], "DIMSTYLE": []}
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


def with_blocks(path):
    # Keep one file traversal, feeding the shared block collector alongside _parse.
    collector = _BlockCollector()

    def records():
        for k, v in iter_pairs(path):
            collector.feed(k, v)
            yield k, v

    parsed = _parse(records())
    return parsed, collector.finish()
