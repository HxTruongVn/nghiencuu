"""Local provenance of files exported by Crop Print, not a photo classifier."""
from __future__ import annotations

from contextlib import closing
import hashlib
import logging
from pathlib import Path
import sqlite3
from typing import Iterable

from studio.data.storage import data_dir

logger = logging.getLogger(__name__)


def _database() -> Path:
    return data_dir() / "crop_exports.sqlite3"


def _signature(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def remember_crop(path: Path, *, template: str, dpi: int) -> None:
    size, digest = _signature(path)
    with closing(sqlite3.connect(_database(), timeout=0.2)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS crop_exports (
                size INTEGER NOT NULL,
                digest TEXT NOT NULL,
                template TEXT NOT NULL,
                dpi INTEGER NOT NULL,
                exported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (size, digest)
            ) WITHOUT ROWID
        """)
        db.execute(
            "INSERT OR IGNORE INTO crop_exports(size, digest, template, dpi) VALUES (?, ?, ?, ?)",
            (size, digest, template, dpi),
        )


def split_reopened_crops(paths: Iterable[Path]) -> tuple[list[Path], list[Path]]:
    """Return (known exports, other inputs), preserving order within each group."""
    files = [Path(p) for p in paths]
    known, other = [], []
    try:
        database = _database()
        if not database.is_file():
            return [], files
        # Read-only: a missing or inaccessible journal must not block imports.
        uri = database.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as db:
            sizes: dict[int, bool] = {}
            for path in files:
                match = False
                try:
                    size = path.stat().st_size
                    if size not in sizes:
                        sizes[size] = db.execute(
                            "SELECT 1 FROM crop_exports WHERE size = ? LIMIT 1", (size,)
                        ).fetchone() is not None
                    if sizes[size]:
                        actual, digest = _signature(path)
                        if size == actual:
                            match = db.execute(
                                "SELECT 1 FROM crop_exports WHERE size = ? AND digest = ?",
                                (size, digest),
                            ).fetchone() is not None
                except OSError:
                    pass
                (known if match else other).append(path)
    except (OSError, sqlite3.Error):
        logger.warning("Không đọc được nhật ký xuất ảnh; giữ luồng mở ảnh thông thường.")
        return [], files
    return known, other
