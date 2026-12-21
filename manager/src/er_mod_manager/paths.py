from __future__ import annotations

from pathlib import Path

APP_NAME = "ER Mod Manager"
APP_VERSION = "0.1.0"
PACKAGE_DIR = Path(__file__).resolve().parent


def find_project_root(start: Path | None = None) -> Path:
    """Find the directory containing pyproject.toml and schemas/."""
    cursor = (start or Path(__file__)).resolve()
    if cursor.is_file():
        cursor = cursor.parent

    for candidate in (cursor, *cursor.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "schemas").is_dir():
            return candidate

    return Path.cwd()


def find_schemas_dir() -> Path:
    """Prefer bundled schemas in an installed wheel, then the source checkout."""
    for candidate in (PACKAGE_DIR / "schemas", *[path / "schemas" for path in PACKAGE_DIR.parents]):
        if candidate.is_dir():
            return candidate
    return PACKAGE_DIR / "schemas"


PROJECT_ROOT = find_project_root()
SCHEMAS_DIR = find_schemas_dir()
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "manager.toml"
