from __future__ import annotations

import hashlib
import json
import os
import zipfile
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from er_mod_manager.services.cache import ArtifactCache, artifact_cache_for
from er_mod_manager.services.environment import EnvironmentSnapshot

BASELINE_MANIFEST_PATH = "state/baseline-files.json"
BASELINE_SCHEMA_VERSION = 1
CONTROLLED_GAME_ROOTS = frozenset(
    {
        "bolus_patch",
        "eldenringdlss",
        "me3",
        "mod",
        "seamlesscoop",
    }
)


class BaselineError(ValueError):
    """Raised when the declared baseline cannot be created or trusted."""


@dataclass(frozen=True)
class BaselineSource:
    path: Path
    signature: str
    entry_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path.as_posix(),
            "signature": self.signature,
            "entry_count": self.entry_count,
        }


@dataclass(frozen=True)
class BaselineManifest:
    path: Path
    generated_at: str
    sources: tuple[BaselineSource, ...]
    files: dict[str, dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": BASELINE_SCHEMA_VERSION,
            "generated_at": self.generated_at,
            "sources": [source.to_dict() for source in self.sources],
            "files": self.files,
        }


@dataclass(frozen=True)
class _ArchiveMember:
    path: str
    size: int
    crc32: int
    archive: Path


def _safe_member_path(raw_name: str) -> str | None:
    normalized = raw_name.replace("\\", "/").lstrip("./")
    if not normalized or normalized.startswith("/") or ":" in normalized:
        return None
    parts = normalized.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    if parts[0].casefold() not in CONTROLLED_GAME_ROOTS:
        return None
    return normalized


def _read_archive_members(
    source_archives: tuple[Path, ...],
) -> tuple[tuple[BaselineSource, ...], dict[str, _ArchiveMember]]:
    sources: list[BaselineSource] = []
    merged: dict[str, _ArchiveMember] = {}

    for raw_path in source_archives:
        archive = Path(raw_path).resolve()
        if not archive.is_file():
            raise BaselineError(f"基线归档不存在：{archive}")
        try:
            with zipfile.ZipFile(archive) as handle:
                infos = [
                    info
                    for info in handle.infolist()
                    if not info.is_dir() and _safe_member_path(info.filename) is not None
                ]
        except (OSError, zipfile.BadZipFile) as exc:
            raise BaselineError(f"无法读取基线归档 {archive}：{exc}") from exc

        source_entries: list[tuple[str, int, int]] = []
        for info in sorted(infos, key=lambda item: item.filename.casefold()):
            normalized = _safe_member_path(info.filename)
            if normalized is None:
                continue
            source_entries.append((normalized, info.file_size, info.CRC))
            merged[normalized.casefold()] = _ArchiveMember(
                path=normalized,
                size=info.file_size,
                crc32=info.CRC,
                archive=archive,
            )

        signature_payload = json.dumps(
            source_entries,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        sources.append(
            BaselineSource(
                path=archive,
                signature=hashlib.sha256(signature_payload).hexdigest(),
                entry_count=len(source_entries),
            )
        )

    return tuple(sources), merged


def _sha256_and_crc32(path: Path) -> tuple[str, int]:
    sha = hashlib.sha256()
    crc = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
            crc = zlib.crc32(chunk, crc)
    return sha.hexdigest(), crc & 0xFFFFFFFF


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _display_path(path: Path, workspace_dir: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(workspace_dir.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def _load_manifest(path: Path) -> BaselineManifest:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BaselineError(f"无法读取基线清单 {path}：{exc}") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != BASELINE_SCHEMA_VERSION:
        raise BaselineError(f"基线清单版本无效：{path}")
    raw_sources = raw.get("sources")
    raw_files = raw.get("files")
    if not isinstance(raw_sources, list) or not isinstance(raw_files, dict):
        raise BaselineError(f"基线清单结构无效：{path}")

    sources: list[BaselineSource] = []
    for item in raw_sources:
        if not isinstance(item, dict):
            raise BaselineError(f"基线清单来源项无效：{path}")
        try:
            sources.append(
                BaselineSource(
                    path=Path(str(item["path"])),
                    signature=str(item["signature"]),
                    entry_count=int(item["entry_count"]),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise BaselineError(f"基线清单来源项无效：{path}") from exc

    files: dict[str, dict[str, Any]] = {}
    for key, item in raw_files.items():
        if not isinstance(key, str) or not isinstance(item, dict):
            raise BaselineError(f"基线清单文件项无效：{path}")
        required = ("path", "size", "sha256", "matches_source")
        if any(field not in item for field in required):
            raise BaselineError(f"基线清单文件项缺少字段：{key}")
        files[key.casefold()] = dict(item)

    return BaselineManifest(
        path=path,
        generated_at=str(raw.get("generated_at", "")),
        sources=tuple(sources),
        files=files,
    )


def _same_source_signature(
    existing: BaselineManifest,
    declared: tuple[BaselineSource, ...],
) -> bool:
    existing_signatures = sorted(
        (source.path.resolve().as_posix().casefold(), source.signature)
        for source in existing.sources
    )
    declared_signatures = sorted(
        (source.path.resolve().as_posix().casefold(), source.signature)
        for source in declared
    )
    return existing_signatures == declared_signatures


def _write_manifest(path: Path, manifest: BaselineManifest) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(manifest.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temporary, path)


def ensure_baseline_manifest(
    environment: EnvironmentSnapshot,
    source_archives: tuple[Path, ...] = (),
    *,
    refresh: bool = False,
    cache: ArtifactCache | None = None,
) -> BaselineManifest:
    """Load the frozen baseline or create it from declared source archives."""

    manifest_path = environment.path("workspace_dir") / BASELINE_MANIFEST_PATH
    declared_sources: tuple[BaselineSource, ...] = ()
    declared_files: dict[str, _ArchiveMember] = {}
    if source_archives:
        declared_sources, declared_files = _read_archive_members(source_archives)

    if manifest_path.is_file() and not refresh:
        existing = _load_manifest(manifest_path)
        if not declared_sources or _same_source_signature(existing, declared_sources):
            return existing

    if not declared_sources:
        raise BaselineError(
            f"基线清单不存在且未指定基线归档：{manifest_path}。"
            "首次审计需要通过 --baseline-archive 声明法魂本体归档。"
        )

    resolved_cache = cache if cache is not None else artifact_cache_for(environment)
    game_dir = environment.path("game_dir")
    workspace_dir = environment.path("workspace_dir")
    stored_files: dict[str, dict[str, Any]] = {}
    for key, member in sorted(declared_files.items(), key=lambda item: item[1].path.casefold()):
        game_path = game_dir / member.path
        if not game_path.is_file():
            continue
        try:
            digest, crc32 = _sha256_and_crc32(game_path)
            resolved_cache.remember(game_path, digest)
        except OSError as exc:
            raise BaselineError(f"无法读取基线文件 {game_path}：{exc}") from exc
        matches_source = game_path.stat().st_size == member.size and crc32 == member.crc32
        stored_files[key] = {
            "path": member.path,
            "size": member.size,
            "sha256": digest,
            "matches_source": matches_source,
            "source_crc32": member.crc32,
            "source_archive": _display_path(member.archive, workspace_dir),
        }

    resolved_cache.flush()
    manifest = BaselineManifest(
        path=manifest_path,
        generated_at=_utc_now(),
        sources=declared_sources,
        files=stored_files,
    )
    _write_manifest(manifest_path, manifest)
    return manifest


def load_baseline_manifest(environment: EnvironmentSnapshot) -> BaselineManifest:
    path = environment.path("workspace_dir") / BASELINE_MANIFEST_PATH
    if not path.is_file():
        raise BaselineError(f"基线清单不存在：{path}")
    return _load_manifest(path)
