"""cli-anything-c1212: agent-native CLI for the MoTeC C1212 dash logger.

Backends (no MoTeC API licence needed):

* ``data``  - read the JSON written by Dash Manager's File > Export User Data
              (any OS): channels, pins, CAN, logging, alarms, maths, diff
* ``file``  - offline read-only inspection of .c1212v65 / .CC9 / .CR9 / .LN1
* ``gui``   - drive the running Dash Manager to export that JSON (Windows)
* ``dash``  - Dash Manager's documented command line: send config, get logs
              (Windows; writes to the dash only with ``--yes``)

Run without a subcommand to enter the REPL. Add ``--json`` for machine output.
"""

from __future__ import annotations

import csv
import functools
import io
import json
import os
import shlex
import sys

import click

from cli_anything.c1212 import __version__
from cli_anything.c1212.core import cfgfile, userdata
from cli_anything.c1212.utils import dm_backend
from cli_anything.c1212.utils.dm_backend import DashManagerError

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}


# ---------------------------------------------------------------- output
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
                click.echo(f"{pad}- " + ", ".join(f"{k}={_short(v)}" for k, v in item.items()
                                                    if v not in ("", None, [], {})))
            else:
                click.echo(f"{pad}- {item}")
    else:
        click.echo(f"{pad}{data}")


def _short(v):
    if isinstance(v, list):
        return "; ".join(map(str, v))
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return v


def emit(ctx, data, human=None):
    if ctx.find_root().obj.get("json"):
        click.echo(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    elif human:
        human(data)
    else:
        _human(data)


def handle_errors(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        ctx = click.get_current_context()
        try:
            return fn(*args, **kwargs)
        except (DashManagerError, cfgfile.ConfigFormatError, userdata.UserDataError,
                ValueError, KeyError, OSError) as e:
            msg = str(e.args[0]) if isinstance(e, KeyError) and e.args else str(e)
            _fail(ctx, msg, type(e).__name__)
        except Exception as e:  # pywinauto/COM errors: never hide the text
            _fail(ctx, f"{type(e).__name__}: {e}", "Error")
    return wrapper


def _fail(ctx, msg, kind):
    root = ctx.find_root().obj or {}
    if root.get("json"):
        click.echo(json.dumps({"error": msg, "type": kind}, ensure_ascii=False))
    else:
        click.echo(f"Error: {msg}", err=True)
    if root.get("in_repl"):
        raise click.exceptions.Exit(1)
    sys.exit(1)


def require_yes(yes: bool, what: str):
    if not yes:
        raise DashManagerError(f"{what} talks to the dash and cannot be undone by this CLI. "
                               "Re-run with --yes to confirm (or --dry-run to see the command).")
    if os.environ.get("C1212_READONLY", "").strip().lower() in ("1", "true", "yes"):
        raise DashManagerError(f"refusing to {what}: C1212_READONLY is set")


def _load(path):
    return userdata.load(path)


# ---------------------------------------------------------------- root
@click.group(context_settings=CONTEXT_SETTINGS, invoke_without_command=True)
@click.option("--json", "as_json", is_flag=True, help="Machine-readable JSON output.")
@click.version_option(__version__, prog_name="cli-anything-c1212")
@click.pass_context
def cli(ctx, as_json):
    """Agent-native CLI for the MoTeC C1212 dash (Dash Manager 6.5x)."""
    ctx.ensure_object(dict)
    if as_json:
        ctx.obj["json"] = True
    ctx.obj.setdefault("json", False)
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_context
@handle_errors
def doctor(ctx):
    """Check OS, pywinauto, Dash Manager install and whether it is open."""
    rep = {"platform": sys.platform, "python": sys.version.split()[0],
           "dash_manager_exe": dm_backend.find_exe(), "config_dir": dm_backend.config_dir(),
           "config_dir_exists": os.path.isdir(dm_backend.config_dir())}
    try:
        import pywinauto
        rep["pywinauto"] = getattr(pywinauto, "__version__", "installed")
    except ImportError:
        rep["pywinauto"] = None
    rep["running"] = dm_backend.is_running()
    if rep["running"] and rep["pywinauto"]:
        rep["gui"] = dm_backend.DashManagerGui().connect().status()
    rep["gui_ready"] = bool(sys.platform == "win32" and rep["pywinauto"] and rep["running"])
    rep["offline_ready"] = True
    emit(ctx, rep)


# ---------------------------------------------------------------- configs
@cli.command("configs")
@click.option("--dir", "directory", default=None, help="Config folder (default Documents\\MoTeC\\Dash\\Config).")
@click.option("--backups", is_flag=True, help="Include Save Backups / From Dash Backups.")
@click.pass_context
@handle_errors
def configs(ctx, directory, backups):
    """List .c1212v65 configuration files."""
    emit(ctx, dm_backend.list_configs(directory, backups))


# ---------------------------------------------------------------- gui
@cli.group()
def gui():
    """Drive the running Dash Manager (Windows, PC idle)."""


@gui.command("status")
@click.pass_context
@handle_errors
def gui_status(ctx):
    """Window title, open configuration and open dialogs."""
    emit(ctx, dm_backend.DashManagerGui().connect().status())


@gui.command("export")
@click.argument("out", type=click.Path(dir_okay=False))
@click.option("--expect", default=None, help="Fail unless the open configuration name contains this.")
@click.option("--overwrite", is_flag=True, help="Replace OUT if it exists.")
@click.option("--timeout", default=60.0, show_default=True)
@click.pass_context
@handle_errors
def gui_export(ctx, out, expect, overwrite, timeout):
    """File > Export User Data of the OPEN configuration -> OUT.json.

    Only writes OUT. Does not save, send or change the configuration.
    """
    g = dm_backend.DashManagerGui(timeout=timeout).connect()
    res = g.export_userdata(out, expect=expect, overwrite=overwrite)
    res["summary"] = userdata.summary(userdata.load(res["path"]))
    emit(ctx, res)


# ---------------------------------------------------------------- data (JSON export)
@cli.group()
def data():
    """Read a Dash Manager 'Export User Data' JSON (any OS)."""


def _jsonfile(f):
    return click.argument("jsonfile", type=click.Path(exists=True, dir_okay=False))(f)


@data.command("summary")
@_jsonfile
@click.pass_context
@handle_errors
def data_summary(ctx, jsonfile):
    """Counts per area: pins, CAN sections, logging, alarms, maths."""
    emit(ctx, userdata.summary(_load(jsonfile)))


@data.command("pins")
@_jsonfile
@click.option("--kind", type=click.Choice(["all", "input", "internal", "output"]), default="all")
@click.pass_context
@handle_errors
def data_pins(ctx, jsonfile, kind):
    """Input/internal/output pins with channel and calibration."""
    emit(ctx, userdata.pins(_load(jsonfile), kind))


@data.command("can")
@_jsonfile
@click.option("--bus", default=None, help='"CAN 1" or "CAN 2".')
@click.pass_context
@handle_errors
def data_can(ctx, jsonfile, bus):
    """CAN sections (templates): direction, address, rate, signal count."""
    emit(ctx, userdata.can_sections(_load(jsonfile), bus))


@data.command("section")
@_jsonfile
@click.argument("name")
@click.option("--raw", is_flag=True, help="Print the section exactly as exported.")
@click.pass_context
@handle_errors
def data_section(ctx, jsonfile, name, raw):
    """One CAN/RS232 section and its signals (name substring or section number)."""
    s = userdata.find_section(_load(jsonfile), name)
    if raw:
        emit(ctx, s)
        return
    head = {k: v for k, v in s.items() if k not in ("received channels", "transmitted channels", "channels")}
    head["signals"] = userdata.section_channels(s)
    emit(ctx, head)


@data.command("logging")
@_jsonfile
@click.option("--search", default=None)
@click.pass_context
@handle_errors
def data_logging(ctx, jsonfile, search):
    """Logged channels and rates."""
    rows = userdata.logging_channels(_load(jsonfile))
    if search:
        rows = [r for r in rows if search.lower() in str(r.get("name", "")).lower()]
    emit(ctx, rows)


@data.command("alarms")
@_jsonfile
@click.pass_context
@handle_errors
def data_alarms(ctx, jsonfile):
    """Alarms: message, conditions, modes, acknowledgement."""
    emit(ctx, userdata.alarms(_load(jsonfile)))


@data.command("display")
@_jsonfile
@click.pass_context
@handle_errors
def data_display(ctx, jsonfile):
    """Channels sent to the display (Display Creator) and their rates."""
    emit(ctx, userdata.display_channels(_load(jsonfile)))


@data.command("telemetry")
@_jsonfile
@click.pass_context
@handle_errors
def data_telemetry(ctx, jsonfile):
    """Telemetry channels, groups and rates."""
    emit(ctx, userdata.telemetry_channels(_load(jsonfile)))


@data.command("conditions")
@_jsonfile
@click.pass_context
@handle_errors
def data_conditions(ctx, jsonfile):
    """User conditions."""
    emit(ctx, userdata.conditions(_load(jsonfile)))


@data.command("calc")
@_jsonfile
@click.argument("kind")
@click.pass_context
@handle_errors
def data_calc(ctx, jsonfile, kind):
    """A calculations block: timers, constants, 'bit combine', 'up / down counters' ..."""
    emit(ctx, userdata.calc(_load(jsonfile), kind))


@data.command("tables")
@_jsonfile
@click.pass_context
@handle_errors
def data_tables(ctx, jsonfile):
    """List 2D/3D tables."""
    emit(ctx, userdata.tables(_load(jsonfile)))


@data.command("table")
@_jsonfile
@click.argument("ref")
@click.option("--csv", "as_csv", is_flag=True, help="Print as CSV grid.")
@click.pass_context
@handle_errors
def data_table(ctx, jsonfile, ref, as_csv):
    """One table by output channel name or 2D:n / 3D:n."""
    t = userdata.table(_load(jsonfile), ref)
    if as_csv and not ctx.find_root().obj.get("json"):
        buf = io.StringIO()
        csv.writer(buf).writerows(userdata.table_grid(t))
        click.echo(buf.getvalue().rstrip())
    else:
        emit(ctx, dict(t, grid=userdata.table_grid(t)))


@data.command("channel")
@_jsonfile
@click.argument("name")
@click.pass_context
@handle_errors
def data_channel(ctx, jsonfile, name):
    """Where a channel is produced/used (pins, CAN, logging, display, telemetry ...)."""
    use = userdata.channel_usage(_load(jsonfile))
    hits = {k: v for k, v in use.items() if name.lower() == k.lower()} or \
        {k: v for k, v in use.items() if name.lower() in k.lower()}
    if not hits:
        raise KeyError(f"channel {name!r} is not referenced in this export")
    emit(ctx, hits)


@data.command("search")
@_jsonfile
@click.argument("text")
@click.option("--limit", default=200, show_default=True)
@click.pass_context
@handle_errors
def data_search(ctx, jsonfile, text, limit):
    """Every value or key path containing TEXT."""
    emit(ctx, userdata.search(_load(jsonfile), text, limit))


@data.command("get")
@_jsonfile
@click.argument("path", default=".")
@click.pass_context
@handle_errors
def data_get(ctx, jsonfile, path):
    """Raw value at a path, e.g. 'functions.logging.base rate' or 'functions/alarms/alarms[0]'."""
    v = userdata.get_path(_load(jsonfile), path)
    if ctx.find_root().obj.get("json") or isinstance(v, (dict, list)):
        click.echo(json.dumps(v, indent=2, ensure_ascii=False))
    else:
        click.echo(v)


@data.command("diff")
@click.argument("a", type=click.Path(exists=True, dir_okay=False))
@click.argument("b", type=click.Path(exists=True, dir_okay=False))
@click.option("--by-position", is_flag=True, help="Compare lists by index instead of by name.")
@click.pass_context
@handle_errors
def data_diff(ctx, a, b, by_position):
    """Differences between two exports (lists of named items matched by name)."""
    d = userdata.diff(_load(a), _load(b), ignore_order=not by_position)

    def human(r):
        for x in r["changed"]:
            click.echo(f"~ {x['path']}: {x['a']!r} -> {x['b']!r}")
        for x in r["removed"]:
            click.echo(f"- {x['path']}: {x['a']!r}")
        for x in r["added"]:
            click.echo(f"+ {x['path']}: {x['b']!r}")
        click.echo(f"{r['counts']}")
    emit(ctx, d, human)


# ---------------------------------------------------------------- file (offline binary)
@cli.group("file")
def file_():
    """Offline read-only inspection of .c1212v65 / .CC9 / .CR9 / .LN1."""


@file_.command("info")
@click.argument("cfg", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
@handle_errors
def file_info(ctx, cfg):
    """Name, comments, CAN/RS232 templates, alarms, display project."""
    emit(ctx, cfgfile.read_config(cfg))


@file_.command("check")
@click.argument("cfg", type=click.Path(exists=True, dir_okay=False))
@click.argument("jsonfile", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
@handle_errors
def file_check(ctx, cfg, jsonfile):
    """Cross-check the offline reader against a JSON export of the same config."""
    emit(ctx, cfgfile.compare_with_userdata(cfgfile.read_config(cfg), _load(jsonfile)))


@file_.command("compare")
@click.argument("a", type=click.Path(exists=True, dir_okay=False))
@click.argument("b", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
@handle_errors
def file_compare(ctx, a, b):
    """Quick offline comparison of two .c1212v65 (templates, alarms, comments, bytes)."""
    ca, cb = cfgfile.read_config(a), cfgfile.read_config(b)
    ra, rb = open(a, "rb").read(), open(b, "rb").read()
    n = min(len(ra), len(rb))
    diff_bytes = sum(1 for i in range(16, n) if ra[i] != rb[i]) + abs(len(ra) - len(rb))
    na, nb = {t["name"] for t in ca["can_templates"]}, {t["name"] for t in cb["can_templates"]}
    emit(ctx, {"a": ca["name"], "b": cb["name"], "bytes_differing_after_header": diff_bytes,
               "can_added": sorted(nb - na), "can_removed": sorted(na - nb),
               "alarms_a": [x["message"] for x in ca["alarms"]],
               "alarms_b": [x["message"] for x in cb["alarms"]],
               "comments_changed": ca["comments"] != cb["comments"],
               "note": "for value-level differences export both to JSON and use 'data diff'"})


@file_.command("lib")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
@handle_errors
def file_lib(ctx, path):
    """Header and chunks of a .CC9/.CR9 (comms) or .LN1 (logging) setup file."""
    emit(ctx, cfgfile.read_library_file(path))


@file_.command("library")
@click.option("--kind", type=click.Choice(["comms", "logging", "templates"]), default="comms")
@click.option("--search", default=None)
@click.pass_context
@handle_errors
def file_library(ctx, kind, search):
    """List Dash Manager's bundled comms templates / logging setups / config templates."""
    d = dm_backend.library_dirs()[kind]
    if not os.path.isdir(d):
        raise DashManagerError(f"folder not found: {d}")
    rows = [{"file": f, "path": os.path.join(d, f)} for f in sorted(os.listdir(d))
            if not search or search.lower() in f.lower()]
    emit(ctx, rows)


# ---------------------------------------------------------------- dash (command line)
@cli.group()
def dash():
    """Dash Manager's documented command line (Windows; Dash Manager closed)."""


def _run(ctx, args, dry_run):
    if dry_run:
        emit(ctx, {"dry_run": True, "args": args})
        return
    emit(ctx, dm_backend.run_cmdline(args))


@dash.command("send")
@click.argument("cfg", type=click.Path(exists=True, dir_okay=False))
@click.option("--connection", default=None, help="Connection name as set up in Dash Manager.")
@click.option("--yes", is_flag=True, help="Really send the configuration to the dash.")
@click.option("--dry-run", is_flag=True, help="Only print the command line.")
@click.pass_context
@handle_errors
def dash_send(ctx, cfg, connection, yes, dry_run):
    """Send Configuration CFG to the connected dash (-s). UNTESTED switch."""
    args = dm_backend.build_cmdline(dm_backend.find_exe() or dm_backend.DEFAULT_EXE,
                                    send=os.path.abspath(cfg), connection=connection)
    if not dry_run:
        require_yes(yes, "send configuration")
    _run(ctx, args, dry_run)


@dash.command("get-logs")
@click.option("--connection", default=None)
@click.option("--yes", is_flag=True, help="Really run Get Logged Data.")
@click.option("--dry-run", is_flag=True)
@click.pass_context
@handle_errors
def dash_get_logs(ctx, connection, yes, dry_run):
    """Get Logged Data from the dash (-l). UNTESTED switch."""
    args = dm_backend.build_cmdline(dm_backend.find_exe() or dm_backend.DEFAULT_EXE,
                                    get_logs=True, connection=connection)
    if not dry_run:
        require_yes(yes, "get logged data")
    _run(ctx, args, dry_run)


@dash.command("print-summary")
@click.argument("cfg", type=click.Path(exists=True, dir_okay=False))
@click.option("--yes", is_flag=True, help="Really print (goes to the default printer).")
@click.option("--dry-run", is_flag=True)
@click.pass_context
@handle_errors
def dash_print_summary(ctx, cfg, yes, dry_run):
    """Print Summary of CFG (-p). UNTESTED switch."""
    args = dm_backend.build_cmdline(dm_backend.find_exe() or dm_backend.DEFAULT_EXE,
                                    print_summary=os.path.abspath(cfg))
    if not dry_run and not yes:
        raise DashManagerError("print-summary prints on the default printer; re-run with --yes")
    _run(ctx, args, dry_run)


# ---------------------------------------------------------------- repl
@cli.command(hidden=True)
@click.pass_context
def repl(ctx):
    """Interactive session."""
    from cli_anything.c1212.utils.repl_skin import ReplSkin
    skin = ReplSkin("c1212", version=__version__)
    skin.print_banner()
    root = ctx.find_root()
    root.obj["in_repl"] = True
    session = skin.create_prompt_session()
    groups = {name: (cmd.help or "").split("\n")[0] for name, cmd in cli.commands.items()
              if name != "repl"}
    while True:
        try:
            line = skin.get_input(session, project_name="C1212")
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
            cli.main(args=args, prog_name="c1212", standalone_mode=False, obj=root.obj)
        except click.exceptions.Exit:
            pass
        except click.ClickException as e:
            e.show()
        except SystemExit:
            pass
        finally:
            root.obj["json"] = json_flag
    skin.print_goodbye()


def main():
    cli(obj={})


if __name__ == "__main__":
    main()
