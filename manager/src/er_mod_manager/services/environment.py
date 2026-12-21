from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_mod_manager.protocols import ProtocolKind, load_document, validate_file


class SettingsError(ValueError):
    """Raised when manager.toml is missing, unreadable, or fails protocol validation."""

    def __init__(self, path: Path, errors: tuple[str, ...]) -> None:
        self.path = path
        self.errors = errors
        super().__init__("; ".join(errors))


@dataclass(frozen=True)
class PathStatus:
    key: str
    label: str
    path: Path
    exists: bool
    required: bool


@dataclass(frozen=True)
class EnvironmentSnapshot:
    config_path: Path
    settings: dict[str, Any]
    path_statuses: tuple[PathStatus, ...]
    profile_count: int
    save_file_count: int

    def path(self, key: str) -> Path:
        for status in self.path_statuses:
            if status.key == key:
                return status.path
        raise KeyError(key)

    def status(self, key: str) -> PathStatus:
        for status in self.path_statuses:
            if status.key == key:
                return status
        raise KeyError(key)

    @property
    def required_missing(self) -> tuple[PathStatus, ...]:
        return tuple(
            status for status in self.path_statuses if status.required and not status.exists
        )

    @property
    def ready(self) -> bool:
        return not self.required_missing


REQUIRED_PATHS = (
    ("workspace_dir", "工作区"),
    ("game_dir", "游戏目录"),
    ("game_exe", "游戏主程序"),
    ("me3_exe", "me3 主程序"),
    ("me3_profiles_dir", "me3 profile 目录"),
    ("save_source_dir", "当前存档目录"),
)

PENDING_PATHS = (
    ("mod_library_dir", "mod 库"),
    ("runtime_dir", "运行缓存"),
    ("generated_profiles_dir", "生成 profile"),
    ("logs_dir", "日志目录"),
    ("save_backup_dir", "存档备份目录"),
)


def load_environment(config_path: Path) -> EnvironmentSnapshot:
    config_path = Path(config_path).resolve()
    validation = validate_file(config_path, ProtocolKind.SETTINGS)
    if not validation.ok:
        raise SettingsError(config_path, validation.errors)

    settings = load_document(config_path)
    raw_paths = settings["paths"]
    statuses: list[PathStatus] = []

    for key, label in REQUIRED_PATHS:
        path = Path(raw_paths[key])
        statuses.append(
            PathStatus(key=key, label=label, path=path, exists=path.exists(), required=True)
        )

    for key, label in PENDING_PATHS:
        path = Path(raw_paths[key])
        statuses.append(
            PathStatus(key=key, label=label, path=path, exists=path.exists(), required=False)
        )

    profile_paths: set[str] = set()
    for key in ("me3_profiles_dir", "generated_profiles_dir"):
        directory = Path(raw_paths[key])
        if directory.is_dir():
            for profile_path in directory.glob("*.me3"):
                if profile_path.is_file():
                    profile_paths.add(str(profile_path.resolve()).casefold())
    profile_count = len(profile_paths)

    save_dir = Path(raw_paths["save_source_dir"])
    save_file_count = (
        sum(1 for path in save_dir.iterdir() if path.is_file()) if save_dir.is_dir() else 0
    )

    return EnvironmentSnapshot(
        config_path=config_path,
        settings=settings,
        path_statuses=tuple(statuses),
        profile_count=profile_count,
        save_file_count=save_file_count,
    )
