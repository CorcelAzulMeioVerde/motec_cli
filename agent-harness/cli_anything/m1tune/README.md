# cli-anything-m1tune

Agent-native command line for **MoTeC M1 Tune 1.5**, built with the
[CLI-Anything](https://github.com/HKUDS/CLI-Anything) methodology on top of
MoTeC's official COM API (the "Tune API").

* **Live mode** (Windows): load packages, connect to the ECU, live channels,
  read/write parameters and tables, reshape axes, CSV import/export, journal
  + undo, save/send packages.
* **Offline mode** (any OS): read-only `.m1pkg` inspection: metadata, embedded
  A2L, and a searchable catalog of every channel/parameter/table with units,
  limits, axes, enums and help text.

## Requirements

* Python 3.10+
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

## Tests

```bash
pytest -q cli_anything/m1tune/tests                  # unit + offline (any OS)
M1TUNE_TEST_PKG=path/to/x.m1pkg pytest -q -s ...     # + a real package
M1TUNE_E2E=1 pytest -v -s cli_anything/m1tune/tests/test_full_e2e.py   # real Tune (Windows)
```
