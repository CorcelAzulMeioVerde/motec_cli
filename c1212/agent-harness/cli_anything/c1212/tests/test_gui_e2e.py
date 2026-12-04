"""Real Dash Manager GUI test. Windows only, opt-in, PC must be idle.

    set C1212_GUI_E2E=1
    pytest cli_anything/c1212/tests/test_gui_e2e.py -v -s

It only runs ``File > Export User Data`` into a temporary folder: no save,
no import, no send. Dash Manager must be open with a configuration loaded.
"""

from __future__ import annotations

import os
import sys

import pytest

from cli_anything.c1212.core import userdata
from cli_anything.c1212.utils import dm_backend

pytestmark = pytest.mark.skipif(sys.platform != "win32" or os.environ.get("C1212_GUI_E2E") != "1",
                                reason="set C1212_GUI_E2E=1 on Windows with Dash Manager open")


def test_status_and_export(tmp_path):
    g = dm_backend.DashManagerGui().connect()
    st = g.status()
    print("status:", st)
    assert st["config"], "no configuration name in the window title"
    out = tmp_path / "export.json"
    res = g.export_userdata(str(out), expect=st["config"])
    print("export:", {k: v for k, v in res.items() if k != "summary"})
    assert res["open_dialogs_after"] == []
    s = userdata.summary(userdata.load(str(out)))
    print("summary:", s)
    assert s["devices"]
    assert g.status()["config"] == st["config"]          # still the same config open
