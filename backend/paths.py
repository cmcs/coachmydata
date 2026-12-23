"""Filesystem layout. Single source of truth for where data lives.

DATA_DIR defaults to <project_root>/data, which inside the Docker container
resolves to /app/data — exactly the bind-mount target in docker-compose.yml.
Production therefore needs no configuration change.
"""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Root of all on-disk state. Re-reads env each call (test-friendly)."""
    return Path(os.getenv('DATA_DIR') or (PROJECT_ROOT / 'data')).resolve()


def garmin_dir_for(email: str) -> Path:
    """Per-user Garmin state dir: <DATA_DIR>/garmin/<lowercased email>."""
    if not email:
        raise ValueError("garmin_dir_for() requires a user email")
    return data_dir() / 'garmin' / str(email).strip().lower()


def garmin_db_for(email: str) -> Path:
    return garmin_dir_for(email) / 'garmin.db'


def app_db_path() -> Path:
    return data_dir() / 'app.db'


def default_database_url() -> str:
    # data_dir() is absolute, so sqlite:/// + /abs/path yields the 4-slash form.
    return f"sqlite:///{app_db_path()}"
