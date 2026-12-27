"""File replacement helpers for persisted scraper data."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any


@contextmanager
def staged_path(destination: Path) -> Iterator[Path]:
    """Replace a file only after the complete write succeeds on the same volume."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as temp:
        path = Path(temp.name)
    try:
        yield path
        path.replace(destination)
    finally:
        path.unlink(missing_ok=True)


def save_json(destination: Path, data: Any, *, indent: int | None = None) -> None:
    """Keep the previous document intact on serialization or I/O failure."""
    with staged_path(destination) as path:
        with path.open("w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=indent)
