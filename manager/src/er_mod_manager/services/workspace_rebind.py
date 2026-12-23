from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_mod_manager.services.environment import EnvironmentSnapshot


class WorkspaceRebindError(ValueError):
    """Raised when a generated workspace config cannot be rebound safely."""


PATH_KEYS = {
    "workspace_dir",
    "game_dir",
    "game_exe",
    "me3_exe",
    "me3_profiles_dir",
    "mod_library_dir",
    "runtime_dir",
    "generated_profiles_dir",
    "logs_dir",
    "manager_repo_dir",
}

PATH_SECTIONS = {
    **{key: "paths" for key in PATH_KEYS - {"manager_repo_dir"}},
    "manager_repo_dir": "git",
}

TEXT_SCAN_SUFFIXES = {
    ".json",
    ".toml",
    ".me3",
    ".ini",
    ".txt",
    ".yml",
    ".yaml",
}


@dataclass(frozen=True)
class WorkspaceRebindResult:
    source_config: Path
    target_root: Path
    output_config: Path
    changed_paths: dict[str, str]
    retained_paths: dict[str, str]
    content: str


@dataclass(frozen=True)
class StalePathReference:
    path: Path
    forbidden_root: str

    def to_dict(self) -> dict[str, str]:
        return {
            "path": str(self.path),
            "forbidden_root": self.forbidden_root,
        }


def _target_paths(target_root: Path) -> dict[str, str]:
    root = target_root.resolve()
    return {
        "workspace_dir": root.as_posix(),
        "game_dir": (root / "Game").as_posix(),
        "game_exe": (root / "Game" / "eldenring.exe").as_posix(),
        "me3_exe": (root / "Game" / "me3" / "Windows" / "me3.exe").as_posix(),
        "me3_profiles_dir": (root / "Game" / "me3").as_posix(),
        "mod_library_dir": (root / "ModManagerData" / "library").as_posix(),
        "runtime_dir": (root / "ModManagerData" / "runtime").as_posix(),
        "generated_profiles_dir": (
            root / "ModManagerData" / "profiles" / "generated"
        ).as_posix(),
        "logs_dir": (root / "ModManagerData" / "logs").as_posix(),
        "manager_repo_dir": (root / "ModManager").as_posix(),
    }


def _replace_path_values(
    content: str,
    replacements: dict[str, str],
) -> str:
    output: list[str] = []
    section = ""
    replaced: set[str] = set()
    section_pattern = re.compile(r"^\s*\[([^\]]+)\]\s*(?:#.*)?$")
    value_pattern = re.compile(
        r'^(\s*)([A-Za-z0-9_]+)(\s*=\s*)("[^"]*"|\'[^\']*\')(\s*(?:#.*)?)$'
    )
    for line in content.splitlines(keepends=True):
        section_match = section_pattern.match(line.rstrip("\r\n"))
        if section_match:
            section = section_match.group(1).strip()
            output.append(line)
            continue
        match = value_pattern.match(line.rstrip("\r\n"))
        if match is not None:
            indent, key, equals, _old_value, suffix = match.groups()
            if key in replacements and PATH_SECTIONS.get(key) == section:
                newline = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
                output.append(
                    f"{indent}{key}{equals}{json.dumps(replacements[key], ensure_ascii=False)}"
                    f"{suffix}{newline}"
                )
                replaced.add(key)
                continue
        output.append(line)
    missing = sorted(set(replacements) - replaced)
    if missing:
        raise WorkspaceRebindError("源管理器配置缺少路径字段：" + ", ".join(missing))
    return "".join(output)


def build_rebound_workspace_config(
    source_config: Path,
    target_root: Path,
) -> WorkspaceRebindResult:
    source = Path(source_config).resolve()
    target = Path(target_root).resolve()
    if source == target / "ModManager" / "config" / "manager.toml":
        raise WorkspaceRebindError("目标配置不能覆盖自身")
    try:
        original = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise WorkspaceRebindError(f"无法读取源管理器配置：{exc}") from exc
    try:
        parsed: dict[str, Any] = tomllib.loads(original)
    except tomllib.TOMLDecodeError as exc:
        raise WorkspaceRebindError(f"源管理器配置不是有效 TOML：{exc}") from exc
    raw_paths = parsed.get("paths")
    if not isinstance(raw_paths, dict):
        raise WorkspaceRebindError("源管理器配置缺少 [paths]")
    raw_git = parsed.get("git")
    if not isinstance(raw_git, dict):
        raise WorkspaceRebindError("源管理器配置缺少 [git]")
    raw_values = {**raw_paths, **raw_git}
    missing = sorted(key for key in PATH_KEYS if key not in raw_values)
    if missing:
        raise WorkspaceRebindError("源管理器配置缺少路径字段：" + ", ".join(missing))

    replacements = _target_paths(target)
    content = _replace_path_values(original, replacements)
    try:
        rebound = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        raise WorkspaceRebindError(f"生成的 TOML 无效：{exc}") from exc
    path_replacements = {
        key: value
        for key, value in replacements.items()
        if PATH_SECTIONS[key] == "paths"
    }
    git_replacements = {
        key: value
        for key, value in replacements.items()
        if PATH_SECTIONS[key] == "git"
    }
    if rebound.get("paths") != {**raw_paths, **path_replacements}:
        raise WorkspaceRebindError("路径重绑结果与预期不一致")
    if rebound.get("git") != {**raw_git, **git_replacements}:
        raise WorkspaceRebindError("路径重绑结果与预期不一致")

    source_root = Path(raw_paths["workspace_dir"]).resolve().as_posix().casefold()
    retained_paths = {
        key: value
        for key, value in {**rebound["paths"], **rebound["git"]}.items()
        if isinstance(value, str) and source_root in value.casefold()
    }
    disallowed = sorted(set(retained_paths) - {"save_source_dir", "save_backup_dir"})
    if disallowed:
        raise WorkspaceRebindError(
            "生成配置仍包含源工作区路径：" + ", ".join(disallowed)
        )

    output = target / "ModManager" / "config" / "manager.toml"
    return WorkspaceRebindResult(
        source_config=source,
        target_root=target,
        output_config=output,
        changed_paths=replacements,
        retained_paths=retained_paths,
        content=content,
    )


def write_rebound_workspace_config(result: WorkspaceRebindResult) -> None:
    if result.output_config.exists():
        current = result.output_config.read_text(encoding="utf-8")
        if current == result.content:
            return
        raise WorkspaceRebindError(
            f"目标管理器配置已存在且内容不同，拒绝覆盖：{result.output_config}"
        )
    result.output_config.parent.mkdir(parents=True, exist_ok=True)
    temporary = result.output_config.with_name(
        f".{result.output_config.name}.er-mm.tmp"
    )
    temporary.write_text(result.content, encoding="utf-8", newline="\n")
    temporary.replace(result.output_config)


def _path_variants(path: str) -> tuple[str, ...]:
    slash = path.replace("\\", "/").rstrip("/")
    backslash = slash.replace("/", "\\")
    return tuple(dict.fromkeys((slash, backslash)))


def scan_stale_workspace_paths(
    environment: EnvironmentSnapshot,
    forbidden_roots: tuple[str, ...],
    *,
    allowed_paths: tuple[str, ...] = (),
) -> tuple[StalePathReference, ...]:
    scan_roots = (
        environment.config_path.parent,
        environment.path("generated_profiles_dir"),
        environment.path("runtime_dir"),
        environment.path("workspace_dir") / "state",
    )
    forbidden = tuple(
        variant
        for root in forbidden_roots
        for variant in _path_variants(root)
    )
    allowed = tuple(
        variant
        for path in allowed_paths
        for variant in _path_variants(path)
    )
    matches: list[StalePathReference] = []
    seen: set[Path] = set()
    for scan_root in scan_roots:
        if not scan_root.is_dir():
            continue
        for path in sorted(scan_root.rglob("*")):
            if (
                not path.is_file()
                or path in seen
                or path.suffix.casefold() not in TEXT_SCAN_SUFFIXES
                or path.stat().st_size > 2 * 1024 * 1024
            ):
                continue
            seen.add(path)
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            scrubbed = text
            for allowed_path in allowed:
                scrubbed = re.sub(
                    re.escape(allowed_path),
                    "",
                    scrubbed,
                    flags=re.IGNORECASE,
                )
            for variant in forbidden:
                if variant.casefold() in scrubbed.casefold():
                    matches.append(
                        StalePathReference(
                            path=path,
                            forbidden_root=variant,
                        )
                    )
                    break
    return tuple(matches)
