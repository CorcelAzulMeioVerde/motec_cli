---
name: "cli-anything-m1tune"
description: "Drive MoTeC M1 Tune (ECU calibration) from the command line: load packages, connect to the ECU, read live channels, read/write parameters and tables, reshape axes, CSV import/export, undo; plus offline .m1pkg inspection (metadata, A2L, object catalog with units/limits). Use when asked to read or change an M1 tune, or to look up M1 parameters/tables."
---

# cli-anything-m1tune

CLI for **MoTeC M1 Tune 1.5** built on MoTeC's official COM API ("Tune API"),
following the CLI-Anything methodology. Every command supports `--json`.

## Two modes

| Mode | Needs | Commands |
|------|-------|----------|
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

## Typical workflow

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
