"""Online SQLite backup service with safe retention pruning."""

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from urllib.parse import urlparse

from fastapi import HTTPException

from app.core.config import get_settings


def _resolve_sqlite_path(database_url: str) -> Path:
    if not database_url.startswith("sqlite:///"):
        raise HTTPException(
            status_code=400,
            detail="Built-in file backup is only supported for SQLite databases.",
        )
    raw = database_url[len("sqlite:///") :]
    parsed = urlparse(raw).path or raw
    return Path(parsed).resolve()


def create_sqlite_backup(keep_last: int = 10) -> dict:
    """Create a consistent point-in-time SQLite backup using sqlite3.Connection.backup()."""
    settings = get_settings()
    src_path = _resolve_sqlite_path(settings.DATABASE_URL)
    if not src_path.is_file():
        raise HTTPException(status_code=404, detail="SQLite database file not found.")

    backup_dir = Path(settings.BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    dest_path = backup_dir / f"meetmind_backup_{stamp}.db"

    with sqlite3.connect(str(src_path)) as src_conn, sqlite3.connect(str(dest_path)) as dest_conn:
        src_conn.backup(dest_conn)

    # Prune oldest backups beyond keep_last
    all_backups = sorted(backup_dir.glob("meetmind_backup_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in all_backups[max(1, keep_last) :]:
        stale.unlink(missing_ok=True)

    return {
        "filename": dest_path.name,
        "path": str(dest_path),
        "size_bytes": dest_path.stat().st_size,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def list_sqlite_backups() -> list[dict]:
    """Return metadata for stored SQLite backups ordered newest first."""
    settings = get_settings()
    backup_dir = Path(settings.BACKUP_DIR)
    if not backup_dir.is_dir():
        return []
    files = sorted(backup_dir.glob("meetmind_backup_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "filename": f.name,
            "size_bytes": f.stat().st_size,
            "created_at": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(),
        }
        for f in files
    ]
