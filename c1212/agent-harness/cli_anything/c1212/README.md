# cli-anything-c1212

Agent-native CLI for the **MoTeC C1212** dash logger, built on C1212 Dash
Manager 6.5x's own features (no MoTeC API licence):

* `gui export` – drives *File > Export User Data* of the open configuration
  and writes the JSON (Windows, pywinauto)
* `data ...` – query that JSON on any OS: summary, pins, CAN sections and
  signals, logging, alarms, display / telemetry channels, user conditions,
  calculations, tables (CSV), channel usage, search, raw path, diff
* `file ...` – read-only offline inspection of `.c1212v65`, `.CC9`, `.CR9`,
  `.LN1` (names, comments, templates, alarms, chunks)
* `dash ...` – Dash Manager's documented command line (send configuration,
  get logged data, print summary); untested on 6.51, needs `--yes`

See `C1212.md` in the harness root for the analysis and safety rules, and
`skills/SKILL.md` for agent usage.

## Install (Windows)

```bat
cd c1212\agent-harness
py -3.13 -m venv .venv
.venv\Scripts\pip install -e .[dev]
.venv\Scripts\cli-anything-c1212 --json doctor
```

## Examples

```bat
cli-anything-c1212 --json gui export C:\motec-cap\c1212\vp3.json --expect "VP3 OIL"
cli-anything-c1212 data alarms C:\motec-cap\c1212\vp3.json
cli-anything-c1212 --json data diff vp2.json vp3.json
cli-anything-c1212 file info "%USERPROFILE%\Documents\MoTeC\Dash\Config\X.c1212v65"
cli-anything-c1212            # REPL
```

## Tests

`pytest cli_anything/c1212/tests -v` (synthetic data, any OS). Optional real
files: `C1212_TEST_JSON`, `C1212_TEST_CFG`. Real GUI: `C1212_GUI_E2E=1`
(see `tests/TEST.md`).
