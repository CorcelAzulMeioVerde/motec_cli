"""cli-anything-m1tune: agent-native CLI for MoTeC M1 Tune.

Two backends:
  * live  - the real M1 Tune through its COM API (Windows, Tune API licence)
  * offline - read-only inspection of .m1pkg files (any OS): ``inspect ...``

Run without a subcommand to enter the REPL. Add ``--json`` for machine output.
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import sys

import click

from cli_anything.m1tune import __version__
from cli_anything.m1tune.core import journal, m1cfg, ops, pkgfile, tablecsv
from cli_anything.m1tune.utils import tune_backend
from cli_anything.m1tune.utils.gui_backend import GuiError
from cli_anything.m1tune.utils.tune_backend import BackendError

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}


# ---------------------------------------------------------------- output
class Out:
    def __init__(self, as_json: bool):
        self.json = as_json

    def emit(self, data, human=None):
        if self.json:
            click.echo(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        elif human is not None:
            human(data)
        else:
            _human(data)


def _human(data, indent=0):
    pad = "  " * indent
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, (dict, list)) and v:
                click.echo(f"{pad}{k}:")
                _human(v, indent + 1)
            else:
                click.echo(f"{pad}{k}: {v}")
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                click.echo(f"{pad}- " + ", ".join(f"{k}={v}" for k, v in item.items()
                                                    if not isinstance(v, (dict, list))))
            else:
                click.echo(f"{pad}- {item}")
    else:
        click.echo(f"{pad}{data}")


def _print_table_grid(t: dict):
    click.echo(f"{t['name']}  ({t['layer']}, shape x={t['shape'][0]} y={t['shape'][1]} z={t['shape'][2]})")
    click.echo(tablecsv.to_csv(t).rstrip())


def handle_errors(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        ctx = click.get_current_context()
        try:
            return fn(*args, **kwargs)
        except (BackendError, GuiError, pkgfile.PackageFormatError, ValueError, KeyError, OSError) as e:
            _fail(ctx, str(e.args[0]) if isinstance(e, KeyError) and e.args else str(e), type(e).__name__)
        except Exception as e:  # COM errors carry useful text; never hide them
            _fail(ctx, f"{type(e).__name__}: {e}", "COMError")
    return wrapper


def _fail(ctx, msg, kind):
    as_json = bool(ctx.find_root().obj and ctx.find_root().obj.get("json"))
    if as_json:
        click.echo(json.dumps({"error": msg, "type": kind}, ensure_ascii=False))
    else:
        click.echo(f"Error: {msg}", err=True)
    if ctx.find_root().obj and ctx.find_root().obj.get("in_repl"):
        raise click.exceptions.Exit(1)
    sys.exit(1)


def out(ctx) -> Out:
    return Out(bool(ctx.find_root().obj.get("json")))


def backend(ctx):
    o = ctx.find_root().obj
    return tune_backend.get_backend(visible=not o.get("hidden"))


def guard_write(ctx, what: str, dry_run: bool = False):
    if dry_run:
        return
    if os.environ.get("M1TUNE_READONLY", "").strip() in ("1", "true", "yes"):
        raise BackendError(f"refusing to {what}: M1TUNE_READONLY is set")


def require_yes(yes: bool, what: str):
    if not yes:
        raise BackendError(f"{what} changes the package/ECU and cannot be undone by this CLI. "
                           "Re-run with --yes to confirm.")


# ---------------------------------------------------------------- root
@click.group(context_settings=CONTEXT_SETTINGS, invoke_without_command=True)
@click.option("--json", "as_json", is_flag=True, help="Machine-readable JSON output.")
@click.option("--hidden", is_flag=True, help="Do not make the M1 Tune window visible.")
@click.version_option(__version__, prog_name="cli-anything-m1tune")
@click.pass_context
def cli(ctx, as_json, hidden):
    """Agent-native CLI for MoTeC M1 Tune (COM API) + offline .m1pkg inspection."""
    ctx.ensure_object(dict)
    ctx.obj.setdefault("json", as_json)
    ctx.obj.setdefault("hidden", hidden)
    if as_json:
        ctx.obj["json"] = True
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


# ---------------------------------------------------------------- doctor
@cli.command()
@click.pass_context
def doctor(ctx):
    """Check the environment: OS, comtypes, type library, Tune exe, API licence."""
    o = out(ctx)
    report = {"platform": sys.platform, "python": sys.version.split()[0]}
    try:
        import comtypes  # noqa: F401
        report["comtypes"] = getattr(comtypes, "__version__", "installed")
    except ImportError:
        report["comtypes"] = None
    report["tune_exe"] = tune_backend.find_tune_exe()
    report["typelib_guid"] = tune_backend.TYPELIB_GUID
    report["typelib_versions"] = tune_backend.typelib_versions()
    report["journal"] = journal.path()
    ok = tune_backend.is_windows() and report["comtypes"] and report["typelib_versions"]
    if ok:
        try:
            b = tune_backend.TuneBackend(visible=not ctx.obj.get("hidden")).connect()
            tune_backend.set_backend(b)
            report["com_connected"] = True
            report["api_licence"] = b.is_activated()
            report["installed_packages"] = ops._count(b.app.InstalledPackages)
            report["devices"] = ops._count(b.app.Devices)
        except Exception as e:
            report["com_connected"] = False
            report["com_error"] = f"{type(e).__name__}: {e}"
    report["live_ready"] = bool(ok and report.get("com_connected") and report.get("api_licence"))
    o.emit(report)
    if not report["live_ready"]:
        ctx.exit(2)


# ---------------------------------------------------------------- app
@cli.group()
def app():
    """M1 Tune application: status, window, exit."""


@app.command("status")
@click.pass_context
@handle_errors
def app_status(ctx):
    """Licence, loaded packages, ECU connection."""
    out(ctx).emit(ops.app_status(backend(ctx)))


@app.command("show")
@click.option("--hide", is_flag=True, help="Hide instead of show.")
@click.pass_context
@handle_errors
def app_show(ctx, hide):
    """Show (or --hide) the M1 Tune window."""
    out(ctx).emit(ops.app_visible(backend(ctx), not hide))


@app.command("exit")
@click.option("--yes", is_flag=True, help="Confirm closing M1 Tune.")
@click.pass_context
@handle_errors
def app_exit(ctx, yes):
    """Close M1 Tune (unsaved changes may prompt inside Tune)."""
    require_yes(yes, "app exit")
    out(ctx).emit(ops.app_exit(backend(ctx)))


# ---------------------------------------------------------------- workspace
@cli.group()
def workspace():
    """Tune workspaces."""


@workspace.command("recent")
@click.pass_context
@handle_errors
def workspace_recent(ctx):
    """List recent workspaces."""
    out(ctx).emit(ops.workspace_recent(backend(ctx)))


@workspace.command("load")
@click.argument("path")
@click.pass_context
@handle_errors
def workspace_load(ctx, path):
    """Load a workspace folder (e.g. ...\\Workspaces\\MoTeC General)."""
    out(ctx).emit(ops.workspace_load(backend(ctx), path))


# ---------------------------------------------------------------- package
@cli.group()
def package():
    """Packages: list, load, compare, save, send."""


@package.command("list")
@click.option("--hardware", help="Filter by ECU model, e.g. M150.")
@click.option("--comment", help="Filter: substring of the package comment.")
@click.pass_context
@handle_errors
def package_list(ctx, hardware, comment):
    """List installed packages (Tune's package library)."""
    out(ctx).emit(ops.package_installed(backend(ctx), hardware, comment))


@package.command("recent")
@click.pass_context
@handle_errors
def package_recent(ctx):
    """List recently opened packages."""
    out(ctx).emit(ops.package_recent(backend(ctx)))


@package.command("load")
@click.option("--path", help="Package file path.")
@click.option("--comment", help="Exact package comment (as in 'package list').")
@click.option("--hardware", help="ECU model to disambiguate --comment.")
@click.option("--recent", type=int, help="Index into 'package recent'.")
@click.pass_context
@handle_errors
def package_load(ctx, path, comment, hardware, recent):
    """Load a package as the main package."""
    out(ctx).emit(ops.package_load(backend(ctx), path, comment, hardware, recent))


@package.command("loaded")
@click.pass_context
@handle_errors
def package_loaded(ctx):
    """Packages open in Tune (main + compare)."""
    out(ctx).emit(ops.package_loaded(backend(ctx)))


@package.command("compare")
@click.argument("path", required=False)
@click.option("--close", is_flag=True, help="Close all compare packages.")
@click.pass_context
@handle_errors
def package_compare(ctx, path, close):
    """Open PATH as a compare package, or --close compare packages."""
    b = backend(ctx)
    if close:
        out(ctx).emit(ops.package_compare_close(b))
    elif path:
        out(ctx).emit(ops.package_compare_add(b, path))
    else:
        raise BackendError("give PATH or --close")


@package.command("save")
@click.option("--yes", is_flag=True, help="Confirm saving the main package.")
@click.pass_context
@handle_errors
def package_save(ctx, yes):
    """Save the main package (required after resource changes; may reset the ECU)."""
    guard_write(ctx, "save the package")
    require_yes(yes, "package save")
    out(ctx).emit(ops.package_save(backend(ctx)))


@package.command("save-as")
@click.argument("name")
@click.option("--comment", default="", help="Package comment.")
@click.option("--yes", is_flag=True, help="Confirm.")
@click.pass_context
@handle_errors
def package_save_as(ctx, name, comment, yes):
    """Save the main package as a new package NAME."""
    guard_write(ctx, "save the package")
    require_yes(yes, "package save-as")
    out(ctx).emit(ops.package_save_as(backend(ctx), name, comment))


@package.command("send")
@click.option("--serial", type=int, help="ECU serial (default: first device).")
@click.option("--yes", is_flag=True, help="Confirm sending to the ECU.")
@click.pass_context
@handle_errors
def package_send(ctx, serial, yes):
    """Send the main package to the ECU (reprograms the ECU)."""
    guard_write(ctx, "send a package")
    require_yes(yes, "package send")
    out(ctx).emit(ops.package_send(backend(ctx), serial))


# ---------------------------------------------------------------- ecu
@cli.group()
def ecu():
    """ECU devices: list, connect, retrieve logged data."""


@ecu.command("list")
@click.pass_context
@handle_errors
def ecu_list(ctx):
    """List ECUs visible to Tune."""
    out(ctx).emit(ops.devices(backend(ctx)))


@ecu.command("connect")
@click.option("--serial", type=int, help="ECU serial (default: first device).")
@click.option("--wait", type=float, default=10.0, show_default=True, help="Seconds to wait.")
@click.pass_context
@handle_errors
def ecu_connect(ctx, serial, wait):
    """Connect to the ECU (its package becomes the main package)."""
    out(ctx).emit(ops.ecu_connect(backend(ctx), serial, wait))


@ecu.command("retrieve-log")
@click.option("--serial", type=int)
@click.pass_context
@handle_errors
def ecu_retrieve_log(ctx, serial):
    """Start logged-data download (Tune then needs a person to pick sectors)."""
    out(ctx).emit(ops.ecu_retrieve_log(backend(ctx), serial))


# ---------------------------------------------------------------- login
@cli.group()
def login():
    """Silent package login (AutoLoginManager)."""


@login.command("password")
@click.argument("user")
@click.option("--password-env", default="M1TUNE_PASSWORD", show_default=True,
              help="Environment variable holding the password (never pass it as an argument).")
@click.pass_context
@handle_errors
def login_password(ctx, user, password_env):
    """Auto-login USER with a password read from an environment variable."""
    pw = os.environ.get(password_env)
    if pw is None:
        raise BackendError(f"environment variable {password_env} is not set")
    out(ctx).emit(ops.login_password(backend(ctx), user, pw))


@login.command("key")
@click.argument("user")
@click.argument("key_file", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
@handle_errors
def login_key(ctx, user, key_file):
    """Auto-login USER with a key file."""
    out(ctx).emit(ops.login_key(backend(ctx), user, os.path.abspath(key_file)))


@login.command("guest")
@click.pass_context
@handle_errors
def login_guest(ctx):
    """Auto-login as Guest."""
    out(ctx).emit(ops.login_guest(backend(ctx)))


@login.command("off")
@click.pass_context
@handle_errors
def login_off(ctx):
    """Disable auto-login (Tune shows its security dialog again)."""
    out(ctx).emit(ops.login_disable(backend(ctx)))


# ---------------------------------------------------------------- channel
@cli.group()
def channel():
    """Live channel values (DAQ)."""


@channel.command("all")
@click.option("--filter", "flt", help="Only channels whose name contains this text.")
@click.pass_context
@handle_errors
def channel_all(ctx, flt):
    """All channels with current value and unit."""
    vals = ops.channel_all(backend(ctx))
    if flt:
        vals = [v for v in vals if flt.lower() in str(v["name"]).lower()]
    out(ctx).emit(vals)


@channel.command("get")
@click.argument("names", nargs=-1, required=True)
@click.pass_context
@handle_errors
def channel_get(ctx, names):
    """Current value of one or more channels ("ECU Uptime" or "ECU.Uptime")."""
    out(ctx).emit(ops.channel_get(backend(ctx), list(names)))


@channel.command("at")
@click.argument("names", nargs=-1, required=True)
@click.option("--time", "seconds", type=float, required=True, help="Seconds into telemetry.")
@click.pass_context
@handle_errors
def channel_at(ctx, names, seconds):
    """Channel values at a time in the telemetry display."""
    out(ctx).emit(ops.channel_at(backend(ctx), list(names), seconds))


# ---------------------------------------------------------------- param
def _limits(check_limits: str | None, name: str, value: str, layer: str, enum: bool):
    if not check_limits or enum:
        return None
    if layer != "device":
        raise BackendError("--check-limits compares device-unit values; use --layer device")
    from cli_anything.m1tune.core.catalog import Catalog, check_value
    obj = Catalog.from_package(check_limits).get(name)
    if obj is None:
        raise BackendError(f"{name!r} is not in the catalog of {check_limits}")
    return check_value(obj, float(value))


@cli.group()
def param():
    """Parameters: get, set, enumerators."""


@param.command("get")
@click.argument("name")
@click.option("--layer", type=click.Choice(ops.LAYERS), default="device", show_default=True)
@click.pass_context
@handle_errors
def param_get(ctx, name, layer):
    """Read a parameter by display name."""
    out(ctx).emit(ops.param_get(backend(ctx), name, layer))


@param.command("set", context_settings={"ignore_unknown_options": True})
@click.argument("name")
@click.argument("value")
@click.option("--enum", is_flag=True, help="VALUE is an enumerator display name.")
@click.option("--layer", type=click.Choice(ops.LAYERS), default="device", show_default=True)
@click.option("--dry-run", is_flag=True, help="Show old/new without writing.")
@click.option("--check-limits", type=click.Path(exists=True, dir_okay=False),
              help="Validate against min/max from this .m1pkg's TuneConfig.")
@click.pass_context
@handle_errors
def param_set(ctx, name, value, enum, layer, dry_run, check_limits):
    """Write a parameter (live in Tune/ECU; journaled for 'history undo')."""
    guard_write(ctx, "set a parameter", dry_run)
    err = _limits(check_limits, name, value, layer, enum)
    if err:
        raise BackendError(err)
    out(ctx).emit(ops.param_set(backend(ctx), name, value, layer, enum, dry_run))


# ---------------------------------------------------------------- table
@cli.group()
def table():
    """Tables: get, set cells, reshape axes, CSV import/export."""


@table.command("get")
@click.argument("name")
@click.option("--layer", type=click.Choice(ops.LAYERS), default="display", show_default=True)
@click.pass_context
@handle_errors
def table_get(ctx, name, layer):
    """Read a table: axes and values[z][y][x]."""
    out(ctx).emit(ops.table_get(backend(ctx), name, layer), _print_table_grid)


def _parse_cell(spec: str):
    try:
        idx, val = spec.split("=", 1)
        parts = [int(p) for p in idx.split(",")]
        while len(parts) < 3:
            parts.append(0)
        x, y, z = parts[:3]
        return x, y, z, float(val)
    except ValueError as e:
        raise BackendError(f"bad cell {spec!r}; use x,y[,z]=value e.g. 3,2=14.5") from e


@table.command("set", context_settings={"ignore_unknown_options": True})
@click.argument("name")
@click.argument("cells", nargs=-1, required=True)
@click.option("--layer", type=click.Choice(ops.LAYERS), default="display", show_default=True)
@click.option("--dry-run", is_flag=True)
@click.pass_context
@handle_errors
def table_set(ctx, name, cells, layer, dry_run):
    """Set cells: CELLS like 3,2=14.5 (x,y[,z]=value, zero-based)."""
    guard_write(ctx, "set table cells", dry_run)
    parsed = [_parse_cell(c) for c in cells]
    out(ctx).emit(ops.table_set_cells(backend(ctx), name, parsed, layer, dry_run))


def _axis_spec(values: str | None, unit: str | None, disable: bool):
    if disable:
        return {"enabled": False}
    if values is None and unit is None:
        return None
    spec = {"enabled": True}
    if values is not None:
        try:
            spec["values"] = [float(v) for v in values.split(",") if v.strip()]
        except ValueError as e:
            raise BackendError(f"bad axis values {values!r}") from e
        if spec["values"] != sorted(spec["values"]):
            raise BackendError(f"axis values must be ascending: {values}")
    if unit:
        spec["unit"] = unit
    return spec


@table.command("reshape")
@click.argument("name")
@click.option("--x", "xv", help="Comma-separated X break points.")
@click.option("--x-unit")
@click.option("--x-off", is_flag=True, help="Disable the X axis.")
@click.option("--y", "yv")
@click.option("--y-unit")
@click.option("--y-off", is_flag=True)
@click.option("--z", "zv")
@click.option("--z-unit")
@click.option("--z-off", is_flag=True)
@click.option("--dry-run", is_flag=True)
@click.pass_context
@handle_errors
def table_reshape(ctx, name, xv, x_unit, x_off, yv, y_unit, y_off, zv, z_unit, z_off, dry_run):
    """Change axis break points/units (Tune interpolates the cells). Not undoable."""
    guard_write(ctx, "reshape a table", dry_run)
    axes = {k: s for k, s in (("x", _axis_spec(xv, x_unit, x_off)),
                               ("y", _axis_spec(yv, y_unit, y_off)),
                               ("z", _axis_spec(zv, z_unit, z_off))) if s is not None}
    if not axes:
        raise BackendError("nothing to change; give --x/--y/--z (or --*-unit / --*-off)")
    out(ctx).emit(ops.table_reshape(backend(ctx), name, axes, dry_run))


@table.command("export")
@click.argument("name")
@click.argument("csv_file", type=click.Path(dir_okay=False, writable=True))
@click.option("--layer", type=click.Choice(ops.LAYERS), default="display", show_default=True)
@click.pass_context
@handle_errors
def table_export(ctx, name, csv_file, layer):
    """Export a table to CSV (X across, Y down, one block per Z)."""
    t = ops.table_get(backend(ctx), name, layer)
    with open(csv_file, "w", encoding="utf-8", newline="") as f:
        f.write(tablecsv.to_csv(t))
    out(ctx).emit({"exported": os.path.abspath(csv_file), "shape": t["shape"], "layer": layer})


@table.command("import")
@click.argument("name")
@click.argument("csv_file", type=click.Path(exists=True, dir_okay=False))
@click.option("--layer", type=click.Choice(ops.LAYERS), default="display", show_default=True)
@click.option("--dry-run", is_flag=True)
@click.pass_context
@handle_errors
def table_import(ctx, name, csv_file, layer, dry_run):
    """Write cell values from CSV (shape must match; only changed cells are written)."""
    guard_write(ctx, "import table values", dry_run)
    b = backend(ctx)
    cur = ops.table_get(b, name, layer)
    with open(csv_file, encoding="utf-8") as f:
        grid = tablecsv.parse_csv(f.read())
    cells = tablecsv.cells_from_grid(grid, tuple(cur["shape"]))
    changed = [c for c in cells if cur["values"][c[2]][c[1]][c[0]] != c[3]]
    if not changed:
        out(ctx).emit({"name": name, "changed": 0, "note": "CSV equals current values"})
        return
    out(ctx).emit(ops.table_set_cells(b, name, changed, layer, dry_run))


# ---------------------------------------------------------------- history
@cli.group()
def history():
    """Journal of changes made by this CLI; undo."""


@history.command("list")
@click.option("--limit", type=int, default=20, show_default=True)
@click.pass_context
@handle_errors
def history_list(ctx, limit):
    """Show the last journal entries."""
    entries = journal.read_all()[-limit:]
    out(ctx).emit({"journal": journal.path(), "entries": entries})


@history.command("undo")
@click.option("--dry-run", is_flag=True)
@click.pass_context
@handle_errors
def history_undo(ctx, dry_run):
    """Revert the last param/table cell change made through this CLI."""
    guard_write(ctx, "undo", dry_run)
    out(ctx).emit(ops.undo_last(backend(ctx), dry_run))


# ---------------------------------------------------------------- inspect (offline)
@cli.group()
def inspect():
    """Offline, read-only .m1pkg inspection (any OS, no Tune needed)."""


@inspect.command("summary")
@click.argument("pkg", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
@handle_errors
def inspect_summary(ctx, pkg):
    """Package metadata: project, ECU model, firmware, dates, embedded files."""
    out(ctx).emit(pkgfile.summary(pkg))


@inspect.command("scan")
@click.argument("folder", type=click.Path(exists=True, file_okay=False), required=False)
@click.pass_context
@handle_errors
def inspect_scan(ctx, folder):
    """Summarise every .m1pkg in FOLDER (default: ~/Documents/MoTeC/M1/Packages)."""
    folder = folder or os.path.join(os.path.expanduser("~"), "Documents", "MoTeC", "M1", "Packages")
    if not os.path.isdir(folder):
        raise BackendError(f"folder not found: {folder}")
    rows = []
    for fn in sorted(os.listdir(folder)):
        if not fn.lower().endswith(".m1pkg"):
            continue
        fp = os.path.join(folder, fn)
        try:
            s = pkgfile.summary(fp)
            rows.append({k: s[k] for k in ("file", "project", "comment", "hardware",
                                           "firmware_version", "modified_utc")})
        except Exception as e:
            rows.append({"file": fp, "error": str(e)})
    out(ctx).emit(rows)


@inspect.command("meta")
@click.argument("pkg", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
@handle_errors
def inspect_meta(ctx, pkg):
    """Full header dictionary of the package."""
    out(ctx).emit(pkgfile.metadata(pkgfile.load(pkg)))


@inspect.command("tree")
@click.argument("pkg", type=click.Path(exists=True, dir_okay=False))
@click.option("--depth", type=int, default=3, show_default=True)
@click.pass_context
@handle_errors
def inspect_tree(ctx, pkg, depth):
    """Chunk structure (for format debugging)."""
    out(ctx).emit(pkgfile.tree(pkgfile.load(pkg), max_depth=depth))


@inspect.command("extract")
@click.argument("pkg", type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--out-dir", required=True, type=click.Path(file_okay=False))
@click.pass_context
@handle_errors
def inspect_extract(ctx, pkg, out_dir):
    """Write the embedded A2L and TuneConfig XML to OUT_DIR."""
    out(ctx).emit(pkgfile.extract(pkg, out_dir))


@inspect.command("objects")
@click.argument("pkg", type=click.Path(exists=True, dir_okay=False))
@click.option("--search", "text", help="Words that must all appear in the name.")
@click.option("--kind", type=click.Choice(["parameter", "table", "channel"]))
@click.option("--tag", help="Only objects with this tag (e.g. Tune, Setup, Engine).")
@click.option("--limit", type=int, default=50, show_default=True)
@click.pass_context
@handle_errors
def inspect_objects(ctx, pkg, text, kind, tag, limit):
    """Search channel/parameter/table definitions (names, units, limits, axes)."""
    from cli_anything.m1tune.core.catalog import Catalog
    cat = Catalog.from_package(pkg)
    res = cat.search(text, kind, tag, limit if limit > 0 else None)
    out(ctx).emit({"counts": cat.counts(), "matches": [o.to_dict() for o in res]},
                  lambda d: [click.echo(f"{m['kind']:9} {m['display_name']}  "
                                        f"[{m.get('type')}{' ' + m['unit'] if m.get('unit') else ''}]"
                                        + (f" min={m['min']}" if m.get('min') is not None else "")
                                        + (f" max={m['max']}" if m.get('max') is not None else ""))
                             for m in d["matches"]])


@inspect.command("describe")
@click.argument("pkg", type=click.Path(exists=True, dir_okay=False))
@click.argument("name")
@click.pass_context
@handle_errors
def inspect_describe(ctx, pkg, name):
    """Full definition and help text of one object (dotted or display name)."""
    from cli_anything.m1tune.core.catalog import Catalog
    obj = Catalog.from_package(pkg).get(name)
    if obj is None:
        raise BackendError(f"{name!r} not found; try 'inspect objects --search'")
    out(ctx).emit(obj.to_dict(with_help=True))


# ---------------------------------------------------------------- config (.m1cfg, no licence)
def _cfg_catalog(pkg):
    if not pkg:
        return None
    from cli_anything.m1tune.core.catalog import Catalog
    return Catalog.from_package(pkg)


def _cfg_check(cat, name: str, values: list):
    """Validate values (internal units) against the package catalog: min/max, enum names."""
    if cat is None:
        return
    obj = cat.get(name) or (cat.get(name[:-6]) if name.endswith(".Value") else None)
    if obj is None:
        raise BackendError(f"{name!r} is not in the package catalog; cannot check limits")
    for v in values:
        if obj.enum:
            names = {e["name"].lower() for e in obj.enum}
            if str(v).lower() not in names:
                raise BackendError(f"{v!r} is not a valid option of {name}: "
                                   + ", ".join(e["name"] for e in obj.enum[:30]))
        elif isinstance(v, (int, float)):
            from cli_anything.m1tune.core.catalog import check_value
            err = check_value(obj, v)
            if err:
                raise BackendError(err)


def _cfg_save(ctx, cfg, src, output, in_place, result):
    if not output and not in_place:
        raise BackendError("give -o OUT.m1cfg (or --in-place to overwrite the input)")
    dest = src if in_place else output
    cfg.save(dest)
    result["written"] = os.path.abspath(dest)
    out(ctx).emit(result)


def _cfg_value(item, raw: str, display: bool):
    if item.type == "enum":
        return raw
    unit = item.unit
    v = float(raw) if item.type in ("f32", "s32e7") else raw
    return m1cfg.from_display(unit, v) if display else v


def _gui(ctx):
    from cli_anything.m1tune.utils.gui_backend import TuneGui
    return TuneGui(timeout=ctx.find_root().obj.get("gui_timeout", 30.0)).connect()


_cfg_out = click.option("-o", "--output", type=click.Path(dir_okay=False),
                        help="Write the edited configuration here.")
_cfg_inplace = click.option("--in-place", is_flag=True, help="Overwrite the input file.")
_cfg_check_opt = click.option("--check", "check_pkg", type=click.Path(exists=True, dir_okay=False),
                              help="Validate min/max and enum options against this .m1pkg.")
_cfg_display = click.option("--display-units", is_flag=True,
                            help="Values in user units (rpm, kPa, km/h) instead of M1 internal "
                                 "units (deg/s, Pa, m/s).")
_cfg_file = click.argument("cfg", type=click.Path(exists=True, dir_okay=False))


@cli.group()
def config():
    """Configuration files (.m1cfg) via M1 Tune's own Export/Import menus. No API licence.

    'export' and 'import' drive the Tune window (Windows, PC must be idle);
    everything else works offline on the file, any OS.
    """


@config.command("gui-status")
@click.pass_context
@handle_errors
def config_gui_status(ctx):
    """Is M1 Tune running and idle (no dialog open)?"""
    out(ctx).emit(_gui(ctx).status())


@config.command("export")
@click.argument("path", type=click.Path(dir_okay=False))
@click.option("--overwrite", is_flag=True, help="Replace PATH if it exists.")
@click.pass_context
@handle_errors
def config_export(ctx, path, overwrite):
    """File > Export Configuration (all items) of the open package to PATH."""
    res = _gui(ctx).export_config(path, overwrite)
    res.update(m1cfg.load(res["path"]).counts())
    out(ctx).emit(res)


@config.command("import")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--yes", is_flag=True, help="Really import (changes the open package at once).")
@click.option("--verify-base", type=click.Path(exists=True, dir_okay=False),
              help="Export taken right before; after the import, export again and report every "
                   "difference from BASE+PATH (what Tune changed beyond the file).")
@click.option("--max-items", type=int, default=20, show_default=True,
              help="Refuse files with more items than this (a full re-import was seen to reset "
                   "sensor proxies and tables).")
@click.pass_context
@handle_errors
def config_import(ctx, path, yes, verify_base, max_items):
    """File > Import Configuration from PATH.

    M1 Tune imports as soon as the file is opened; there is no confirmation.
    Without --yes this only opens and cancels the file dialog. With --yes it
    imports; Package Auto Save then writes it into the package. Import small
    files from 'config changes', never a whole export.
    """
    cfg = m1cfg.load(path)
    n = sum(1 for _ in cfg.items())
    if yes:
        guard_write(ctx, "import a configuration")
        if n > max_items:
            raise BackendError(f"{path} has {n} items (> --max-items {max_items}). Importing a full "
                               "export changed sensor proxies and tables on the real PC; import "
                               "only the changes ('config changes BASE EDITED -o OUT').")
    gui = _gui(ctx)
    res = gui.import_config(path, apply=yes)
    res["items_in_file"] = n
    if yes:
        res["note"] = ("Imported into the open package; Tune's Package Auto Save will save it. "
                       "Nothing is sent to the ECU until the package is sent.")
        if verify_base:
            import tempfile
            tmp = os.path.join(tempfile.mkdtemp(prefix="m1cfg-verify-"), "after.m1cfg")
            gui.export_config(tmp)
            expected = m1cfg.merge(m1cfg.load(verify_base), cfg)
            d = m1cfg.diff(expected, m1cfg.load(tmp))
            res["verify"] = {"after_export": tmp,
                             "unexpected_changes": len(d["changed"]),
                             "new_items": d["only_in_b"], "missing_items": d["only_in_a"],
                             "changed": [{k: v for k, v in c.items() if k != "cells"}
                                         for c in d["changed"]]}
    out(ctx).emit(res)


@config.command("summary")
@_cfg_file
@click.pass_context
@handle_errors
def config_summary(ctx, cfg):
    """Counts and header of a .m1cfg."""
    c = m1cfg.load(cfg)
    out(ctx).emit({"file": os.path.abspath(cfg), **c.attrs, **c.counts()})


@config.command("list")
@_cfg_file
@click.option("--search", "text", help="Words that must all appear in the name.")
@click.option("--kind", type=click.Choice(["parameter", "table"]))
@click.option("--limit", type=int, default=50, show_default=True)
@click.pass_context
@handle_errors
def config_list(ctx, cfg, text, kind, limit):
    """Items in the file with their values (parameters) or shapes (tables)."""
    c = m1cfg.load(cfg)
    rows = []
    for i in c.search(text, kind, limit if limit > 0 else None):
        if isinstance(i, m1cfg.Parameter):
            rows.append({"kind": "parameter", "name": i.name, "value": i.value,
                         "unit": i.unit, "type": i.type})
        else:
            rows.append({"kind": "table", "name": i.name, "shape": list(i.shape),
                         "unit": i.body.unit, "type": i.body.type})
    out(ctx).emit(rows)


@config.command("get")
@_cfg_file
@click.argument("name")
@_cfg_display
@click.option("--csv", "csv_path", type=click.Path(dir_okay=False), help="Tables: write CSV here.")
@click.pass_context
@handle_errors
def config_get(ctx, cfg, name, display_units, csv_path):
    """One parameter value or a whole table (values[z][y][x])."""
    item = m1cfg.load(cfg).find(name)
    d = item.to_dict()
    if display_units:
        conv = m1cfg.to_display
        if d["kind"] == "parameter":
            d["value"], d["unit"] = conv(d["unit"], d["value"]), m1cfg.display_unit(d["unit"])
        else:
            for a in ("x", "y", "z"):
                if d.get(a):
                    u = d[a]["unit"]
                    d[a]["values"] = [conv(u, v) for v in d[a]["values"]]
                    d[a]["unit"] = m1cfg.display_unit(u)
            u = d["unit"]
            d["values"] = [[[conv(u, v) for v in row] for row in blk] for blk in d["values"]]
            d["unit"] = m1cfg.display_unit(u)
    if d["kind"] == "table" and csv_path:
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            f.write(tablecsv.to_csv(d))
        d = {"name": d["name"], "shape": d["shape"], "csv": os.path.abspath(csv_path)}
    out(ctx).emit(d, _print_table_grid if d.get("kind") == "table" else None)


@config.command("set", context_settings={"ignore_unknown_options": True})
@_cfg_file
@click.argument("name")
@click.argument("value")
@_cfg_out
@_cfg_inplace
@_cfg_check_opt
@_cfg_display
@click.pass_context
@handle_errors
def config_set(ctx, cfg, name, value, output, in_place, check_pkg, display_units):
    """Set a parameter in the file (enum text, number, 0x.. for u32)."""
    c = m1cfg.load(cfg)
    p = c.find(name, "parameter")
    v = _cfg_value(p, value, display_units)
    _cfg_check(_cfg_catalog(check_pkg), p.name, [m1cfg.decode(p.type, m1cfg.encode(p.type, v, p.cell.raw))])
    _cfg_save(ctx, c, cfg, output, in_place, c.set_parameter(p.name, v))


@config.command("cells", context_settings={"ignore_unknown_options": True})
@_cfg_file
@click.argument("name")
@click.argument("cells", nargs=-1, required=True)
@_cfg_out
@_cfg_inplace
@_cfg_check_opt
@_cfg_display
@click.pass_context
@handle_errors
def config_cells(ctx, cfg, name, cells, output, in_place, check_pkg, display_units):
    """Set table cells: CELLS like 3,2=14.5 (x,y[,z]=value, zero-based)."""
    c = m1cfg.load(cfg)
    t = c.find(name, "table")
    parsed = [_parse_cell(s) for s in cells]
    if display_units:
        parsed = [(x, y, z, m1cfg.from_display(t.body.unit, v)) for x, y, z, v in parsed]
    _cfg_check(_cfg_catalog(check_pkg), t.name, [v for *_, v in parsed])
    _cfg_save(ctx, c, cfg, output, in_place, c.set_cells(t.name, parsed))


@config.command("axis", context_settings={"ignore_unknown_options": True})
@_cfg_file
@click.argument("name")
@click.argument("axis", type=click.Choice(["x", "y", "z", "X", "Y", "Z"]))
@click.argument("values")
@_cfg_out
@_cfg_inplace
@_cfg_display
@click.pass_context
@handle_errors
def config_axis(ctx, cfg, name, axis, values, output, in_place, display_units):
    """Replace axis breakpoints (comma separated, same count as now)."""
    c = m1cfg.load(cfg)
    t = c.find(name, "table")
    p = t.part(axis.upper())
    if p is None:
        raise BackendError(f"{t.name} has no {axis.upper()} axis")
    vals = [s.strip() for s in values.split(",") if s.strip()]
    if p.type != "enum":
        vals = [float(v) for v in vals]
        if display_units:
            vals = [m1cfg.from_display(p.unit, v) for v in vals]
    _cfg_save(ctx, c, cfg, output, in_place, c.set_axis(t.name, axis, vals))


@config.command("table-import")
@_cfg_file
@click.argument("name")
@click.argument("csv_path", type=click.Path(exists=True, dir_okay=False))
@_cfg_out
@_cfg_inplace
@_cfg_check_opt
@_cfg_display
@click.pass_context
@handle_errors
def config_table_import(ctx, cfg, name, csv_path, output, in_place, check_pkg, display_units):
    """Replace a table body from CSV (layout of 'config get --csv'); axes are not changed."""
    c = m1cfg.load(cfg)
    t = c.find(name, "table")
    with open(csv_path, encoding="utf-8") as f:
        grid = tablecsv.parse_csv(f.read())
    cells = tablecsv.cells_from_grid(grid, t.shape)
    if display_units:
        cells = [(x, y, z, m1cfg.from_display(t.body.unit, v)) for x, y, z, v in cells]
    _cfg_check(_cfg_catalog(check_pkg), t.name, [v for *_, v in cells])
    _cfg_save(ctx, c, cfg, output, in_place, c.set_cells(t.name, cells))


@config.command("diff")
@click.argument("a", type=click.Path(exists=True, dir_okay=False))
@click.argument("b", type=click.Path(exists=True, dir_okay=False))
@click.option("--tol", type=float, default=0.0, help="Relative tolerance for numbers.")
@click.option("--max-cells", type=int, default=50, show_default=True,
              help="Cells listed per table (0 = all).")
@click.pass_context
@handle_errors
def config_diff(ctx, a, b, tol, max_cells):
    """What changed from A to B."""
    d = m1cfg.diff(m1cfg.load(a), m1cfg.load(b), tol)
    if max_cells > 0:
        for ch in d["changed"]:
            if "cells" in ch and len(ch["cells"]) > max_cells:
                ch["cells"] = ch["cells"][:max_cells]
                ch["truncated"] = True
    out(ctx).emit(d)


@config.command("changes")
@click.argument("base", type=click.Path(exists=True, dir_okay=False))
@click.argument("edited", type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--output", required=True, type=click.Path(dir_okay=False))
@click.pass_context
@handle_errors
def config_changes(ctx, base, edited, output):
    """Write only the items of EDITED that differ from BASE (smaller file to import)."""
    a, b = m1cfg.load(base), m1cfg.load(edited)
    d = m1cfg.diff(a, b)
    names = [ch["name"] for ch in d["changed"]] + d["only_in_b"]
    if not names:
        raise BackendError("no differences; nothing to write")
    sub = b.subset(names)
    sub.save(output)
    out(ctx).emit({"written": os.path.abspath(output), "items": names, **sub.counts()})


# ---------------------------------------------------------------- repl
@cli.command()
@click.pass_context
def repl(ctx):
    """Interactive session (one COM connection kept open)."""
    from cli_anything.m1tune.utils.repl_skin import ReplSkin
    skin = ReplSkin("m1tune", version=__version__)
    skin.print_banner()
    root = ctx.find_root()
    root.obj["in_repl"] = True
    session = skin.create_prompt_session()
    groups = {name: (cmd.help or "").split("\n")[0] for name, cmd in cli.commands.items()
              if name != "repl"}
    while True:
        try:
            line = skin.get_input(session, project_name="M1 Tune")
        except (EOFError, KeyboardInterrupt):
            break
        line = (line or "").strip()
        if not line:
            continue
        if line in ("exit", "quit", "q"):
            break
        if line in ("help", "?"):
            skin.help(groups)
            continue
        try:
            args = shlex.split(line, posix=os.name != "nt")
        except ValueError as e:
            skin.error(str(e))
            continue
        json_flag = root.obj.get("json")
        try:
            cli.main(args=args, prog_name="m1tune", standalone_mode=False, obj=root.obj)
        except click.exceptions.Exit:
            pass
        except click.ClickException as e:
            e.show()
        except SystemExit:
            pass
        finally:
            root.obj["json"] = json_flag  # a per-line --json must not stick
    skin.print_goodbye()


def main():
    cli(obj={})


if __name__ == "__main__":
    main()
