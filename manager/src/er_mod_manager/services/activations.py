from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_mod_manager.protocols import ProtocolKind, validate_data
from er_mod_manager.services.cache import ArtifactCache, artifact_cache_for
from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.plugins import PluginDescriptor, PluginRegistry, build_plugin_registry

RUNTIME_ACTIVATION_PATH = "mod/plugins/activation.json"


@dataclass(frozen=True)
class ActivationWriteResult:
    snapshot_path: Path
    snapshot_sha256: str
    runtime_path: Path
    runtime_sha256: str
    registry: PluginRegistry


def write_activation_snapshot(
    environment: EnvironmentSnapshot,
    ledger: dict[str, Any],
    *,
    profile_path: Path,
    profile_sha256: str,
    cache: ArtifactCache | None = None,
    registry: PluginRegistry | None = None,
) -> ActivationWriteResult:
    resolved_cache = cache if cache is not None else artifact_cache_for(environment)
    resolved_registry = (
        registry
        if registry is not None
        else build_plugin_registry(environment, ledger, cache=resolved_cache)
    )
    document = activation_snapshot_document(
        resolved_registry,
        base_profile=str(ledger["base_profile"]),
        profile_file=Path(profile_path).name,
        profile_sha256=profile_sha256,
    )
    errors = validate_data(document, ProtocolKind.ACTIVATION_SNAPSHOT)
    if errors:
        raise ValueError("插件激活快照无效：" + "；".join(errors))

    snapshot_bytes = _json_bytes(document)
    snapshot_path = (
        environment.path("runtime_dir")
        / "activation"
        / f"{Path(profile_path).stem}.activation.json"
    )
    runtime_path = environment.path("game_dir") / RUNTIME_ACTIVATION_PATH
    _write_bytes_atomic(snapshot_path, snapshot_bytes)
    _write_bytes_atomic(runtime_path, snapshot_bytes)
    resolved_cache.invalidate(snapshot_path)
    resolved_cache.invalidate(runtime_path)
    resolved_cache.flush()
    return ActivationWriteResult(
        snapshot_path=snapshot_path,
        snapshot_sha256=_sha256_bytes(snapshot_bytes),
        runtime_path=runtime_path,
        runtime_sha256=_sha256_bytes(snapshot_bytes),
        registry=resolved_registry,
    )


def activation_snapshot_document(
    registry: PluginRegistry,
    *,
    base_profile: str,
    profile_file: str,
    profile_sha256: str,
) -> dict[str, Any]:
    plugins = registry.plugins
    activation_modules = [
        _activation_module(plugin)
        for plugin in plugins
        if plugin.plugin_id is not None and plugin.activation_kind != "legacy"
    ]
    return {
        "kind": "plugin-activation-snapshot",
        "schema_version": 2,
        "generated_at": registry.generated_at,
        "base_profile": base_profile,
        "profile_file": profile_file,
        "profile_sha256": profile_sha256,
        "summary": {
            "total_packs": len(plugins),
            "plugin_count": registry.plugin_count,
            "legacy_count": registry.legacy_count,
            "plugin_error_count": registry.error_count,
            "effective_enabled_count": sum(1 for item in plugins if item.effective_enabled),
            "module_disabled_count": sum(
                1
                for item in plugins
                if item.activation_kind == "module" and not item.effective_enabled
            ),
        },
        "activation_modules": activation_modules,
        "plugins": [_plugin_document(plugin) for plugin in plugins],
    }


def _activation_module(plugin: PluginDescriptor) -> dict[str, Any]:
    return {
        "pack_id": plugin.pack_id,
        "plugin_id": plugin.plugin_id,
        "activation_kind": plugin.activation_kind,
        "activation_id": plugin.activation_id,
        "requested": plugin.enabled,
        "active": plugin.effective_enabled,
        "requires_core": plugin.requires_core,
        "series": plugin.series,
        "subseries": plugin.subseries,
        "abi_version": plugin.abi_version,
        "effective_reason": _effective_reason(plugin),
        "runtime_path": plugin.runtime_path,
        "config_paths": [item.path for item in plugin.config_files],
    }


def _plugin_document(plugin: PluginDescriptor) -> dict[str, Any]:
    return {
        "pack_id": plugin.pack_id,
        "name": plugin.name,
        "version": plugin.version,
        "series": plugin.series,
        "subseries": plugin.subseries,
        "abi_version": plugin.abi_version,
        "status": plugin.status,
        "requested_enabled": plugin.enabled,
        "effective_enabled": plugin.effective_enabled,
        "effective_reason": _effective_reason(plugin),
        "plugin_id": plugin.plugin_id,
        "activation_kind": plugin.activation_kind,
        "activation_id": plugin.activation_id,
        "requires_core": plugin.requires_core,
        "manifest_path": plugin.manifest_path,
        "manifest_sha256": plugin.manifest_sha256,
        "runtime": (
            {
                "path": plugin.runtime_path,
                "sha256": plugin.runtime_sha256,
                "exists": plugin.runtime_exists,
            }
            if plugin.runtime_path is not None
            else None
        ),
        "config_files": [
            {
                "id": item.id,
                "name": item.name,
                "path": item.path,
                "format": item.format,
                "schema_path": item.schema_path,
                "required": item.required,
                "exists": item.exists,
                "schema_exists": item.schema_exists,
                "sha256": item.sha256,
                "schema_sha256": item.schema.sha256 if item.schema is not None else None,
            }
            for item in plugin.config_files
        ],
        "dependencies": [
            {
                "id": str(item["id"]),
                "optional": bool(item.get("optional", False)),
                **(
                    {"min_version": str(item["min_version"])}
                    if isinstance(item.get("min_version"), str)
                    else {}
                ),
                **(
                    {"max_version": str(item["max_version"])}
                    if isinstance(item.get("max_version"), str)
                    else {}
                ),
            }
            for item in plugin.dependencies
        ],
        "capabilities": list(plugin.capabilities),
        "diagnostics": [
            {
                "severity": item.severity,
                "code": item.code,
                "message": item.message,
                **({"path": item.path} if item.path is not None else {}),
            }
            for item in plugin.diagnostics
        ],
    }


def _effective_reason(plugin: PluginDescriptor) -> str:
    if plugin.effective_enabled:
        return "active"
    if not plugin.enabled:
        return "disabled"
    for diagnostic in plugin.diagnostics:
        if diagnostic.severity == "error" or diagnostic.code.startswith(("core.", "dependency.")):
            return diagnostic.code
    return "inactive"


def _json_bytes(document: dict[str, Any]) -> bytes:
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.er-mm.tmp")
    temp_path.write_bytes(data)
    os.replace(temp_path, path)


def _sha256_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()
