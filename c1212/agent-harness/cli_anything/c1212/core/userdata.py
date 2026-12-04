"""Read the JSON written by C1212 Dash Manager's ``File > Export User Data``.

The export is the only human-readable view of a whole dash configuration that
Dash Manager offers. It is export only: Dash Manager cannot import it back.

Observed on Dash Manager 6.51.12.0 (see ``C1212.md``): the top level has three
keys, ``connections``, ``functions`` and ``calculations``. Numbers that carry
units or decimals are strings formatted with the Windows locale, for example
``"0,000"`` and ``"0,00 mm"`` on a pt-BR PC. ``parse_number`` turns them into
floats; the raw strings are always kept in the output.

Everything here is pure Python and works on any OS.
"""

from __future__ import annotations

import json
import re
from typing import Any

TOP_KEYS = ("connections", "functions", "calculations")


class UserDataError(ValueError):
    pass


# ---------------------------------------------------------------- loading
def load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as e:
        raise UserDataError(f"{path} is not valid JSON: {e}") from e
    if not isinstance(data, dict) or not any(k in data for k in TOP_KEYS):
        raise UserDataError(f"{path} does not look like a Dash Manager 'Export User Data' file "
                            f"(expected keys {', '.join(TOP_KEYS)})")
    return data


# ---------------------------------------------------------------- numbers
_NUM = re.compile(r"^\s*([-+]?(?:\d{1,3}(?:[.,\s]\d{3})+|\d+)(?:[.,]\d+)?|[-+]?[.,]\d+)\s*(.*)$")


def parse_number(text: Any, decimal: str | None = None) -> tuple[float | None, str]:
    """``"1,50 bar"`` -> ``(1.5, "bar")``. Returns ``(None, text)`` when not numeric.

    ``decimal`` forces the decimal separator ("," or "."); by default a single
    comma is a decimal comma (Dash Manager writes no thousands separators).
    """
    if isinstance(text, bool):
        return float(text), ""
    if isinstance(text, (int, float)):
        return float(text), ""
    if not isinstance(text, str):
        return None, ""
    m = _NUM.match(text)
    if not m:
        return None, text
    num, unit = m.group(1).replace(" ", ""), m.group(2).strip()
    if decimal == ".":
        num = num.replace(",", "")
    elif decimal == ",":
        num = num.replace(".", "").replace(",", ".")
    else:
        if "," in num and "." in num:      # 1.234,5 or 1,234.5
            if num.rfind(",") > num.rfind("."):
                num = num.replace(".", "").replace(",", ".")
            else:
                num = num.replace(",", "")
        else:
            num = num.replace(",", ".")
    try:
        return float(num), unit
    except ValueError:
        return None, text


# ---------------------------------------------------------------- navigation
def get_path(data: Any, path: str) -> Any:
    """``functions.alarms.alarms[0].message.text`` or ``functions/logging/base rate``.

    Keys may contain spaces. List items are addressed with ``[n]`` or a bare
    number segment.
    """
    cur = data
    if not path or path in (".", "/"):
        return cur
    for seg in _split_path(path):
        if isinstance(cur, list):
            try:
                cur = cur[int(seg)]
            except (ValueError, IndexError) as e:
                raise KeyError(f"no list item {seg!r} in path {path!r}") from e
        elif isinstance(cur, dict):
            if seg in cur:
                cur = cur[seg]
            else:
                low = {k.lower(): k for k in cur}
                if seg.lower() not in low:
                    raise KeyError(f"no key {seg!r} in path {path!r}; available: {list(cur)[:30]}")
                cur = cur[low[seg.lower()]]
        else:
            raise KeyError(f"cannot descend into {type(cur).__name__} at {seg!r}")
    return cur


def _split_path(path: str) -> list[str]:
    sep = "/" if "/" in path else "."
    out = []
    for part in path.strip(sep).split(sep):
        m = re.match(r"^(.*?)((?:\[\d+\])+)$", part)
        if m:
            if m.group(1):
                out.append(m.group(1))
            out += re.findall(r"\[(\d+)\]", m.group(2))
        elif part:
            out.append(part)
    return out


def flatten(data: Any, prefix: str = "") -> dict[str, Any]:
    """Leaf values keyed by a dotted path with ``[n]`` list indices."""
    out: dict[str, Any] = {}
    if isinstance(data, dict):
        if not data and prefix:
            out[prefix] = {}
        for k, v in data.items():
            out.update(flatten(v, f"{prefix}.{k}" if prefix else k))
    elif isinstance(data, list):
        if not data and prefix:
            out[prefix] = []
        for i, v in enumerate(data):
            out.update(flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = data
    return out


# ---------------------------------------------------------------- views
def summary(data: dict) -> dict:
    c, f, k = data.get("connections", {}), data.get("functions", {}), data.get("calculations", {})
    comms = c.get("communications", {}) or {}
    buses = {}
    for name, bus in comms.items():
        if isinstance(bus, dict) and "sections" in bus:
            secs = bus.get("sections") or []
            buses[name] = {"options": bus.get("options", {}), "sections": len(secs),
                           "receive": sum(1 for s in secs if "received channels" in s),
                           "transmit": sum(1 for s in secs if "transmitted channels" in s)}
        elif isinstance(bus, dict):
            buses[name] = {"template": bus.get("name", ""),
                           "device": (bus.get("parameters") or {}).get("device", "")}
    logging = f.get("logging", {}) or {}
    tables = k.get("tables", {}) or {}
    return {
        "devices": [d.get("device hw name") for d in c.get("devices", [])],
        "input_pins": len(c.get("input pins", []) or []),
        "internal_pins": len(c.get("internal pins", []) or []),
        "output_pins": len(c.get("output pins", []) or []),
        "communications": buses,
        "logging": {"base_rate": logging.get("base rate"),
                    "channels": len(logging.get("channels", []) or []),
                    "start_conditions": logging.get("start conditions", []),
                    "stop_conditions": logging.get("stop conditions", [])},
        "alarms": len(((f.get("alarms") or {}).get("alarms")) or []),
        "display_channels": sum(len(d.get("channels", []) or []) for d in f.get("display", []) or []),
        "telemetry_channels": len((f.get("telemetry") or {}).get("channels", []) or []),
        "calculations": {name: (len(v) if isinstance(v, (list, dict)) else v)
                         for name, v in k.items() if name != "tables"}
                        | {"tables_2d": len(tables.get("2D", []) or []),
                           "tables_3d": len(tables.get("3D", []) or [])},
    }


def pins(data: dict, kind: str = "all") -> list[dict]:
    c = data.get("connections", {})
    keys = {"input": ["input pins"], "internal": ["internal pins"], "output": ["output pins"],
            "all": ["input pins", "internal pins", "output pins"]}[kind]
    rows = []
    for key in keys:
        val = c.get(key) or []
        items = val if isinstance(val, list) else [dict(v, output=n) for n, v in val.items()] \
            if isinstance(val, dict) else []
        for p in items:
            for entry in [p] + list(p.get("duplicates", []) or []):
                cal = entry.get("calibration") or {}
                tab = cal.get("table") or {}
                rows.append({
                    "kind": key.split()[0], "connection": entry.get("connection", ""),
                    "input": entry.get("input", entry.get("output", "")),
                    "pin": entry.get("pin number", ""), "channel": entry.get("channel", ""),
                    "default": entry.get("default", ""),
                    "calibration": cal.get("description", ""),
                    "cal_in": _axis(tab.get("input")), "cal_out": _axis(tab.get("output")),
                    "duplicate": entry is not p,
                })
    return rows


def _axis(ax) -> str:
    if not isinstance(ax, dict):
        return ""
    vals = ax.get("values") or []
    return f"{' / '.join(map(str, vals))} [{ax.get('unit', '')}]"


def can_sections(data: dict, bus: str | None = None) -> list[dict]:
    comms = (data.get("connections") or {}).get("communications") or {}
    rows = []
    for name, b in comms.items():
        if not isinstance(b, dict) or "sections" not in b:
            continue
        if bus and name.lower().replace(" ", "") != bus.lower().replace(" ", ""):
            continue
        for s in b.get("sections") or []:
            p, cs = s.get("parameters") or {}, s.get("CAN settings") or {}
            direction = "rx" if "received channels" in s else "tx" if "transmitted channels" in s else ""
            body = s.get("received channels") or s.get("transmitted channels") or {}
            rows.append({
                "bus": name, "section": s.get("section"), "name": s.get("name", ""),
                "direction": direction, "device": p.get("device", ""),
                "base_address": cs.get("base address", ""), "address_format": cs.get("address format", ""),
                "rate": cs.get("transmission rate", ""), "timeout_ms": p.get("receive timeout"),
                "message_type": body.get("message type", ""),
                "channels": len(section_channels(s)), "encrypted": s.get("encrypted", False),
                "password": s.get("password", False),
            })
    return rows


def section_channels(section: dict) -> list[dict]:
    """Every signal of a CAN/serial section with its frame id and byte offset."""
    body = section.get("received channels") or section.get("transmitted channels") or \
        section.get("channels") or {}
    if isinstance(body, list):
        groups = body
    else:
        groups = body.get("channels", []) or []
    out = []
    for g in groups:
        ident = g.get("identifier") if isinstance(g, dict) else None
        if ident is not None:
            for ch in ident.get("channels", []) or []:
                out.append(dict(ch, frame_id=ident.get("id"), frame_number=ident.get("number")))
        elif isinstance(g, dict):
            out.append(dict(g, frame_id=None, frame_number=None))
    return out


def find_section(data: dict, name: str) -> dict:
    comms = (data.get("connections") or {}).get("communications") or {}
    hits = []
    for bus, b in comms.items():
        if isinstance(b, dict) and "sections" in b:
            hits += [(bus, s) for s in b["sections"] if _match(s.get("name", ""), name)
                     or str(s.get("section")) == name]
        elif isinstance(b, dict) and _match(b.get("name", ""), name):
            hits.append((bus, b))
    if not hits:
        raise KeyError(f"no communications section named {name!r}")
    exact = [h for h in hits if h[1].get("name", "").lower() == name.lower()]
    if len(exact) == 1:
        hits = exact
    if len(hits) > 1:
        raise KeyError(f"{name!r} matches several sections: "
                       + ", ".join(f"{b}:{s.get('name')}" for b, s in hits))
    bus, s = hits[0]
    return dict(s, bus=bus)


def logging_channels(data: dict) -> list[dict]:
    return list(((data.get("functions") or {}).get("logging") or {}).get("channels", []) or [])


def alarms(data: dict) -> list[dict]:
    rows = []
    for a in (((data.get("functions") or {}).get("alarms") or {}).get("alarms")) or []:
        ack = a.get("acknowledgement") or {}
        rows.append({"number": a.get("number"), "message": (a.get("message") or {}).get("text", ""),
                     "condition": a.get("condition", []), "race": a.get("race"),
                     "practice": a.get("practice"), "warm_up": a.get("warm up"),
                     "auto_ack_s": ack.get("auto acknowledge time"),
                     "redisplay_s": ack.get("redisplay time"),
                     "warning_light": a.get("warning light", ""),
                     "output_channel": a.get("output channel", "")})
    return rows


def display_channels(data: dict) -> list[dict]:
    rows = []
    for d in (data.get("functions") or {}).get("display", []) or []:
        for ch in d.get("channels", []) or []:
            rows.append(dict(ch, display=d.get("name", "")))
    return rows


def telemetry_channels(data: dict) -> list[dict]:
    return list(((data.get("functions") or {}).get("telemetry") or {}).get("channels", []) or [])


def conditions(data: dict) -> list[dict]:
    rows = []
    for u in (data.get("calculations") or {}).get("user conditions", []) or []:
        c = u.get("condition") or {}
        rows.append({"number": u.get("number"), "output_channel": u.get("output channel", ""),
                     "activation": c.get("activation type", ""),
                     "activate": c.get("activate condition", []),
                     "deactivate": c.get("deactivate condition", [])})
    return rows


CALC_KINDS = ("up / down counters", "bit combine", "constants", "channel maths", "advanced maths",
              "user conditions", "timers", "tables")


def calc(data: dict, kind: str) -> Any:
    k = data.get("calculations") or {}
    if kind in k:
        return k[kind]
    low = {x.lower().replace(" ", "").replace("/", ""): x for x in k}
    key = kind.lower().replace(" ", "").replace("/", "").replace("-", "")
    if key in low:
        return k[low[key]]
    raise KeyError(f"no calculation {kind!r}; available: {list(k)}")


def tables(data: dict) -> list[dict]:
    t = (data.get("calculations") or {}).get("tables") or {}
    rows = []
    for dim in ("2D", "3D"):
        for i, tab in enumerate(t.get(dim, []) or []):
            out = (tab.get("output") or {}).get("channel") or {}
            axes = {ax: (tab.get(ax) or {}).get("channel", {}).get("name", "")
                    for ax in ("input", "X axis", "Y axis") if ax in tab}
            rows.append({"dim": dim, "index": i, "output": out.get("name", ""),
                         "unit": out.get("unit", ""), "axes": axes})
    return rows


def table(data: dict, ref: str) -> dict:
    """A table by output channel name or ``2D:0`` / ``3D:1``."""
    t = (data.get("calculations") or {}).get("tables") or {}
    m = re.match(r"^([23]D):(\d+)$", ref, re.I)
    if m:
        try:
            tab = (t.get(m.group(1).upper()) or [])[int(m.group(2))]
        except IndexError as e:
            raise KeyError(f"no table {ref}") from e
        return dict(tab, dim=m.group(1).upper())
    hits = [(dim, tab) for dim in ("2D", "3D") for tab in t.get(dim, []) or []
            if _match(((tab.get("output") or {}).get("channel") or {}).get("name", ""), ref)]
    if len(hits) != 1:
        raise KeyError(f"{ref!r} matches {len(hits)} tables; use 2D:n / 3D:n")
    return dict(hits[0][1], dim=hits[0][0])


def table_grid(tab: dict) -> list[list[str]]:
    """Rows for CSV: header row of X values, then Y value + row of outputs."""
    if tab.get("dim") == "2D" or "input" in tab:
        xs = (tab.get("input") or {}).get("values", []) or []
        ys = (tab.get("output") or {}).get("values", []) or []
        return [["input", *xs], ["output", *ys]]
    xs = (tab.get("X axis") or {}).get("values", []) or []
    ys = (tab.get("Y axis") or {}).get("values", []) or []
    zs = (tab.get("output") or {}).get("values", []) or []
    grid = [["Y\\X", *xs]]
    for i, y in enumerate(ys):
        grid.append([y, *(zs[i] if i < len(zs) else [])])
    return grid


# ---------------------------------------------------------------- channel index / search
def channel_usage(data: dict) -> dict[str, list[str]]:
    """Channel name -> places that mention it (pins, CAN, logging, alarms ...)."""
    use: dict[str, list[str]] = {}

    def add(name, where):
        if name:
            use.setdefault(_base_name(name), []).append(where)

    for p in pins(data):
        add(p["channel"], f"pin {p['input']}")
    comms = (data.get("connections") or {}).get("communications") or {}
    for bus, b in comms.items():
        secs = b.get("sections", []) if isinstance(b, dict) and "sections" in b else [b]
        for s in secs:
            if not isinstance(s, dict):
                continue
            d = "tx" if "transmitted channels" in s else "rx"
            for ch in section_channels(s):
                add(ch.get("channel"), f"{bus} {d} {s.get('name', '')}")
    for ch in logging_channels(data):
        add(ch.get("name"), f"logging {ch.get('rate')} Hz")
    for ch in display_channels(data):
        add(ch.get("name"), "display")
    for ch in telemetry_channels(data):
        add(ch.get("name"), "telemetry")
    for u in conditions(data):
        add(u["output_channel"], f"user condition {u['number']} (output)")
    for a in alarms(data):
        add(a["output_channel"], f"alarm {a['number']} (output)")
    return use


def _base_name(name: str) -> str:
    """``"Damper Pos FR [mm]"`` -> ``"Damper Pos FR"``."""
    return re.sub(r"\s*\[[^\]]*\]\s*$", "", str(name)).strip()


def search(data: dict, text: str, limit: int = 200) -> list[dict]:
    """Every leaf whose key path or value contains ``text`` (case-insensitive)."""
    t = text.lower()
    hits = []
    for path, val in flatten(data).items():
        if t in path.lower() or (isinstance(val, str) and t in val.lower()):
            hits.append({"path": path, "value": val})
            if len(hits) >= limit:
                break
    return hits


def _match(name: str, wanted: str) -> bool:
    return wanted.lower() in str(name).lower()


# ---------------------------------------------------------------- diff
def diff(a: dict, b: dict, ignore_order: bool = True) -> dict:
    """Differences between two exports.

    CAN sections are matched by name (the export numbers them by slot, and the
    slot can change), other lists by position.
    """
    if ignore_order:
        a, b = _keyed(a), _keyed(b)
    fa, fb = flatten(a), flatten(b)
    changed = [{"path": p, "a": fa[p], "b": fb[p]} for p in fa if p in fb and fa[p] != fb[p]]
    removed = [{"path": p, "a": fa[p]} for p in fa if p not in fb]
    added = [{"path": p, "b": fb[p]} for p in fb if p not in fa]
    return {"changed": changed, "removed": removed, "added": added,
            "counts": {"changed": len(changed), "removed": len(removed), "added": len(added)}}


def _keyed(data: Any) -> Any:
    """Turn lists of named things into dicts keyed by name so diffs line up."""
    if isinstance(data, dict):
        return {k: _keyed(v) for k, v in data.items()}
    if isinstance(data, list) and data and all(isinstance(x, dict) for x in data):
        for key in ("name", "output channel", "channel"):
            names = [x.get(key) for x in data]
            if all(isinstance(n, str) and n for n in names) and len(set(names)) == len(names):
                return {f"<{n}>": _keyed({kk: vv for kk, vv in x.items()
                                          if not (key == "name" and kk == "section")})
                        for n, x in zip(names, data)}
        return [_keyed(x) for x in data]
    return data
