"""Drive M1 Tune's own GUI to export/import a configuration (.m1cfg).

No Tune API licence is needed: this clicks the same menu items and dialogs a
person would (``File > Export Configuration...`` / ``Import Configuration...``)
through Windows UI Automation (pywinauto). It moves the mouse and takes the
foreground, so the PC must not be in use while it runs.

What was observed on M1 Tune 1.5 (see ``M1TUNE.md``):

* the menu bar is a custom control; clicking "File" opens a standard Win32
  popup menu (class ``#32768``) whose HMENU is readable with MN_GETHMENU
* Export: dialog "Export Configuration" (radio "Export All Items", button
  "Export..." id 1) -> Windows save dialog "Export M1 Configuration" (file
  name edit id 1148, save button id 1) -> message box "Export Succeeded"
* Import: the dialog sequence has NOT been observed yet. ``import_config``
  handles the dialogs it recognises and stops, leaving the dialog open and
  reporting its controls, on anything else.

Fragile by nature: a Tune update that renames a menu item or dialog breaks it,
with a clear error naming what was not found.
"""

from __future__ import annotations

import os
import re
import sys
import time

MENU_EXPORT = "Export Configuration..."
MENU_IMPORT = "Import Configuration..."
EXPORT_DIALOG = "Export Configuration"
EXPORT_SAVE_DIALOG = "Export M1 Configuration"
EXPORT_OK_DIALOG = "Export Succeeded"
FILE_NAME_ID = "1148"      # file name box in the common file dialogs
OK_ID = "1"                # IDOK: Save / Open / Export... / Import...
CANCEL_ID = "2"            # IDCANCEL

MN_GETHMENU = 0x01E1
MF_GRAYED, MF_DISABLED, MF_SEPARATOR = 0x1, 0x2, 0x800


class GuiError(RuntimeError):
    pass


# ---------------------------------------------------------------- pure helpers (tested on any OS)
def menu_text(s: str) -> str:
    """'&Export Configuration...\\tCtrl+E' -> 'Export Configuration...'"""
    s = s.split("\t", 1)[0]
    return re.sub(r"&(.)", r"\1", s).strip()


def classify_dialog(controls: list[dict]) -> str:
    """Kind of an open dialog from its control dump (``ct``/``name``/``aid``).

    file   - common open/save dialog (file name box id 1148)
    select - Tune's item selection dialog (radio "... All Items")
    message- message box: static text + only OK/Cancel-type buttons
    question - message box with Yes/No buttons
    unknown
    """
    names = {(c.get("ct"), c.get("name") or "") for c in controls}
    aids = {(c.get("ct"), str(c.get("aid") or "")) for c in controls}
    if ("Edit", FILE_NAME_ID) in aids or ("ComboBox", FILE_NAME_ID) in aids:
        return "file"
    if any(ct == "RadioButton" and n.endswith("All Items") for ct, n in names):
        return "select"
    buttons = [n for ct, n in names if ct == "Button" and n]
    yes_no = {"yes", "no", "sim", "não", "nao", "&yes", "&no"}
    if any(b.lower() in yes_no for b in buttons):
        return "question"
    texts = [n for ct, n in names if ct == "Text" and n]
    if texts and len(buttons) <= 2:
        return "message"
    return "unknown"


def dialog_texts(controls: list[dict]) -> list[str]:
    return [c["name"] for c in controls if c.get("ct") == "Text" and c.get("name")]


# ---------------------------------------------------------------- the driver
class TuneGui:
    """Thin pywinauto layer. Windows only."""

    def __init__(self, timeout: float = 30.0):
        if sys.platform != "win32":
            raise GuiError("GUI automation needs Windows with M1 Tune running")
        try:
            import pywinauto  # noqa: F401
        except ImportError as e:
            raise GuiError("pywinauto is not installed: pip install pywinauto") from e
        self.timeout = timeout
        self.pid = None
        self.main = None

    # ------------------------------------------------ discovery
    def connect(self):
        from pywinauto import Desktop
        from pywinauto.findwindows import find_elements
        tops = [e for e in find_elements(backend="win32", top_level_only=True, visible_only=True)
                if _exe_of(e.process_id).lower() == "m1tune.exe" and e.class_name != "#32770"]
        if not tops:
            raise GuiError("M1 Tune is not running (no visible M1Tune.exe window)")
        best = max(tops, key=lambda e: _area(e.rectangle))
        self.pid = best.process_id
        self.main = Desktop(backend="uia").window(handle=best.handle)
        return self

    def status(self) -> dict:
        self._need()
        return {"pid": self.pid, "title": self.main.window_text(),
                "open_dialogs": [d["title"] for d in self.dialogs()]}

    def dialogs(self) -> list[dict]:
        """Open dialog boxes (#32770) of the Tune process."""
        from pywinauto.findwindows import find_elements
        return [{"handle": e.handle, "title": e.name}
                for e in find_elements(backend="win32", top_level_only=True, visible_only=True,
                                       class_name="#32770", process=self.pid)]

    def dump(self, handle) -> list[dict]:
        from pywinauto import Desktop
        w = Desktop(backend="uia").window(handle=handle)
        out = [{"ct": "Window", "name": w.window_text(), "aid": ""}]
        for d in w.descendants():
            ei = d.element_info
            out.append({"ct": ei.control_type, "name": ei.name or "",
                        "aid": ei.automation_id or "", "cls": ei.class_name or ""})
        return out

    # ------------------------------------------------ actions
    def export_config(self, path: str, overwrite: bool = False) -> dict:
        """File > Export Configuration > Export All Items -> ``path``."""
        self._need()
        path = os.path.abspath(path)
        if not path.lower().endswith(".m1cfg"):
            raise GuiError("export path must end with .m1cfg")
        if os.path.exists(path):
            if not overwrite:
                raise GuiError(f"{path} exists; pass --overwrite to replace it")
            os.remove(path)  # avoids Windows' own overwrite prompt
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._require_idle()
        steps = []
        self._menu(MENU_EXPORT)
        dlg = self._wait_dialog(lambda t: t == EXPORT_DIALOG, "the Export Configuration dialog")
        w = self._uia(dlg)
        w.child_window(title="Export All Items", control_type="RadioButton").click_input()
        w.child_window(auto_id=OK_ID, control_type="Button").click_input()
        steps.append(EXPORT_DIALOG)
        sd = self._wait_dialog(lambda t: t == EXPORT_SAVE_DIALOG, "the save dialog")
        self._fill_file_dialog(sd, path)
        steps.append(EXPORT_SAVE_DIALOG)
        res = self._wait_dialog(lambda t: True, "the export result", exclude={sd["handle"]})
        controls = self.dump(res["handle"])
        texts = dialog_texts(controls)
        if res["title"] != EXPORT_OK_DIALOG:
            raise GuiError(f"export did not succeed: dialog {res['title']!r} says {texts}; "
                           "it was left open")
        self._uia(res).child_window(control_type="Button", found_index=0).click_input()
        steps.append(EXPORT_OK_DIALOG)
        if not _wait_file(path, self.timeout):
            raise GuiError(f"Tune reported success but {path} was not written")
        return {"path": path, "bytes": os.path.getsize(path), "dialogs": steps,
                "tune_title": self.main.window_text()}

    def import_config(self, path: str, apply: bool = False) -> dict:
        """File > Import Configuration with ``path``.

        ``apply=False`` (inspect): walks the dialogs up to the confirmation and
        cancels, returning what each dialog showed. ``apply=True`` confirms.
        Any dialog it does not recognise is left open and reported.
        """
        self._need()
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            raise GuiError(f"{path} not found")
        self._require_idle()
        self._menu(MENU_IMPORT)
        seen: list[dict] = []
        handled: set = set()
        result = {"path": path, "applied": False, "dialogs": seen,
                  "tune_title": self.main.window_text()}
        deadline = time.time() + self.timeout * 3
        while time.time() < deadline:
            try:
                d = self._wait_dialog(lambda t: True, "an import dialog", exclude=handled,
                                      timeout=self.timeout if not seen else 5.0)
            except GuiError:
                if seen:
                    return result     # no more dialogs
                raise
            handled.add(d["handle"])
            controls = self.dump(d["handle"])
            kind = classify_dialog(controls)
            entry = {"title": d["title"], "kind": kind, "texts": dialog_texts(controls)}
            seen.append(entry)
            w = self._uia(d)
            if kind == "file":
                self._fill_file_dialog(d, path)
                entry["action"] = "file name entered, Open"
            elif kind == "select":
                entry["controls"] = _short(controls)
                if not apply:
                    w.child_window(auto_id=CANCEL_ID, control_type="Button").click_input()
                    entry["action"] = "cancelled (inspect mode)"
                    return result
                radio = [c for c in controls
                         if c["ct"] == "RadioButton" and c["name"].endswith("All Items")]
                w.child_window(title=radio[0]["name"], control_type="RadioButton").click_input()
                w.child_window(auto_id=OK_ID, control_type="Button").click_input()
                entry["action"] = f"{radio[0]['name']}, confirmed"
                result["applied"] = True
            elif kind == "message":
                w.child_window(control_type="Button", found_index=0).click_input()
                entry["action"] = "acknowledged"
            else:
                entry["controls"] = _short(controls)
                entry["action"] = "left open for a person"
                raise GuiError(f"unrecognised dialog {d['title']!r} ({kind}): "
                               f"{entry['texts']}; nothing was clicked in it")
        return result

    # ------------------------------------------------ internals
    def _need(self):
        if self.main is None:
            self.connect()

    def _uia(self, d: dict):
        from pywinauto import Desktop
        return Desktop(backend="uia").window(handle=d["handle"])

    def _require_idle(self):
        open_ = self.dialogs()
        if open_:
            raise GuiError("M1 Tune has a dialog open: " + ", ".join(repr(d["title"]) for d in open_)
                           + "; close it first")
        if not self.main.is_enabled():
            raise GuiError("M1 Tune's main window is disabled (busy or modal)")

    def _menu(self, item: str):
        """Open File and click ``item`` in the popup."""
        from pywinauto import mouse
        from pywinauto.findwindows import find_elements
        self.main.set_focus()
        file_btn = None
        for ct in ("MenuItem", "Button"):
            hits = self.main.descendants(title="File", control_type=ct)
            if hits:
                file_btn = hits[0]
                break
        if file_btn is not None:
            file_btn.click_input()
        else:
            self.main.type_keys("%f", set_foreground=True)
        popup = None
        end = time.time() + 5
        while time.time() < end and popup is None:
            pops = find_elements(backend="win32", class_name="#32768", visible_only=True)
            popup = pops[0] if pops else None
            if popup is None:
                time.sleep(0.1)
        if popup is None:
            raise GuiError("the File menu did not open")
        _idx, rect = _menu_item(popup.handle, item)
        mouse.click(coords=((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2))

    def _wait_dialog(self, match, what: str, exclude=frozenset(), timeout: float | None = None) -> dict:
        end = time.time() + (timeout or self.timeout)
        while time.time() < end:
            for d in self.dialogs():
                if d["handle"] not in exclude and match(d["title"]):
                    time.sleep(0.3)   # let the dialog finish creating its controls
                    return d
            time.sleep(0.2)
        raise GuiError(f"timed out waiting for {what}")

    def _fill_file_dialog(self, d: dict, path: str):
        w = self._uia(d)
        edit = w.child_window(auto_id=FILE_NAME_ID, control_type="Edit")
        edit.set_edit_text(path)
        if edit.get_value() != path:
            raise GuiError("could not type the file name into the dialog")
        w.child_window(auto_id=OK_ID, control_type="Button").click_input()


# ---------------------------------------------------------------- win32 helpers
def _menu_item(popup_hwnd: int, wanted: str):
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    hmenu = u.SendMessageW(popup_hwnd, MN_GETHMENU, 0, 0)
    if not hmenu:
        raise GuiError("could not read the File menu")
    n = u.GetMenuItemCount(hmenu)
    names = []
    for i in range(n):
        buf = ctypes.create_unicode_buffer(256)
        u.GetMenuStringW(hmenu, i, buf, 256, 0x400)  # MF_BYPOSITION
        text = menu_text(buf.value)
        names.append(text)
        if text == wanted:
            state = u.GetMenuState(hmenu, i, 0x400)
            if state & (MF_GRAYED | MF_DISABLED):
                raise GuiError(f"menu item {wanted!r} is disabled")
            r = wintypes.RECT()
            if not u.GetMenuItemRect(None, hmenu, i, ctypes.byref(r)):
                raise GuiError(f"could not locate menu item {wanted!r}")
            return i, (r.left, r.top, r.right, r.bottom)
    raise GuiError(f"menu item {wanted!r} not found in File menu: {[x for x in names if x]}")


def _exe_of(pid: int) -> str:
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        k.CloseHandle(h)


def _area(r) -> int:
    return max(0, r.right - r.left) * max(0, r.bottom - r.top)


def _short(controls: list[dict]) -> list[dict]:
    return [{k: c[k] for k in ("ct", "name", "aid") if c.get(k)} for c in controls
            if c.get("ct") in ("Button", "RadioButton", "CheckBox", "Text", "Edit", "ComboBox")][:60]


def _wait_file(path: str, timeout: float) -> bool:
    end = time.time() + timeout
    last = -1
    while time.time() < end:
        if os.path.exists(path):
            size = os.path.getsize(path)
            if size > 0 and size == last:
                return True
            last = size
        time.sleep(0.5)
    return os.path.exists(path) and os.path.getsize(path) > 0
