from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.installer import running_game_processes

MANUAL_ENTRIES_FILE = "launch-entries.json"
ENTRY_SUFFIXES = (".cmd", ".bat")
SCRIPT_SUFFIXES = {".ps1", *ENTRY_SUFFIXES}
MAX_SCRIPT_BYTES = 2_000_000

KNOWN_ENTRY_LABELS = {
    "start-managed": "标准管理器启动",
    "start-managed-retry": "崩溃重试启动",
    "restart-steam-and-launch": "重启 Steam 后启动",
    "start-singleplayer": "单人快速启动",
    "start-dlss5-patched": "DLSS5 补丁启动",
}

STATUS_LINKED_AUTO = "linked_auto"
STATUS_LINKED_MANUAL = "linked_manual"
STATUS_LINKED_BOTH = "linked_both"
STATUS_UNRECOGNIZED = "unrecognized"
STATUS_MISSING = "missing"

MANAGER_COMMAND_RE = re.compile(
    r"er-mod-manager(?:\.exe)?\s+(?:launch|rebuild-profile)\b",
    re.IGNORECASE,
)
ME3_LAUNCH_RE = re.compile(
    r"(?:\bme3(?:\.exe)?\b|\$me3Exe\b|\bme3Exe\b)[^\r\n]{0,200}\blaunch\b"
    r"|\blaunch\b[^\r\n]{0,200}(?:\bme3(?:\.exe)?\b|\$me3Exe\b|\bme3Exe\b)",
    re.IGNORECASE,
)
GAME_LAUNCH_RE = re.compile(
    r"(?:Start-Process|&\s*['\"]?)[^\r\n]{0,200}(?:\beldenring\.exe\b|\$gameExe\b)"
    r"|\bstart\s+(?:\"[^\"]*\"\s+)?\"?[^\"\r\n]*eldenring\.exe\b",
    re.IGNORECASE,
)
QUOTED_SCRIPT_RE = re.compile(
    r'"([^"\r\n]+?\.(?:ps1|cmd|bat))"|\'([^\'\r\n]+?\.(?:ps1|cmd|bat))\'',
    re.IGNORECASE,
)
UNQUOTED_DP0_SCRIPT_RE = re.compile(
    r'%~dp0([^\s"\'<>|]+\.(?:ps1|cmd|bat))',
    re.IGNORECASE,
)

STATUS_LABELS = {
    STATUS_LINKED_AUTO: "已接入",
    STATUS_LINKED_MANUAL: "人工接入",
    STATUS_LINKED_BOTH: "已接入",
    STATUS_UNRECOGNIZED: "未识别",
    STATUS_MISSING: "文件缺失",
}
SOURCE_LABELS = {
    STATUS_LINKED_AUTO: "自动",
    STATUS_LINKED_MANUAL: "人工",
    STATUS_LINKED_BOTH: "自动 + 人工",
    STATUS_UNRECOGNIZED: "待人工确认",
    STATUS_MISSING: "人工",
}
STATUS_ORDER = {
    STATUS_LINKED_AUTO: 0,
    STATUS_LINKED_BOTH: 0,
    STATUS_LINKED_MANUAL: 1,
    STATUS_UNRECOGNIZED: 2,
    STATUS_MISSING: 3,
}


class LaunchEntryError(RuntimeError):
    """Raised when a launch entry cannot be registered, removed, or executed."""


@dataclass(frozen=True)
class LaunchEntry:
    path: Path
    name: str
    label: str
    status: str
    status_label: str
    source_label: str
    reason: str
    auto_recognized: bool
    manual_registered: bool
    linked: bool
    exists: bool
    in_workspace: bool


@dataclass(frozen=True)
class LaunchEntrySnapshot:
    workspace_dir: Path
    storage_path: Path
    entries: tuple[LaunchEntry, ...] = ()
    error: str | None = None

    @property
    def linked_count(self) -> int:
        return sum(1 for entry in self.entries if entry.linked)

    @property
    def total_count(self) -> int:
        return len(self.entries)

    @property
    def unrecognized_count(self) -> int:
        return sum(1 for entry in self.entries if entry.status == STATUS_UNRECOGNIZED)

    def entry_for(self, path: Path | str) -> LaunchEntry | None:
        resolved = _resolve_entry_path(self.workspace_dir, path)
        key = _path_key(resolved)
        return next(
            (entry for entry in self.entries if _path_key(entry.path) == key),
            None,
        )


@dataclass(frozen=True)
class LaunchEntryRunResult:
    path: Path
    label: str
    source_label: str
    pid: int
    log_path: Path


def _workspace_dir(environment: EnvironmentSnapshot) -> Path:
    return environment.path("workspace_dir").resolve()


def _storage_path(environment: EnvironmentSnapshot) -> Path:
    return environment.path("runtime_dir") / MANUAL_ENTRIES_FILE


def _resolve_entry_path(workspace_dir: Path, path: Path | str) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = workspace_dir / candidate
    return candidate.resolve()


def _path_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _serialize_entry_path(workspace_dir: Path, path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(workspace_dir.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def _load_manual_entries(
    workspace_dir: Path,
    storage_path: Path,
) -> tuple[tuple[Path, ...], str | None]:
    if not storage_path.is_file():
        return (), None
    try:
        document = json.loads(storage_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return (), f"人工登记文件无法读取：{exc}"
    if not isinstance(document, dict):
        return (), "人工登记文件格式无效：根节点应为对象"
    raw_entries = document.get("manual_entries", [])
    if not isinstance(raw_entries, list):
        return (), "人工登记文件格式无效：manual_entries 应为数组"

    entries: list[Path] = []
    seen: set[str] = set()
    for item in raw_entries:
        if not isinstance(item, str) or not item.strip():
            continue
        candidate = _resolve_entry_path(workspace_dir, item.strip())
        key = _path_key(candidate)
        if key in seen:
            continue
        seen.add(key)
        entries.append(candidate)
    return tuple(entries), None


def _save_manual_entries(
    workspace_dir: Path,
    storage_path: Path,
    entries: Iterable[Path],
) -> None:
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "manual_entries": [
            _serialize_entry_path(workspace_dir, path)
            for path in entries
        ],
    }
    temporary = storage_path.with_name(f"{storage_path.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, storage_path)


def _entry_label(path: Path) -> str:
    return KNOWN_ENTRY_LABELS.get(path.stem.casefold(), path.stem)


def _resolve_script_reference(
    raw_value: str,
    current_script: Path,
    workspace_dir: Path,
) -> Path | None:
    cleaned = raw_value.strip().strip("\"'")
    if not cleaned:
        return None
    cleaned = cleaned.replace("%~dp0", "").replace("\\", "/")
    if not cleaned:
        return None

    if re.match(r"^[A-Za-z]:/", cleaned) or cleaned.startswith("//"):
        candidates = (Path(cleaned),)
    elif "/" in cleaned:
        candidates = (
            current_script.parent / cleaned,
            workspace_dir / cleaned,
        )
    else:
        candidates = (
            current_script.parent / cleaned,
            workspace_dir / cleaned,
        )

    for candidate in candidates:
        try:
            if candidate.is_file() and candidate.suffix.casefold() in SCRIPT_SUFFIXES:
                return candidate.resolve()
        except OSError:
            continue
    return None


def _referenced_scripts(
    current_script: Path,
    workspace_dir: Path,
    text: str,
) -> tuple[Path, ...]:
    raw_references: list[str] = []
    for match in QUOTED_SCRIPT_RE.finditer(text):
        raw_references.append(match.group(1) or match.group(2) or "")
    raw_references.extend(match.group(1) for match in UNQUOTED_DP0_SCRIPT_RE.finditer(text))

    resolved: list[Path] = []
    seen: set[str] = set()
    for raw_reference in raw_references:
        candidate = _resolve_script_reference(raw_reference, current_script, workspace_dir)
        if candidate is None:
            continue
        key = _path_key(candidate)
        if key in seen:
            continue
        seen.add(key)
        resolved.append(candidate)
    return tuple(resolved)


def _read_script_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_SCRIPT_BYTES:
            return None
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


def _scan_script_launch_status(
    script_path: Path,
    workspace_dir: Path,
    visited: set[str],
    depth: int = 0,
) -> tuple[bool, str]:
    if depth > 12:
        return False, "脚本引用层级过深"
    key = _path_key(script_path)
    if key in visited:
        return False, "脚本引用存在循环"
    visited.add(key)

    text = _read_script_text(script_path)
    if text is None:
        return False, "脚本无法读取或体积超出限制"
    if MANAGER_COMMAND_RE.search(text):
        return True, "检测到 er-mod-manager 启动调用"
    if ME3_LAUNCH_RE.search(text):
        return True, "检测到 me3 启动调用"
    if GAME_LAUNCH_RE.search(text):
        return True, "检测到 eldenring.exe 启动调用"

    for referenced in _referenced_scripts(script_path, workspace_dir, text):
        recognized, reason = _scan_script_launch_status(
            referenced,
            workspace_dir,
            visited,
            depth + 1,
        )
        if recognized:
            return True, f"委托给 {referenced.name}：{reason}"
    return False, "未发现管理器、me3 或游戏主程序启动调用"


def _build_entry(
    workspace_dir: Path,
    path: Path,
    *,
    auto_recognized: bool,
    manual_registered: bool,
) -> LaunchEntry:
    exists = path.is_file()
    if not exists:
        status = STATUS_MISSING
        reason = "人工登记的启动入口文件不存在"
    elif auto_recognized and manual_registered:
        status = STATUS_LINKED_BOTH
        reason = "自动识别命中，并同时由人工登记"
    elif auto_recognized:
        status = STATUS_LINKED_AUTO
        _, reason = _scan_script_launch_status(path, workspace_dir, set())
    elif manual_registered:
        status = STATUS_LINKED_MANUAL
        reason = "由人工选择或拖入接入"
    else:
        status = STATUS_UNRECOGNIZED
        _, reason = _scan_script_launch_status(path, workspace_dir, set())

    try:
        in_workspace = path.resolve().is_relative_to(workspace_dir.resolve())
    except ValueError:
        in_workspace = False
    return LaunchEntry(
        path=path,
        name=path.name,
        label=_entry_label(path),
        status=status,
        status_label=STATUS_LABELS[status],
        source_label=SOURCE_LABELS[status],
        reason=reason,
        auto_recognized=auto_recognized,
        manual_registered=manual_registered,
        linked=exists and (auto_recognized or manual_registered),
        exists=exists,
        in_workspace=in_workspace,
    )


def scan_launch_entries(environment: EnvironmentSnapshot) -> LaunchEntrySnapshot:
    workspace_dir = _workspace_dir(environment)
    storage_path = _storage_path(environment)
    manual_paths, error = _load_manual_entries(workspace_dir, storage_path)
    manual_keys = {_path_key(path) for path in manual_paths}

    workspace_entries: dict[str, Path] = {}
    if workspace_dir.is_dir():
        for candidate in workspace_dir.iterdir():
            if (
                not candidate.is_file()
                or candidate.suffix.casefold() not in ENTRY_SUFFIXES
            ):
                continue
            resolved = candidate.resolve()
            workspace_entries[_path_key(resolved)] = resolved

    entries: list[LaunchEntry] = []
    seen: set[str] = set()
    for key, path in workspace_entries.items():
        seen.add(key)
        auto_recognized, _ = _scan_script_launch_status(path, workspace_dir, set())
        entries.append(
            _build_entry(
                workspace_dir,
                path,
                auto_recognized=auto_recognized,
                manual_registered=key in manual_keys,
            )
        )
    for path in manual_paths:
        key = _path_key(path)
        if key in seen:
            continue
        seen.add(key)
        entries.append(
            _build_entry(
                workspace_dir,
                path,
                auto_recognized=False,
                manual_registered=True,
            )
        )

    entries.sort(
        key=lambda entry: (
            STATUS_ORDER[entry.status],
            entry.name.casefold(),
            str(entry.path).casefold(),
        )
    )
    return LaunchEntrySnapshot(
        workspace_dir=workspace_dir,
        storage_path=storage_path,
        entries=tuple(entries),
        error=error,
    )


def register_manual_launch_entry(
    environment: EnvironmentSnapshot,
    entry_path: Path | str,
) -> LaunchEntrySnapshot:
    workspace_dir = _workspace_dir(environment)
    storage_path = _storage_path(environment)
    resolved = _resolve_entry_path(workspace_dir, entry_path)
    if resolved.suffix.casefold() not in ENTRY_SUFFIXES:
        raise LaunchEntryError(f"仅支持 .cmd 或 .bat 启动入口：{resolved}")
    if not resolved.is_file():
        raise LaunchEntryError(f"启动入口文件不存在：{resolved}")

    manual_entries, _ = _load_manual_entries(workspace_dir, storage_path)
    key = _path_key(resolved)
    updated = [
        path for path in manual_entries if _path_key(path) != key
    ]
    updated.append(resolved)
    if len(updated) != len(manual_entries):
        _save_manual_entries(workspace_dir, storage_path, updated)
    return scan_launch_entries(environment)


def remove_manual_launch_entry(
    environment: EnvironmentSnapshot,
    entry_path: Path | str,
) -> LaunchEntrySnapshot:
    workspace_dir = _workspace_dir(environment)
    storage_path = _storage_path(environment)
    resolved = _resolve_entry_path(workspace_dir, entry_path)
    manual_entries, _ = _load_manual_entries(workspace_dir, storage_path)
    key = _path_key(resolved)
    updated = [path for path in manual_entries if _path_key(path) != key]
    if len(updated) != len(manual_entries):
        _save_manual_entries(workspace_dir, storage_path, updated)
    return scan_launch_entries(environment)


def run_launch_entry(
    environment: EnvironmentSnapshot,
    entry_path: Path | str,
    *,
    process_checker: Callable[[], Iterable[str]] = running_game_processes,
) -> LaunchEntryRunResult:
    workspace_dir = _workspace_dir(environment)
    snapshot = scan_launch_entries(environment)
    if snapshot.error is not None:
        raise LaunchEntryError(snapshot.error)
    resolved = _resolve_entry_path(workspace_dir, entry_path)
    entry = snapshot.entry_for(resolved)
    if entry is None:
        raise LaunchEntryError(f"未在启动入口列表中找到：{resolved}")
    if not entry.exists:
        raise LaunchEntryError(f"启动入口文件不存在：{entry.path}")
    if not entry.linked:
        raise LaunchEntryError("入口仍处于未识别状态，请先人工接入后再运行")

    for key, label in (("game_exe", "eldenring.exe"), ("me3_exe", "me3.exe")):
        if not environment.status(key).exists:
            raise LaunchEntryError(f"缺少 {label}：{environment.path(key)}")

    blocking = tuple(process_checker())
    if blocking:
        raise LaunchEntryError(f"检测到运行中的进程：{', '.join(blocking)}")

    logs_dir = environment.path("logs_dir")
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "cmd-entry-launch.log"
    command = ["cmd.exe", "/d", "/c", "call", str(entry.path)]
    child_env = os.environ.copy()
    child_env["ER_MOD_MANAGER_LAUNCH_ENTRY"] = str(entry.path)
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess,
        "CREATE_NEW_PROCESS_GROUP",
        0,
    )

    with log_path.open("ab") as log_stream:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        header = (
            f"\n=== {stamp} cmd-entry launch ===\n"
            f"entry: {entry.path}\n"
            f"source: {entry.source_label}\n"
            f"command: {subprocess.list2cmdline(command)}\n"
            f"cwd: {workspace_dir}\n"
        )
        log_stream.write(header.encode("utf-8"))
        process = subprocess.Popen(
            command,
            cwd=workspace_dir,
            env=child_env,
            stdin=subprocess.DEVNULL,
            stdout=log_stream,
            stderr=subprocess.STDOUT,
            creationflags=creation_flags,
        )

    return LaunchEntryRunResult(
        path=entry.path,
        label=entry.label,
        source_label=entry.source_label,
        pid=int(process.pid),
        log_path=log_path,
    )


def launch_entry_summary(snapshot: LaunchEntrySnapshot | None) -> dict[str, Any]:
    if snapshot is None:
        return {"linked": 0, "total": 0, "unrecognized": 0}
    return {
        "linked": snapshot.linked_count,
        "total": snapshot.total_count,
        "unrecognized": snapshot.unrecognized_count,
    }
