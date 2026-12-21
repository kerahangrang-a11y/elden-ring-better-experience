from __future__ import annotations

import hashlib
import os
import re
import shutil
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.installer import (
    PackInstallError,
    load_pack_ledger,
    running_game_processes,
)

StorageKind = Literal[
    "input_archive",
    "input_extracted",
    "install_backup",
    "edit_original",
    "edit_backup",
    "workspace_backup",
]

KIND_LABELS: dict[StorageKind, str] = {
    "input_archive": "输入归档",
    "input_extracted": "解压目录",
    "install_backup": "安装备份",
    "edit_original": "编辑原件",
    "edit_backup": "编辑备份",
    "workspace_backup": "项目备份",
}

_KIND_ORDER: dict[StorageKind, int] = {
    kind: index for index, kind in enumerate(KIND_LABELS)
}
_ARCHIVE_SUFFIXES = {
    ".zip",
    ".7z",
    ".rar",
    ".tar",
    ".gz",
    ".tgz",
    ".xz",
    ".bz2",
}
_SIZE_CACHE: dict[tuple[str, int, int], tuple[int, float]] = {}
_SIZE_CACHE_LIMIT = 4096


class StorageError(ValueError):
    """Raised when a managed archive or backup cannot be inspected or removed."""


@dataclass(frozen=True)
class StorageItem:
    item_id: str
    kind: StorageKind
    name: str
    path: Path
    root: Path
    relative_path: str
    size_bytes: int
    modified_at: datetime
    source_label: str
    pack_id: str | None
    in_use: bool
    deletable: bool
    protection_reason: str | None = None

    @property
    def kind_label(self) -> str:
        return KIND_LABELS[self.kind]

    @property
    def status_label(self) -> str:
        return "使用中" if self.in_use else "可清理"


@dataclass(frozen=True)
class StorageInventory:
    items: tuple[StorageItem, ...] = ()
    scan_errors: tuple[str, ...] = ()

    def by_id(self, item_id: str) -> StorageItem | None:
        return next((item for item in self.items if item.item_id == item_id), None)

    @property
    def total_count(self) -> int:
        return len(self.items)

    @property
    def total_size_bytes(self) -> int:
        return sum(item.size_bytes for item in self.items)

    @property
    def in_use_count(self) -> int:
        return sum(1 for item in self.items if item.in_use)

    @property
    def reclaimable_count(self) -> int:
        return sum(1 for item in self.items if item.deletable)

    @property
    def reclaimable_size_bytes(self) -> int:
        return sum(item.size_bytes for item in self.items if item.deletable)


@dataclass(frozen=True)
class StorageDeleteResult:
    item_id: str
    name: str
    kind: StorageKind
    kind_label: str
    removed_path: Path
    manifest_paths: tuple[Path, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class _LedgerReferences:
    pack_labels: dict[str, str]
    source_names: dict[str, str]
    source_stems: dict[str, str]
    backup_paths: dict[str, str]


def scan_managed_storage(
    environment: EnvironmentSnapshot,
    pack_ledger: dict[str, Any] | None = None,
) -> StorageInventory:
    """Inventory archives and backups without modifying any files."""

    if pack_ledger is None:
        try:
            pack_ledger = load_pack_ledger(environment)
        except PackInstallError:
            pack_ledger = None

    references = _ledger_references(pack_ledger)
    workspace_dir = environment.path("workspace_dir")
    runtime_dir = environment.path("runtime_dir")
    archive_root = workspace_dir / "输入归档Incomed"
    roots: tuple[tuple[Path, StorageKind], ...] = (
        (archive_root, "input_archive"),
        (runtime_dir / "install-backups", "install_backup"),
        (runtime_dir / "pack-file-originals", "edit_original"),
        (runtime_dir / "pack-file-backups", "edit_backup"),
        (workspace_dir / "Archives备份", "workspace_backup"),
    )
    items: list[StorageItem] = []
    scan_errors: list[str] = []

    for root, kind in roots:
        if not root.is_dir():
            continue
        try:
            if kind == "input_archive":
                items.extend(_scan_input_archives(root, references, scan_errors))
            elif kind == "install_backup":
                items.extend(
                    _scan_backup_entries(root, kind, references, scan_errors)
                )
            elif kind in {"edit_original", "edit_backup"}:
                items.extend(
                    _scan_edit_entries(root, kind, references, scan_errors)
                )
            else:
                items.extend(
                    _scan_workspace_backups(root, references, scan_errors)
                )
        except OSError as exc:
            scan_errors.append(f"{root}：{exc}")

    items.sort(
        key=lambda item: (
            _KIND_ORDER[item.kind],
            item.in_use,
            item.name.casefold(),
            item.relative_path.casefold(),
        )
    )
    return StorageInventory(
        items=tuple(items),
        scan_errors=tuple(scan_errors),
    )


def delete_managed_storage_item(
    environment: EnvironmentSnapshot,
    item_id: str,
    *,
    process_checker: Callable[[], tuple[str, ...]] = running_game_processes,
) -> StorageDeleteResult:
    """Delete one unreferenced archive or backup item as a small transaction."""

    blocking = process_checker()
    if blocking:
        raise StorageError(
            f"检测到运行中的进程，拒绝清理归档或备份：{', '.join(blocking)}"
        )

    try:
        ledger = load_pack_ledger(environment)
    except PackInstallError as exc:
        raise StorageError(f"无法读取安装账本，拒绝清理：{exc}") from exc
    try:
        inventory = scan_managed_storage(environment, ledger)
    except OSError as exc:
        raise StorageError(f"无法扫描归档或备份，拒绝清理：{exc}") from exc
    item = inventory.by_id(item_id)
    if item is None:
        raise StorageError("归档或备份项目已不存在，请刷新后重试")
    if not item.deletable:
        detail = item.protection_reason or "该项目仍被当前插件或账本引用"
        raise StorageError(detail)
    _validate_item_path(item)

    manifest_updates: list[tuple[Path, str, str]] = []
    if item.kind in {"input_archive", "input_extracted"}:
        unique_name = (
            sum(
                1
                for other in inventory.items
                if other.kind == item.kind
                and other.name.casefold() == item.name.casefold()
            )
            == 1
        )
        manifest_updates = _archive_manifest_updates(
            environment,
            item.relative_path,
            item.name if unique_name else "",
        )

    token = uuid.uuid4().hex[:10]
    temporary = item.path.with_name(
        f".{item.path.name}.er-mm-storage-{token}"
    )
    if temporary.exists():
        raise StorageError(f"暂存路径已存在：{temporary}")

    committed_manifests: list[tuple[Path, str, str]] = []
    try:
        os.replace(item.path, temporary)
        for manifest_path, original, updated in manifest_updates:
            _write_text_atomic(manifest_path, updated)
            committed_manifests.append((manifest_path, original, updated))
    except Exception as exc:
        for manifest_path, original, _updated in reversed(committed_manifests):
            try:
                _write_text_atomic(manifest_path, original)
            except OSError:
                pass
        if temporary.exists() and not item.path.exists():
            os.replace(temporary, item.path)
        if isinstance(exc, StorageError):
            raise
        raise StorageError(f"清理归档或备份失败：{exc}") from exc

    warnings: list[str] = []
    try:
        _remove_path(temporary)
    except OSError as exc:
        warnings.append(f"暂存清理失败：{temporary}（{exc}）")

    return StorageDeleteResult(
        item_id=item.item_id,
        name=item.name,
        kind=item.kind,
        kind_label=item.kind_label,
        removed_path=item.path,
        manifest_paths=tuple(path for path, _original, _updated in manifest_updates),
        warnings=tuple(warnings),
    )


def format_storage_size(size_bytes: int) -> str:
    value = max(0, int(size_bytes))
    units = ("B", "KB", "MB", "GB", "TB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(amount)} B"
            precision = 1 if amount < 100 else 0
            return f"{amount:.{precision}f} {unit}"
        amount /= 1024
    return f"{value} B"


def _ledger_references(pack_ledger: dict[str, Any] | None) -> _LedgerReferences:
    pack_labels: dict[str, str] = {}
    source_names: dict[str, str] = {}
    source_stems: dict[str, str] = {}
    backup_paths: dict[str, str] = {}
    if not isinstance(pack_ledger, dict):
        return _LedgerReferences(
            pack_labels=pack_labels,
            source_names=source_names,
            source_stems=source_stems,
            backup_paths=backup_paths,
        )

    for raw_pack in pack_ledger.get("packs", []):
        if not isinstance(raw_pack, dict):
            continue
        pack_id = str(raw_pack.get("id", "")).strip()
        if not pack_id:
            continue
        name = str(raw_pack.get("name", pack_id)).strip() or pack_id
        pack_labels[pack_id.casefold()] = f"{name} · {pack_id}"
        source = raw_pack.get("source")
        if isinstance(source, dict):
            raw_source = str(source.get("file_name", "")).strip()
            if raw_source:
                file_name = Path(raw_source).name
                source_names[file_name.casefold()] = pack_id
                source_stems[Path(file_name).stem.casefold()] = pack_id
        for file_item in raw_pack.get("files", []):
            if not isinstance(file_item, dict):
                continue
            raw_backup = file_item.get("backup")
            if isinstance(raw_backup, str) and raw_backup:
                normalized = raw_backup.replace("\\", "/").casefold()
                backup_paths[normalized] = pack_id
    return _LedgerReferences(
        pack_labels=pack_labels,
        source_names=source_names,
        source_stems=source_stems,
        backup_paths=backup_paths,
    )


def _pack_label(pack_id: str, references: _LedgerReferences) -> str:
    return references.pack_labels.get(pack_id.casefold(), pack_id)


def _scan_input_archives(
    archive_root: Path,
    references: _LedgerReferences,
    scan_errors: list[str],
) -> list[StorageItem]:
    items: list[StorageItem] = []
    seen_directories: set[Path] = set()
    try:
        candidates = sorted(archive_root.rglob("*"), key=lambda path: str(path).casefold())
    except OSError as exc:
        scan_errors.append(f"{archive_root}：{exc}")
        return items

    for path in candidates:
        if path.is_symlink() or not path.is_file():
            continue
        if path.suffix.casefold() not in _ARCHIVE_SUFFIXES:
            continue
        pack_id = references.source_names.get(path.name.casefold())
        items.append(
            _build_item(
                archive_root,
                "input_archive",
                path,
                pack_id=pack_id,
                source_label=(
                    _pack_label(pack_id, references)
                    if pack_id
                    else "未关联当前插件"
                ),
                in_use=pack_id is not None,
                protection_reason=(
                    "仍被已安装插件引用；请先在插件页面处理对应插件"
                    if pack_id
                    else None
                ),
            )
        )
        expanded = path.with_name(path.stem)
        if (
            expanded.is_dir()
            and not expanded.is_symlink()
            and expanded not in seen_directories
        ):
            seen_directories.add(expanded)
            expanded_pack = references.source_stems.get(
                expanded.name.casefold()
            )
            items.append(
                _build_item(
                    archive_root,
                    "input_extracted",
                    expanded,
                    pack_id=expanded_pack,
                    source_label=(
                        _pack_label(expanded_pack, references)
                        if expanded_pack
                        else "未关联当前插件"
                    ),
                    in_use=expanded_pack is not None,
                    protection_reason=(
                        "仍被已安装插件引用；请先在插件页面处理对应插件"
                        if expanded_pack
                        else None
                    ),
                )
            )
    return items


def _scan_backup_entries(
    backup_root: Path,
    kind: StorageKind,
    references: _LedgerReferences,
    scan_errors: list[str],
) -> list[StorageItem]:
    items: list[StorageItem] = []
    for entry in _safe_children(backup_root, scan_errors):
        relative = entry.relative_to(backup_root).as_posix().casefold()
        pack_id = next(
            (
                owner
                for backup_path, owner in references.backup_paths.items()
                if backup_path == relative
                or backup_path.startswith(f"{relative}/")
            ),
            None,
        )
        if pack_id is None:
            match = re.match(
                r"^\d{8}T\d{6}Z-(.+)-[0-9a-f]{8}$",
                entry.name,
                flags=re.IGNORECASE,
            )
            pack_id = match.group(1) if match else None
        in_use = any(
            backup_path == relative or backup_path.startswith(f"{relative}/")
            for backup_path in references.backup_paths
        )
        items.append(
            _build_item(
                backup_root,
                kind,
                entry,
                pack_id=pack_id,
                source_label=(
                    _pack_label(pack_id, references)
                    if pack_id
                    else "未关联当前插件"
                ),
                in_use=in_use,
                protection_reason=(
                    "仍被当前安装账本引用；删除插件后可在这里单独清理"
                    if in_use
                    else None
                ),
            )
        )
    return items


def _scan_edit_entries(
    root: Path,
    kind: StorageKind,
    references: _LedgerReferences,
    scan_errors: list[str],
) -> list[StorageItem]:
    items: list[StorageItem] = []
    for entry in _safe_children(root, scan_errors):
        pack_id = entry.stem if entry.is_file() else entry.name
        in_use = pack_id.casefold() in references.pack_labels
        items.append(
            _build_item(
                root,
                kind,
                entry,
                pack_id=pack_id,
                source_label=_pack_label(pack_id, references),
                in_use=in_use,
                protection_reason=(
                    "仍被当前插件使用；删除插件后可在这里单独清理"
                    if in_use
                    else None
                ),
            )
        )
    return items


def _scan_workspace_backups(
    root: Path,
    references: _LedgerReferences,
    scan_errors: list[str],
) -> list[StorageItem]:
    del references
    return [
        _build_item(
            root,
            "workspace_backup",
            entry,
            pack_id=None,
            source_label="项目 / 阶段备份",
            in_use=False,
            protection_reason=None,
        )
        for entry in _safe_children(root, scan_errors)
    ]


def _safe_children(root: Path, scan_errors: list[str]) -> tuple[Path, ...]:
    try:
        children = sorted(root.iterdir(), key=lambda path: path.name.casefold())
    except OSError as exc:
        scan_errors.append(f"{root}：{exc}")
        return ()
    return tuple(
        child for child in children if not child.is_symlink() and child.exists()
    )


def _build_item(
    root: Path,
    kind: StorageKind,
    path: Path,
    *,
    pack_id: str | None,
    source_label: str,
    in_use: bool,
    protection_reason: str | None,
) -> StorageItem:
    resolved = path.resolve()
    size_bytes, modified_timestamp = _entry_metrics(resolved)
    relative_path = resolved.relative_to(root.resolve()).as_posix()
    return StorageItem(
        item_id=_item_id(kind, resolved),
        kind=kind,
        name=resolved.name,
        path=resolved,
        root=root.resolve(),
        relative_path=relative_path,
        size_bytes=size_bytes,
        modified_at=datetime.fromtimestamp(modified_timestamp, tz=UTC),
        source_label=source_label,
        pack_id=pack_id,
        in_use=in_use,
        deletable=not in_use,
        protection_reason=protection_reason,
    )


def _item_id(kind: StorageKind, path: Path) -> str:
    digest = hashlib.sha256(f"{kind}\0{path.resolve()}".encode()).hexdigest()[:20]
    return f"{kind}:{digest}"


def _entry_metrics(path: Path) -> tuple[int, float]:
    stat = path.stat()
    if not path.is_dir():
        return stat.st_size, stat.st_mtime
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _SIZE_CACHE.get(key)
    if cached is not None:
        return cached
    total = 0
    latest = stat.st_mtime
    for current_root, directories, files in os.walk(path, followlinks=False):
        root_path = Path(current_root)
        directories[:] = [
            name for name in directories if not (root_path / name).is_symlink()
        ]
        for file_name in files:
            child = root_path / file_name
            try:
                child_stat = child.stat()
            except OSError:
                continue
            total += child_stat.st_size
            latest = max(latest, child_stat.st_mtime)
    if len(_SIZE_CACHE) >= _SIZE_CACHE_LIMIT:
        _SIZE_CACHE.clear()
    _SIZE_CACHE[key] = (total, latest)
    return total, latest


def _validate_item_path(item: StorageItem) -> None:
    path = item.path.resolve()
    root = item.root.resolve()
    if path == root or root not in path.parents:
        raise StorageError(f"拒绝清理越界路径：{path}")
    if (
        item.kind not in {"input_archive", "input_extracted"}
        and path.parent != root
    ):
        raise StorageError(f"拒绝清理非直属备份条目：{path}")
    if not path.exists():
        raise StorageError(f"目标已不存在：{path}")


def _archive_manifest_updates(
    environment: EnvironmentSnapshot,
    relative_path: str,
    unique_name: str,
) -> list[tuple[Path, str, str]]:
    archive_root = environment.path("workspace_dir") / "输入归档Incomed"
    needles = [relative_path.replace("\\", "/")]
    if unique_name:
        needles.append(unique_name)
    updates: list[tuple[Path, str, str]] = []
    for file_name in ("_归档路径清单.md", "人工阅读路径清单.md"):
        path = archive_root / file_name
        if not path.is_file():
            continue
        original = path.read_text(encoding="utf-8")
        updated = _remove_manifest_references(original, needles)
        if updated != original:
            updates.append((path, original, updated))
    return updates


def _remove_manifest_references(
    text: str,
    needles: Iterable[str],
) -> str:
    normalized = tuple(
        needle.replace("\\", "/").casefold()
        for needle in needles
        if needle
    )
    if not normalized:
        return text
    normalized_text = text.replace("\\", "/").casefold()
    if not any(needle in normalized_text for needle in normalized):
        return text

    lines = text.splitlines(keepends=True)
    headings: list[tuple[int, int]] = []
    for index, line in enumerate(lines):
        match = re.match(r"^(#{1,6})\s+", line)
        if match:
            headings.append((index, len(match.group(1))))

    candidates: list[tuple[int, int]] = []
    for position, (start, level) in enumerate(headings):
        if level < 3:
            continue
        end = len(lines)
        for next_start, next_level in headings[position + 1 :]:
            if next_level <= level:
                end = next_start
                break
        block = "".join(lines[start:end]).replace("\\", "/").casefold()
        if any(needle in block for needle in normalized):
            candidates.append((start, end))

    leaf_sections = [
        (start, end)
        for start, end in candidates
        if not any(
            other_start > start and other_end <= end
            for other_start, other_end in candidates
        )
    ]
    removed = [False] * len(lines)
    for start, end in leaf_sections:
        for index in range(start, end):
            removed[index] = True

    for index, line in enumerate(lines):
        if removed[index] or line.lstrip().startswith("#"):
            continue
        normalized_line = line.replace("\\", "/").casefold()
        if any(needle in normalized_line for needle in normalized):
            removed[index] = True

    cleaned = "".join(
        line for index, line in enumerate(lines) if not removed[index]
    )
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    today = datetime.now(UTC).date().isoformat()
    return re.sub(
        r"(?m)^更新时间：\d{4}-\d{2}-\d{2}$",
        f"更新时间：{today}",
        cleaned,
        count=1,
    )


def _write_text_atomic(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.er-mm-{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)
