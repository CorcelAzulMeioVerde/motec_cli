---
name: "cli-anything-c1212"
description: "Read and compare MoTeC C1212 dash configurations from the command line: export the open configuration to JSON through C1212 Dash Manager's own File > Export User Data, then query pins, CAN templates and signals, logging, alarms, display/telemetry channels, user conditions and tables, find where a channel is used, and diff two configurations. Offline read of .c1212v65/.CC9/.LN1 files. Send config / get logs through Dash Manager's command line only with --yes. Use when asked about a C1212 dash setup."
---

# cli-anything-c1212

CLI for the **MoTeC C1212** dash (C1212 Dash Manager 6.5x) following the
CLI-Anything methodology. Every command supports `--json` (put it before the
subcommand: `cli-anything-c1212 --json data summary X.json`).

## Modes

| Group | Needs | What |
|---|---|---|
| `data` | any OS, a JSON from *File > Export User Data* | query / search / diff the configuration |
| `file` | any OS | read-only `.c1212v65`, `.CC9`, `.CR9`, `.LN1` |
| `gui` | Windows, Dash Manager open with the config loaded, PC idle | `gui status`, `gui export OUT.json` |
| `dash` | Windows, Dash Manager closed | `send`, `get-logs`, `print-summary` (command line, untested, `--yes`) |
| `configs` | Windows paths | list `.c1212v65` in `Documents\MoTeC\Dash\Config` |

Start with `cli-anything-c1212 --json doctor`.

## Workflow

```bash
cli-anything-c1212 --json gui status                       # which config is open?
cli-anything-c1212 --json gui export C:\tmp\vp3.json --expect "VP3 OIL"
cli-anything-c1212 --json data summary C:\tmp\vp3.json
cli-anything-c1212 --json data can C:\tmp\vp3.json --bus "CAN 1"
cli-anything-c1212 --json data section C:\tmp\vp3.json "0x640"   # signals of one template
cli-anything-c1212 --json data channel C:\tmp\vp3.json "Engine Oil Pressure"
cli-anything-c1212 --json data alarms C:\tmp\vp3.json
cli-anything-c1212 data table C:\tmp\vp3.json "Fuel Pressure Alarm" --csv
cli-anything-c1212 --json data diff old.json new.json      # what changed between two configs
cli-anything-c1212 --json data get C:\tmp\vp3.json "functions.logging.base rate"
```

To compare two saved configurations: open each in Dash Manager, export each,
then `data diff`. For a quick check without the GUI: `file compare A B`
(template/alarm names, comments, byte count only).

## Rules

* Values are strings as Dash Manager wrote them, in the PC's locale
  (`"95,0 C"`, `"1,500 bar"`). Do not reformat them when quoting.
* The JSON is **export only**. To change the dash configuration, the person
  edits it in Dash Manager. Never claim the CLI changed a setting.
* Never run `dash send` without the person's explicit OK in the conversation;
  it overwrites the configuration in the dash. `C1212_READONLY=1` blocks it.
* `gui export` moves focus to Dash Manager: the PC must not be in use.
* CAN section numbers follow slot order and can change between configs;
  refer to sections by name.
* Display layout (Display Creator) is not covered.
