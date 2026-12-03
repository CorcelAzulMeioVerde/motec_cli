"""Backend: drives the real MoTeC M1 Tune through its COM automation API.

Source of truth for the API surface is MoTeC's own sample shipped with Tune:
``C:\\Program Files\\MoTeC\\M1\\Tune\\1.5\\Samples\\TuneAPI\\C#\\SampleAPI.cs``.
Only members used by that sample are relied on here. Everything else in this
module is plumbing (finding the type library, COM apartment, busy-retry).

Requirements (Windows only):
  * MoTeC M1 Tune 1.5 installed (registers the "M1Tune" type library)
  * A Tune API licence (``IsActivated()`` must return True)
  * ``pip install comtypes``

comtypes is used rather than pywin32 because it binds through the type
library exactly like the C# interop does (custom and dual interfaces,
``QueryInterface`` to the secondary interfaces such as IMtcPackage3, and
indexed properties such as ``table.Site[x, y, z]``).
"""

from __future__ import annotations

import os
import sys
import time
from typing import Any

TYPELIB_GUID = "{A4C70054-9469-4E93-99AC-F5D16CBDC31E}"
DEFAULT_EXE = r"C:\Program Files\MoTeC\M1\Tune\1.5\M1Tune.exe"

# HRESULTs returned while Tune is busy (a modal dialog open, a long operation).
RPC_E_CALL_REJECTED = -2147418111        # 0x80010001
RPC_E_SERVERCALL_RETRYLATER = -2147417846  # 0x8001010A
_BUSY = {RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER}


class BackendError(RuntimeError):
    """A clear, user-facing error from the M1 Tune backend."""


def is_windows() -> bool:
    return sys.platform == "win32"


def find_tune_exe() -> str | None:
    env = os.environ.get("M1TUNE_EXE")
    if env and os.path.isfile(env):
        return env
    if is_windows():
        base = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "MoTeC", "M1", "Tune")
        if os.path.isdir(base):
            for ver in sorted(os.listdir(base), reverse=True):
                exe = os.path.join(base, ver, "M1Tune.exe")
                if os.path.isfile(exe):
                    return exe
    return DEFAULT_EXE if os.path.isfile(DEFAULT_EXE) else None


def typelib_versions() -> list[str]:
    """Versions of the M1Tune type library registered in HKCR\\TypeLib."""
    if not is_windows():
        return []
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"TypeLib\{TYPELIB_GUID}")
    except OSError:
        return []
    out, i = [], 0
    with key:
        while True:
            try:
                out.append(winreg.EnumKey(key, i))
            except OSError:
                break
            i += 1
    return out


def _version_tuple(v: str) -> tuple[int, int]:
    # Registry stores versions in hex, e.g. "1.0" or "1.a".
    major, _, minor = v.partition(".")
    return int(major, 16), int(minor or "0", 16)


def hresult(exc: BaseException) -> int | None:
    hr = getattr(exc, "hresult", None)
    if hr is None and getattr(exc, "args", None):
        a0 = exc.args[0]
        if isinstance(a0, int):
            hr = a0
    return hr


def retry_busy(fn, *args, attempts: int = 40, delay: float = 0.25, **kw):
    """Call ``fn`` retrying while Tune rejects calls because it is busy.

    This is the role played by OleMessageFilter.cs in MoTeC's C# sample: a COM
    server with a modal dialog open answers RPC_E_CALL_REJECTED and the client
    is expected to retry.
    """
    for i in range(attempts):
        try:
            return fn(*args, **kw)
        except Exception as e:  # comtypes raises COMError / OSError subclasses
            if hresult(e) in _BUSY and i < attempts - 1:
                time.sleep(delay)
                continue
            raise


class TuneBackend:
    """Owns the COM connection to M1 Tune.

    ``app`` is the IMtcM1TuneApplication1 interface, ``tune`` the coclass
    object. Core modules use only these two plus :meth:`cast`.
    """

    def __init__(self, visible: bool = True):
        self.visible = visible
        self.module = None
        self.tune = None
        self.app = None

    # ---- connection ---------------------------------------------------
    def connect(self) -> "TuneBackend":
        if not is_windows():
            raise BackendError(
                "M1 Tune automation needs Windows: M1 Tune and its COM API exist only there. "
                "Offline commands (inspect ...) work on any OS.")
        try:
            import comtypes
            import comtypes.client
        except ImportError as e:
            raise BackendError("comtypes is not installed. Run: pip install comtypes") from e
        versions = typelib_versions()
        if not versions:
            raise BackendError(
                f"M1Tune type library {TYPELIB_GUID} is not registered. Install MoTeC M1 Tune 1.5 "
                "(https://www.motec.com.au/products/M1%20Tune) and run it once.")
        comtypes.CoInitialize()
        major, minor = max(_version_tuple(v) for v in versions)
        try:
            self.module = comtypes.client.GetModule((TYPELIB_GUID, major, minor))
        except Exception as e:
            raise BackendError(f"Could not load the M1Tune type library {major}.{minor}: {e}") from e
        coclass = getattr(self.module, "Tune", None)
        if coclass is None:
            raise BackendError("The M1Tune type library has no 'Tune' coclass; unsupported Tune version.")
        try:
            obj = retry_busy(comtypes.client.CreateObject, coclass)
        except Exception as e:
            raise BackendError(f"Could not start/attach to M1 Tune via COM: {e}") from e
        self.tune = obj
        self.app = self.cast(obj, "IMtcM1TuneApplication1")
        if self.visible:
            try:
                self.tune.Visible = True
            except Exception:
                pass
        return self

    def cast(self, obj: Any, iface: str) -> Any:
        """QueryInterface ``obj`` to the named interface from the type library."""
        if obj is None or self.module is None:
            return obj
        itf = getattr(self.module, iface, None)
        if itf is None:
            return obj
        try:
            return obj.QueryInterface(itf)
        except Exception:
            return obj

    def is_activated(self) -> bool:
        return bool(retry_busy(self.app.IsActivated))

    def require_licence(self) -> None:
        if not self.is_activated():
            raise BackendError(
                "M1 Tune reports no valid Tune API licence (IsActivated() == False). "
                "The COM API refuses to work without it; contact MoTeC to license it.")


_backend: TuneBackend | None = None


def get_backend(visible: bool = True, require_licence: bool = True) -> TuneBackend:
    """Process-wide backend (one COM connection per CLI process / REPL session)."""
    global _backend
    if _backend is None:
        _backend = TuneBackend(visible=visible).connect()
        if require_licence:
            _backend.require_licence()
    return _backend


def set_backend(backend) -> None:
    """Inject a backend (used by unit tests with an in-memory fake)."""
    global _backend
    _backend = backend
