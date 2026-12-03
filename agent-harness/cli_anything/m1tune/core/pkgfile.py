"""Offline, read-only reader for MoTeC M1 Tune package files (.m1pkg).

Format notes (reverse-engineered from real M1 Tune 1.5 packages; not documented
by MoTeC, so treat as best-effort and read-only):

* The file is a tree of chunks. Every chunk starts with a 12-byte header::

      0  2  b"Mo"          magic
      2  1  a              unknown (0x00 for most chunks, 0x01-0x03 seen)
      3  1  b              unknown (0x00, 0x0a or 0x14 seen)
      4  1  kind           0x01 = container/leaf family, 0x00 = leaf, 0x02 = opaque blob
      5  1  sub            0x00 / 0x01
      6  2  tag            big-endian u16
      8  4  length         big-endian u32, payload length (unpadded)

  The payload follows and the next chunk starts at the next 4-byte boundary.
  A chunk is a container when ``kind == 1 and sub == 0``; its payload is a
  sequence of child chunks.

* Known chunk shapes:

  - container tag 0x09: dictionary; children are tag 0x0A key/value pairs
  - container tag 0x0A: key/value pair; first child is a string leaf (key)
  - leaf kind=0 sub=1 tag=0: string (UTF-8/latin-1, no terminator)
  - leaf kind=1 sub=1 tag=8: typed scalar, ``type:u8`` followed by u32 LE
  - leaf kind=0 sub=1 tag=7 len=16: Windows SYSTEMTIME (8 x u16 LE)
  - kind=2 chunks: opaque/signed blobs (they contain their own nested chunks
    and a DER signature); not walked by this parser.

* Three xz streams (``FD 37 7A 58 5A``) are embedded inside the opaque blobs:
  an ASAP2 (A2L) file, the ``TuneConfig`` XML (definition of every channel,
  parameter and table: names, types, units, min/max, axes, enums, help text,
  calibration addresses) and a small chunk container (``cal_flags.bin``).

* The calibration values themselves (``data.bin``, the ``.ecu_cal`` section)
  are stored per security group with ~8 bits/byte entropy, i.e. encrypted.
  This module does not and must not try to decrypt them.

This module never writes packages. Modifying a package outside M1 Tune would
bypass MoTeC's package security and risks sending a corrupt package to an ECU.
All mutations go through the M1 Tune COM API (see ``utils/tune_backend``).
"""

from __future__ import annotations

import lzma
import os
import struct
from dataclasses import dataclass, field
from typing import Iterator

MAGIC = b"Mo"
HEADER_LEN = 12
XZ_MAGIC = b"\xfd7zXZ\x00"


class PackageFormatError(ValueError):
    """Raised when a file does not follow the chunk layout described above."""


@dataclass
class Chunk:
    offset: int
    a: int
    b: int
    kind: int
    sub: int
    tag: int
    length: int
    data: bytes = b""
    children: list["Chunk"] = field(default_factory=list)

    @property
    def is_container(self) -> bool:
        return self.kind == 1 and self.sub == 0

    @property
    def is_string(self) -> bool:
        return not self.is_container and self.kind == 0 and self.sub == 1 and self.tag == 0

    @property
    def is_scalar(self) -> bool:
        return not self.is_container and self.kind == 1 and self.sub == 1 and self.tag == 8

    @property
    def is_timestamp(self) -> bool:
        return (not self.is_container and self.kind == 0 and self.sub == 1
                and self.tag == 7 and self.length == 16)

    def header_hex(self) -> str:
        return f"{self.a:02x}{self.b:02x}{self.kind:02x}{self.sub:02x}{self.tag:04x}"

    def text(self) -> str:
        try:
            return self.data.decode("utf-8")
        except UnicodeDecodeError:
            return self.data.decode("latin-1")

    def scalar(self) -> int | None:
        if not self.is_scalar or len(self.data) < 5:
            return None
        return struct.unpack("<I", self.data[1:5])[0]

    def value(self):
        """Best-effort Python value of a leaf (str, int, ISO time, or a description)."""
        if self.is_container:
            return None
        if self.is_string:
            return self.text()
        if self.is_scalar:
            return self.scalar()
        if self.is_timestamp:
            y, mo, _dow, d, h, mi, sec, ms = struct.unpack("<8H", self.data)
            return f"{y:04d}-{mo:02d}-{d:02d}T{h:02d}:{mi:02d}:{sec:02d}.{ms:03d}"
        if self.data.lstrip().startswith(b"<?xml"):
            return f"<xml, {self.length} bytes>"
        return f"<binary {self.header_hex()}, {self.length} bytes>"

    def walk(self) -> Iterator["Chunk"]:
        yield self
        for c in self.children:
            yield from c.walk()


def parse_chunks(buf: bytes, start: int = 0, end: int | None = None,
                 _depth: int = 0) -> list[Chunk]:
    """Parse a sequence of chunks in ``buf[start:end]``."""
    if end is None:
        end = len(buf)
    if _depth > 64:
        raise PackageFormatError("chunk nesting deeper than 64 levels")
    out: list[Chunk] = []
    off = start
    while off < end:
        if end - off < HEADER_LEN:
            raise PackageFormatError(f"truncated chunk header at offset {off}")
        if buf[off:off + 2] != MAGIC:
            raise PackageFormatError(
                f"bad chunk magic at offset {off}: {buf[off:off + 4].hex()}")
        a, b, kind, sub = buf[off + 2], buf[off + 3], buf[off + 4], buf[off + 5]
        tag = struct.unpack(">H", buf[off + 6:off + 8])[0]
        length = struct.unpack(">I", buf[off + 8:off + 12])[0]
        p = off + HEADER_LEN
        if p + length > end:
            raise PackageFormatError(
                f"chunk at offset {off} (len {length}) overruns its parent (end {end})")
        ch = Chunk(off, a, b, kind, sub, tag, length)
        if ch.is_container:
            ch.children = parse_chunks(buf, p, p + length, _depth + 1)
        else:
            ch.data = bytes(buf[p:p + length])
        out.append(ch)
        off = (p + length + 3) & ~3
    return out


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def load(path: str) -> Chunk:
    """Parse a .m1pkg file and return its root chunk."""
    chunks = parse_chunks(_read(path))
    if len(chunks) != 1:
        raise PackageFormatError(f"expected 1 root chunk, found {len(chunks)}")
    return chunks[0]


def kv_pairs(container: Chunk) -> Iterator[tuple[str, Chunk]]:
    """Yield (key, value_chunk) for a tag-0x09 dictionary container."""
    for kv in container.children:
        if kv.is_container and kv.tag == 0x0A and len(kv.children) >= 2 \
                and kv.children[0].is_string:
            yield kv.children[0].text(), kv.children[1]


def metadata(root: Chunk) -> dict:
    """Return the package header dictionary (first tag-0x09 child of the root)."""
    for child in root.children:
        if child.is_container and child.tag == 0x09:
            return _dict_value(child)
    raise PackageFormatError("no metadata dictionary found")


def _dict_value(container: Chunk) -> dict:
    out: dict = {}
    for key, val in kv_pairs(container):
        if val.is_container and val.tag == 0x09:
            out[key] = _dict_value(val)
        elif val.is_container:
            out[key] = f"<container tag 0x{val.tag:02x}, {len(val.children)} children>"
        else:
            v = val.value()
            if isinstance(v, str) and len(v) > 500:
                v = v[:500] + "..."
            out[key] = v
    return out


def xz_streams(buf: bytes) -> list[dict]:
    """Find and decompress every xz stream embedded anywhere in ``buf``.

    The streams live inside opaque blob chunks, so they are located by scanning
    for the xz magic instead of walking the chunk tree. Each result has
    ``offset``, ``kind`` (``a2l`` | ``tuneconfig`` | ``other``) and ``data``
    (decompressed bytes; for a2l/tuneconfig, trimmed to the document start).
    """
    out = []
    pos = buf.find(XZ_MAGIC)
    while pos >= 0:
        dec = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
        try:
            raw = dec.decompress(buf[pos:])
        except lzma.LZMAError:
            pos = buf.find(XZ_MAGIC, pos + 1)
            continue
        kind, data = "other", raw
        i = raw.find(b"ASAP2_VERSION", 0, 4096)
        j = raw.find(b"<?xml", 0, 4096)
        if i >= 0 and (j < 0 or i < j):
            kind, data = "a2l", raw[i:]
        elif j >= 0 and raw.find(b"<TuneConfig", j, j + 400) >= 0:
            kind, data = "tuneconfig", raw[j:]
        out.append({"offset": pos, "kind": kind, "data": data})
        consumed = len(buf) - pos - len(dec.unused_data)
        pos = buf.find(XZ_MAGIC, pos + max(consumed, 1))
    return out


def tuneconfig_xml(path: str) -> bytes | None:
    """Return the embedded TuneConfig XML (object definitions), if present."""
    for s in xz_streams(_read(path)):
        if s["kind"] == "tuneconfig":
            return s["data"]
    return None


def a2l_text(path: str) -> str | None:
    """Return the embedded ASAP2 (A2L) text, if present."""
    for s in xz_streams(_read(path)):
        if s["kind"] == "a2l":
            return s["data"].decode("latin-1")
    return None


def summary(path: str) -> dict:
    """High-level summary used by ``inspect summary``."""
    buf = _read(path)
    chunks = parse_chunks(buf)
    if len(chunks) != 1:
        raise PackageFormatError(f"expected 1 root chunk, found {len(chunks)}")
    meta = metadata(chunks[0])
    streams = xz_streams(buf)
    s = meta.get
    return {
        "file": os.path.abspath(path),
        "size": len(buf),
        "project": s("project.name"),
        "comment": s("Summary.Comment"),
        "version": ".".join(str(s(k)) for k in ("version.major", "version.minor", "version.build")
                            if s(k) is not None),
        "hardware": s("Summary.Hardware"),
        "firmware": s("Summary.Firmware"),
        "firmware_version": s("Summary.Firmware Version"),
        "firmware_version_name": s("Summary.Firmware Version Name"),
        "system_version": s("Summary.System Version"),
        "build_version": s("Summary.Build Version"),
        "firmware_licence": s("Summary.Firmware Licence"),
        "minimum_logging": s("Summary.Minimum Data Logging"),
        "author": s("Summary.Author"),
        "built": s("Summary.Built"),
        "modified_utc": s("modified.utc"),
        "published": s("Summary.Published"),
        "embedded": [{"offset": x["offset"], "kind": x["kind"], "bytes": len(x["data"])}
                     for x in streams],
    }


def extract(path: str, out_dir: str) -> list[dict]:
    """Write the embedded A2L, TuneConfig XML and other xz payloads to ``out_dir``."""
    os.makedirs(out_dir, exist_ok=True)
    ext = {"a2l": ".a2l", "tuneconfig": ".tuneconfig.xml", "other": ".bin"}
    manifest = []
    for x in xz_streams(_read(path)):
        fp = os.path.join(out_dir, f"{x['offset']:08x}{ext[x['kind']]}")
        with open(fp, "wb") as f:
            f.write(x["data"])
        manifest.append({"offset": x["offset"], "kind": x["kind"], "file": os.path.abspath(fp),
                         "bytes": len(x["data"])})
    return manifest


def tree(root: Chunk, max_depth: int = 4, max_children: int = 50) -> dict:
    """JSON-able structural dump of the chunk tree."""
    def node(c: Chunk, depth: int) -> dict:
        d = {"offset": c.offset, "header": c.header_hex(), "tag": c.tag, "length": c.length}
        if c.is_container:
            d["children_count"] = len(c.children)
            if c.tag == 0x0A and c.children and c.children[0].is_string:
                d["key"] = c.children[0].text()
            if depth < max_depth:
                d["children"] = [node(x, depth + 1) for x in c.children[:max_children]]
        else:
            v = c.value()
            if isinstance(v, str) and len(v) > 120:
                v = v[:120] + "..."
            d["value"] = v
        return d
    return node(root, 0)
