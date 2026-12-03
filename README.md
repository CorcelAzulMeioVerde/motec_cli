# motec_cli

CLI-Anything harness for **MoTeC M1 Tune**: an agent-native command line over
M1 Tune's official COM API, plus offline `.m1pkg` inspection.

* Code: [`agent-harness/`](agent-harness/) (`pip install -e agent-harness`)
* Agent skill: [`skills/cli-anything-m1tune/SKILL.md`](skills/cli-anything-m1tune/SKILL.md)
* API analysis and limits: [`agent-harness/M1TUNE.md`](agent-harness/M1TUNE.md)

Status: offline mode tested on real M1 Tune 1.5 packages; live mode implemented
against MoTeC's SampleAPI.cs and unit-tested with an API fake, **not yet run
against a real M1 Tune** (needs Windows + Tune API licence).
