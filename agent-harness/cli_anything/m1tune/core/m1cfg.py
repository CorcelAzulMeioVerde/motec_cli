"""Read, edit and write M1 Tune configuration files (``.m1cfg``).

``File > Export Configuration`` in M1 Tune writes every parameter and table of
the open package as XML; ``File > Import Configuration`` reads it back. This
module is the offline half of that round trip: it parses the file, exposes
typed values, edits them, diffs two files and writes a file that M1 Tune can
import. It never touches packages or the ECU.

Format, as observed in files exported by M1 Tune 1.5 (no public spec)::

    <?xml version="1.0"?>
    <Configuration Locale="..." DefaultLocale="C">
     <Group Name="">
      <Parameter Name="ADR.CAN Bus.Value">
       <Cell Type="enum">
    <![CDATA[CAN Bus 2]]>
       </Cell>
      </Parameter>
      <Table Name="Ignition.Timing.Main">
       <X><Cells Type="f32" Unit="deg/s"><Cell Site="0,0,0">...</Cell>...</Cells></X>
       <Y>...</Y> <Z>...</Z>                     (optional)
       <Body><Cells Type="f32" Unit="deg">...</Cells></Body>
      </Table>
     </Group>
    </Configuration>

* one space of indent per level, CDATA on its own line at column 0, LF
* values are written in the DefaultLocale ("C"): ``f32`` as ``%.17e`` of the
  float32 value, ``s32`` decimal, ``u32`` hex (``0x0448``), ``s32e7`` as
  ``%.17e`` of an integer that is the value times 1e7 (GPS lat/long)
* body cell sites are ``"x,y,z"``; axis sites are ``"i,0,0"``, ``"0,i,0"``,
  ``"0,0,i"``
* some cells carry ``State="4"``; meaning unknown, preserved as is
* units are M1 internal units (engine speed in deg/s, pressure in Pa, ...)

The writer reproduces exported files byte for byte (tested), so a diff
between an export and an edited file contains only the edited values.
Text is decoded as latin-1 to keep every byte; M1 writes the Windows code
page named in ``Locale``.
"""

from __future__ import annotations

import math
import re
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Iterator

ENCODING = "latin-1"
AXES = ("X", "Y", "Z")


class ConfigFormatError(ValueError):
    pass


# ---------------------------------------------------------------- model
@dataclass
class Cell:
    attrs: dict            # Site / Type / Unit / State ..., in file order
    raw: str               # text inside CDATA, exactly as in the file

    @property
    def site(self) -> str | None:
        return self.attrs.get("Site")


@dataclass
class Cells:
    attrs: dict            # Type, Unit
    cells: list[Cell]

    @property
    def type(self) -> str:
        return self.attrs.get("Type", "")

    @property
    def unit(self) -> str:
        return self.attrs.get("Unit", "")

    def by_site(self) -> dict[str, Cell]:
        return {c.site: c for c in self.cells}


@dataclass
class Parameter:
    name: str
    attrs: dict            # attributes of <Parameter>
    cell: Cell             # its single <Cell Type=.. [Unit=..]>

    kind = "parameter"

    @property
    def type(self) -> str:
        return self.cell.attrs.get("Type", "")

    @property
    def unit(self) -> str:
        return self.cell.attrs.get("Unit", "")

    @property
    def value(self):
        return decode(self.type, self.cell.raw)

    def to_dict(self) -> dict:
        return {"kind": "parameter", "name": self.name, "type": self.type,
                "unit": self.unit, "value": self.value, "raw": self.cell.raw}


@dataclass
class Table:
    name: str
    attrs: dict
    parts: list[tuple[str, Cells]]   # ("X", cells), ("Y", ...), ("Body", ...) in file order

    kind = "table"

    def part(self, tag: str) -> Cells | None:
        for t, c in self.parts:
            if t == tag:
                return c
        return None

    @property
    def body(self) -> Cells:
        b = self.part("Body")
        if b is None:
            raise ConfigFormatError(f"table {self.name!r} has no <Body>")
        return b

    @property
    def shape(self) -> tuple[int, int, int]:
        return tuple(len(self.part(a).cells) if self.part(a) else 1 for a in AXES)

    def axis_values(self, axis: str) -> list | None:
        p = self.part(axis)
        return [decode(p.type, c.raw) for c in p.cells] if p else None

    def grid(self) -> list[list[list]]:
        """values[z][y][x], decoded."""
        nx, ny, nz = self.shape
        out = [[[None] * nx for _ in range(ny)] for _ in range(nz)]
        t = self.body.type
        for c in self.body.cells:
            x, y, z = _site(c.site)
            if x >= nx or y >= ny or z >= nz:
                raise ConfigFormatError(f"{self.name}: body site {c.site} outside shape {self.shape}")
            out[z][y][x] = decode(t, c.raw)
        return out

    def to_dict(self) -> dict:
        """Same layout as ``ops.table_get`` so ``tablecsv`` works on it."""
        d = {"kind": "table", "name": self.name, "layer": "m1cfg", "shape": list(self.shape),
             "type": self.body.type, "unit": self.body.unit, "values": self.grid()}
        for a in AXES:
            p = self.part(a)
            d[a.lower()] = ({"type": p.type, "unit": p.unit, "values": self.axis_values(a)}
                            if p else None)
        return d


@dataclass
class Group:
    attrs: dict
    items: list            # Parameter | Table | Group


@dataclass
class Config:
    xml_decl: str
    attrs: dict            # of <Configuration>
    groups: list[Group] = field(default_factory=list)

    # ------------------------------------------------ iteration / lookup
    def items(self) -> Iterator[Parameter | Table]:
        def walk(items):
            for it in items:
                if isinstance(it, Group):
                    yield from walk(it.items)
                else:
                    yield it
        for g in self.groups:
            yield from walk(g.items)

    def parameters(self) -> list[Parameter]:
        return [i for i in self.items() if isinstance(i, Parameter)]

    def tables(self) -> list[Table]:
        return [i for i in self.items() if isinstance(i, Table)]

    def index(self) -> dict[str, Parameter | Table]:
        return {i.name: i for i in self.items()}

    def find(self, name: str, kind: str | None = None) -> Parameter | Table:
        """Exact dotted name, else case-insensitive, else with ``.Value`` appended.

        Display names (spaces instead of dots) are accepted when unambiguous.
        """
        cands = [i for i in self.items() if kind is None or i.kind == kind]
        for test in (lambda n: n == name,
                     lambda n: n.lower() == name.lower(),
                     lambda n: n.lower() == (name + ".Value").lower(),
                     lambda n: n.replace(".", " ").lower() == name.lower(),
                     lambda n: n.replace(".", " ").lower() == (name + " Value").lower()):
            hits = [i for i in cands if test(i.name)]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise KeyError(f"{name!r} is ambiguous: " + ", ".join(h.name for h in hits[:10]))
        what = kind or "item"
        raise KeyError(f"{what} {name!r} not found in configuration")

    def search(self, text: str | None = None, kind: str | None = None,
               limit: int | None = None) -> list:
        words = (text or "").lower().split()
        res = []
        for i in self.items():
            if kind and i.kind != kind:
                continue
            hay = i.name.lower().replace(".", " ")
            if all(w in hay for w in words):
                res.append(i)
                if limit and len(res) >= limit:
                    break
        return res

    def counts(self) -> dict:
        ps, ts = self.parameters(), self.tables()
        return {"parameters": len(ps), "tables": len(ts),
                "table_cells": sum(len(t.body.cells) for t in ts)}

    # ------------------------------------------------ edits
    def set_parameter(self, name: str, value) -> dict:
        p = self.find(name, "parameter")
        old_raw = p.cell.raw
        new_raw = encode(p.type, value, old_raw)
        p.cell.raw = new_raw
        return {"name": p.name, "type": p.type, "unit": p.unit,
                "old": decode(p.type, old_raw), "new": decode(p.type, new_raw),
                "changed": old_raw != new_raw}

    def set_cells(self, name: str, cells: list[tuple[int, int, int, object]]) -> dict:
        """Set body cells ``(x, y, z, value)``. All are validated before any change."""
        t = self.find(name, "table")
        by = t.body.by_site()
        plan = []
        for x, y, z, v in cells:
            site = f"{x},{y},{z}"
            c = by.get(site)
            if c is None:
                raise ValueError(f"{t.name}: no cell at x={x} y={y} z={z} (shape {t.shape})")
            plan.append((c, site, encode(t.body.type, v, c.raw)))
        changes = []
        for c, site, new_raw in plan:
            if c.raw != new_raw:
                changes.append({"site": site, "old": decode(t.body.type, c.raw),
                                "new": decode(t.body.type, new_raw)})
                c.raw = new_raw
        return {"name": t.name, "unit": t.body.unit, "changed": len(changes), "cells": changes}

    def set_axis(self, name: str, axis: str, values: list) -> dict:
        """Replace the breakpoints of one axis. The count must stay the same:
        changing the number of sites needs a reshape inside M1 Tune."""
        t = self.find(name, "table")
        axis = axis.upper()
        p = t.part(axis)
        if p is None:
            raise ValueError(f"{t.name} has no {axis} axis")
        if len(values) != len(p.cells):
            raise ValueError(f"{t.name} {axis} axis has {len(p.cells)} sites, got {len(values)} values "
                             "(changing the site count is not supported in .m1cfg edits)")
        new = [encode(p.type, v, c.raw) for v, c in zip(values, p.cells)]
        nums = [decode(p.type, r) for r in new]
        if all(isinstance(n, (int, float)) for n in nums) and \
                any(b <= a for a, b in zip(nums, nums[1:])):
            raise ValueError(f"{t.name} {axis} axis values must be strictly increasing")
        old = t.axis_values(axis)
        for c, r in zip(p.cells, new):
            c.raw = r
        return {"name": t.name, "axis": axis, "unit": p.unit, "old": old, "new": nums}

    # ------------------------------------------------ output
    def to_bytes(self) -> bytes:
        return serialize(self).encode(ENCODING)

    def save(self, path: str) -> None:
        with open(path, "wb") as f:
            f.write(self.to_bytes())

    def subset(self, names: list[str] | set[str]) -> "Config":
        """A new Config holding only the named items, in original order and groups."""
        names = set(names)

        def keep(items):
            res = []
            for it in items:
                if isinstance(it, Group):
                    sub = keep(it.items)
                    if sub:
                        res.append(Group(dict(it.attrs), sub))
                elif it.name in names:
                    res.append(it)
            return res
        groups = []
        for g in self.groups:
            items = keep(g.items)
            if items:
                groups.append(Group(dict(g.attrs), items))
        return Config(self.xml_decl, dict(self.attrs), groups)


# ---------------------------------------------------------------- values
def _f32(v: float) -> float:
    return struct.unpack("<f", struct.pack("<f", v))[0]


def _site(s: str) -> tuple[int, int, int]:
    try:
        x, y, z = (int(p) for p in s.split(","))
    except Exception as e:
        raise ConfigFormatError(f"bad Site {s!r}") from e
    return x, y, z


def decode(type_: str, raw: str):
    """Typed value of a cell. Unknown types come back as the raw string."""
    try:
        if type_ == "f32":
            return float(raw)
        if type_ == "s32":
            return int(raw, 0)
        if type_ == "u32":
            return int(raw, 0)
        if type_ == "s32e7":
            return float(raw) / 1e7
    except ValueError:
        return raw
    return raw  # enum and anything unknown


def encode(type_: str, value, old_raw: str = "") -> str:
    """Raw text for ``value`` in M1's export format; raises ValueError if invalid."""
    if type_ == "enum":
        s = str(value)
        if not s or "]]>" in s:
            raise ValueError(f"invalid enum text {s!r}")
        return s
    if type_ == "f32":
        v = float(value)
        if not math.isfinite(v):
            raise ValueError(f"f32 value must be finite, got {value!r}")
        try:
            f = _f32(v)
        except OverflowError:
            raise ValueError(f"{value!r} overflows f32") from None
        return "%.17e" % f
    if type_ == "s32":
        v = _as_int(value)
        if not -2**31 <= v < 2**31:
            raise ValueError(f"{value!r} out of s32 range")
        return str(v)
    if type_ == "u32":
        v = _as_int(value)
        if not 0 <= v < 2**32:
            raise ValueError(f"{value!r} out of u32 range")
        m = re.fullmatch(r"0[xX]([0-9A-Fa-f]+)", old_raw.strip())
        width = len(m.group(1)) if m else 2
        return "0x%0*X" % (width, v)
    if type_ == "s32e7":
        v = round(float(value) * 1e7)
        if not -2**31 <= v < 2**31:
            raise ValueError(f"{value!r} out of s32e7 range")
        return "%.17e" % float(v)
    raise ValueError(f"cannot encode values of unknown type {type_!r}")


def _as_int(value) -> int:
    if isinstance(value, bool):
        raise ValueError("boolean is not an integer value")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"{value!r} is not an integer")
        return int(value)
    s = str(value).strip()
    try:
        return int(s, 0)
    except ValueError:
        f = float(s)
        if not f.is_integer():
            raise ValueError(f"{value!r} is not an integer") from None
        return int(f)


# ---------------------------------------------------------------- parse
def parse(data: bytes | str) -> Config:
    text = data.decode(ENCODING) if isinstance(data, (bytes, bytearray)) else data
    m = re.match(r"\s*(<\?xml[^>]*\?>)", text)
    xml_decl = m.group(1) if m else '<?xml version="1.0"?>'
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise ConfigFormatError(f"not a valid .m1cfg XML: {e}") from e
    if root.tag != "Configuration":
        raise ConfigFormatError(f"root element is <{root.tag}>, expected <Configuration>")
    cfg = Config(xml_decl, dict(root.attrib))
    for g in root:
        if g.tag != "Group":
            raise ConfigFormatError(f"unexpected <{g.tag}> under <Configuration>")
        cfg.groups.append(_group(g))
    return cfg


def load(path: str) -> Config:
    with open(path, "rb") as f:
        return parse(f.read())


def _text(el) -> str:
    # ElementTree merges the CDATA with the layout whitespace around it:
    # "\n<value>\n   ". Drop exactly that layout, keep the value verbatim.
    s = el.text or ""
    if s.startswith("\n"):
        s = s[1:]
    return re.sub(r"\n[ \t]*\Z", "", s)


def _cell(el) -> Cell:
    if el.tag != "Cell":
        raise ConfigFormatError(f"expected <Cell>, got <{el.tag}>")
    if len(el):
        raise ConfigFormatError("<Cell> with child elements")
    return Cell(dict(el.attrib), _text(el))


def _cells(el) -> Cells:
    if el.tag != "Cells":
        raise ConfigFormatError(f"expected <Cells>, got <{el.tag}>")
    return Cells(dict(el.attrib), [_cell(c) for c in el])


def _group(el) -> Group:
    items = []
    for it in el:
        if it.tag == "Group":
            items.append(_group(it))
        elif it.tag == "Parameter":
            if len(it) != 1:
                raise ConfigFormatError(f"parameter {it.get('Name')!r} has {len(it)} cells")
            items.append(Parameter(it.get("Name", ""), dict(it.attrib), _cell(it[0])))
        elif it.tag == "Table":
            parts = []
            for p in it:
                if p.tag not in AXES + ("Body",) or len(p) != 1:
                    raise ConfigFormatError(f"table {it.get('Name')!r}: unexpected <{p.tag}>")
                parts.append((p.tag, _cells(p[0])))
            items.append(Table(it.get("Name", ""), dict(it.attrib), parts))
        else:
            raise ConfigFormatError(f"unexpected <{it.tag}> in <Group>")
    return Group(dict(el.attrib), items)


# ---------------------------------------------------------------- serialize
def _attrs(d: dict) -> str:
    return "".join(f' {k}="{_esc(v)}"' for k, v in d.items())


def _esc(v: str) -> str:
    return (str(v).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def serialize(cfg: Config) -> str:
    out: list[str] = [cfg.xml_decl, f"<Configuration{_attrs(cfg.attrs)}>"]

    def cell(c: Cell, ind: int):
        sp = " " * ind
        out.append(f"{sp}<Cell{_attrs(c.attrs)}>")
        out.append(f"<![CDATA[{c.raw}]]>")
        out.append(f"{sp}</Cell>")

    def cells(cs: Cells, ind: int):
        sp = " " * ind
        out.append(f"{sp}<Cells{_attrs(cs.attrs)}>")
        for c in cs.cells:
            cell(c, ind + 1)
        out.append(f"{sp}</Cells>")

    def group(g: Group, ind: int):
        sp = " " * ind
        out.append(f"{sp}<Group{_attrs(g.attrs)}>")
        for it in g.items:
            isp = " " * (ind + 1)
            if isinstance(it, Group):
                group(it, ind + 1)
            elif isinstance(it, Parameter):
                out.append(f"{isp}<Parameter{_attrs(it.attrs)}>")
                cell(it.cell, ind + 2)
                out.append(f"{isp}</Parameter>")
            else:
                out.append(f"{isp}<Table{_attrs(it.attrs)}>")
                for tag, cs in it.parts:
                    out.append(f"{isp} <{tag}>")
                    cells(cs, ind + 3)
                    out.append(f"{isp} </{tag}>")
                out.append(f"{isp}</Table>")
        out.append(f"{sp}</Group>")

    for g in cfg.groups:
        group(g, 1)
    out.append("</Configuration>")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- merge
def merge(base: Config, overlay: Config) -> Config:
    """Copy of ``base`` with every item that ``overlay`` also has replaced by
    overlay's version: what the package should look like after importing
    ``overlay`` if Tune applied it literally."""
    import copy
    out = copy.deepcopy(base)
    repl = {i.name: copy.deepcopy(i) for i in overlay.items()}

    def walk(items):
        for k, it in enumerate(items):
            if isinstance(it, Group):
                walk(it.items)
            elif it.name in repl:
                items[k] = repl[it.name]
    for g in out.groups:
        walk(g.items)
    return out


# ---------------------------------------------------------------- diff
def diff(a: Config, b: Config, rel_tol: float = 0.0) -> dict:
    """Differences from ``a`` to ``b``. Numeric values compare with ``rel_tol``."""
    ia, ib = a.index(), b.index()

    def same(t, ra, rb):
        if ra == rb:
            return True
        va, vb = decode(t, ra), decode(t, rb)
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            return math.isclose(va, vb, rel_tol=rel_tol, abs_tol=0.0) if rel_tol else va == vb
        return False

    changed = []
    for name in ia.keys() & ib.keys():
        x, y = ia[name], ib[name]
        if x.kind != y.kind:
            changed.append({"name": name, "kind": "kind", "old": x.kind, "new": y.kind})
            continue
        if isinstance(x, Parameter):
            if x.type != y.type or not same(x.type, x.cell.raw, y.cell.raw):
                changed.append({"name": name, "kind": "parameter", "unit": y.unit,
                                "old": x.value, "new": y.value})
            continue
        if x.shape != y.shape:
            changed.append({"name": name, "kind": "table", "shape": {"old": x.shape, "new": y.shape}})
            continue
        cells = []
        for tag, cs in y.parts:
            ocs = x.part(tag)
            obs = ocs.by_site() if ocs else {}
            for c in cs.cells:
                o = obs.get(c.site)
                if o is None or not same(cs.type, o.raw, c.raw):
                    cells.append({"part": tag, "site": c.site,
                                  "old": decode(cs.type, o.raw) if o else None,
                                  "new": decode(cs.type, c.raw)})
        if cells:
            changed.append({"name": name, "kind": "table", "unit": y.body.unit,
                            "changed_cells": len(cells), "cells": cells})
    order = {n: i for i, n in enumerate(ib)}
    changed.sort(key=lambda d: order.get(d["name"], 0))
    return {"changed": changed,
            "only_in_a": sorted(ia.keys() - ib.keys()),
            "only_in_b": sorted(ib.keys() - ia.keys())}


# ---------------------------------------------------------------- display units
# M1 stores SI-like internal units; Tune shows user units. Only conversions
# that are unambiguous are listed: value_user = value_internal * factor.
DISPLAY_UNITS = {
    "deg/s": ("rpm", 1 / 6),
    "Pa": ("kPa", 1e-3),
    "m/s": ("km/h", 3.6),
}


def to_display(unit: str, v):
    if unit in DISPLAY_UNITS and isinstance(v, (int, float)) and not isinstance(v, bool):
        return v * DISPLAY_UNITS[unit][1]
    return v


def from_display(unit: str, v):
    if unit in DISPLAY_UNITS:
        return float(v) / DISPLAY_UNITS[unit][1]
    return v


def display_unit(unit: str) -> str:
    return DISPLAY_UNITS.get(unit, (unit, 1))[0]
