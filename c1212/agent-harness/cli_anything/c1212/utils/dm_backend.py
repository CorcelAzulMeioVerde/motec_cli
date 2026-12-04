"""Drive the real C1212 Dash Manager (Windows only).

Two mechanisms, both using Dash Manager itself (no MoTeC API licence):

1. **GUI automation** (pywinauto) for ``File > Export User Data...``. The
   menu bar is a standard Win32/MFC menu, so the item is selected with menu
   messages (no mouse coordinates, unaffected by display scaling). The save
   dialog is the Windows common file dialog (file name box id 1148).

2. **Command line** documented in Dash Manager's help
   (``c1212.chm > Reference Topics > Command Line``)::

       c1212manager.exe -c"Connection" -x -l -p "cfg" -s "cfg" -u

   ``-x`` exit when done, ``-l`` Get Logged Data, ``-p`` Print Summary,
   ``-s`` Send Configuration, ``-u`` Upgrade dash. The help page was written
   for the older ``dash.exe``; these switches are NOT yet verified against
   c1212manager.exe 6.51. ``-s`` writes to the dash, so the CLI only runs it
   with ``--yes``.

Observed on Dash Manager 6.51.12.0 (2026-12-04, see ``C1212.md``):

* main window title ``MoTeC C1212 Dash Manager - <configuration name>``; the
  last configuration opens on start
* clicking the dash picture in the main window opens setup dialogs, so this
  module never clicks the main window client area
* File > Open / Save As show a custom "Dash Configuration" manager whose
  default button is Save: this module never opens it
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

EXE_NAME = "c1212manager.exe"
DEFAULT_EXE = r"C:\Program Files (x86)\MoTeC\Dash\C1212 Dash Manager 6.5\c1212manager.exe"
TITLE_PREFIX = "MoTeC C1212 Dash Manager"
MENU_EXPORT = "File->Export User Data..."
EXPORT_DIALOG = "Export User Data"
FILE_NAME_ID = "1148"
OK_ID = "1"
CANCEL_ID = "2"


class DashManagerError(RuntimeError):
    pass


# ---------------------------------------------------------------- locations (any OS)
def find_exe() -> str | None:
    cand = [os.environ.get("C1212_DM_EXE", ""), DEFAULT_EXE]
    pf86 = os.environ.get("ProgramFiles(x86)")
    if pf86:
        base = os.path.join(pf86, "MoTeC", "Dash")
        if os.path.isdir(base):
            for d in sorted(os.listdir(base), reverse=True):
                cand.append(os.path.join(base, d, EXE_NAME))
    for c in cand:
        if c and os.path.isfile(c):
            return c
    return None


def config_dir() -> str:
    env = os.environ.get("C1212_CONFIG_DIR")
    if env:
        return env
    home = os.path.expanduser("~")
    return os.path.join(home, "Documents", "MoTeC", "Dash", "Config")


def library_dirs() -> dict:
    base = os.path.dirname(os.path.dirname(find_exe() or DEFAULT_EXE))
    return {"comms": os.path.join(base, "Comms Setup"), "logging": os.path.join(base, "Logging Setup"),
            "templates": os.path.join(os.path.dirname(find_exe() or DEFAULT_EXE), "Templates")}


def list_configs(directory: str | None = None, backups: bool = False) -> list[dict]:
    d = directory or config_dir()
    if not os.path.isdir(d):
        raise DashManagerError(f"configuration folder not found: {d}")
    rows = []
    for root, dirs, files in os.walk(d):
        rel = os.path.relpath(root, d)
        if rel != "." and not backups:
            dirs[:] = []
            continue
        for f in files:
            if f.lower().endswith(".c1212v65"):
                p = os.path.join(root, f)
                st = os.stat(p)
                rows.append({"name": os.path.splitext(f)[0], "folder": "" if rel == "." else rel,
                             "path": p, "bytes": st.st_size,
                             "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))})
    rows.sort(key=lambda r: (r["folder"], r["modified"]), reverse=False)
    return rows


def title_config(title: str) -> str:
    """``"MoTeC C1212 Dash Manager - BSC ... VP3 OIL"`` -> ``"BSC ... VP3 OIL"``."""
    if " - " in title and title.startswith(TITLE_PREFIX):
        return title.split(" - ", 1)[1].strip()
    return ""


# ---------------------------------------------------------------- command line
def build_cmdline(exe: str, *, send: str | None = None, get_logs: bool = False,
                  print_summary: str | None = None, connection: str | None = None,
                  exit_when_done: bool = True) -> list[str]:
    """Argument list for the documented command line. Pure; tested on any OS."""
    if not (send or get_logs or print_summary):
        raise ValueError("nothing to do: give send, get_logs or print_summary")
    args = [exe]
    if connection:
        args.append(f"-c{connection}")       # no space allowed after -c
    if exit_when_done:
        args.append("-x")
    if get_logs:
        args.append("-l")
    for flag, path in (("-p", print_summary), ("-s", send)):
        if path:
            if not os.path.isabs(path) or not path.lower().endswith(".c1212v65"):
                raise ValueError(f"{flag} needs a fully qualified .c1212v65 path, got {path!r}")
            args += [flag, path]
    return args


def run_cmdline(args: list[str], timeout: float = 600.0) -> dict:
    if sys.platform != "win32":
        raise DashManagerError("Dash Manager runs on Windows only")
    if is_running():
        raise DashManagerError("Dash Manager is already open; close it first (a second instance "
                               "started from the command line was not tested)")
    t0 = time.time()
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise DashManagerError(f"Dash Manager did not exit within {timeout:.0f} s; it may be "
                               "waiting for input on screen") from e
    return {"args": args, "returncode": p.returncode, "seconds": round(time.time() - t0, 1),
            "stdout": p.stdout.strip(), "stderr": p.stderr.strip()}


# ---------------------------------------------------------------- GUI
def _need_windows():
    if sys.platform != "win32":
        raise DashManagerError("GUI automation needs Windows with Dash Manager running")
    try:
        import pywinauto  # noqa: F401
    except ImportError as e:
        raise DashManagerError("pywinauto is not installed: pip install pywinauto") from e


def _main_windows() -> list:
    from pywinauto.findwindows import find_elements
    return [e for e in find_elements(backend="win32", top_level_only=True, visible_only=True)
            if (e.name or "").startswith(TITLE_PREFIX)]


def is_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        return bool(_main_windows())
    except ImportError:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}"],
                             capture_output=True, text=True).stdout
        return EXE_NAME.lower() in out.lower()


class DashManagerGui:
    def __init__(self, timeout: float = 30.0):
        _need_windows()
        self.timeout = timeout
        self.handle = None
        self.pid = None

    def connect(self):
        mains = _main_windows()
        if not mains:
            raise DashManagerError("Dash Manager is not open (no window titled "
                                   f"{TITLE_PREFIX!r}); open it and the configuration first")
        if len(mains) > 1:
            raise DashManagerError("more than one Dash Manager window is open")
        self.handle, self.pid = mains[0].handle, mains[0].process_id
        return self

    def _win(self):
        from pywinauto import Desktop
        return Desktop(backend="win32").window(handle=self.handle)

    def dialogs(self) -> list[dict]:
        from pywinauto.findwindows import find_elements
        return [{"handle": e.handle, "title": e.name}
                for e in find_elements(backend="win32", top_level_only=True, visible_only=True,
                                       class_name="#32770", process=self.pid)]

    def status(self) -> dict:
        if self.handle is None:
            self.connect()
        w = self._win()
        title = w.window_text()
        return {"pid": self.pid, "title": title, "config": title_config(title),
                "enabled": w.is_enabled(), "open_dialogs": [d["title"] for d in self.dialogs()]}

    def _require_idle(self):
        st = self.status()
        if st["open_dialogs"]:
            raise DashManagerError("Dash Manager has a dialog open: "
                                   + ", ".join(repr(t) for t in st["open_dialogs"]) + "; close it first")
        if not st["enabled"]:
            raise DashManagerError("Dash Manager's main window is disabled (busy or modal)")
        return st

    def export_userdata(self, path: str, expect: str | None = None, overwrite: bool = False) -> dict:
        """File > Export User Data -> ``path`` (.json). Writes only that file."""
        if self.handle is None:
            self.connect()
        path = os.path.abspath(path)
        if not path.lower().endswith(".json"):
            raise DashManagerError("export path must end with .json")
        st = self._require_idle()
        if expect and expect.lower() not in st["config"].lower():
            raise DashManagerError(f"the open configuration is {st['config']!r}, not {expect!r}; "
                                   "open the right one in Dash Manager first")
        if os.path.exists(path):
            if not overwrite:
                raise DashManagerError(f"{path} exists; pass --overwrite to replace it")
            os.remove(path)          # avoid Windows' own overwrite prompt
        os.makedirs(os.path.dirname(path), exist_ok=True)
        before = {d["handle"] for d in self.dialogs()}
        w = self._win()
        w.set_focus()
        w.menu_select(MENU_EXPORT)
        dlg = self._wait_dialog(lambda t: t == EXPORT_DIALOG, "the Export User Data dialog", before)
        self._fill_file_dialog(dlg, path)
        if not _wait_file(path, self.timeout):
            left = [d["title"] for d in self.dialogs()]
            raise DashManagerError(f"{path} was not written; open dialogs: {left}")
        left = [d["title"] for d in self.dialogs()]
        return {"path": path, "bytes": os.path.getsize(path), "config": st["config"],
                "open_dialogs_after": left}

    def _wait_dialog(self, match, what: str, exclude=frozenset()) -> dict:
        end = time.time() + self.timeout
        while time.time() < end:
            for d in self.dialogs():
                if d["handle"] not in exclude and match(d["title"]):
                    time.sleep(0.3)
                    return d
            time.sleep(0.2)
        raise DashManagerError(f"timed out waiting for {what}")

    def _fill_file_dialog(self, d: dict, path: str):
        from pywinauto import Desktop
        w = Desktop(backend="uia").window(handle=d["handle"])
        edit = w.child_window(auto_id=FILE_NAME_ID, control_type="Edit")
        edit.set_edit_text(path)
        if edit.get_value() != path:
            w.child_window(auto_id=CANCEL_ID, control_type="Button").invoke()
            raise DashManagerError("could not type the file name; the dialog was cancelled")
        w.child_window(auto_id=OK_ID, control_type="Button").invoke()


def _wait_file(path: str, timeout: float) -> bool:
    end, last = time.time() + timeout, -1
    while time.time() < end:
        if os.path.exists(path):
            size = os.path.getsize(path)
            if size > 0 and size == last:
                return True
            last = size
        time.sleep(0.5)
    return os.path.exists(path) and os.path.getsize(path) > 0
