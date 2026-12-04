"""CLI end-to-end through Click and through the installed console script.

Real files are optional: set C1212_TEST_JSON (an Export User Data file) and
C1212_TEST_CFG (the matching .c1212v65) to run the checks against them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import pytest
from click.testing import CliRunner

from cli_anything.c1212.c1212_cli import cli
from cli_anything.c1212.tests import fixtures


@pytest.fixture()
def files(tmp_path):
    j = tmp_path / "ud.json"
    j.write_text(json.dumps(fixtures.USERDATA), encoding="utf-8")
    c = tmp_path / "Test.c1212v65"
    c.write_bytes(fixtures.config_bytes())
    lib = tmp_path / "t.CC9"
    lib.write_bytes(fixtures.cc9_bytes())
    return {"json": str(j), "cfg": str(c), "lib": str(lib), "dir": tmp_path}


def run(*args):
    r = CliRunner().invoke(cli, ["--json", *args], obj={})
    return r, (json.loads(r.output) if r.output.strip().startswith(("{", "[")) else None)


def test_data_commands(files):
    j = files["json"]
    r, out = run("data", "summary", j)
    assert r.exit_code == 0 and out["alarms"] == 1
    r, out = run("data", "can", j, "--bus", "CAN 1")
    assert [x["name"] for x in out] == ["M1_General_0x640_Version 5.1", "Brake Bias Transmit"]
    r, out = run("data", "section", j, "0x640")
    assert out["signals"][0]["channel"] == "Engine Speed" and "received channels" not in out
    r, out = run("data", "channel", j, "engine speed")
    assert "display" in out["Engine Speed"]
    r, out = run("data", "table", j, "3D:0")
    assert out["grid"][0] == ["Y\\X", "0,0", "50,0"]
    r, out = run("data", "get", j, "functions.alarms.alarms[0].message")
    assert out == {"text": "OIL PRES"}
    r, out = run("data", "logging", j, "--search", "force")
    assert [x["name"] for x in out] == ["G Force Lat"]


def test_data_table_csv(files):
    r = CliRunner().invoke(cli, ["data", "table", files["json"], "2D:0", "--csv"], obj={})
    assert r.exit_code == 0 and r.output.splitlines() == ["input,0,1", "output,0,1000"]


def test_data_diff(files, tmp_path):
    b = fixtures.userdata()
    b["functions"]["logging"]["channels"][0]["rate"] = 200
    pb = tmp_path / "b.json"
    pb.write_text(json.dumps(b))
    r, out = run("data", "diff", files["json"], str(pb))
    assert out["counts"]["changed"] == 1 and out["changed"][0]["b"] == 200


def test_errors_are_json(files):
    r, out = run("data", "section", files["json"], "does-not-exist")
    assert r.exit_code == 1 and out["type"] == "KeyError"
    r, out = run("file", "info", files["json"])
    assert r.exit_code == 1 and out["type"] == "ConfigFormatError"


def test_file_commands(files):
    r, out = run("file", "info", files["cfg"])
    assert out["name"] == "Test Config" and len(out["can_templates"]) == 3
    r, out = run("file", "check", files["cfg"], files["json"])
    assert out["can_match"] and out["alarms_match"]
    r, out = run("file", "lib", files["lib"])
    assert out["template"] == "M1_General_0x640_Version 5"
    other = files["dir"] / "Other.c1212v65"
    other.write_bytes(fixtures.config_bytes(can=("Brake Bias Transmit", "New One")))
    r, out = run("file", "compare", files["cfg"], str(other))
    assert out["can_added"] == ["New One"] and "ADR2 to C1212 - Message 6" in out["can_removed"]


def test_configs_listing(files):
    r, out = run("configs", "--dir", str(files["dir"]))
    assert [x["name"] for x in out] == ["Test"]


def test_dash_commands_need_yes(files):
    r, out = run("dash", "send", files["cfg"])
    assert r.exit_code == 1 and "--yes" in out["error"]
    r, out = run("dash", "send", files["cfg"], "--dry-run", "--connection", "USB")
    assert out["dry_run"] and out["args"][1:] == ["-cUSB", "-x", "-s", os.path.abspath(files["cfg"])]
    r, out = run("dash", "get-logs", "--dry-run")
    assert out["args"][1:] == ["-x", "-l"]
    r, out = run("dash", "print-summary", files["cfg"])
    assert r.exit_code == 1


def test_readonly_env_blocks_send(files, monkeypatch):
    monkeypatch.setenv("C1212_READONLY", "1")
    r, out = run("dash", "send", files["cfg"], "--yes")
    assert r.exit_code == 1 and "C1212_READONLY" in out["error"]


@pytest.mark.skipif(sys.platform == "win32", reason="non-Windows behaviour")
def test_gui_needs_windows():
    r, out = run("gui", "status")
    assert r.exit_code == 1 and "Windows" in out["error"]


def test_console_script(files):
    exe = shutil.which("cli-anything-c1212")
    cmd = [exe] if exe else [sys.executable, "-m", "cli_anything.c1212"]
    p = subprocess.run(cmd + ["--json", "data", "summary", files["json"]], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["devices"] == ["C1212"]


# ---------------------------------------------------------------- real files (optional)
REAL_JSON = os.environ.get("C1212_TEST_JSON")
REAL_CFG = os.environ.get("C1212_TEST_CFG")


@pytest.mark.skipif(not REAL_JSON, reason="set C1212_TEST_JSON to a real Export User Data file")
def test_real_json_views():
    for args in (["summary"], ["pins"], ["can"], ["logging"], ["alarms"], ["display"], ["telemetry"],
                 ["conditions"], ["tables"]):
        r, out = run("data", args[0], REAL_JSON, *args[1:])
        assert r.exit_code == 0, r.output


@pytest.mark.skipif(not (REAL_JSON and REAL_CFG), reason="set C1212_TEST_JSON and C1212_TEST_CFG")
def test_real_offline_reader_matches_export():
    r, out = run("file", "check", REAL_CFG, REAL_JSON)
    assert out["can_match"] and out["serial_match"] and out["alarms_match"], out
