---
name: "cli-anything-m1tune"
description: "Drive MoTeC M1 Tune (ECU calibration) from the command line. Without a Tune API licence: export the full configuration (.m1cfg) through Tune's own menus, read/edit/diff parameters and tables in it, import it back. With the licence: load packages, connect to the ECU, read live channels, read/write parameters and tables, reshape axes, CSV import/export, undo; plus offline .m1pkg inspection (metadata, A2L, object catalog with units/limits). Use when asked to read or change an M1 tune, or to look up M1 parameters/tables."
---

# cli-anything-m1tune

CLI for **MoTeC M1 Tune 1.5** following the CLI-Anything methodology.
Every command supports `--json`.

## Modes

| Mode | Needs | Commands |
|------|-------|----------|
| config | file commands: any OS. `config export/import/gui-status`: Windows, M1 Tune open and idle | `config ...` |
| live | Windows, M1 Tune 1.5 installed, **Tune API licence**, `comtypes` | `app`, `workspace`, `package`, `ecu`, `login`, `channel`, `param`, `table`, `history` |
| offline | any OS, a `.m1pkg` file | `inspect ...` (read-only) |

Always start a live session with:

```bash
cli-anything-m1tune --json doctor     # exit 0 only when live_ready is true
```

## Names (important)

* Parameters and tables use the **display name** shown in Tune:
  `"Inlet Air Temperature Sensor Default"`, `"Ignition Timing Main"`.
* Channels accept `"ECU Uptime"` or `"ECU.Uptime"`.
* Unsure of a name, unit or limit? Look it up offline first:
  `inspect objects PKG --search "ignition timing" --kind table`,
  `inspect describe PKG "Ignition Timing Main"`.
  Catalog units are **device units** (e.g. engine speed in deg/s, not rpm).

## Config workflow (no licence; use this first)

Values are in M1 **internal units** (engine speed deg/s, pressure Pa, speed
m/s) unless `--display-units` (rpm, kPa, km/h). Names are dotted
(`Ignition.Timing.Main`); display names with spaces also work.

```bash
M=cli-anything-m1tune
$M --json config gui-status                      # Tune running, no dialog open?
$M --json config export C:\motec-cap\base.m1cfg  # File > Export Configuration (all)
$M --json config list base.m1cfg --search "ignition timing" --kind table
$M --json config get base.m1cfg "ADR CAN ID"
$M --json config get base.m1cfg "Ignition Timing Main" --display-units   # values[z][y][x]
$M config get base.m1cfg "Ignition Timing Main" --csv ign.csv
$M --json config set base.m1cfg "Engine Run Delay" 0.5 -o new.m1cfg --check PKG.m1pkg
$M --json config cells new.m1cfg "Ignition Timing Main" 3,2,0=14.5 --in-place --check PKG.m1pkg
$M --json config table-import new.m1cfg "Ignition Timing Main" ign.csv --in-place
$M --json config axis new.m1cfg "Idle Target" x 0,40,80 --in-place   # same site count as now
$M --json config diff base.m1cfg new.m1cfg       # review with the user
$M --json config changes base.m1cfg new.m1cfg -o apply.m1cfg   # only changed items
$M --json config import apply.m1cfg              # only opens/cancels the file dialog
$M --json config import apply.m1cfg --yes --verify-base base.m1cfg   # imports at once, then re-exports and reports surprises
```

Rules for `config`:

1. Always `config export` a fresh base right before editing; never edit an old export.
2. Show `config diff` to the user and get an explicit OK before `config import --yes`.
   Tune imports the moment the file is opened (no confirmation) and Package
   Auto Save then writes it into the package.
   **Never import a whole export**: it resets sensor Calibration.Proxy items to
   "Manual" and changes dependent tables. Import only `config changes` output
   (the CLI refuses more than `--max-items`, default 20). Always pass
   `--verify-base` and show the user any `unexpected_changes`.
3. Pass `--check PKG.m1pkg` (the package that is open) to validate min/max and enum options.
4. Axis edits keep the number of sites; resizing an axis must be done in Tune.
5. `export`/`import` move the mouse: the PC must not be in use. If a dialog is
   left open the command reports it; a person closes it.

## COM API workflow (needs the Tune API licence)

```bash
M=cli-anything-m1tune
$M --json package list --hardware M150
$M --json package load --comment "Base v5" --hardware M150   # or --path / --recent 0
$M --json ecu connect                     # optional: online with the ECU
$M --json channel get "Engine Speed" "ECU Uptime"
$M --json param get "Inlet Air Temperature Sensor Default"
$M --json param set "Inlet Air Temperature Sensor Default" 40 --dry-run
$M --json param set "Inlet Air Temperature Sensor Default" 40 --check-limits PKG.m1pkg
$M --json param set "ADR CAN Bus" "CAN Bus 1" --enum
$M --json table get "Ignition Timing Main"           # values[z][y][x]
$M --json table set "Ignition Timing Main" 3,2=14.5 4,2=15
$M table export "Ignition Timing Main" ign.csv
$M --json table import "Ignition Timing Main" ign.csv --dry-run
$M --json table reshape "Engine Efficiency" --x 0,500,5000 --x-unit rpm
$M --json history list
$M --json history undo
$M --json package save --yes            # persist; resource changes need this (ECU may reset)
$M --json package send --yes            # reprogram the ECU
```

## Safety rules for agents

1. `param set`, `table set/import`, `history undo` write **live** to Tune (and to the
   ECU when connected). Run with `--dry-run` first and show the old/new values.
2. `package save`, `package save-as`, `package send`, `app exit` require `--yes`.
   Never pass `--yes` without the user's explicit approval: these can reprogram or reset an ECU.
3. `table reshape` interpolates cells and is **not** undoable by `history undo`.
4. Set `M1TUNE_READONLY=1` to block every write (dry-runs still work).
5. Passwords for `login password` come only from an environment variable
   (`--password-env`, default `M1TUNE_PASSWORD`), never from the command line.
6. `ecu retrieve-log` only starts the download; Tune then needs a person to pick sectors.

## Output

* Success: JSON object/array on stdout, exit 0.
* Failure: `{"error": "...", "type": "..."}` on stdout with `--json`, exit 1.
* `doctor` exits 2 when live mode is not ready.

## Offline inspection

```bash
$M --json inspect summary PKG.m1pkg      # project, ECU model, firmware, dates
$M --json inspect scan                   # all packages in ~/Documents/MoTeC/M1/Packages
$M --json inspect objects PKG --search "fuel pressure" --kind parameter
$M --json inspect describe PKG "Fuel Pressure Sensor Default"
$M --json inspect extract PKG -o out/    # embedded .a2l and TuneConfig XML
```

Calibration **values** inside a package are encrypted by MoTeC; offline mode
reads definitions only. Read values live through `param get` / `table get`.

## REPL

`cli-anything-m1tune` with no arguments opens a REPL that keeps one COM
connection open; type the same subcommands (`param get "..."`), `help`, `exit`.
