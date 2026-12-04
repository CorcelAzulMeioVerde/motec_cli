"""Unit tests for the offline parts (any OS)."""

from __future__ import annotations

import json
import os

import pytest

from cli_anything.c1212.core import cfgfile, userdata
from cli_anything.c1212.tests import fixtures
from cli_anything.c1212.utils import dm_backend


# ---------------------------------------------------------------- userdata
def test_parse_number_locales():
    assert userdata.parse_number("0,00 mm") == (0.0, "mm")
    assert userdata.parse_number("1,50 bar") == (1.5, "bar")
    assert userdata.parse_number("1.234,5") == (1234.5, "")
    assert userdata.parse_number("1,234.5") == (1234.5, "")
    assert userdata.parse_number("50 Hz") == (50.0, "Hz")
    assert userdata.parse_number(2200) == (2200.0, "")
    assert userdata.parse_number("activate") == (None, "activate")
    assert userdata.parse_number("1,5", decimal=",") == (1.5, "")


def test_load_rejects_other_json(tmp_path):
    p = tmp_path / "x.json"
    p.write_text('{"a": 1}')
    with pytest.raises(userdata.UserDataError):
        userdata.load(str(p))


def test_load_accepts_bom(tmp_path):
    p = tmp_path / "x.json"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps(fixtures.USERDATA).encode())
    assert "connections" in userdata.load(str(p))


def test_summary_counts():
    s = userdata.summary(fixtures.USERDATA)
    assert s["devices"] == ["C1212"]
    assert s["communications"]["CAN 1"] == {"options": {"mode": "CAN", "rate": "1M"},
                                            "sections": 2, "receive": 1, "transmit": 1}
    assert s["communications"]["RS232-1"]["template"] == "Telemetry Only"
    assert s["logging"]["channels"] == 2 and s["alarms"] == 1
    assert s["calculations"]["tables_3d"] == 1


def test_pins_include_duplicates():
    rows = userdata.pins(fixtures.USERDATA)
    assert [r["channel"] for r in rows] == ["Damper Pos FR [mm]", "Damper Pos FR Volt [V]", "5V Aux Supply [V]"]
    assert rows[0]["cal_out"] == "0,00 / 120,00 [millimetre (mm)]"
    assert rows[1]["duplicate"] is True


def test_can_sections_and_signals():
    rows = userdata.can_sections(fixtures.USERDATA)
    assert [(r["bus"], r["name"], r["direction"]) for r in rows] == [
        ("CAN 1", "M1_General_0x640_Version 5.1", "rx"), ("CAN 1", "Brake Bias Transmit", "tx"),
        ("CAN 2", "ADR2 to C1212 - Message 6", "rx")]
    assert userdata.can_sections(fixtures.USERDATA, "can2")[0]["bus"] == "CAN 2"
    s = userdata.find_section(fixtures.USERDATA, "0x640")
    sig = userdata.section_channels(s)
    assert [(x["channel"], x["frame_id"]) for x in sig] == [("Engine Speed", 1600), ("Throttle Position", 1600)]
    assert userdata.find_section(fixtures.USERDATA, "Telemetry")["bus"] == "RS232-1"


def test_find_section_ambiguous():
    with pytest.raises(KeyError):
        userdata.find_section(fixtures.USERDATA, "a")   # matches several
    with pytest.raises(KeyError):
        userdata.find_section(fixtures.USERDATA, "nope")


def test_alarms_conditions_calc():
    a = userdata.alarms(fixtures.USERDATA)[0]
    assert a["message"] == "OIL PRES" and a["auto_ack_s"] == 10
    assert userdata.conditions(fixtures.USERDATA)[0]["activate"] == ["Mark Button >= 1 (for 3,00 s)"]
    assert userdata.calc(fixtures.USERDATA, "Constants")[0]["value"] == "255"
    with pytest.raises(KeyError):
        userdata.calc(fixtures.USERDATA, "nothing")


def test_tables_and_grid():
    assert [(t["dim"], t["output"]) for t in userdata.tables(fixtures.USERDATA)] == \
        [("2D", "GP 1"), ("3D", "Fuel Pressure Alarm")]
    t = userdata.table(fixtures.USERDATA, "Fuel Pressure Alarm")
    assert userdata.table_grid(t) == [["Y\\X", "0,0", "50,0"], ["0,0", "1", "1"], ["300,0", "0", "1"]]
    assert userdata.table_grid(userdata.table(fixtures.USERDATA, "2d:0")) == [["input", "0", "1"],
                                                                             ["output", "0", "1000"]]


def test_get_path_and_search():
    d = fixtures.USERDATA
    assert userdata.get_path(d, "functions.logging.base rate") == 1
    assert userdata.get_path(d, "functions/alarms/alarms[0]/message/text") == "OIL PRES"
    assert userdata.get_path(d, "Functions.Logging.Channels.1.name") == "Engine Speed"
    with pytest.raises(KeyError):
        userdata.get_path(d, "functions.nope")
    hits = userdata.search(d, "oil pres")
    assert any(h["value"] == "OIL PRES" for h in hits)


def test_channel_usage():
    use = userdata.channel_usage(fixtures.USERDATA)
    assert "pin AV 1" in use["Damper Pos FR"]
    assert set(use["Engine Speed"]) >= {"CAN 1 rx M1_General_0x640_Version 5.1", "logging 50 Hz",
                                         "display", "telemetry"}


def test_diff_matches_by_name_not_position():
    a = fixtures.userdata()
    b = fixtures.userdata()
    secs = b["connections"]["communications"]["CAN 1"]["sections"]
    secs.reverse()                                   # slot order changes...
    for i, s in enumerate(secs, 1):
        s["section"] = i                             # ...and so do the numbers
    b["functions"]["alarms"]["alarms"][0]["acknowledgement"]["auto acknowledge time"] = 5
    d = userdata.diff(a, b)
    assert d["counts"] == {"changed": 1, "removed": 0, "added": 0}
    assert d["changed"][0]["path"].endswith("auto acknowledge time")
    assert userdata.diff(a, b, ignore_order=False)["counts"]["changed"] > 1


# ---------------------------------------------------------------- cfgfile
def test_parse_config_roundtrip_fields():
    c = cfgfile.parse_config(fixtures.config_bytes(comments="- a\n- b"))
    assert c["name"] == "Test Config"
    assert c["comments"] == "- a\n- b"
    assert [t["name"] for t in c["can_templates"]] == ["M1_General_0x640_Version 5.1", "Brake Bias Transmit",
                                                      "ADR2 to C1212 - Message 6"]
    assert c["serial_templates"] == [{"slot": 0, "name": "Telemetry Only"}]
    assert c["alarms"] == [{"slot": 0, "message": "OIL PRES"}]
    assert c["header"]["check_a"] == "0x11111111"
    assert c["display"] == {"device": "Internal Display (using Display Creator)", "project": "Test Dash"}


def test_parse_config_rejects_bad():
    with pytest.raises(cfgfile.ConfigFormatError):
        cfgfile.parse_config(b"\0" * 100)
    bad = bytearray(fixtures.config_bytes())
    bad[4] = 1
    with pytest.raises(cfgfile.ConfigFormatError):
        cfgfile.parse_config(bytes(bad))


def test_compare_with_userdata():
    c = cfgfile.parse_config(fixtures.config_bytes())
    r = cfgfile.compare_with_userdata(c, fixtures.USERDATA)
    assert r["can_match"] and r["serial_match"] and r["alarms_match"]
    c2 = cfgfile.parse_config(fixtures.config_bytes(can=("Other",)))
    r2 = cfgfile.compare_with_userdata(c2, fixtures.USERDATA)
    assert not r2["can_match"] and r2["can_only_in_file"] == ["Other"]


def test_library_file():
    r = cfgfile.parse_library_file(fixtures.cc9_bytes())
    assert r["kind"] == "communications setup" and r["template"] == "M1_General_0x640_Version 5"
    assert [c["tag"] for c in r["chunks"]] == ["CANI___", "USERCHN"]
    with pytest.raises(cfgfile.ConfigFormatError):
        cfgfile.parse_library_file(b"XXXXXXXX" + b"\0" * 300)


# ---------------------------------------------------------------- backend (pure parts)
def test_build_cmdline():
    exe = r"C:\x\c1212manager.exe"
    cfg = os.path.abspath("a.c1212v65")
    assert dm_backend.build_cmdline(exe, send=cfg, connection="USB") == [exe, "-cUSB", "-x", "-s", cfg]
    assert dm_backend.build_cmdline(exe, get_logs=True) == [exe, "-x", "-l"]
    with pytest.raises(ValueError):
        dm_backend.build_cmdline(exe)
    with pytest.raises(ValueError):
        dm_backend.build_cmdline(exe, send="relative.c1212v65")
    with pytest.raises(ValueError):
        dm_backend.build_cmdline(exe, send=os.path.abspath("a.txt"))


def test_title_config():
    assert dm_backend.title_config("MoTeC C1212 Dash Manager - BSC - PIT47 VP3") == "BSC - PIT47 VP3"
    assert dm_backend.title_config("Other") == ""


def test_list_configs(tmp_path):
    (tmp_path / "A.c1212v65").write_bytes(b"x")
    (tmp_path / "Save Backups").mkdir()
    (tmp_path / "Save Backups" / "A - 000.c1212v65").write_bytes(b"x")
    assert [r["name"] for r in dm_backend.list_configs(str(tmp_path))] == ["A"]
    assert len(dm_backend.list_configs(str(tmp_path), backups=True)) == 2
