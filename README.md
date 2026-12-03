# motec_cli

CLI-Anything harness for **MoTeC M1 Tune**: an agent-native command line to
read and change an M1 calibration.

* Code: [`agent-harness/`](agent-harness/) (`pip install -e agent-harness`)
* Agent skill: [`skills/cli-anything-m1tune/SKILL.md`](skills/cli-anything-m1tune/SKILL.md)
* Analysis and limits: [`agent-harness/M1TUNE.md`](agent-harness/M1TUNE.md)

Three backends:

| Backend | Needs | Status |
|---------|-------|--------|
| `config` — M1 Tune's own **Export/Import Configuration** menus driven by UI Automation, plus offline read/edit/diff of the `.m1cfg` file | Windows + M1 Tune for export/import; any OS for the file | file side tested on a real export (byte-identical round trip); GUI side written against the observed dialogs, **not yet run** |
| `inspect` — offline `.m1pkg` definitions (names, units, limits, enums) | any OS | tested on 36 real packages |
| `param`/`table`/`package`/... — MoTeC COM Tune API | Windows + **Tune API licence** | blocked: no licence on the target PC |
