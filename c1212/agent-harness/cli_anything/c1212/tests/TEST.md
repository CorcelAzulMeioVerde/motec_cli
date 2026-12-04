# Tests

| File | Needs | Covers |
|---|---|---|
| `test_core.py` | any OS | JSON views, number parsing, path/search, diff matched by name, `.c1212v65` and `.CC9` readers on synthetic bytes, command-line builder |
| `test_full_e2e.py` | any OS | every `data`/`file`/`configs`/`dash --dry-run` command through Click, JSON errors, `--yes` and `C1212_READONLY` guards, installed console script; optional real-file checks |
| `test_gui_e2e.py` | Windows, Dash Manager open, PC idle, `C1212_GUI_E2E=1` | `gui status` + `gui export` into a temp folder |

Real files stay outside git. Optional variables:

* `C1212_TEST_JSON` – a JSON from File > Export User Data
* `C1212_TEST_CFG` – the `.c1212v65` it was exported from

## Last run (2026-12-04, Linux container, Python 3.12)

With `C1212_TEST_JSON`/`C1212_TEST_CFG` set to the user's "VP3 OIL" export
and file: **31 passed**. The offline reader's CAN (62), RS232 (2) and alarm
(10) names matched the JSON export. `test_gui_e2e.py` not yet run on the PC.
