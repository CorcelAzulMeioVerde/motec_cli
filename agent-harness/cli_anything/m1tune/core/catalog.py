"""Object catalog built from a package's embedded TuneConfig XML.

The TuneConfig lists every channel, parameter and table of the firmware with
type, unit, min/max validator, axes, enumeration and help text. M1 Tune's COM
API addresses objects by *display name* (dots replaced by spaces, e.g.
``"Ignition Timing Main"``) for parameters/tables and by *dotted name*
(``"Ignition.Timing.Main"``) for DAQ channels; both are reported here.

The catalog contains definitions only. Calibration values are encrypted in the
package and are read live through the COM API.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field

KINDS = {
    "BuiltIn.Parameter": "parameter",
    "BuiltIn.CalibrationParameter": "parameter",
    "BuiltIn.IOResourceParameter": "parameter",
    "BuiltIn.Table": "table",
    "BuiltIn.CalibrationTable": "table",
    "BuiltIn.Channel": "channel",
    "BuiltIn.CalibrationChannel": "channel",
}

_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class Axis:
    name: str
    max_sites: int | None
    input: str | None
    type: str | None
    unit: str | None
    min: float | None = None
    max: float | None = None


@dataclass
class CatalogObject:
    kind: str
    name: str               # dotted name, e.g. "Ignition.Timing.Main"
    display_name: str       # COM/display name, e.g. "Ignition Timing Main"
    element: str            # TuneConfig element, e.g. "BuiltIn.Table"
    type: str | None = None
    unit: str | None = None
    min: float | None = None
    max: float | None = None
    enum: list[dict] | None = None
    axes: list[Axis] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    help: str | None = None

    def to_dict(self, with_help: bool = False) -> dict:
        d = asdict(self)
        if not with_help:
            d.pop("help", None)
        if not self.axes:
            d.pop("axes")
        if self.enum is None:
            d.pop("enum")
        return d


def _float(e: ET.Element | None) -> float | None:
    if e is None or e.get("Enabled", "1") != "1":
        return None
    try:
        return float(e.get("Value"))
    except (TypeError, ValueError):
        return None


def _value_info(v: ET.Element | None, parent: ET.Element | None):
    typ = unit = enum_id = None
    if v is not None:
        typ, unit, enum_id = v.get("Type"), v.get("Unit"), v.get("EnumID")
    vmin = vmax = None
    if parent is not None:
        val = parent.find("Validator")
        if val is not None:
            vmin, vmax = _float(val.find("Min")), _float(val.find("Max"))
    return typ, unit, enum_id, vmin, vmax


def _clean_help(s: str | None) -> str | None:
    if not s:
        return None
    s = _TAG_RE.sub("", s)
    s = (s.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
          .replace("&quot;", '"'))
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s).strip()
    return s or None


class Catalog:
    def __init__(self, xml_bytes: bytes):
        root = ET.fromstring(xml_bytes)
        self.project = (root.find("Project").get("Name")
                        if root.find("Project") is not None else None)
        self.strings = {s.get("ID"): (s.text or "") for s in root.iterfind("StringTable/String")}
        self.enums: dict[str, list[dict]] = {}
        for en in root.iterfind("EnumTable/Enum"):
            items = []
            for it in en.iterfind("EnumItem"):
                try:
                    val = int(it.get("Value"))
                except (TypeError, ValueError):
                    val = it.get("Value")
                items.append({"value": val, "name": it.get("Name")})
            self.enums[en.get("ID")] = items
        self.objects: list[CatalogObject] = []
        device = root.find("Device")
        if device is not None:
            self._walk(device, [])
        self._by_name = {}
        for o in self.objects:
            self._by_name.setdefault(o.name.lower(), o)
            self._by_name.setdefault(o.display_name.lower(), o)

    @classmethod
    def from_package(cls, path: str) -> "Catalog":
        from cli_anything.m1tune.core import pkgfile
        xml = pkgfile.tuneconfig_xml(path)
        if xml is None:
            raise ValueError(f"no TuneConfig found in {path}")
        return cls(xml)

    def _walk(self, elem: ET.Element, path: list[str]):
        for c in elem:
            name = c.get("Name")
            p = path + [name] if (name and c.tag.startswith("BuiltIn.")) else path
            kind = KINDS.get(c.tag)
            if kind and name:
                self.objects.append(self._make(kind, c, p))
            self._walk(c, p)

    def _make(self, kind: str, e: ET.Element, path: list[str]) -> CatalogObject:
        dotted = ".".join(path)
        obj = CatalogObject(kind=kind, name=dotted, display_name=" ".join(path), element=e.tag)
        props = e.find("Properties")
        if props is None:
            return obj
        body = props.find("Body")
        holder = body if body is not None else props
        typ, unit, enum_id, vmin, vmax = _value_info(holder.find("Value"), holder)
        obj.type, obj.unit, obj.min, obj.max = typ, unit, vmin, vmax
        if enum_id is not None:
            obj.enum = self.enums.get(enum_id, [])
        for ax in ("X", "Y", "Z"):
            a = props.find(ax)
            if a is None:
                continue
            at, au, _aenum, amin, amax = _value_info(a.find("Value"), a)
            try:
                ms = int(a.get("MaxSites")) if a.get("MaxSites") else None
            except ValueError:
                ms = None
            obj.axes.append(Axis(ax, ms, a.get("ItemInput"), at, au, amin, amax))
        tags = props.find("Tags")
        if tags is not None and tags.text:
            obj.tags = [t.strip() for t in tags.text.split(",") if t.strip()]
        cm = props.find("Comment")
        if cm is not None:
            obj.help = _clean_help(self.strings.get(cm.get("StringID")))
        return obj

    def get(self, name: str) -> CatalogObject | None:
        """Look up by dotted name or display name (case-insensitive)."""
        return self._by_name.get(name.strip().lower())

    def search(self, text: str | None = None, kind: str | None = None,
               tag: str | None = None, limit: int | None = None) -> list[CatalogObject]:
        terms = [t.lower() for t in (text or "").split()]
        out = []
        for o in self.objects:
            if kind and o.kind != kind:
                continue
            if tag and tag.lower() not in (t.lower() for t in o.tags):
                continue
            hay = f"{o.name} {o.display_name}".lower()
            if all(t in hay for t in terms):
                out.append(o)
                if limit and len(out) >= limit:
                    break
        return out

    def counts(self) -> dict:
        c: dict[str, int] = {}
        for o in self.objects:
            c[o.kind] = c.get(o.kind, 0) + 1
        return c


def check_value(obj: CatalogObject, value: float) -> str | None:
    """Return an error message if ``value`` violates the catalog min/max, else None."""
    if obj.min is not None and value < obj.min:
        return f"{value} is below the minimum {obj.min} {obj.unit or ''} of '{obj.display_name}'"
    if obj.max is not None and value > obj.max:
        return f"{value} is above the maximum {obj.max} {obj.unit or ''} of '{obj.display_name}'"
    return None
