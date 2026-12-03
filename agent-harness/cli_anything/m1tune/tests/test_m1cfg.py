"""Tests for .m1cfg read/edit/write and the GUI helpers that need no Windows.

Set M1TUNE_TEST_CFG=path/to/export.m1cfg to also run the byte-identical
round trip on a real file exported by M1 Tune.
"""

import json
import os

import pytest
from click.testing import CliRunner

from cli_anything.m1tune.core import m1cfg
from cli_anything.m1tune.m1tune_cli import cli
from cli_anything.m1tune.utils import gui_backend

# Same layout as an M1 Tune 1.5 export (1-space indent, CDATA at column 0).
SAMPLE = """<?xml version="1.0"?>
<Configuration Locale="Portuguese_Brazil.1252" DefaultLocale="C">
 <Group Name="">
  <Parameter Name="ADR.CAN Bus.Value">
   <Cell Type="enum">
<![CDATA[CAN Bus 2]]>
   </Cell>
  </Parameter>
  <Parameter Name="ADR.CAN ID.Value">
   <Cell Type="u32">
<![CDATA[0x0448]]>
   </Cell>
  </Parameter>
  <Parameter Name="Engine.Run.Delay">
   <Cell Type="f32" Unit="s">
<![CDATA[5.00000000000000000e-01]]>
   </Cell>
  </Parameter>
  <Parameter Name="Track.Start.Latitude">
   <Cell Type="s32e7" Unit="deg">
<![CDATA[-2.98236722000000000e+08]]>
   </Cell>
  </Parameter>
  <Parameter Name="Logging.Rate">
   <Cell Type="s32">
<![CDATA[16]]>
   </Cell>
  </Parameter>
  <Table Name="Ignition.Timing.Main">
   <X>
    <Cells Type="f32" Unit="deg/s">
     <Cell Site="0,0,0">
<![CDATA[0.00000000000000000e+00]]>
     </Cell>
     <Cell Site="1,0,0">
<![CDATA[6.00000000000000000e+03]]>
     </Cell>
     <Cell Site="2,0,0">
<![CDATA[1.20000000000000000e+04]]>
     </Cell>
    </Cells>
   </X>
   <Y>
    <Cells Type="f32" Unit="ratio">
     <Cell Site="0,0,0">
<![CDATA[0.00000000000000000e+00]]>
     </Cell>
     <Cell Site="0,1,0">
<![CDATA[1.00000000000000000e+00]]>
     </Cell>
    </Cells>
   </Y>
   <Body>
    <Cells Type="f32" Unit="deg">
     <Cell Site="0,0,0" State="4">
<![CDATA[1.00000000000000000e+01]]>
     </Cell>
     <Cell Site="1,0,0">
<![CDATA[1.20000000000000000e+01]]>
     </Cell>
     <Cell Site="2,0,0">
<![CDATA[1.39999997615814209e+00]]>
     </Cell>
     <Cell Site="0,1,0">
<![CDATA[2.00000000000000000e+01]]>
     </Cell>
     <Cell Site="1,1,0">
<![CDATA[2.20000000000000000e+01]]>
     </Cell>
     <Cell Site="2,1,0">
<![CDATA[2.40000000000000000e+01]]>
     </Cell>
    </Cells>
   </Body>
  </Table>
 </Group>
</Configuration>
"""


@pytest.fixture
def cfg_path(tmp_path):
    p = tmp_path / "base.m1cfg"
    p.write_bytes(SAMPLE.encode("latin-1"))
    return str(p)


def run(*args):
    r = CliRunner().invoke(cli, ["--json", *args], obj={})
    return r, (json.loads(r.output) if r.output.strip().startswith(("{", "[")) else None)


# ---------------------------------------------------------------- parse / write
def test_roundtrip_identical():
    c = m1cfg.parse(SAMPLE.encode())
    assert c.to_bytes() == SAMPLE.encode()


@pytest.mark.skipif(not os.environ.get("M1TUNE_TEST_CFG"), reason="set M1TUNE_TEST_CFG")
def test_real_file_roundtrip_and_reencode():
    raw = open(os.environ["M1TUNE_TEST_CFG"], "rb").read()
    c = m1cfg.parse(raw)
    assert c.to_bytes() == raw
    for item in c.items():
        if isinstance(item, m1cfg.Parameter):
            pairs = [(item.type, item.cell.raw)]
        else:
            pairs = [(cs.type, x.raw) for _, cs in item.parts for x in cs.cells]
        for t, r in pairs:
            if t in ("f32", "s32", "u32", "s32e7"):
                assert m1cfg.encode(t, m1cfg.decode(t, r), r) == r, (item.name, r)


def test_model():
    c = m1cfg.parse(SAMPLE)
    assert c.counts() == {"parameters": 5, "tables": 1, "table_cells": 6}
    t = c.find("Ignition Timing Main", "table")
    assert t.shape == (3, 2, 1)
    assert t.grid()[0][1] == [20.0, 22.0, 24.0]
    assert t.axis_values("X") == [0.0, 6000.0, 12000.0]
    assert t.body.cells[0].attrs["State"] == "4"
    assert c.find("adr can id").value == 0x448
    assert c.find("Track.Start.Latitude").value == pytest.approx(-29.8236722)


def test_find_ambiguous_and_missing():
    c = m1cfg.parse(SAMPLE)
    with pytest.raises(KeyError):
        c.find("nope")
    with pytest.raises(KeyError):
        c.find("ADR CAN Bus", "table")


@pytest.mark.parametrize("bad", ["<Foo/>", "<Configuration><Item/></Configuration>", "not xml"])
def test_bad_files(bad):
    with pytest.raises(m1cfg.ConfigFormatError):
        m1cfg.parse(bad)


# ---------------------------------------------------------------- encode
def test_encode_formats():
    assert m1cfg.encode("f32", 1.4) == "1.39999997615814209e+00"
    assert m1cfg.encode("f32", "-3") == "-3.00000000000000000e+00"
    assert m1cfg.encode("s32", "16") == "16"
    assert m1cfg.encode("s32", 2.0) == "2"
    assert m1cfg.encode("u32", 0x449, "0x0448") == "0x0449"
    assert m1cfg.encode("u32", "0x10", "0x00") == "0x10"
    assert m1cfg.encode("u32", 0x12345, "0x04") == "0x12345"
    assert m1cfg.encode("s32e7", -29.8236722) == "-2.98236722000000000e+08"
    assert m1cfg.encode("enum", "CAN Bus 1") == "CAN Bus 1"


@pytest.mark.parametrize("t,v", [("s32", 2**31), ("u32", -1), ("s32", "1.5"), ("f32", "nan"),
                                 ("f32", 1e39), ("enum", ""), ("enum", "a]]>b"), ("x", 1)])
def test_encode_rejects(t, v):
    with pytest.raises(ValueError):
        m1cfg.encode(t, v, "0x00")


# ---------------------------------------------------------------- edits
def test_set_parameter_changes_only_that_value():
    c = m1cfg.parse(SAMPLE)
    r = c.set_parameter("ADR.CAN ID", "0x449")
    assert r["old"] == 0x448 and r["new"] == 0x449 and r["changed"]
    assert c.to_bytes() == SAMPLE.replace("0x0448", "0x0449").encode()


def test_set_cells_atomic():
    c = m1cfg.parse(SAMPLE)
    with pytest.raises(ValueError):
        c.set_cells("Ignition.Timing.Main", [(0, 0, 0, 5.0), (9, 9, 0, 1.0)])
    assert c.to_bytes() == SAMPLE.encode()   # nothing applied
    r = c.set_cells("Ignition.Timing.Main", [(1, 1, 0, 30), (0, 0, 0, 10)])
    assert r["changed"] == 1
    assert c.find("Ignition.Timing.Main").grid()[0][1][1] == 30.0
    assert c.find("Ignition.Timing.Main").body.cells[0].attrs["State"] == "4"


def test_set_axis():
    c = m1cfg.parse(SAMPLE)
    r = c.set_axis("Ignition.Timing.Main", "x", [0, 3000, 12000])
    assert r["new"] == [0.0, 3000.0, 12000.0]
    with pytest.raises(ValueError):
        c.set_axis("Ignition.Timing.Main", "x", [0, 1])
    with pytest.raises(ValueError):
        c.set_axis("Ignition.Timing.Main", "x", [0, 5, 5])
    with pytest.raises(ValueError):
        c.set_axis("Ignition.Timing.Main", "z", [0])


def test_diff_and_subset():
    a = m1cfg.parse(SAMPLE)
    b = m1cfg.parse(SAMPLE)
    b.set_parameter("Engine.Run.Delay", 0.75)
    b.set_cells("Ignition.Timing.Main", [(2, 1, 0, 25)])
    d = m1cfg.diff(a, b)
    assert [x["name"] for x in d["changed"]] == ["Engine.Run.Delay", "Ignition.Timing.Main"]
    assert d["changed"][1]["cells"] == [{"part": "Body", "site": "2,1,0", "old": 24.0, "new": 25.0}]
    sub = b.subset([x["name"] for x in d["changed"]])
    assert sub.counts() == {"parameters": 1, "tables": 1, "table_cells": 6}
    again = m1cfg.parse(sub.to_bytes())
    assert again.find("Engine.Run.Delay").value == 0.75
    assert m1cfg.diff(a, a)["changed"] == []
    assert m1cfg.diff(a, b, rel_tol=0.5)["changed"] == []


def test_display_units():
    assert m1cfg.to_display("deg/s", 6000.0) == pytest.approx(1000.0)
    assert m1cfg.from_display("deg/s", 1000) == pytest.approx(6000.0)
    assert m1cfg.display_unit("Pa") == "kPa"
    assert m1cfg.to_display("deg", 5.0) == 5.0


# ---------------------------------------------------------------- CLI
def test_cli_get_set_diff_changes(cfg_path, tmp_path):
    r, d = run("config", "get", cfg_path, "ADR CAN Bus")
    assert r.exit_code == 0 and d["value"] == "CAN Bus 2"
    out = str(tmp_path / "e.m1cfg")
    r, d = run("config", "set", cfg_path, "Engine.Run.Delay", "-0.25", "-o", out)
    assert r.exit_code == 0 and d["new"] == -0.25
    r, d = run("config", "cells", out, "Ignition Timing Main", "2,1=-5", "--in-place")
    assert r.exit_code == 0 and d["changed"] == 1
    r, d = run("config", "diff", cfg_path, out)
    assert len(d["changed"]) == 2
    only = str(tmp_path / "only.m1cfg")
    r, d = run("config", "changes", cfg_path, out, "-o", only)
    assert r.exit_code == 0 and d["parameters"] == 1 and d["tables"] == 1


def test_cli_set_needs_output(cfg_path):
    r, d = run("config", "set", cfg_path, "Engine.Run.Delay", "1")
    assert r.exit_code == 1 and "-o" in d["error"]


def test_cli_table_csv_roundtrip(cfg_path, tmp_path):
    csv_path = str(tmp_path / "t.csv")
    r, d = run("config", "get", cfg_path, "Ignition.Timing.Main", "--csv", csv_path)
    assert r.exit_code == 0
    out = str(tmp_path / "same.m1cfg")
    r, d = run("config", "table-import", cfg_path, "Ignition.Timing.Main", csv_path, "-o", out)
    assert r.exit_code == 0 and d["changed"] == 0
    assert open(out, "rb").read() == open(cfg_path, "rb").read()


def test_cli_display_units(cfg_path, tmp_path):
    r, d = run("config", "get", cfg_path, "Ignition.Timing.Main", "--display-units")
    assert d["x"]["unit"] == "rpm" and d["x"]["values"] == pytest.approx([0, 1000, 2000])
    out = str(tmp_path / "ax.m1cfg")
    r, d = run("config", "axis", cfg_path, "Ignition.Timing.Main", "x", "0,500,2000",
               "--display-units", "-o", out)
    assert r.exit_code == 0 and d["new"] == pytest.approx([0, 3000, 12000])


def test_cli_missing_item(cfg_path, tmp_path):
    r, d = run("config", "set", cfg_path, "Nope", "1", "-o", str(tmp_path / "x.m1cfg"))
    assert r.exit_code == 1 and d["type"] == "KeyError" and "not found" in d["error"]


# ---------------------------------------------------------------- GUI helpers (no Windows needed)
def test_menu_text():
    assert gui_backend.menu_text("&Export Configuration...") == "Export Configuration..."
    assert gui_backend.menu_text("&Save Package\tCtrl+S") == "Save Package"


def test_classify_dialog():
    file_dlg = [{"ct": "Edit", "name": "Nome:", "aid": "1148"}, {"ct": "Button", "name": "Salvar", "aid": "1"}]
    select = [{"ct": "RadioButton", "name": "Export All Items"}, {"ct": "Button", "name": "Export...", "aid": "1"}]
    msg = [{"ct": "Text", "name": "The data was successfully exported."}, {"ct": "Button", "name": "OK", "aid": "2"}]
    q = [{"ct": "Text", "name": "Overwrite?"}, {"ct": "Button", "name": "Yes"}, {"ct": "Button", "name": "No"}]
    assert gui_backend.classify_dialog(file_dlg) == "file"
    assert gui_backend.classify_dialog(select) == "select"
    assert gui_backend.classify_dialog(msg) == "message"
    assert gui_backend.classify_dialog(q) == "question"
    assert gui_backend.classify_dialog([{"ct": "Pane", "name": ""}]) == "unknown"


@pytest.mark.skipif(os.name == "nt", reason="non-Windows behaviour")
def test_gui_refuses_off_windows():
    with pytest.raises(gui_backend.GuiError):
        gui_backend.TuneGui()


def test_merge():
    base = m1cfg.parse(SAMPLE)
    over = m1cfg.parse(SAMPLE)
    over.set_parameter("Logging.Rate", 32)
    sub = over.subset(["Logging.Rate"])
    merged = m1cfg.merge(base, sub)
    assert merged.find("Logging.Rate").value == 32
    assert base.find("Logging.Rate").value == 16          # base untouched
    d = m1cfg.diff(base, merged)
    assert [c["name"] for c in d["changed"]] == ["Logging.Rate"]


def test_cli_import_refuses_big_file(cfg_path):
    r, d = run("config", "import", cfg_path, "--yes", "--max-items", "3")
    assert r.exit_code == 1 and "max-items" in d["error"]
