"""Turn a project manager's upload into (key, text) pairs."""

import csv
import io
import re
from pathlib import Path

MAX_TEXT_CHARS = 5000


def _lines(raw: str) -> list[str]:
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _slug(name: str) -> str:
    # Keys end up in export file names: keep them filesystem-safe.
    return re.sub(r"[^\w-]+", "_", name).strip("_")[:100] or "texto"


def parse_txt(filename: str, raw: str) -> list[tuple[str, str]]:
    """One text per non-empty line; key = <file name>_<n>, so re-uploading the
    same file yields the same keys (and its duplicates are skipped)."""
    stem = _slug(Path(filename).stem)
    return [(f"{stem}_{i:04d}", line) for i, line in enumerate(_lines(raw), 1)]


def parse_pasted(raw: str, prefix: str, start: int) -> list[tuple[str, str]]:
    """One text per non-empty line; key = <date>_<n>, counting on from `start`
    so a second paste the same day adds texts instead of colliding."""
    return [
        (f"{prefix}_{i:04d}", line) for i, line in enumerate(_lines(raw), start + 1)
    ]


def parse_csv(raw: str) -> list[tuple[str, str]]:
    """Two columns, id and text; a header row named id,text is optional.
    Raises ValueError naming the first bad row."""
    rows = [r for r in csv.reader(io.StringIO(raw)) if any(c.strip() for c in r)]
    if rows and [c.strip().lower() for c in rows[0][:2]] == ["id", "text"]:
        rows = rows[1:]
    out, seen = [], set()
    for n, row in enumerate(rows, 1):
        if len(row) < 2 or not row[0].strip() or not row[1].strip():
            raise ValueError(f"Fila {n}: se esperan dos columnas, id y texto.")
        key = row[0].strip()
        if len(key) > 200:
            raise ValueError(f"Fila {n}: el id tiene más de 200 caracteres.")
        if key in seen:
            raise ValueError(f"Fila {n}: el id «{key}» está repetido.")
        seen.add(key)
        out.append((key, row[1].strip()))
    return out


def check_lengths(pairs: list[tuple[str, str]]) -> None:
    for key, text in pairs:
        if len(text) > MAX_TEXT_CHARS:
            raise ValueError(f"«{key}» pasa de {MAX_TEXT_CHARS} caracteres.")
