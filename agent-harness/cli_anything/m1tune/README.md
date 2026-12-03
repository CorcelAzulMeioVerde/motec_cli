# cli-anything-m1tune

Agent-native command line for **MoTeC M1 Tune 1.5**, built with the
[CLI-Anything](https://github.com/HKUDS/CLI-Anything) methodology.

* **Config mode** (no licence): `config export` drives Tune's own
  *File > Export Configuration* to get every parameter and table as a
  `.m1cfg` file; `config get/set/cells/axis/table-import/diff/changes` read and
  edit that file offline; `config import --yes` loads it back through
  *File > Import Configuration*. Windows + M1 Tune for export/import.
* **Live mode** (COM "Tune API", needs MoTeC's Tune API licence) (Windows): load packages, connect to the ECU, live channels,
  read/write parameters and tables, reshape axes, CSV import/export, journal
  + undo, save/send packages.
* **Offline mode** (any OS): read-only `.m1pkg` inspection: metadata, embedded
  A2L, and a searchable catalog of every channel/parameter/table with units,
  limits, axes, enums and help text.

## Requirements

* Python 3.10+
* Config export/import: Windows, MoTeC M1 Tune 1.5, `pywinauto` (installed
  automatically on Windows)
* Live mode: Windows, MoTeC M1 Tune 1.5, a **Tune API licence** from MoTeC,
  `comtypes` (installed automatically on Windows)

## Install

```bash
cd agent-harness
pip install -e .
cli-anything-m1tune --json doctor
```

`doctor` prints whether the type library is registered, whether COM can reach
Tune, and whether the API licence is active (`live_ready`).

## Quick tour

```bash
cli-anything-m1tune --json config export C:\motec-cap\now.m1cfg       # Tune must be idle
cli-anything-m1tune --json config get now.m1cfg "Ignition Timing Main" --display-units
cli-anything-m1tune --json config cells now.m1cfg "Ignition Timing Main" 3,2,0=14.5 -o new.m1cfg --check PKG.m1pkg
cli-anything-m1tune --json config diff now.m1cfg new.m1cfg
cli-anything-m1tune --json config changes now.m1cfg new.m1cfg -o apply.m1cfg
cli-anything-m1tune --json config import apply.m1cfg            # opens/cancels the file dialog only
cli-anything-m1tune --json config import apply.m1cfg --yes --verify-base now.m1cfg   # imports at once
```

COM API (licence):

```bash
cli-anything-m1tune                         # REPL
cli-anything-m1tune --json package list
cli-anything-m1tune --json package load --recent 0
cli-anything-m1tune --json param get "Inlet Air Temperature Sensor Default"
cli-anything-m1tune --json param set "Inlet Air Temperature Sensor Default" 40 --dry-run
cli-anything-m1tune table get "Ignition Timing Main"
cli-anything-m1tune --json history undo
cli-anything-m1tune --json inspect objects PKG.m1pkg --search "ignition timing" --kind table
```

See `skills/SKILL.md` for the full agent guide and the safety rules, and
`../M1TUNE.md` for the API analysis.

## Safety

* Writes are journaled (`~/.cli-anything-m1tune/journal.jsonl`) with the old
  value; `history undo` restores parameter and cell changes.
* `package save|save-as|send` and `app exit` need `--yes`.
* `M1TUNE_READONLY=1` blocks all writes.
* Packages are never written directly; everything goes through Tune.
* Tune imports as soon as the file is opened; there is no confirmation.
  `config import` without `--yes` only opens and cancels the file dialog.
  With `--yes` the open package changes, and Tune's Package Auto Save persists it.
* Never import a full export: on the real PC it reset every sensor
  Calibration.Proxy to "Manual" and changed dependent tables. `config import`
  refuses files with more than `--max-items` (20) items.
  Nothing reaches the ECU until the package is sent.
* `config export/import` move the mouse and take the foreground: do not use
  the PC while they run.

## Tests

```bash
pytest -q cli_anything/m1tune/tests                  # unit + offline (any OS)
M1TUNE_TEST_PKG=path/to/x.m1pkg pytest -q -s ...     # + a real package
M1TUNE_TEST_CFG=path/to/export.m1cfg pytest -q ...   # + a real .m1cfg round trip
M1TUNE_GUI_E2E=1 pytest -v -s cli_anything/m1tune/tests/test_gui_e2e.py  # real Tune window, export + import inspect
M1TUNE_E2E=1 pytest -v -s cli_anything/m1tune/tests/test_full_e2e.py   # COM API (licence)
```
