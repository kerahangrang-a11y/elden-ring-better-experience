from __future__ import annotations

import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any


class EntryKind(str, Enum):
    PACKAGE = "package"
    NATIVE = "native"


class EntryState(str, Enum):
    OK = "ok"
    MISSING_REQUIRED = "missing_required"
    MISSING_OPTIONAL = "missing_optional"
    DISABLED = "disabled"


@dataclass(frozen=True)
class ProfileEntry:
    kind: EntryKind
    identifier: str
    raw_path: str
    resolved_path: Path
    exists: bool
    enabled: bool
    optional: bool
    load_early: bool

    @property
    def state(self) -> EntryState:
        if not self.enabled:
            return EntryState.DISABLED
        if self.exists:
            return EntryState.OK
        if self.optional:
            return EntryState.MISSING_OPTIONAL
        return EntryState.MISSING_REQUIRED


@dataclass(frozen=True)
class Me3Profile:
    path: Path
    profile_version: str
    save_file: str | None
    supported_games: tuple[str, ...]
    packages: tuple[ProfileEntry, ...]
    natives: tuple[ProfileEntry, ...]
    parse_error: str | None = None

    @property
    def entries(self) -> tuple[ProfileEntry, ...]:
        return (*self.packages, *self.natives)

    @property
    def missing_required(self) -> tuple[ProfileEntry, ...]:
        return tuple(entry for entry in self.entries if entry.state is EntryState.MISSING_REQUIRED)

    @property
    def missing_optional(self) -> tuple[ProfileEntry, ...]:
        return tuple(entry for entry in self.entries if entry.state is EntryState.MISSING_OPTIONAL)

    @property
    def valid(self) -> bool:
        return self.parse_error is None and not self.missing_required

    @property
    def warnings(self) -> tuple[str, ...]:
        warnings: list[str] = []
        if self.parse_error:
            warnings.append(self.parse_error)
        if self.parse_error is None and self.profile_version != "v1":
            warnings.append(f"未知 profileVersion：{self.profile_version}")
        if (
            self.parse_error is None
            and self.supported_games
            and "eldenring" not in self.supported_games
        ):
            warnings.append(f"[[supports]] 未声明 eldenring：{', '.join(self.supported_games)}")
        return tuple(warnings)

    @property
    def display_name(self) -> str:
        return self.path.stem


def _read_bool(item: dict[str, Any], key: str, default: bool, context: str) -> bool:
    value = item.get(key, default)
    if not isinstance(value, bool):
        raise TypeError(f"{context}.{key} 必须是 true 或 false")
    return value


def _parse_entries(
    data: dict[str, Any],
    table_name: str,
    kind: EntryKind,
    profile_dir: Path,
) -> tuple[ProfileEntry, ...]:
    raw_entries = data.get(table_name, [])
    if not isinstance(raw_entries, list):
        raise TypeError(f"[[{table_name}]] 必须是数组表")

    entries: list[ProfileEntry] = []
    for index, raw_item in enumerate(raw_entries):
        context = f"[[{table_name}]][{index}]"
        if not isinstance(raw_item, dict):
            raise TypeError(f"{context} 必须是表对象")

        raw_path = raw_item.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError(f"{context}.path 必须是非空字符串")

        resolved_path = (profile_dir / raw_path).resolve(strict=False)
        exists = resolved_path.exists()
        enabled = _read_bool(raw_item, "enabled", True, context)
        optional = _read_bool(raw_item, "optional", False, context)
        load_early = _read_bool(raw_item, "load_early", False, context)

        if kind is EntryKind.PACKAGE:
            raw_id = raw_item.get("id")
            identifier = (
                raw_id.strip()
                if isinstance(raw_id, str) and raw_id.strip()
                else Path(raw_path).name
            )
        else:
            identifier = Path(raw_path.replace("\\", "/")).stem

        entries.append(
            ProfileEntry(
                kind=kind,
                identifier=identifier,
                raw_path=raw_path,
                resolved_path=resolved_path,
                exists=exists,
                enabled=enabled,
                optional=optional,
                load_early=load_early,
            )
        )

    return tuple(entries)


def load_me3_profile(path: Path) -> Me3Profile:
    path = Path(path).resolve()
    try:
        raw = path.read_text(encoding="utf-8-sig")
        data = tomllib.loads(raw)
        profile_version = data.get("profileVersion", "unknown")
        if not isinstance(profile_version, str):
            profile_version = "unknown"

        raw_save_file = data.get("savefile")
        save_file = raw_save_file if isinstance(raw_save_file, str) and raw_save_file else None

        supported_games: list[str] = []
        raw_supports = data.get("supports", [])
        if not isinstance(raw_supports, list):
            raise TypeError("[[supports]] 必须是数组表")
        for item in raw_supports:
            if isinstance(item, dict) and isinstance(item.get("game"), str):
                supported_games.append(item["game"])

        packages = _parse_entries(data, "package", EntryKind.PACKAGE, path.parent)
        natives = _parse_entries(data, "natives", EntryKind.NATIVE, path.parent)
        return Me3Profile(
            path=path,
            profile_version=profile_version,
            save_file=save_file,
            supported_games=tuple(supported_games),
            packages=packages,
            natives=natives,
        )
    except (OSError, UnicodeError, tomllib.TOMLDecodeError, TypeError, ValueError) as exc:
        return Me3Profile(
            path=path,
            profile_version="unknown",
            save_file=None,
            supported_games=(),
            packages=(),
            natives=(),
            parse_error=f"无法解析 profile：{exc}",
        )


def scan_me3_profiles(profiles_dir: Path) -> tuple[Me3Profile, ...]:
    return scan_profile_dirs((Path(profiles_dir),))


def scan_profile_dirs(profiles_dirs: Iterable[Path]) -> tuple[Me3Profile, ...]:
    unique_paths: dict[str, Path] = {}
    for raw_dir in profiles_dirs:
        directory = Path(raw_dir)
        if not directory.is_dir():
            continue
        for path in directory.glob("*.me3"):
            if path.is_file():
                unique_paths.setdefault(str(path.resolve()).casefold(), path)

    ordered_paths = sorted(
        unique_paths.values(),
        key=lambda path: (path.name.casefold(), str(path).casefold()),
    )
    return tuple(load_me3_profile(path) for path in ordered_paths)


def profile_to_dict(profile: Me3Profile) -> dict[str, Any]:
    return {
        "path": str(profile.path),
        "name": profile.display_name,
        "profile_version": profile.profile_version,
        "save_file": profile.save_file,
        "supported_games": list(profile.supported_games),
        "valid": profile.valid,
        "parse_error": profile.parse_error,
        "warnings": list(profile.warnings),
        "packages": [_entry_to_dict(entry) for entry in profile.packages],
        "natives": [_entry_to_dict(entry) for entry in profile.natives],
    }


def _entry_to_dict(entry: ProfileEntry) -> dict[str, Any]:
    return {
        "kind": entry.kind.value,
        "identifier": entry.identifier,
        "raw_path": entry.raw_path,
        "resolved_path": str(entry.resolved_path),
        "exists": entry.exists,
        "enabled": entry.enabled,
        "optional": entry.optional,
        "load_early": entry.load_early,
        "state": entry.state.value,
    }
