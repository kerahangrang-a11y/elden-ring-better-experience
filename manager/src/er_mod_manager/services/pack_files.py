from __future__ import annotations

import codecs
import hashlib
import os
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from er_mod_manager.protocols import ProtocolKind, validate_data
from er_mod_manager.services.cache import (
    artifact_cache_for,
    cached_file_sha256,
    invalidate_cached_file,
)
from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.installer import (
    PackInstallError,
    _is_safe_relative_path,
    _ledger_path,
    _load_existing_ledger,
    _write_ledger_atomic,
    running_game_processes,
)
from er_mod_manager.services.profile_builder import file_sha256

MAX_TEXT_FILE_BYTES = 2 * 1024 * 1024
BLOCKED_TEXT_SUFFIXES = frozenset(
    {
        ".7z",
        ".asi",
        ".bin",
        ".bnd",
        ".bdt",
        ".co2",
        ".dat",
        ".db",
        ".dcx",
        ".dds",
        ".dll",
        ".exe",
        ".fate",
        ".ffx",
        ".gfx",
        ".jpg",
        ".jpeg",
        ".lib",
        ".pdb",
        ".png",
        ".pyd",
        ".rar",
        ".sl2",
        ".so",
        ".sqlite",
        ".tpf",
        ".webp",
        ".zip",
    }
)


@dataclass(frozen=True)
class PackFileInfo:
    pack_id: str
    path: str
    location: Path
    exists: bool
    size: int | None
    sha256: str | None
    action: str
    editable: bool
    modified: bool
    ledger_matches: bool
    status: str


@dataclass(frozen=True)
class PackTextDocument:
    info: PackFileInfo
    text: str
    encoding: str
    bom: bytes
    newline: str


@dataclass(frozen=True)
class _TextEncoding:
    encoding: str
    bom: bytes
    newline: str


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _normalize_path(relative_path: str) -> str:
    normalized = relative_path.replace("\\", "/")
    if not _is_safe_relative_path(normalized):
        raise PackInstallError(f"插件文件路径不安全：{relative_path}")
    return normalized


def _pack_file_item(
    ledger: dict[str, Any],
    pack_id: str,
    relative_path: str,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    pack = next((entry for entry in ledger["packs"] if entry["id"] == pack_id), None)
    if pack is None:
        raise PackInstallError(f"安装账本中没有插件：{pack_id}")
    normalized = _normalize_path(relative_path)
    item = next((entry for entry in pack["files"] if entry["path"] == normalized), None)
    if item is None:
        raise PackInstallError(f"插件 {pack_id} 不管理文件：{normalized}")
    return pack, item, normalized


def _active_location(
    environment: EnvironmentSnapshot,
    pack: dict[str, Any],
    relative_path: str,
) -> Path:
    if pack.get("enabled", True) is not False:
        return environment.path("game_dir") / relative_path
    return environment.path("runtime_dir") / "disabled-packs" / pack["id"] / relative_path


def _original_snapshot_path(
    environment: EnvironmentSnapshot,
    pack_id: str,
    relative_path: str,
) -> Path:
    return environment.path("runtime_dir") / "pack-file-originals" / pack_id / relative_path


def _is_potentially_editable(relative_path: str, size: int) -> bool:
    return (
        size <= MAX_TEXT_FILE_BYTES
        and Path(relative_path).suffix.casefold() not in BLOCKED_TEXT_SUFFIXES
    )


def _describe_file(
    environment: EnvironmentSnapshot,
    pack: dict[str, Any],
    item: dict[str, Any],
    cache: Any | None = None,
) -> PackFileInfo:
    relative_path = _normalize_path(item["path"])
    location = _active_location(environment, pack, relative_path)
    if not location.is_file():
        return PackFileInfo(
            pack_id=pack["id"],
            path=relative_path,
            location=location,
            exists=False,
            size=None,
            sha256=None,
            action=item["action"],
            editable=False,
            modified=bool(item.get("original_sha256")),
            ledger_matches=False,
            status="文件缺失",
        )

    size = location.stat().st_size
    digest = cached_file_sha256(
        location,
        cache if cache is not None else artifact_cache_for(environment),
    )
    ledger_matches = digest == item["sha256"] and size == item["size"]
    original_sha256 = item.get("original_sha256")
    modified = isinstance(original_sha256, str)
    editable = _is_potentially_editable(relative_path, size)
    if modified:
        status = "已修改"
    elif not ledger_matches:
        status = "外部改动"
    elif not editable:
        status = "只读"
    else:
        status = "一致"

    return PackFileInfo(
        pack_id=pack["id"],
        path=relative_path,
        location=location,
        exists=True,
        size=size,
        sha256=digest,
        action=item["action"],
        editable=editable,
        modified=modified,
        ledger_matches=ledger_matches,
        status=status,
    )


def list_pack_files(
    environment: EnvironmentSnapshot,
    pack_id: str,
    *,
    ledger: dict[str, Any] | None = None,
) -> tuple[PackFileInfo, ...]:
    resolved_ledger = ledger if ledger is not None else _load_existing_ledger(_ledger_path(environment))
    if not resolved_ledger:
        raise PackInstallError(f"安装账本不存在：{_ledger_path(environment)}")
    pack = next((entry for entry in resolved_ledger["packs"] if entry["id"] == pack_id), None)
    if pack is None:
        raise PackInstallError(f"安装账本中没有插件：{pack_id}")
    cache = artifact_cache_for(environment)
    descriptors = tuple(_describe_file(environment, pack, item, cache) for item in pack["files"])
    cache.flush()
    return descriptors


def _decode_text(data: bytes, relative_path: str) -> tuple[str, _TextEncoding]:
    if len(data) > MAX_TEXT_FILE_BYTES:
        raise PackInstallError("文本文件超过 2 MiB，不能在内置编辑器中打开")
    suffix = Path(relative_path).suffix.casefold()
    if suffix in BLOCKED_TEXT_SUFFIXES:
        raise PackInstallError(f"{suffix or '无扩展名'} 是二进制文件类型，不能作为文本编辑")

    if data.startswith(codecs.BOM_UTF8):
        encoding, bom, payload = "utf-8", codecs.BOM_UTF8, data[len(codecs.BOM_UTF8) :]
    elif data.startswith(codecs.BOM_UTF16_LE):
        encoding, bom, payload = (
            "utf-16-le",
            codecs.BOM_UTF16_LE,
            data[len(codecs.BOM_UTF16_LE) :],
        )
    elif data.startswith(codecs.BOM_UTF16_BE):
        encoding, bom, payload = (
            "utf-16-be",
            codecs.BOM_UTF16_BE,
            data[len(codecs.BOM_UTF16_BE) :],
        )
    else:
        encoding, bom, payload = "utf-8", b"", data

    try:
        decoded = payload.decode(encoding)
    except UnicodeDecodeError as exc:
        raise PackInstallError("文件不是可编辑的 UTF-8 或 UTF-16 文本") from exc
    if "\x00" in decoded:
        raise PackInstallError("文件包含空字符，不能作为文本编辑")

    crlf_count = decoded.count("\r\n")
    cr_count = decoded.count("\r") - crlf_count
    lf_count = decoded.count("\n") - crlf_count
    if crlf_count >= lf_count and crlf_count >= cr_count and crlf_count:
        newline = "\r\n"
    elif cr_count > lf_count:
        newline = "\r"
    else:
        newline = "\n"
    normalized = decoded.replace("\r\n", "\n").replace("\r", "\n")
    return normalized, _TextEncoding(encoding=encoding, bom=bom, newline=newline)


def _encode_text(text: str, text_encoding: _TextEncoding) -> bytes:
    if "\x00" in text:
        raise PackInstallError("文本中不能写入空字符")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    encoded_text = normalized.replace("\n", text_encoding.newline)
    data = text_encoding.bom + encoded_text.encode(text_encoding.encoding)
    if len(data) > MAX_TEXT_FILE_BYTES:
        raise PackInstallError("保存后的文本超过 2 MiB 限制")
    return data


def read_pack_text_file(
    environment: EnvironmentSnapshot,
    pack_id: str,
    relative_path: str,
) -> PackTextDocument:
    ledger = _load_existing_ledger(_ledger_path(environment))
    if not ledger:
        raise PackInstallError(f"安装账本不存在：{_ledger_path(environment)}")
    pack, item, normalized = _pack_file_item(ledger, pack_id, relative_path)
    info = _describe_file(environment, pack, item)
    if not info.exists:
        raise PackInstallError(f"插件文件不存在：{info.location}")
    if not info.editable:
        suffix = Path(normalized).suffix.casefold()
        if suffix in BLOCKED_TEXT_SUFFIXES:
            raise PackInstallError(f"{suffix or '无扩展名'} 是二进制文件类型，不能作为文本编辑")
        raise PackInstallError("文件超过 2 MiB，不能在内置编辑器中打开")
    try:
        data = info.location.read_bytes()
    except OSError as exc:
        raise PackInstallError(f"无法读取插件文件：{info.location}") from exc
    text, text_encoding = _decode_text(data, normalized)
    return PackTextDocument(
        info=info,
        text=text,
        encoding=text_encoding.encoding,
        bom=text_encoding.bom,
        newline=text_encoding.newline,
    )


def original_pack_file_exists(
    environment: EnvironmentSnapshot,
    pack_id: str,
    relative_path: str,
) -> bool:
    normalized = _normalize_path(relative_path)
    return _original_snapshot_path(environment, pack_id, normalized).is_file()


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.er-mm-{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _backup_current(
    environment: EnvironmentSnapshot,
    pack_id: str,
    relative_path: str,
    current: Path,
    expected_sha256: str,
) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{timestamp}-{uuid.uuid4().hex[:8]}-{pack_id}"
    backup = environment.path("runtime_dir") / "pack-file-backups" / run_id / relative_path
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(current, backup)
    if file_sha256(backup) != expected_sha256:
        raise PackInstallError(f"编辑前备份校验失败：{relative_path}")
    return backup


def _commit_change(
    environment: EnvironmentSnapshot,
    ledger_path: Path,
    ledger: dict[str, Any],
    pack: dict[str, Any],
    item: dict[str, Any],
    location: Path,
    new_bytes: bytes,
    *,
    next_size: int,
    next_sha256: str,
    clear_edit_metadata: bool = False,
) -> PackFileInfo:
    current_bytes = location.read_bytes()
    current_sha256 = file_sha256(location)
    _backup_current(
        environment,
        pack["id"],
        item["path"],
        location,
        current_sha256,
    )

    snapshot = _original_snapshot_path(environment, pack["id"], item["path"])
    previous_original_size = item.get("original_size")
    previous_original_sha256 = item.get("original_sha256")
    if not snapshot.is_file() and not isinstance(previous_original_sha256, str):
        _write_bytes_atomic(snapshot, current_bytes)
    if snapshot.is_file():
        original_size = snapshot.stat().st_size
        original_sha256 = file_sha256(snapshot)
    else:
        original_size = previous_original_size if isinstance(previous_original_size, int) else None
        original_sha256 = previous_original_sha256
    previous_item = dict(item)

    try:
        _write_bytes_atomic(location, new_bytes)
        invalidate_cached_file(location)
        item["size"] = next_size
        item["sha256"] = next_sha256
        if clear_edit_metadata or (
            isinstance(original_sha256, str) and next_sha256 == original_sha256
        ):
            item.pop("original_size", None)
            item.pop("original_sha256", None)
            item.pop("modified_at", None)
        else:
            if original_size is not None:
                item["original_size"] = original_size
            else:
                item.pop("original_size", None)
            item["original_sha256"] = original_sha256
            item["modified_at"] = _utc_now()

        errors = validate_data(ledger, ProtocolKind.INSTALL_LEDGER)
        if errors:
            raise PackInstallError("更新文件配置后的安装账本无效：" + "；".join(errors))
        _write_ledger_atomic(ledger_path, ledger)
    except Exception:
        _write_bytes_atomic(location, current_bytes)
        invalidate_cached_file(location)
        item.clear()
        item.update(previous_item)
        raise

    return _describe_file(environment, pack, item)


def save_pack_text_file(
    environment: EnvironmentSnapshot,
    pack_id: str,
    relative_path: str,
    text: str,
    *,
    process_checker: Callable[[], tuple[str, ...]] = running_game_processes,
) -> PackFileInfo:
    if not isinstance(text, str):
        raise PackInstallError("文件内容必须是文本")
    document = read_pack_text_file(environment, pack_id, relative_path)
    normalized_text = text.replace("\r\n", "\n").replace("\r", "\n")
    if normalized_text == document.text:
        return document.info
    new_bytes = _encode_text(
        text,
        _TextEncoding(
            encoding=document.encoding,
            bom=document.bom,
            newline=document.newline,
        ),
    )
    original_snapshot = _original_snapshot_path(
        environment,
        pack_id,
        document.info.path,
    )
    if original_snapshot.is_file():
        original_bytes = original_snapshot.read_bytes()
        try:
            original_text, _ = _decode_text(
                original_bytes,
                document.info.path,
            )
        except PackInstallError:
            original_text = ""
        if normalized_text == original_text:
            new_bytes = original_bytes
    current_bytes = document.info.location.read_bytes()
    if new_bytes == current_bytes:
        return document.info

    blocking = process_checker()
    if blocking:
        raise PackInstallError(f"检测到运行中的进程，拒绝修改插件文件：{', '.join(blocking)}")

    ledger_path = _ledger_path(environment)
    ledger = _load_existing_ledger(ledger_path)
    pack, item, normalized = _pack_file_item(ledger, pack_id, relative_path)
    location = _active_location(environment, pack, normalized)
    return _commit_change(
        environment,
        ledger_path,
        ledger,
        pack,
        item,
        location,
        new_bytes,
        next_size=len(new_bytes),
        next_sha256=hashlib.sha256(new_bytes).hexdigest(),
        clear_edit_metadata=False,
    )


def restore_pack_file_original(
    environment: EnvironmentSnapshot,
    pack_id: str,
    relative_path: str,
    *,
    process_checker: Callable[[], tuple[str, ...]] = running_game_processes,
) -> PackFileInfo:
    blocking = process_checker()
    if blocking:
        raise PackInstallError(f"检测到运行中的进程，拒绝还原插件文件：{', '.join(blocking)}")

    ledger_path = _ledger_path(environment)
    ledger = _load_existing_ledger(ledger_path)
    if not ledger:
        raise PackInstallError(f"安装账本不存在：{ledger_path}")
    pack, item, normalized = _pack_file_item(ledger, pack_id, relative_path)
    location = _active_location(environment, pack, normalized)
    if not location.is_file():
        raise PackInstallError(f"插件文件不存在：{location}")
    snapshot = _original_snapshot_path(environment, pack_id, normalized)
    if not snapshot.is_file():
        raise PackInstallError("没有可还原的原始版本：该文件尚未在管理器中修改")

    original_bytes = snapshot.read_bytes()
    original_sha256 = file_sha256(snapshot)
    current_sha256 = file_sha256(location)
    if current_sha256 == original_sha256:
        item.pop("original_size", None)
        item.pop("original_sha256", None)
        item.pop("modified_at", None)
        errors = validate_data(ledger, ProtocolKind.INSTALL_LEDGER)
        if errors:
            raise PackInstallError("还原后的安装账本无效：" + "；".join(errors))
        _write_ledger_atomic(ledger_path, ledger)
        return _describe_file(environment, pack, item)

    return _commit_change(
        environment,
        ledger_path,
        ledger,
        pack,
        item,
        location,
        original_bytes,
        next_size=len(original_bytes),
        next_sha256=original_sha256,
        clear_edit_metadata=True,
    )
