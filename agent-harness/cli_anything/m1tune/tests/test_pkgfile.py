"""Tests for the offline .m1pkg reader and the TuneConfig catalog.

Synthetic packages are built byte-by-byte in the layout documented in
core/pkgfile.py. Set ``M1TUNE_TEST_PKG`` to a real package to also run the
real-file checks (they are skipped otherwise, since real packages are
customer data and are not committed).
"""

import json
import lzma
import os
import struct

import pytest
from click.testing import CliRunner

from cli_anything.m1tune.core import pkgfile
from cli_anything.m1tune.core.catalog import Catalog, check_value
from cli_anything.m1tune.m1tune_cli import cli


# ---------------------------------------------------------------- builders
def chunk(kind, sub, tag, payload=b"", a=0, b=0):
    hdr = b"Mo" + bytes([a, b, kind, sub]) + struct.pack(">H", tag) + struct.pack(">I", len(payload))
    pad = (-len(payload)) % 4
    return hdr + payload + b"\0" * pad


def container(tag, children):
    return chunk(1, 0, tag, b"".join(children))


def s(text):
    return chunk(0, 1, 0, text.encode())


def i(value, typ=2):
    return chunk(1, 1, 8, bytes([typ]) + struct.pack("<I", value))


def ts(y, mo, d, h, mi, sec):
    return chunk(0, 1, 7, struct.pack("<8H", y, mo, 0, d, h, mi, sec, 0))


def kv(key, val):
    return container(0x0A, [s(key), val])


TUNECONFIG = b"""<?xml version="1.0"?>
<TuneConfig Locale="C" DefaultLocale="C" FileVersion="104">
 <Project Name="Test Firmware"/>
 <StringTable><String ID="1"><![CDATA[<p>Main <em>ignition</em> map &amp; help.</p>]]></String></StringTable>
 <EnumTable><Enum ID="7"><EnumItem Name="Off" Value="0"/><EnumItem Name="On" Value="1"/></Enum></EnumTable>
 <Device>
  <Items>
   <BuiltIn.Group Name="Ignition">
    <Items>
     <BuiltIn.Group Name="Timing">
      <Items>
       <BuiltIn.Table Name="Main">
        <Properties>
         <Body><Value Type="f32" Unit="deg"/><Validator CLSID="MinMax"><Min Enabled="1" Value="-90"/><Max Enabled="1" Value="90"/></Validator></Body>
         <X MaxSites="31" ItemInput="Engine.Speed"><Value Type="f32" Unit="deg/s"/></X>
         <Y MaxSites="21" ItemInput="Engine.Load"><Value Type="f32" Unit="ratio"/></Y>
         <Tags>Engine,Tune</Tags>
         <Comment StringID="1"/>
        </Properties>
        <Items><BuiltIn.Channel Name="Value"><Properties><Value Type="f32" Unit="deg"/></Properties></BuiltIn.Channel></Items>
       </BuiltIn.Table>
      </Items>
     </BuiltIn.Group>
    </Items>
   </BuiltIn.Group>
   <BuiltIn.Parameter Name="Mode Switch"><Properties><Value Type="enum" EnumID="7"/><Tags>Setup</Tags></Properties></BuiltIn.Parameter>
   <BuiltIn.Parameter Name="Default Temp"><Properties><Value Type="f32" Unit="C"/><Validator CLSID="MinMax"><Min Enabled="1" Value="-273"/><Max Enabled="0" Value="0"/></Validator></Properties></BuiltIn.Parameter>
  </Items>
 </Device>
</TuneConfig>
"""

A2L = b"ASAP2_VERSION 1 51\r\n/begin PROJECT PRJNAME \"\"\r\n/end PROJECT\r\n"


def build_package(path):
    meta = container(0x09, [
        kv("schema", i(8)),
        kv("project.name", s("Test Firmware")),
        kv("version.major", i(1)), kv("version.minor", i(2)), kv("version.build", i(3)),
        kv("Summary.Hardware", s("M150")),
        kv("Summary.Firmware Version", s("01.02.0003")),
        kv("Summary.Comment", s("unit test package")),
        kv("modified.utc", ts(2026, 12, 3, 19, 0, 1)),
        kv("nested", container(0x09, [kv("a", s("b"))])),
    ])
    # opaque blob holding the xz streams, like the real kind=2 chunks
    blob = (b"\x00" * 7 + lzma.compress(b"Mo\0\0\2\1\0\x2d\0\0\0\0" + A2L)
            + b"\x11" * 5 + lzma.compress(b"Mo\0\0\2\1\0\x2c\0\0\0\0" + TUNECONFIG))
    root = container(0x0E, [meta, chunk(2, 0, 0x05, blob, b=0x14)])
    with open(path, "wb") as f:
        f.write(root)
    return path


@pytest.fixture
def pkg(tmp_path):
    return build_package(str(tmp_path / "test.m1pkg"))


# ---------------------------------------------------------------- parser
def test_parse_metadata(pkg):
    m = pkgfile.metadata(pkgfile.load(pkg))
    assert m["project.name"] == "Test Firmware"
    assert m["schema"] == 8 and m["version.build"] == 3
    assert m["modified.utc"] == "2026-12-03T19:00:01.000"
    assert m["nested"] == {"a": "b"}


def test_summary_and_embedded(pkg):
    sm = pkgfile.summary(pkg)
    assert sm["version"] == "1.2.3" and sm["hardware"] == "M150"
    assert [e["kind"] for e in sm["embedded"]] == ["a2l", "tuneconfig"]


def test_a2l_and_tuneconfig(pkg):
    assert pkgfile.a2l_text(pkg).startswith("ASAP2_VERSION")
    assert pkgfile.tuneconfig_xml(pkg).startswith(b"<?xml")


def test_extract(pkg, tmp_path):
    man = pkgfile.extract(pkg, str(tmp_path / "out"))
    kinds = {m["kind"]: m for m in man}
    assert open(kinds["a2l"]["file"], "rb").read() == A2L
    assert open(kinds["tuneconfig"]["file"], "rb").read() == TUNECONFIG


def test_tree_has_keys(pkg):
    t = pkgfile.tree(pkgfile.load(pkg), max_depth=3)
    keys = [c.get("key") for c in t["children"][0]["children"]]
    assert "project.name" in keys


def test_bad_magic(tmp_path):
    p = tmp_path / "bad.m1pkg"
    p.write_bytes(b"XX" + b"\0" * 20)
    with pytest.raises(pkgfile.PackageFormatError, match="magic"):
        pkgfile.load(str(p))


def test_overrun(tmp_path):
    p = tmp_path / "bad.m1pkg"
    p.write_bytes(b"Mo\0\0\1\0\0\x0e" + struct.pack(">I", 1000) + b"\0" * 8)
    with pytest.raises(pkgfile.PackageFormatError, match="overruns"):
        pkgfile.load(str(p))


def test_truncated_header(tmp_path):
    p = tmp_path / "bad.m1pkg"
    p.write_bytes(b"Mo\0\0\1")
    with pytest.raises(pkgfile.PackageFormatError, match="truncated"):
        pkgfile.load(str(p))


def test_corrupt_xz_is_skipped():
    buf = b"\0" + pkgfile.XZ_MAGIC + b"garbage" + lzma.compress(A2L)
    kinds = [x["kind"] for x in pkgfile.xz_streams(buf)]
    assert kinds == ["a2l"]


# ---------------------------------------------------------------- catalog
def test_catalog_objects(pkg):
    cat = Catalog.from_package(pkg)
    t = cat.get("Ignition Timing Main")
    assert t is cat.get("ignition.timing.main")
    assert (t.kind, t.unit, t.min, t.max) == ("table", "deg", -90.0, 90.0)
    assert [a.name for a in t.axes] == ["X", "Y"] and t.axes[0].max_sites == 31
    assert t.tags == ["Engine", "Tune"]
    assert t.help == "Main ignition map & help."
    assert cat.get("Ignition Timing Main Value").kind == "channel"


def test_catalog_enum_and_disabled_max(pkg):
    cat = Catalog.from_package(pkg)
    assert cat.get("Mode Switch").enum == [{"value": 0, "name": "Off"}, {"value": 1, "name": "On"}]
    d = cat.get("Default Temp")
    assert d.min == -273.0 and d.max is None


def test_catalog_search_and_counts(pkg):
    cat = Catalog.from_package(pkg)
    assert cat.counts() == {"table": 1, "channel": 1, "parameter": 2}
    assert [o.name for o in cat.search("timing", kind="table")] == ["Ignition.Timing.Main"]
    assert [o.name for o in cat.search(tag="setup")] == ["Mode Switch"]


def test_check_value(pkg):
    t = Catalog.from_package(pkg).get("Ignition Timing Main")
    assert check_value(t, 10) is None
    assert "maximum" in check_value(t, 91)
    assert "minimum" in check_value(t, -91)


# ---------------------------------------------------------------- CLI (offline)
def run(*args):
    r = CliRunner().invoke(cli, ["--json", *args], obj={})
    return r.exit_code, json.loads(r.output)


def test_cli_inspect(pkg, tmp_path):
    code, d = run("inspect", "summary", pkg)
    assert code == 0 and d["project"] == "Test Firmware"
    code, d = run("inspect", "objects", pkg, "--search", "timing")
    assert d["matches"][0]["display_name"] == "Ignition Timing Main"
    code, d = run("inspect", "describe", pkg, "Default Temp")
    assert d["unit"] == "C"
    code, d = run("inspect", "describe", pkg, "Nope")
    assert code == 1 and "not found" in d["error"]
    code, d = run("inspect", "scan", str(tmp_path))
    assert d[0]["hardware"] == "M150"


def test_cli_check_limits_blocks_before_com(pkg):
    code, d = run("param", "set", "Default Temp", "-300", "--check-limits", pkg)
    assert code == 1 and "minimum" in d["error"]


# ---------------------------------------------------------------- real package (optional)
REAL = os.environ.get("M1TUNE_TEST_PKG")


@pytest.mark.skipif(not REAL, reason="set M1TUNE_TEST_PKG to a real .m1pkg")
def test_real_package():
    sm = pkgfile.summary(REAL)
    print(f"\n  {REAL}: {sm['project']} / {sm['hardware']} / {sm['firmware_version']}")
    assert sm["project"] and sm["hardware"]
    assert {e["kind"] for e in sm["embedded"]} >= {"a2l", "tuneconfig"}
    cat = Catalog.from_package(REAL)
    c = cat.counts()
    print(f"  catalog: {c}")
    assert c["parameter"] > 100 and c["table"] > 10 and c["channel"] > 100
