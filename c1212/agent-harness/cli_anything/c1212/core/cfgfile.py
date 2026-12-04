"""Read-only inspection of C1212 Dash Manager files without Dash Manager.

* ``.c1212v65`` - the dash configuration (Dash Manager 6.5x)
* ``.CC9`` / ``.CR9`` - CAN / RS232 communications templates ("Comms Setup")
* ``.LN1`` - logging setups

Format notes come from comparing the user's own files with the JSON that
Dash Manager exports for the same configuration (see ``C1212.md``). Nothing
here writes these files: the configuration header carries two 32-bit check
values that change on every save and are not a plain CRC32/MD5/SHA of the
file, so a file edited outside Dash Manager could be rejected or corrupt the
dash. Changes go through Dash Manager.

Layout of ``.c1212v65`` as observed on 6.51 (offsets in hex):

=========  ===================================================================
0x00       u32 check value A (changes on every save)
0x04       u32 650   (constant in every file seen)
0x08       u32 check value B (changes on every save)
0x0C       u32 100   (constant)
0x10       u32 unknown (differs between templates and user files)
0x14       configuration name, NUL-terminated, 256-byte field
0x114      configuration comments (File > Edit Configuration Comments)
0x6F90     RS232 template slots, stride 0x1F74, name at slot start
0xCE7C     CAN template slots, 64 x stride 0x2050, name at slot start
0x1177CE   alarm slots, stride 242 (0xF2), message text at slot start
...        MFC-serialised objects: channels (CHANL_D), pins, calibrations
=========  ===================================================================

The CAN slot order is the order templates were added, not the order of the
JSON export; compare as sets.
"""

from __future__ import annotations

import os
import struct

HEADER_CONST = (650, 100)
NAME_OFF, NAME_LEN = 0x14, 0x100
COMMENTS_OFF, COMMENTS_LEN = 0x114, 0x1000
SERIAL_OFF, SERIAL_STRIDE, SERIAL_SLOTS = 0x6F90, 0x1F74, 3
CAN_OFF, CAN_STRIDE, CAN_SLOTS = 0xCE7C, 0x2050, 64
ALARM_OFF, ALARM_STRIDE, ALARM_SLOTS = 0x1177CE, 0xF2, 32
MIN_SIZE = CAN_OFF + CAN_SLOTS * CAN_STRIDE


class ConfigFormatError(ValueError):
    pass


def _cstr(buf: bytes, off: int, n: int) -> str:
    raw = buf[off:off + n].split(b"\0", 1)[0]
    return raw.decode("cp1252", errors="replace")


def _printable(s: str) -> bool:
    return bool(s) and all(c.isprintable() for c in s)


# ---------------------------------------------------------------- .c1212v65
def read_config(path: str) -> dict:
    with open(path, "rb") as fh:
        buf = fh.read()
    return parse_config(buf, path)


def parse_config(buf: bytes, path: str = "") -> dict:
    if len(buf) < MIN_SIZE:
        raise ConfigFormatError(f"{path or 'buffer'}: {len(buf)} bytes is too small for a "
                                f".c1212v65 file (need at least {MIN_SIZE})")
    a, k1, b, k2, unk = struct.unpack_from("<IIIII", buf, 0)
    if (k1, k2) != HEADER_CONST:
        raise ConfigFormatError(f"{path or 'buffer'}: header constants {k1},{k2} are not "
                                f"{HEADER_CONST}; not a Dash Manager 6.5 configuration")
    serial = []
    for i in range(SERIAL_SLOTS):
        n = _cstr(buf, SERIAL_OFF + i * SERIAL_STRIDE, 64)
        if _printable(n):
            serial.append({"slot": i, "name": n})
    can = []
    for i in range(CAN_SLOTS):
        n = _cstr(buf, CAN_OFF + i * CAN_STRIDE, 64)
        if _printable(n):
            can.append({"slot": i, "name": n})
    alarms = []
    for i in range(ALARM_SLOTS):
        off = ALARM_OFF + i * ALARM_STRIDE
        if off + 32 > len(buf):
            break
        n = _cstr(buf, off, 32)
        if _printable(n):
            alarms.append({"slot": i, "message": n})
    comments = _cstr(buf, COMMENTS_OFF, COMMENTS_LEN).replace("\r\n", "\n").strip()
    return {
        "path": os.path.abspath(path) if path else "",
        "bytes": len(buf),
        "name": _cstr(buf, NAME_OFF, NAME_LEN),
        "comments": comments,
        "header": {"check_a": f"0x{a:08x}", "check_b": f"0x{b:08x}", "unknown_0x10": unk},
        "serial_templates": serial,
        "can_templates": can,
        "alarms": alarms,
        "display": _display_ref(buf),
    }


def _display_ref(buf: bytes) -> dict:
    """The display device block names the Display Creator project, if any."""
    i = buf.rfind(b"SDISPDEV")
    if i < 0:
        return {}
    strings = [s for s in strings_in(buf[i:i + 1024], 4) if s["text"] not in ("SDISPDEV", "Blob Table")]
    out = {"device": strings[0]["text"] if strings else ""}
    if len(strings) > 1:
        out["project"] = strings[1]["text"]
    return out


def strings_in(buf: bytes, min_len: int = 5) -> list[dict]:
    """Printable cp1252 runs (like ``strings``), with offsets."""
    out, start = [], None
    for i, ch in enumerate(buf):
        ok = 32 <= ch < 127 or ch in (9,) or ch >= 0xA0
        if ok and start is None:
            start = i
        elif not ok and start is not None:
            if i - start >= min_len:
                out.append({"offset": start, "text": buf[start:i].decode("cp1252", "replace")})
            start = None
    if start is not None and len(buf) - start >= min_len:
        out.append({"offset": start, "text": buf[start:].decode("cp1252", "replace")})
    return out


def compare_with_userdata(cfg: dict, data: dict) -> dict:
    """Cross-check an offline read with a JSON export of the same configuration."""
    comms = (data.get("connections") or {}).get("communications") or {}
    j_can = sorted(s.get("name", "") for b in comms.values() if isinstance(b, dict)
                   for s in b.get("sections", []) or [])
    j_ser = sorted(b.get("name", "") for b in comms.values()
                   if isinstance(b, dict) and "sections" not in b and b.get("name"))
    j_al = [(a.get("message") or {}).get("text", "") for a in
            (((data.get("functions") or {}).get("alarms") or {}).get("alarms") or [])]
    f_can = sorted(t["name"] for t in cfg["can_templates"])
    f_ser = sorted(t["name"] for t in cfg["serial_templates"])
    f_al = [a["message"] for a in cfg["alarms"]]
    return {
        "can_match": f_can == j_can, "serial_match": f_ser == j_ser, "alarms_match": f_al == j_al,
        "can_only_in_file": sorted(set(f_can) - set(j_can)),
        "can_only_in_json": sorted(set(j_can) - set(f_can)),
        "alarms_file": f_al, "alarms_json": j_al,
    }


# ---------------------------------------------------------------- .CC9 / .CR9 / .LN1
LIB_MAGICS = {b"COMSETV\0": "communications setup", b"LOGSETF\0": "logging setup"}


def read_library_file(path: str) -> dict:
    with open(path, "rb") as fh:
        buf = fh.read()
    return parse_library_file(buf, path)


def parse_library_file(buf: bytes, path: str = "") -> dict:
    """Header (256 bytes) + chunks ``tag[8] u32 version u32 size data[size-16]``."""
    if len(buf) < 256:
        raise ConfigFormatError(f"{path or 'buffer'}: too small for a Dash Manager setup file")
    magic = buf[:8]
    if magic not in LIB_MAGICS:
        raise ConfigFormatError(f"{path or 'buffer'}: unknown magic {magic!r}")
    ver, flags = struct.unpack_from("<II", buf, 8)
    out = {"path": os.path.abspath(path) if path else "", "bytes": len(buf),
           "kind": LIB_MAGICS[magic], "magic": magic.rstrip(b"\0").decode(),
           "version": ver, "flags": flags, "description": _cstr(buf, 16, 64), "chunks": []}
    off = 256
    while off + 16 <= len(buf):
        tag = buf[off:off + 8].rstrip(b"\0").decode("latin1")
        cver, size = struct.unpack_from("<II", buf, off + 8)
        if size < 16 or off + size > len(buf) or not tag.replace("_", "").isalnum():
            out["trailing_bytes"] = len(buf) - off
            break
        chunk = {"tag": tag, "version": cver, "offset": off, "size": size}
        if tag.startswith(("CANI", "CANO", "RS2", "SER")):
            chunk["name"] = _cstr(buf, off + 16, 64)
        out["chunks"].append(chunk)
        off += size
    names = [c["name"] for c in out["chunks"] if c.get("name")]
    if names:
        out["template"] = names[0]
    return out
