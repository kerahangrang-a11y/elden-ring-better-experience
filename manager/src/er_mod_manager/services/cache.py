from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_mod_manager.services.environment import EnvironmentSnapshot

CACHE_SCHEMA_VERSION = 1
# Leave headroom for the frozen baseline plus active pack files in one audit pass.
MAX_CACHE_ENTRIES = 16384


@dataclass(frozen=True)
class _FileFingerprint:
    size: int
    mtime_ns: int
    ctime_ns: int
    sha256: str


class ArtifactCache:
    """Persistent stat-validated cache for file hashes used by manager views."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._entries: dict[str, _FileFingerprint] = {}
        self._dirty = False
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict) or raw.get("schema_version") != CACHE_SCHEMA_VERSION:
            return
        entries = raw.get("files")
        if not isinstance(entries, dict):
            return
        loaded: dict[str, _FileFingerprint] = {}
        for path_key, item in entries.items():
            if not isinstance(path_key, str) or not isinstance(item, dict):
                continue
            size = item.get("size")
            mtime_ns = item.get("mtime_ns")
            ctime_ns = item.get("ctime_ns")
            digest = item.get("sha256")
            if (
                isinstance(size, int)
                and isinstance(mtime_ns, int)
                and isinstance(ctime_ns, int)
                and isinstance(digest, str)
                and len(digest) == 64
            ):
                loaded[path_key] = _FileFingerprint(size, mtime_ns, ctime_ns, digest)
        self._entries = loaded

    def sha256(self, path: Path) -> str:
        resolved = Path(path).resolve()
        stat = resolved.stat()
        key = resolved.as_posix()
        with self._lock:
            cached = self._entries.get(key)
            if (
                cached is not None
                and cached.size == stat.st_size
                and cached.mtime_ns == stat.st_mtime_ns
                and cached.ctime_ns == stat.st_ctime_ns
            ):
                return cached.sha256

        digest = hashlib.sha256()
        with resolved.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        value = digest.hexdigest()

        with self._lock:
            self._entries.pop(key, None)
            self._entries[key] = _FileFingerprint(
                stat.st_size,
                stat.st_mtime_ns,
                stat.st_ctime_ns,
                value,
            )
            if len(self._entries) > MAX_CACHE_ENTRIES:
                overflow = len(self._entries) - MAX_CACHE_ENTRIES
                for stale_key in list(self._entries)[:overflow]:
                    self._entries.pop(stale_key, None)
            self._dirty = True
        return value

    def remember(self, path: Path, sha256: str) -> None:
        """Store an already-computed digest so a one-pass audit does not reread the file."""
        resolved = Path(path).resolve()
        stat = resolved.stat()
        key = resolved.as_posix()
        with self._lock:
            self._entries.pop(key, None)
            self._entries[key] = _FileFingerprint(
                stat.st_size,
                stat.st_mtime_ns,
                stat.st_ctime_ns,
                sha256,
            )
            if len(self._entries) > MAX_CACHE_ENTRIES:
                overflow = len(self._entries) - MAX_CACHE_ENTRIES
                for stale_key in list(self._entries)[:overflow]:
                    self._entries.pop(stale_key, None)
            self._dirty = True

    def invalidate(self, path: Path | None = None) -> None:
        with self._lock:
            if path is None:
                self._entries.clear()
            else:
                self._entries.pop(Path(path).resolve().as_posix(), None)
            self._dirty = True

    def clear(self) -> None:
        self.invalidate(None)

    def flush(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            payload: dict[str, Any] = {
                "schema_version": CACHE_SCHEMA_VERSION,
                "files": {
                    key: {
                        "size": value.size,
                        "mtime_ns": value.mtime_ns,
                        "ctime_ns": value.ctime_ns,
                        "sha256": value.sha256,
                    }
                    for key, value in self._entries.items()
                },
            }
            data = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            self._dirty = False

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
            temporary.write_text(data, encoding="utf-8", newline="\n")
            os.replace(temporary, self.path)
        except OSError:
            with self._lock:
                self._dirty = True


_CACHES: dict[str, ArtifactCache] = {}
_CACHES_LOCK = threading.Lock()


def artifact_cache_for(environment: EnvironmentSnapshot) -> ArtifactCache:
    path = environment.path("runtime_dir") / "cache" / "file-fingerprints.json"
    key = path.resolve().as_posix().casefold()
    with _CACHES_LOCK:
        cache = _CACHES.get(key)
        if cache is None:
            cache = ArtifactCache(path)
            _CACHES[key] = cache
        return cache


def cached_file_sha256(path: Path, cache: ArtifactCache) -> str:
    return cache.sha256(path)


def invalidate_cached_file(path: Path) -> None:
    resolved = Path(path).resolve()
    with _CACHES_LOCK:
        caches = tuple(_CACHES.values())
    for cache in caches:
        cache.invalidate(resolved)

