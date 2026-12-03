"""M1 Tune operations on top of the COM backend.

Every function takes a backend ``b`` (``utils.tune_backend.TuneBackend`` or a
test fake) and returns plain JSON-serialisable data. Member names follow
MoTeC's SampleAPI.cs exactly; see that file for the reference usage.

Names:
  * parameters and tables are addressed by display name, e.g.
    ``"Inlet Air Temperature Sensor Default"``, ``"Ignition Timing Main"``
  * DAQ channels are addressed by dotted name, e.g. ``"ECU.Uptime"``; a
    display name with spaces is converted (SampleAPI does ``Replace(' ', '.')``)

Layers (``Site.Device`` vs ``Site.Display``): the sample writes parameters
through ``Site.Device.Value`` and table cells through ``Site.Display.Value``,
so those are the defaults here. Both are selectable.
"""

from __future__ import annotations

import time
from typing import Any

from cli_anything.m1tune.core import journal
from cli_anything.m1tune.utils.tune_backend import BackendError, retry_busy

LAYERS = ("device", "display")


# ---------------------------------------------------------------- helpers
def _s(v: Any) -> Any:
    """Make a COM value JSON-friendly."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (list, tuple)):
        return [_s(x) for x in v]
    return str(v)


def _count(coll) -> int:
    if coll is None:
        return 0
    return int(coll.Count)


def _items(coll):
    """Iterate a COM collection (index-based, like the C# for-loops)."""
    for i in range(_count(coll)):
        yield coll[i]


def _layer(site, layer: str):
    if layer not in LAYERS:
        raise BackendError(f"layer must be one of {LAYERS}, got {layer!r}")
    return site.Device if layer == "device" else site.Display


def _read_layer(site, layer: str) -> dict:
    lv = _layer(site, layer)
    out = {"value": _s(lv.Value)}
    for attr, key in (("DisplayValue", "display_value"),):
        try:
            out[key] = _s(getattr(lv, attr))
        except Exception:
            pass
    return out


def channel_id(name: str) -> str:
    return name.strip().replace(" ", ".")


# ---------------------------------------------------------------- app
def app_status(b) -> dict:
    app = b.app
    pk = app.Packages
    out = {
        "activated": bool(retry_busy(app.IsActivated)),
        "packages_loaded": _count(pk),
        "devices": _count(app.Devices),
        "connected": False,
        "main_package": None,
    }
    if out["packages_loaded"]:
        main = b.cast(pk[0], "IMtcPackage3")
        out["connected"] = bool(main.Connected)
        out["main_package"] = _s(main.Name)
    return out


def app_visible(b, visible: bool) -> dict:
    b.tune.Visible = bool(visible)
    return {"visible": bool(visible)}


def app_exit(b) -> dict:
    b.app.Exit()
    return {"exited": True}


# ---------------------------------------------------------------- workspaces
def workspace_recent(b) -> list[dict]:
    return [{"index": i, "path": _s(w.Path)} for i, w in enumerate(_items(b.app.RecentWorkspaces))]


def workspace_load(b, path: str) -> dict:
    retry_busy(b.app.WorkspaceLoad, path)
    return {"loaded": path}


# ---------------------------------------------------------------- packages
PKGINFO_FIELDS = ("FileName", "VehicleId", "SerialNumber", "Comment", "FirmwareVersionName",
                  "FirmwareVersion", "Hardware", "ModifiedDateTime", "ImportedDateTime")


def _pkginfo(p) -> dict:
    out = {}
    for f in PKGINFO_FIELDS:
        try:
            out[f] = _s(getattr(p, f))
        except Exception as e:  # keep listing even if one field fails
            out[f] = f"<error: {e}>"
    return out


def package_installed(b, hardware: str | None = None, comment: str | None = None) -> list[dict]:
    out = []
    for p in _items(b.app.InstalledPackages):
        info = _pkginfo(p)
        if hardware and str(info.get("Hardware", "")).lower() != hardware.lower():
            continue
        if comment and comment.lower() not in str(info.get("Comment", "")).lower():
            continue
        out.append(info)
    return out


def package_recent(b) -> list[dict]:
    return [{"index": i, "path": _s(r.Path)} for i, r in enumerate(_items(b.app.RecentPackages))]


def package_load(b, path: str | None = None, comment: str | None = None,
                 hardware: str | None = None, recent: int | None = None) -> dict:
    """Load a package as the main package.

    Exactly one selector: ``path`` (file), ``comment`` (+ optional
    ``hardware``, exact match like SampleAPI.LoadPackageByName) or ``recent``
    (index into RecentPackages).
    """
    chosen = [x is not None for x in (path, comment, recent)]
    if sum(chosen) != 1:
        raise BackendError("give exactly one of: --path, --comment, --recent")
    if recent is not None:
        rp = b.app.RecentPackages
        if recent >= _count(rp):
            raise BackendError(f"no recent package #{recent} (have {_count(rp)})")
        path = rp[recent].Path
    elif comment is not None:
        matches = [p for p in _items(b.app.InstalledPackages)
                   if str(p.Comment) == comment and (hardware is None or str(p.Hardware) == hardware)]
        if not matches:
            raise BackendError(f"no installed package with comment {comment!r}"
                               + (f" and hardware {hardware!r}" if hardware else ""))
        if len(matches) > 1:
            raise BackendError(f"{len(matches)} installed packages match {comment!r}; "
                               "use --path or add --hardware")
        path = matches[0].FileName
    retry_busy(b.app.Packages.Load, path, False)
    return {"loaded": _s(path)}


def package_loaded(b) -> list[dict]:
    pkgs = b.cast(b.app.Packages, "IMtcPackages2")
    out = []
    for i in range(_count(pkgs)):
        p = b.cast(pkgs[i], "IMtcPackage3")
        out.append({"index": i, "name": _s(p.Name), "main": bool(p.IsMain),
                    "connected": bool(p.Connected)})
    return out


def package_compare_add(b, path: str) -> dict:
    pkgs = b.cast(b.app.Packages, "IMtcPackages2")
    retry_busy(pkgs.AddCompare, path)
    return {"compare_added": path}


def package_compare_close(b) -> dict:
    pkgs = b.cast(b.app.Packages, "IMtcPackages2")
    pkgs.CloseComparePackages()
    return {"compare_closed": True}


def main_package(b):
    pk = b.app.Packages
    if pk is None or _count(pk) == 0:
        raise BackendError("no main package loaded (use: package load ...)")
    return b.cast(pk[0], "IMtcPackage3")


def package_save(b) -> dict:
    pkg = main_package(b)
    ok = bool(retry_busy(pkg.Save))
    if not ok:
        raise BackendError("M1 Tune reported the package save failed")
    journal.record({"op": "package.save", "package": _s(pkg.Name)})
    return {"saved": True, "package": _s(pkg.Name)}


def package_save_as(b, name: str, comment: str = "") -> dict:
    pkg = main_package(b)
    res = retry_busy(pkg.SaveAs, name, comment)
    journal.record({"op": "package.save_as", "name": name, "comment": comment})
    return {"saved_as": name, "comment": comment, "result": _s(res)}


def package_send(b, serial: int | None = None) -> dict:
    pkg = main_package(b)
    if serial is None:
        serial = first_device_serial(b)
    ok = bool(retry_busy(pkg.Send, int(serial)))
    journal.record({"op": "package.send", "serial": int(serial), "ok": ok,
                    "package": _s(pkg.Name)})
    if not ok:
        raise BackendError(f"package send to ECU #{serial} failed")
    return {"sent": True, "serial": int(serial), "package": _s(pkg.Name)}


# ---------------------------------------------------------------- devices / ECU
def devices(b) -> list[dict]:
    return [{"index": i, "serial": int(d.Serial)} for i, d in enumerate(_items(b.app.Devices))]


def first_device_serial(b) -> int:
    devs = b.app.Devices
    if _count(devs) == 0 or devs[0] is None or int(devs[0].Serial) == 0:
        raise BackendError("no ECU found (check the cable/network and that Tune sees the ECU)")
    return int(devs[0].Serial)


def is_connected(b) -> bool:
    pk = b.app.Packages
    return _count(pk) > 0 and bool(pk[0].Connected)


def ecu_connect(b, serial: int | None = None, wait: float = 10.0) -> dict:
    """Connect to an ECU (retrieves its package as the main package)."""
    if is_connected(b):
        return {"connected": True, "already": True}
    if serial is None:
        serial = first_device_serial(b)
    retry_busy(b.app.Devices.Connect, int(serial))
    deadline = time.monotonic() + wait
    while not is_connected(b) and time.monotonic() < deadline:
        time.sleep(0.25)
    if not is_connected(b):
        raise BackendError(f"Connect({serial}) returned but no connected package after {wait}s")
    return {"connected": True, "serial": int(serial)}


def ecu_retrieve_log(b, serial: int | None = None) -> dict:
    if serial is None:
        serial = first_device_serial(b)
    retry_busy(b.app.Devices.RetrieveLogData, int(serial))
    return {"started": True, "serial": int(serial),
            "note": "M1 Tune opens its log-sector selection dialog; finishing the download "
                    "requires a person to interact with Tune (API limitation)."}


# ---------------------------------------------------------------- login
def login_password(b, user: str, password: str) -> dict:
    alm = b.app.AutoLoginManager
    alm.Enabled = True
    alm.SetLoginPassword(user, password)
    alm.SetAutoLoginName(user)
    return {"auto_login": user, "method": "password"}


def login_key(b, user: str, key_path: str) -> dict:
    alm = b.app.AutoLoginManager
    alm.Enabled = True
    alm.SetLoginKey(user, key_path)
    alm.SetAutoLoginName(user)
    return {"auto_login": user, "method": "key"}


def login_guest(b) -> dict:
    alm = b.app.AutoLoginManager
    alm.Enabled = True
    alm.SetAutoLoginName("")
    return {"auto_login": "", "method": "guest"}


def login_disable(b) -> dict:
    b.app.AutoLoginManager.Enabled = False
    return {"auto_login": None}


# ---------------------------------------------------------------- channels
def _daq_value(v) -> dict:
    return {"name": _s(v.DisplayName), "value": _s(v.DisplayValue), "unit": _s(v.DisplayUnit)}


def channel_all(b) -> list[dict]:
    vals = main_package(b).DAQ.GetRealTimeValueAll()
    if vals is None:
        raise BackendError("failed to fetch channels (is an ECU connected?)")
    return [_daq_value(v) for v in vals]


def channel_get(b, names: list[str]) -> list[dict]:
    daq = main_package(b).DAQ
    out = []
    for n in names:  # one call per name so a missing channel is reported precisely
        vals = daq.GetRealTimeValue([channel_id(n)])
        if not vals:
            out.append({"name": n, "error": "not found"})
        else:
            out.append(_daq_value(vals[0]))
    return out


def channel_at(b, names: list[str], seconds: float) -> dict:
    daq = main_package(b).DAQ
    us = seconds * 1e6
    t = float(daq.Time)
    if t <= us:
        raise BackendError(f"telemetry time {seconds}s not reached yet (max {t / 1e6:.2f}s)")
    out = []
    for n in names:
        vals = daq.GetValue([channel_id(n)], us)
        out.append(_daq_value(vals[0]) if vals else {"name": n, "error": "not found"})
    return {"time_s": seconds, "values": out}


# ---------------------------------------------------------------- enumerations
def enumeration(e) -> list[dict] | None:
    if e is None:
        return None
    return [{"value": _s(x.Value), "name": _s(x.DisplayName)} for x in _items(e)]


# ---------------------------------------------------------------- parameters
def _param(b, name: str):
    p = main_package(b).Parameters[name]
    if p is None:
        raise BackendError(f"parameter not found: {name!r}")
    return p


def param_get(b, name: str, layer: str = "device") -> dict:
    p = _param(b, name)
    out = {"name": name, "layer": layer, **_read_layer(p.Site, layer)}
    for attr, key in (("ReadOnly", "read_only"), ("DataType", "data_type")):
        try:
            out[key] = _s(getattr(p, attr))
        except Exception:
            pass
    try:
        en = enumeration(p.Enumeration)
        if en:
            out["enumeration"] = en
            cur = out["value"]
            out["enum_name"] = next((x["name"] for x in en if x["value"] == cur), None)
    except Exception:
        pass
    return out


def param_set(b, name: str, value: str, layer: str = "device", enum: bool = False,
              dry_run: bool = False) -> dict:
    """Set a parameter. ``enum=True`` resolves ``value`` by enumerator display name."""
    p = _param(b, name)
    lv = _layer(p.Site, layer)
    old = _s(lv.Value)
    if enum:
        e = p.Enumeration
        if e is None:
            raise BackendError(f"{name!r} has no enumeration")
        try:
            new = e.EnumeratorByDisplayName[value].Value
        except Exception as ex:
            names = [x["name"] for x in (enumeration(e) or [])]
            raise BackendError(f"{value!r} is not an enumerator of {name!r}; valid: {names}") from ex
    else:
        try:
            new = float(value)
        except ValueError as ex:
            raise BackendError(f"value must be numeric (or use --enum): {value!r}") from ex
    res = {"name": name, "layer": layer, "old": old, "new": _s(new), "dry_run": dry_run}
    if dry_run:
        return res
    lv.Value = new
    readback = _s(lv.Value)
    res["readback"] = readback
    journal.record({"op": "param.set", "name": name, "layer": layer, "old": old, "new": _s(new)})
    if isinstance(new, float) and isinstance(readback, (int, float)) and abs(readback - new) > 1e-6 * max(1, abs(new)):
        res["warning"] = "read-back differs from the written value (rounded or rejected by Tune)"
    return res


# ---------------------------------------------------------------- tables
def _table(b, name: str):
    t = main_package(b).Tables[name]
    if t is None:
        raise BackendError(f"table not found: {name!r}")
    return t


def _axis_info(axis) -> dict | None:
    if axis is None:
        return None
    used = int(axis.UsedSites)
    info = {
        "name": _s(axis.DisplayName), "enabled": bool(axis.Enabled),
        "read_only": bool(axis.ReadOnly), "max_sites": int(axis.MaxSites),
        "used_sites": used,
        "values": [_s(axis.Site[i].Display.DisplayValue) for i in range(used)],
    }
    try:
        info["unit"] = _s(axis.Shape.Unit)
    except Exception:
        pass
    return info


def _dims(t) -> tuple[int, int, int]:
    def n(ax):
        if ax is None or not bool(ax.Enabled):
            return 1
        return max(1, int(ax.UsedSites))
    return n(t.XAxis), n(t.YAxis), n(t.ZAxis)


def table_get(b, name: str, layer: str = "display") -> dict:
    t = _table(b, name)
    nx, ny, nz = _dims(t)
    grid = [[[_s(_layer(t.Site[x, y, z], layer).Value) for x in range(nx)] for y in range(ny)]
            for z in range(nz)]
    return {
        "name": _s(t.DisplayName), "layer": layer, "read_only": bool(t.ReadOnly),
        "data_type": _s(t.DataType),
        "x": _axis_info(t.XAxis), "y": _axis_info(t.YAxis), "z": _axis_info(t.ZAxis),
        "shape": [nx, ny, nz],
        "values": grid,  # values[z][y][x]
    }


def _check_index(t, x: int, y: int, z: int):
    nx, ny, nz = _dims(t)
    if not (0 <= x < nx and 0 <= y < ny and 0 <= z < nz):
        raise BackendError(f"cell ({x},{y},{z}) outside table shape ({nx},{ny},{nz})")


def table_set_cells(b, name: str, cells: list[tuple[int, int, int, float]],
                    layer: str = "display", dry_run: bool = False) -> dict:
    t = _table(b, name)
    changes = []
    for x, y, z, v in cells:
        _check_index(t, x, y, z)
        lv = _layer(t.Site[x, y, z], layer)
        changes.append({"x": x, "y": y, "z": z, "old": _s(lv.Value), "new": float(v)})
    if dry_run:
        return {"name": name, "layer": layer, "dry_run": True, "changes": changes}
    for c in changes:
        _layer(t.Site[c["x"], c["y"], c["z"]], layer).Value = c["new"]
    journal.record({"op": "table.set", "name": name, "layer": layer, "changes": changes})
    return {"name": name, "layer": layer, "dry_run": False, "changed": len(changes),
            "changes": changes}


def table_reshape(b, name: str, axes: dict, dry_run: bool = False) -> dict:
    """Re-shape axes. ``axes`` maps "x"/"y"/"z" -> {"enabled": bool, "values": [...], "unit": str}.

    Axes not mentioned keep their current shape. Mirrors SampleAPI.SetupTableAxis.
    Cell values are interpolated by Tune (last ReShape argument = true, as in the sample).
    """
    t = _table(b, name)
    before = {k: _axis_info(getattr(t, f"{k.upper()}Axis")) for k in ("x", "y", "z")}
    if dry_run:
        return {"name": name, "dry_run": True, "before": before, "requested": axes}
    shapes = []
    for k in ("x", "y", "z"):
        ax = getattr(t, f"{k.upper()}Axis")
        if ax is None:
            shapes.append(None)
            continue
        shape = ax.Shape
        spec = axes.get(k)
        if spec is not None:
            if spec.get("enabled", True):
                shape.Enabled = True
                if spec.get("values") is not None:
                    shape.Values = [float(v) for v in spec["values"]]
                if spec.get("unit"):
                    shape.Unit = spec["unit"]
            else:
                shape.Enabled = False
        shapes.append(shape)
    retry_busy(t.ReShape, shapes[0], shapes[1], shapes[2], True)
    journal.record({"op": "table.reshape", "name": name, "before": before, "requested": axes})
    after = {k: _axis_info(getattr(t, f"{k.upper()}Axis")) for k in ("x", "y", "z")}
    return {"name": name, "dry_run": False, "before": before, "after": after}


# ---------------------------------------------------------------- undo
def undo_last(b, dry_run: bool = False) -> dict:
    """Revert the most recent param.set / table.set that has not been undone."""
    entry = journal.last_undoable()
    if entry is None:
        raise BackendError("nothing to undo")
    if entry["op"] == "param.set":
        p = _param(b, entry["name"])
        lv = _layer(p.Site, entry["layer"])
        res = {"undo": entry["id"], "op": "param.set", "name": entry["name"],
               "current": _s(lv.Value), "restore": entry["old"], "dry_run": dry_run}
        if not dry_run:
            lv.Value = entry["old"]
    elif entry["op"] == "table.set":
        t = _table(b, entry["name"])
        res = {"undo": entry["id"], "op": "table.set", "name": entry["name"],
               "cells": len(entry["changes"]), "dry_run": dry_run}
        if not dry_run:
            for c in reversed(entry["changes"]):
                _layer(t.Site[c["x"], c["y"], c["z"]], entry["layer"]).Value = c["old"]
    else:
        raise BackendError(f"cannot undo {entry['op']}")
    if not dry_run:
        journal.record({"op": "undo", "target": entry["id"]})
    return res
