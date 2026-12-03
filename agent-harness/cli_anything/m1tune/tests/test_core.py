"""Unit tests: ops/journal/tablecsv/CLI against the in-memory API fake."""

import json

import pytest
from click.testing import CliRunner

from cli_anything.m1tune.core import journal, ops, tablecsv
from cli_anything.m1tune.m1tune_cli import cli
from cli_anything.m1tune.tests.fakes import FakeBackend
from cli_anything.m1tune.utils import tune_backend
from cli_anything.m1tune.utils.tune_backend import BackendError


@pytest.fixture(autouse=True)
def _journal(tmp_path, monkeypatch):
    monkeypatch.setenv("M1TUNE_JOURNAL", str(tmp_path / "journal.jsonl"))
    monkeypatch.delenv("M1TUNE_READONLY", raising=False)
    yield
    tune_backend.set_backend(None)


@pytest.fixture
def b():
    fb = FakeBackend()
    tune_backend.set_backend(fb)
    return fb


@pytest.fixture
def loaded(b):
    ops.package_load(b, path="C:/p/b.m1pkg")
    return b


def run(*args):
    r = CliRunner().invoke(cli, ["--json", *args], obj={})
    data = json.loads(r.output) if r.output.strip() else None
    return r.exit_code, data


# ---------------------------------------------------------------- packages
def test_installed_packages_and_filters(b):
    assert len(ops.package_installed(b)) == 2
    only = ops.package_installed(b, hardware="m142")
    assert [p["Comment"] for p in only] == ["Brazil Stockcar LT1"]
    assert ops.package_installed(b, comment="base")[0]["Hardware"] == "M150"


def test_load_by_comment_exact_like_sample(b):
    r = ops.package_load(b, comment="Base v5", hardware="M150")
    assert r["loaded"] == "C:/p/a.m1pkg"
    with pytest.raises(BackendError):
        ops.package_load(b, comment="Base")  # sample matches Comment exactly


def test_load_requires_one_selector(b):
    with pytest.raises(BackendError):
        ops.package_load(b)
    with pytest.raises(BackendError):
        ops.package_load(b, path="x", recent=0)


def test_load_recent_and_out_of_range(b):
    assert ops.package_load(b, recent=1)["loaded"] == "C:/p/a.m1pkg"
    with pytest.raises(BackendError):
        ops.package_load(b, recent=5)


def test_compare_add_and_close(loaded):
    ops.package_compare_add(loaded, "C:/p/a.m1pkg")
    lst = ops.package_loaded(loaded)
    assert [p["main"] for p in lst] == [True, False]
    ops.package_compare_close(loaded)
    assert len(ops.package_loaded(loaded)) == 1


def test_save_send_journaled(loaded):
    ops.package_save(loaded)
    ops.package_send(loaded)
    ops_logged = [e["op"] for e in journal.read_all()]
    assert ops_logged == ["package.save", "package.send"]
    assert loaded.app.Packages[0].sent_to == [2851]


def test_no_main_package_errors(b):
    with pytest.raises(BackendError, match="no main package"):
        ops.param_get(b, "ADR CAN Bus")


# ---------------------------------------------------------------- ecu
def test_ecu_connect_and_status(b):
    r = ops.ecu_connect(b)
    assert r == {"connected": True, "serial": 2851}
    assert ops.ecu_connect(b)["already"] is True
    st = ops.app_status(b)
    assert st["connected"] and st["activated"]


def test_ecu_none_found():
    fb = FakeBackend(serials=())
    with pytest.raises(BackendError, match="no ECU"):
        ops.ecu_connect(fb)


def test_retrieve_log_notes_manual_step(b):
    r = ops.ecu_retrieve_log(b)
    assert b.app.log_requested == 2851 and "person" in r["note"]


# ---------------------------------------------------------------- login
def test_login_password_sequence_matches_sample(b):
    ops.login_password(b, "user", "pw")
    alm = b.app.AutoLoginManager
    assert alm.Enabled and alm.calls == [("password", "user", "pw"), ("name", "user")]


def test_login_guest_uses_empty_name(b):
    ops.login_guest(b)
    assert b.app.AutoLoginManager.calls == [("name", "")]


# ---------------------------------------------------------------- channels
def test_channels(loaded):
    assert len(ops.channel_all(loaded)) == 2
    got = ops.channel_get(loaded, ["ECU Uptime", "Nope"])
    assert got[0] == {"name": "ECU Uptime", "value": "12.5", "unit": "s"}
    assert got[1]["error"] == "not found"


def test_channel_at_time_bounds(loaded):
    assert ops.channel_at(loaded, ["ECU.Uptime"], 1.5)["values"][0]["value"] == "12.5"
    with pytest.raises(BackendError, match="not reached"):
        ops.channel_at(loaded, ["ECU.Uptime"], 99)


def test_channel_id():
    assert ops.channel_id(" ECU Uptime ") == "ECU.Uptime"


# ---------------------------------------------------------------- params
def test_param_get_enum_name(loaded):
    r = ops.param_get(loaded, "ADR CAN Bus")
    assert r["value"] == 0 and r["enum_name"] == "Not In Use"
    assert len(r["enumeration"]) == 3


def test_param_set_numeric_and_journal(loaded):
    r = ops.param_set(loaded, "Inlet Air Temperature Sensor Default", "75")
    assert (r["old"], r["new"], r["readback"]) == (35.0, 75.0, 75.0)
    e = journal.last_undoable()
    assert e["op"] == "param.set" and e["old"] == 35.0


def test_param_set_enum(loaded):
    r = ops.param_set(loaded, "ADR CAN Bus", "CAN Bus 1", enum=True)
    assert r["new"] == 1
    with pytest.raises(BackendError, match="valid"):
        ops.param_set(loaded, "ADR CAN Bus", "CAN Bus 9", enum=True)


def test_param_set_dry_run_does_not_write(loaded):
    ops.param_set(loaded, "Inlet Air Temperature Sensor Default", "80", dry_run=True)
    assert ops.param_get(loaded, "Inlet Air Temperature Sensor Default")["value"] == 35.0
    assert journal.read_all() == []


def test_param_errors(loaded):
    with pytest.raises(BackendError, match="not found"):
        ops.param_get(loaded, "Nope")
    with pytest.raises(BackendError, match="numeric"):
        ops.param_set(loaded, "Inlet Air Temperature Sensor Default", "abc")
    with pytest.raises(BackendError, match="layer"):
        ops.param_get(loaded, "ADR CAN Bus", layer="raw")


# ---------------------------------------------------------------- tables
def test_table_get_shape_and_values(loaded):
    t = ops.table_get(loaded, "Engine Efficiency")
    assert t["shape"] == [3, 4, 1]
    assert t["values"][0][1][2] == 12.0  # x=2, y=1 -> 2 + 10*1
    assert t["x"]["values"] == ["0", "500", "5000"]
    assert t["z"] is None


def test_table_set_cells_bounds_and_undo(loaded):
    r = ops.table_set_cells(loaded, "Engine Efficiency", [(0, 0, 0, 55.5), (2, 3, 0, 99.0)])
    assert r["changed"] == 2
    assert ops.table_get(loaded, "Engine Efficiency")["values"][0][3][2] == 99.0
    with pytest.raises(BackendError, match="outside"):
        ops.table_set_cells(loaded, "Engine Efficiency", [(3, 0, 0, 1.0)])
    ops.undo_last(loaded)
    t = ops.table_get(loaded, "Engine Efficiency")
    assert t["values"][0][0][0] == 0.0 and t["values"][0][3][2] == 32.0


def test_undo_param_then_nothing_left(loaded):
    ops.param_set(loaded, "Inlet Air Temperature Sensor Default", "75")
    ops.undo_last(loaded)
    assert ops.param_get(loaded, "Inlet Air Temperature Sensor Default")["value"] == 35.0
    with pytest.raises(BackendError, match="nothing to undo"):
        ops.undo_last(loaded)


def test_reshape_calls_tune_with_interpolate(loaded):
    r = ops.table_reshape(loaded, "Engine Efficiency", {"x": {"values": [0, 1000, 3000, 7000],
                                                              "unit": "rpm"}})
    t = loaded.app.Packages[0].Tables["Engine Efficiency"]
    assert t.reshape_calls[-1][3] is True
    assert r["after"]["x"]["used_sites"] == 4
    assert r["after"]["y"]["used_sites"] == 4  # untouched axis kept


def test_reshape_dry_run(loaded):
    ops.table_reshape(loaded, "Engine Efficiency", {"x": {"values": [1, 2]}}, dry_run=True)
    assert loaded.app.Packages[0].Tables["Engine Efficiency"].reshape_calls == []


# ---------------------------------------------------------------- csv
def test_csv_roundtrip_2d(loaded):
    t = ops.table_get(loaded, "Engine Efficiency")
    text = tablecsv.to_csv(t)
    assert text.splitlines()[0] == "y\\x,0,500,5000"
    grid = tablecsv.parse_csv(text)
    assert grid == t["values"]
    cells = tablecsv.cells_from_grid(grid, (3, 4, 1))
    assert len(cells) == 12


def test_csv_1d_and_shape_mismatch(loaded):
    t = ops.table_get(loaded, "Translation 1D")
    assert t["shape"] == [3, 1, 1]
    grid = tablecsv.parse_csv(tablecsv.to_csv(t))
    with pytest.raises(ValueError, match="columns"):
        tablecsv.cells_from_grid(grid, (4, 1, 1))


def test_csv_3d_blocks():
    t = {"shape": [2, 1, 2], "x": {"values": ["1", "2"]}, "y": None,
         "z": {"values": ["100", "102"]}, "values": [[[1.0, 2.0]], [[3.0, 4.5]]]}
    text = tablecsv.to_csv(t)
    assert text.count("# z=") == 2
    assert tablecsv.parse_csv(text) == t["values"]


def test_csv_non_numeric():
    with pytest.raises(ValueError, match="non-numeric"):
        tablecsv.parse_csv("y\\x,1\n0,abc\n")


# ---------------------------------------------------------------- journal
def test_journal_undo_skips_undone(tmp_path):
    a = journal.record({"op": "param.set", "name": "a", "layer": "device", "old": 1, "new": 2})
    b_ = journal.record({"op": "param.set", "name": "b", "layer": "device", "old": 1, "new": 2})
    journal.record({"op": "undo", "target": b_["id"]})
    assert journal.last_undoable()["id"] == a["id"]


# ---------------------------------------------------------------- CLI
def test_cli_param_set_and_get_json(loaded):
    code, d = run("param", "set", "Inlet Air Temperature Sensor Default", "70")
    assert code == 0 and d["new"] == 70.0
    code, d = run("param", "get", "Inlet Air Temperature Sensor Default")
    assert d["value"] == 70.0


def test_cli_send_requires_yes(loaded):
    code, d = run("package", "send")
    assert code == 1 and "--yes" in d["error"]
    code, d = run("package", "send", "--yes")
    assert code == 0 and d["sent"]


def test_cli_readonly_env_blocks_writes(loaded, monkeypatch):
    monkeypatch.setenv("M1TUNE_READONLY", "1")
    code, d = run("param", "set", "ADR CAN Bus", "1")
    assert code == 1 and "READONLY" in d["error"]
    code, d = run("param", "set", "ADR CAN Bus", "1", "--dry-run")
    assert code == 0 and d["dry_run"]


def test_cli_table_set_cell_syntax(loaded):
    code, d = run("table", "set", "Engine Efficiency", "1,2=42")
    assert code == 0 and d["changes"][0] == {"x": 1, "y": 2, "z": 0, "old": 21.0, "new": 42.0}
    code, d = run("table", "set", "Engine Efficiency", "1;2=42")
    assert code == 1


def test_cli_table_export_import(loaded, tmp_path):
    f = tmp_path / "ee.csv"
    assert run("table", "export", "Engine Efficiency", str(f))[0] == 0
    text = f.read_text().replace("\n30,0,1,2", "\n30,7,1,2")
    f.write_text(text)
    code, d = run("table", "import", "Engine Efficiency", str(f))
    assert code == 0 and d["changed"] == 1 and d["changes"][0]["new"] == 7.0
    code, d = run("table", "import", "Engine Efficiency", str(f))
    assert d["changed"] == 0


def test_cli_reshape_rejects_descending(loaded):
    code, d = run("table", "reshape", "Engine Efficiency", "--x", "5,1")
    assert code == 1 and "ascending" in d["error"]


def test_cli_login_password_from_env(b, monkeypatch):
    code, d = run("login", "password", "team")
    assert code == 1 and "M1TUNE_PASSWORD" in d["error"]
    monkeypatch.setenv("M1TUNE_PASSWORD", "s3cret")
    code, d = run("login", "password", "team")
    assert code == 0 and "s3cret" not in json.dumps(d)


def test_cli_history_list_and_undo(loaded):
    run("param", "set", "Inlet Air Temperature Sensor Default", "70")
    code, d = run("history", "list")
    assert d["entries"][-1]["op"] == "param.set"
    code, d = run("history", "undo")
    assert code == 0 and d["restore"] == 35.0


def test_cli_offline_on_non_windows_error_is_clear(monkeypatch):
    tune_backend.set_backend(None)
    monkeypatch.setattr(tune_backend, "is_windows", lambda: False)
    code, d = run("app", "status")
    assert code == 1 and "Windows" in d["error"]


def test_licence_required():
    fb = FakeBackend(activated=False)
    tb = tune_backend.TuneBackend()
    tb.app = fb.app
    with pytest.raises(BackendError, match="licence"):
        tb.require_licence()


def test_retry_busy_retries_then_succeeds():
    calls = {"n": 0}

    class Busy(Exception):
        hresult = tune_backend.RPC_E_CALL_REJECTED

    def f():
        calls["n"] += 1
        if calls["n"] < 3:
            raise Busy()
        return "ok"

    assert tune_backend.retry_busy(f, delay=0) == "ok" and calls["n"] == 3


def test_retry_busy_does_not_swallow_other_errors():
    def f():
        raise ValueError("boom")
    with pytest.raises(ValueError):
        tune_backend.retry_busy(f, delay=0)


def test_cli_negative_values_are_not_options(loaded):
    code, d = run("param", "set", "Inlet Air Temperature Sensor Default", "-5")
    assert code == 0 and d["new"] == -5.0
    code, d = run("table", "set", "Engine Efficiency", "0,0=-3.5")
    assert code == 0 and d["changes"][0]["new"] == -3.5
