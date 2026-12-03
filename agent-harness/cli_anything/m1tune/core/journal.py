"""Append-only journal of every mutation made through the CLI.

Each line is a JSON object with ``id``, ``ts`` and ``op``. ``param.set`` and
``table.set`` entries keep the old values so ``history undo`` can restore them.
Default location: ``~/.cli-anything-m1tune/journal.jsonl`` (override with
``M1TUNE_JOURNAL``).
"""

from __future__ import annotations

import json
import os
import time
import uuid

UNDOABLE = ("param.set", "table.set")


def path() -> str:
    p = os.environ.get("M1TUNE_JOURNAL")
    if p:
        return p
    return os.path.join(os.path.expanduser("~"), ".cli-anything-m1tune", "journal.jsonl")


def _lock(f):
    try:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        return lambda: fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except ImportError:
        import msvcrt
        f.seek(0, os.SEEK_END)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        pos = f.tell()

        def unlock():
            f.seek(pos)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return unlock


def record(entry: dict) -> dict:
    entry = {"id": uuid.uuid4().hex[:12], "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **entry}
    p = path()
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    with open(p, "a", encoding="utf-8") as f:
        unlock = _lock(f)
        try:
            f.write(line)
            f.flush()
        finally:
            unlock()
    return entry


def read_all() -> list[dict]:
    p = path()
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def last_undoable() -> dict | None:
    entries = read_all()
    undone = {e.get("target") for e in entries if e.get("op") == "undo"}
    for e in reversed(entries):
        if e.get("op") in UNDOABLE and e["id"] not in undone:
            return e
    return None
