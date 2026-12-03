"""End-to-end tests against the REAL M1 Tune (Windows + Tune API licence).

Opt-in, because they drive a real application and possibly a real ECU:

    set M1TUNE_E2E=1                      # read-only checks (default)
    set M1TUNE_E2E_PACKAGE=C:\\...\\x.m1pkg  # package to load (default: most recent)
    set M1TUNE_E2E_WRITE=1                # also write+undo one parameter
    set M1TUNE_E2E_PARAM=Inlet Air Temperature Sensor Default
    pytest -v -s cli_anything/m1tune/tests/test_full_e2e.py

With M1TUNE_E2E=1 the tests FAIL (not skip) when Tune / the licence is
missing, per the CLI-Anything rule "no graceful degradation". Without it they
are skipped so the unit suite runs on any machine.

Tests run the installed ``cli-anything-m1tune`` command as a subprocess,
exactly as an agent would.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

E2E = os.environ.get("M1TUNE_E2E") == "1"
WRITE = os.environ.get("M1TUNE_E2E_WRITE") == "1"
pytestmark = pytest.mark.skipif(not E2E, reason="set M1TUNE_E2E=1 to run against real M1 Tune")


def _resolve_cli(name):
    force = os.environ.get("CLI_ANYTHING_FORCE_INSTALLED", "").strip() == "1"
    path = shutil.which(name)
    if path:
        print(f"[_resolve_cli] Using installed command: {path}")
        return [path]
    if force:
        raise RuntimeError(f"{name} not found in PATH. Install with: pip install -e .")
    print(f"[_resolve_cli] Falling back to: {sys.executable} -m cli_anything.m1tune")
    return [sys.executable, "-m", "cli_anything.m1tune"]


CLI = _resolve_cli("cli-anything-m1tune")


def m1(*args, check=True):
    r = subprocess.run(CLI + ["--json", *args], capture_output=True, text=True, timeout=180)
    if check and r.returncode != 0:
        raise AssertionError(f"{args} -> rc={r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}")
    return json.loads(r.stdout) if r.stdout.strip() else None


def test_doctor_live_ready():
    d = m1("doctor", check=False)
    print(json.dumps(d, indent=2))
    assert d["typelib_versions"], "M1Tune type library not registered"
    assert d.get("com_connected"), d.get("com_error")
    assert d.get("api_licence") is True, "Tune API licence not active"


def test_installed_packages_listed():
    pk = m1("package", "list")
    print(f"\n  {len(pk)} installed packages")
    assert isinstance(pk, list) and pk, "Tune reports no installed packages"
    assert {"FileName", "Comment", "Hardware"} <= set(pk[0])


def test_load_package_and_read_objects(tmp_path):
    pkg = os.environ.get("M1TUNE_E2E_PACKAGE")
    if pkg:
        m1("package", "load", "--path", pkg)
    else:
        m1("package", "load", "--recent", "0")
    loaded = m1("package", "loaded")
    assert loaded and loaded[0]["main"]

    # cross-check: catalog says "Ignition Timing Main" is a table in most
    # MoTeC firmwares; read it through the live API and export to CSV
    t = m1("table", "get", "Ignition Timing Main", check=False)
    if t and "error" not in t:
        nx, ny, nz = t["shape"]
        assert len(t["values"]) == nz and len(t["values"][0]) == ny and len(t["values"][0][0]) == nx
        out = tmp_path / "ign.csv"
        m1("table", "export", "Ignition Timing Main", str(out))
        size = out.stat().st_size
        print(f"\n  CSV: {out} ({size:,} bytes)")
        assert size > 0 and out.read_text().startswith("y\\x,")


def test_param_dry_run_reports_current_value():
    name = os.environ.get("M1TUNE_E2E_PARAM", "Inlet Air Temperature Sensor Default")
    cur = m1("param", "get", name)
    r = m1("param", "set", name, str(cur["value"]), "--dry-run")
    assert r["dry_run"] and r["old"] == cur["value"]


@pytest.mark.skipif(not WRITE, reason="set M1TUNE_E2E_WRITE=1 to write a parameter")
def test_param_write_then_undo():
    name = os.environ.get("M1TUNE_E2E_PARAM", "Inlet Air Temperature Sensor Default")
    before = m1("param", "get", name)["value"]
    target = float(before) + 1.0
    r = m1("param", "set", name, str(target))
    assert abs(float(r["readback"]) - target) < 1e-3
    m1("history", "undo")
    after = m1("param", "get", name)["value"]
    assert abs(float(after) - float(before)) < 1e-6
