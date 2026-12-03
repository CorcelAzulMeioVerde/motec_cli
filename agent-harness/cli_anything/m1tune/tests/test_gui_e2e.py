"""E2E against the real M1 Tune window (Windows, no API licence needed).

Opt-in, because it moves the mouse and takes the foreground.

    M1TUNE_GUI_E2E=1 pytest -v -s cli_anything/m1tune/tests/test_gui_e2e.py

Needs M1 Tune open with a package loaded and no dialog open. It exports the
configuration to a temp folder, then opens Import Configuration and cancels
its file dialog (Tune imports as soon as a file is opened). It never imports.
"""

import json
import os

import pytest
from click.testing import CliRunner

from cli_anything.m1tune.core import m1cfg
from cli_anything.m1tune.m1tune_cli import cli

pytestmark = pytest.mark.skipif(not os.environ.get("M1TUNE_GUI_E2E"),
                                reason="set M1TUNE_GUI_E2E=1 to drive the real M1 Tune window")


def run(*args):
    r = CliRunner().invoke(cli, ["--json", *args], obj={})
    print(r.output)
    return r, json.loads(r.output)


def test_gui_status():
    r, d = run("config", "gui-status")
    assert r.exit_code == 0 and d["open_dialogs"] == []


def test_export_then_import_inspect(tmp_path):
    path = str(tmp_path / "e2e.m1cfg")
    r, d = run("config", "export", path)
    assert r.exit_code == 0, d
    c = m1cfg.load(path)
    assert c.counts()["parameters"] > 0
    assert c.to_bytes() == open(path, "rb").read()
    r, d = run("config", "import", path)          # no --yes: cancels the file dialog
    assert d.get("applied") is False, d
    r, d = run("config", "gui-status")
    assert d["open_dialogs"] == []
