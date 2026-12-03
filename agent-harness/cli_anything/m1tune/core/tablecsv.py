"""CSV import/export for M1 Tune tables (pure functions, no COM).

Layout (one block per Z site; a single block when there is no Z axis)::

    # z=0 <z axis value>        (only when the table has more than one z site)
    y\\x,<x0>,<x1>,...
    <y0>,<v00>,<v01>,...
    <y1>,<v10>,<v11>,...

1-D tables (no Y axis) have one data row whose label is empty. This is the
same row/column orientation M1 Tune shows (X across, Y down).
"""

from __future__ import annotations

import csv
import io


def to_csv(table: dict) -> str:
    """``table`` is the dict returned by ``ops.table_get``."""
    nx, ny, nz = table["shape"]
    xs = (table.get("x") or {}).get("values") or [""] * nx
    ys = (table.get("y") or {}).get("values") or [""] * ny
    zs = (table.get("z") or {}).get("values") or [""] * nz
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for z in range(nz):
        if nz > 1:
            buf.write(f"# z={z} {zs[z] if z < len(zs) else ''}\n")
        w.writerow(["y\\x"] + [xs[i] if i < len(xs) else "" for i in range(nx)])
        for y in range(ny):
            label = ys[y] if y < len(ys) else ""
            w.writerow([label] + [_fmt(v) for v in table["values"][z][y]])
    return buf.getvalue()


def _fmt(v):
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return str(int(v))
    return repr(v) if isinstance(v, float) else v


def parse_csv(text: str) -> list[list[list[float]]]:
    """Return values[z][y][x] parsed from :func:`to_csv` layout."""
    blocks: list[list[list[float]]] = []
    current: list[list[float]] | None = None
    for row in csv.reader(io.StringIO(text)):
        if not row or all(not c.strip() for c in row):
            continue
        if row[0].lstrip().startswith("#"):
            current = None
            continue
        if row[0].strip() == "y\\x":
            current = []
            blocks.append(current)
            continue
        if current is None:  # data without header: start an implicit block
            current = []
            blocks.append(current)
        try:
            current.append([float(c) for c in row[1:]])
        except ValueError as e:
            raise ValueError(f"non-numeric cell in row {row!r}") from e
    return blocks


def cells_from_grid(grid: list[list[list[float]]], shape: tuple[int, int, int]):
    """Validate ``grid`` against ``shape`` (nx, ny, nz) and return (x, y, z, v) cells."""
    nx, ny, nz = shape
    if len(grid) != nz:
        raise ValueError(f"CSV has {len(grid)} z-blocks, table has {nz}")
    cells = []
    for z, block in enumerate(grid):
        if len(block) != ny:
            raise ValueError(f"z={z}: CSV has {len(block)} rows, table has {ny}")
        for y, row in enumerate(block):
            if len(row) != nx:
                raise ValueError(f"z={z} y={y}: CSV has {len(row)} columns, table has {nx}")
            for x, v in enumerate(row):
                cells.append((x, y, z, v))
    return cells
