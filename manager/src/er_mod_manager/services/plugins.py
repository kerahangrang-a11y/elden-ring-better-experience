from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from er_mod_manager.protocols import (
    ProtocolError,
    ProtocolKind,
    load_document,
    validate_data,
)
from er_mod_manager.services.cache import ArtifactCache, artifact_cache_for
from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.plugin_schemas import PluginConfigSchema, PluginSchemaError

Severity = Literal["error", "warning", "info"]
PLUGIN_MANIFEST_DIRECTORY = "mod/plugins/"
PLUGIN_MANIFEST_FILE_NAME = "plugin.json"


@dataclass(frozen=True)
class PluginDiagnostic:
    severity: Severity
    code: str
    message: str
    path: str | None = None


@dataclass(frozen=True)
class PluginConfigDescriptor:
    id: str
    name: str
    path: str
    format: str
    schema_path: str
    required: bool
    location: Path
    schema_location: Path
    exists: bool
    schema_exists: bool
    schema: PluginConfigSchema | None
    sha256: str | None

    @property
    def schema_version(self) -> int | None:
        return 2 if self.schema is not None else None


@dataclass(frozen=True)
class PluginDescriptor:
    pack_id: str
    name: str
    version: str
    enabled: bool
    locked: bool
    source_file: str
    source_sha256: str
    status: Literal["plugin", "legacy", "invalid"]
    manifest_path: str | None
    manifest_sha256: str | None
    plugin_id: str | None
    activation_kind: Literal["core", "module", "legacy"]
    activation_id: str
    requires_core: str | None
    runtime_path: str | None
    runtime_location: Path | None
    runtime_exists: bool
    runtime_sha256: str | None
    effective_enabled: bool
    config_files: tuple[PluginConfigDescriptor, ...]
    dependencies: tuple[dict[str, Any], ...]
    capabilities: tuple[str, ...]
    diagnostics: tuple[PluginDiagnostic, ...]

    @property
    def config_count(self) -> int:
        return len(self.config_files)

    @property
    def schema_ready(self) -> bool:
        return bool(self.config_files) and all(
            item.schema is not None for item in self.config_files
        )

    @property
    def has_errors(self) -> bool:
        return any(item.severity == "error" for item in self.diagnostics)

    def config_for(self, relative_path: str) -> PluginConfigDescriptor | None:
        normalized = relative_path.replace("\\", "/").removeprefix("mod/")
        return next((item for item in self.config_files if item.path == normalized), None)


@dataclass(frozen=True)
class PluginRegistry:
    plugins: tuple[PluginDescriptor, ...]
    generated_at: str

    def by_pack_id(self, pack_id: str) -> PluginDescriptor | None:
        return next((item for item in self.plugins if item.pack_id == pack_id), None)

    def by_activation_id(self, activation_id: str) -> PluginDescriptor | None:
        return next(
            (
                item
                for item in self.plugins
                if item.activation_kind != "legacy" and item.activation_id == activation_id
            ),
            None,
        )

    @property
    def plugin_count(self) -> int:
        return sum(1 for item in self.plugins if item.status != "legacy")

    @property
    def legacy_count(self) -> int:
        return sum(1 for item in self.plugins if item.status == "legacy")

    @property
    def error_count(self) -> int:
        return sum(1 for item in self.plugins if item.has_errors)

    @property
    def config_count(self) -> int:
        return sum(item.config_count for item in self.plugins)


def build_plugin_registry(
    environment: EnvironmentSnapshot,
    ledger: dict[str, Any],
    *,
    cache: ArtifactCache | None = None,
) -> PluginRegistry:
    resolved_cache = cache if cache is not None else artifact_cache_for(environment)
    base_plugins = tuple(
        _inspect_pack(environment, pack, resolved_cache)
        for pack in ledger.get("packs", [])
        if isinstance(pack, dict)
    )
    plugins = _resolve_dependencies(base_plugins)
    resolved_cache.flush()
    return PluginRegistry(
        plugins=plugins,
        generated_at=_utc_now(),
    )


def _inspect_pack(
    environment: EnvironmentSnapshot,
    pack: dict[str, Any],
    cache: ArtifactCache,
) -> PluginDescriptor:
    pack_id = str(pack["id"])
    enabled = pack.get("enabled", True) is not False
    locked = pack.get("locked") is True
    source = pack.get("source", {})
    source_file = str(source.get("file_name", "")) if isinstance(source, dict) else ""
    source_sha256 = str(source.get("sha256", "")) if isinstance(source, dict) else ""
    manifest_candidates = sorted(
        str(item["path"])
        for item in pack.get("files", [])
        if isinstance(item, dict)
        and isinstance(item.get("path"), str)
        and _is_manifest_candidate(item["path"])
    )
    if not manifest_candidates:
        return PluginDescriptor(
            pack_id=pack_id,
            name=str(pack.get("name", pack_id)),
            version=str(pack.get("version", "0.0.0")),
            enabled=enabled,
            locked=locked,
            source_file=source_file,
            source_sha256=source_sha256,
            status="legacy",
            manifest_path=None,
            manifest_sha256=None,
            plugin_id=None,
            activation_kind="legacy",
            activation_id=pack_id,
            requires_core=None,
            runtime_path=None,
            runtime_location=None,
            runtime_exists=False,
            runtime_sha256=None,
            effective_enabled=enabled,
            config_files=(),
            dependencies=(),
            capabilities=(),
            diagnostics=(),
        )
    if len(manifest_candidates) > 1:
        diagnostic = PluginDiagnostic(
            "error",
            "manifest.ambiguous",
            "一个插件包只能包含一份 plugin.json 清单",
        )
        return _invalid_descriptor(
            pack,
            manifest_path=manifest_candidates[0],
            diagnostics=(diagnostic,),
        )

    manifest_path = manifest_candidates[0]
    mod_root = _pack_mod_root(environment, pack)
    owned_paths = {
        str(item["path"])
        for item in pack.get("files", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    manifest_location = _relative_to_mod_root(mod_root, manifest_path, "mod/")
    try:
        manifest = load_document(manifest_location)
        errors = validate_data(manifest, ProtocolKind.PLUGIN_MANIFEST)
        if errors:
            raise ProtocolError("；".join(errors[:6]))
        manifest_sha256 = cache.sha256(manifest_location)
    except (ProtocolError, OSError) as exc:
        diagnostic = PluginDiagnostic(
            "error",
            "manifest.invalid",
            f"插件清单无效：{exc}",
            manifest_path,
        )
        return _invalid_descriptor(
            pack,
            manifest_path=manifest_path,
            diagnostics=(diagnostic,),
        )

    diagnostics: list[PluginDiagnostic] = []
    activation = manifest["activation"]
    activation_kind = str(activation["kind"])
    requires_core = (
        str(activation["requires_core"])
        if isinstance(activation.get("requires_core"), str)
        else None
    )
    plugin_id = str(manifest["id"])
    runtime_document = manifest.get("runtime")
    runtime_path: str | None = None
    runtime_location: Path | None = None
    runtime_exists = False
    runtime_sha256: str | None = None
    if isinstance(runtime_document, dict):
        runtime_path = str(runtime_document["path"])
        runtime_location = mod_root / runtime_path
        runtime_exists = runtime_location.is_file()
        _check_owned_path(
            diagnostics,
            owned_paths,
            runtime_path,
            label="运行时 DLL",
            required=True,
        )
        if not runtime_exists:
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "runtime.missing",
                    f"运行时 DLL 不存在：mod/{runtime_path}",
                    f"mod/{runtime_path}",
                )
            )
        else:
            try:
                runtime_sha256 = cache.sha256(runtime_location)
            except OSError as exc:
                diagnostics.append(
                    PluginDiagnostic(
                        "error",
                        "runtime.unreadable",
                        f"无法读取运行时 DLL：{exc}",
                        f"mod/{runtime_path}",
                    )
                )

    config_descriptors: list[PluginConfigDescriptor] = []
    for config in manifest.get("config_files", []):
        config_id = str(config["id"])
        relative_path = str(config["path"])
        schema_path = str(config["schema_path"])
        required = config.get("required", True) is not False
        config_location = mod_root / relative_path
        schema_location = mod_root / schema_path
        config_exists = config_location.is_file()
        schema_exists = schema_location.is_file()
        config_sha256: str | None = None
        _check_owned_path(
            diagnostics,
            owned_paths,
            relative_path,
            label="配置文件",
            required=required,
        )
        _check_owned_path(
            diagnostics,
            owned_paths,
            schema_path,
            label="配置 schema",
            required=True,
        )
        if required and not config_exists:
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "config.missing",
                    f"配置文件不存在：mod/{relative_path}",
                    f"mod/{relative_path}",
                )
            )
        elif config_exists:
            try:
                config_sha256 = cache.sha256(config_location)
            except OSError as exc:
                diagnostics.append(
                    PluginDiagnostic(
                        "error",
                        "config.unreadable",
                        f"无法读取配置文件：{exc}",
                        f"mod/{relative_path}",
                    )
                )
        schema: PluginConfigSchema | None = None
        if not schema_exists:
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "schema.missing",
                    f"配置 schema 不存在：mod/{schema_path}",
                    f"mod/{schema_path}",
                )
            )
        else:
            try:
                schema = PluginConfigSchema.load(
                    schema_location,
                    expected_plugin_id=plugin_id,
                    cache=cache,
                )
            except PluginSchemaError as exc:
                diagnostics.append(
                    PluginDiagnostic(
                        "error",
                        "schema.invalid",
                        str(exc),
                        f"mod/{schema_path}",
                    )
                )
        config_descriptors.append(
            PluginConfigDescriptor(
                id=config_id,
                name=str(config["name"]),
                path=relative_path,
                format=str(config["format"]),
                schema_path=schema_path,
                required=required,
                location=config_location,
                schema_location=schema_location,
                exists=config_exists,
                schema_exists=schema_exists,
                schema=schema,
                sha256=config_sha256,
            )
        )

    dependencies = tuple(
        dict(item) for item in manifest.get("dependencies", []) if isinstance(item, dict)
    )
    capabilities = tuple(str(item) for item in manifest.get("capabilities", []))
    status: Literal["plugin", "legacy", "invalid"] = (
        "invalid" if any(item.severity == "error" for item in diagnostics) else "plugin"
    )
    return PluginDescriptor(
        pack_id=pack_id,
        name=str(pack.get("name", manifest["name"])),
        version=str(pack.get("version", manifest["version"])),
        enabled=enabled,
        locked=locked,
        source_file=source_file,
        source_sha256=source_sha256,
        status=status,
        manifest_path=manifest_path,
        manifest_sha256=manifest_sha256,
        plugin_id=plugin_id,
        activation_kind=activation_kind,  # type: ignore[arg-type]
        activation_id=str(activation["id"]),
        requires_core=requires_core,
        runtime_path=runtime_path,
        runtime_location=runtime_location,
        runtime_exists=runtime_exists,
        runtime_sha256=runtime_sha256,
        effective_enabled=enabled
        and not any(item.severity == "error" for item in diagnostics),
        config_files=tuple(config_descriptors),
        dependencies=dependencies,
        capabilities=capabilities,
        diagnostics=tuple(diagnostics),
    )


def _invalid_descriptor(
    pack: dict[str, Any],
    *,
    manifest_path: str | None,
    diagnostics: tuple[PluginDiagnostic, ...],
) -> PluginDescriptor:
    source = pack.get("source", {})
    source_file = str(source.get("file_name", "")) if isinstance(source, dict) else ""
    source_sha256 = str(source.get("sha256", "")) if isinstance(source, dict) else ""
    return PluginDescriptor(
        pack_id=str(pack["id"]),
        name=str(pack.get("name", pack["id"])),
        version=str(pack.get("version", "0.0.0")),
        enabled=pack.get("enabled", True) is not False,
        locked=pack.get("locked") is True,
        source_file=source_file,
        source_sha256=source_sha256,
        status="invalid",
        manifest_path=manifest_path,
        manifest_sha256=None,
        plugin_id=None,
        activation_kind="legacy",
        activation_id=str(pack["id"]),
        requires_core=None,
        runtime_path=None,
        runtime_location=None,
        runtime_exists=False,
        runtime_sha256=None,
        effective_enabled=False,
        config_files=(),
        dependencies=(),
        capabilities=(),
        diagnostics=diagnostics,
    )


def _resolve_dependencies(
    plugins: tuple[PluginDescriptor, ...],
) -> tuple[PluginDescriptor, ...]:
    core_by_activation = {
        plugin.activation_id: plugin
        for plugin in plugins
        if plugin.status != "legacy" and plugin.activation_kind == "core"
    }
    plugin_id_counts: dict[str, int] = {}
    activation_counts: dict[str, int] = {}
    for plugin in plugins:
        if plugin.plugin_id:
            plugin_id_counts[plugin.plugin_id] = plugin_id_counts.get(plugin.plugin_id, 0) + 1
        if plugin.activation_kind != "legacy":
            activation_counts[plugin.activation_id] = (
                activation_counts.get(plugin.activation_id, 0) + 1
            )

    resolved: list[PluginDescriptor] = []
    for plugin in plugins:
        diagnostics = list(plugin.diagnostics)
        effective_enabled = plugin.enabled
        if plugin.plugin_id and plugin_id_counts.get(plugin.plugin_id, 0) > 1:
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "plugin.duplicate",
                    f"多个插件包声明了相同 plugin id：{plugin.plugin_id}",
                )
            )
        if (
            plugin.activation_kind != "legacy"
            and activation_counts.get(plugin.activation_id, 0) > 1
        ):
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "activation.duplicate",
                    f"多个插件声明了相同激活 ID：{plugin.activation_id}",
                )
            )
        if plugin.activation_kind == "module" and plugin.requires_core:
            core = core_by_activation.get(plugin.requires_core)
            if core is None:
                diagnostics.append(
                    PluginDiagnostic(
                        "error",
                        "core.missing",
                        f"模块依赖的 core 激活项不存在：{plugin.requires_core}",
                    )
                )
                effective_enabled = False
            elif not core.enabled:
                diagnostics.append(
                    PluginDiagnostic(
                        "warning" if plugin.enabled else "info",
                        "core.disabled",
                        f"模块依赖的 core 当前已停用：{core.name}",
                    )
                )
                effective_enabled = False
            else:
                effective_enabled = plugin.enabled
        if any(item.severity == "error" for item in diagnostics):
            effective_enabled = False
        resolved.append(
            replace(
                plugin,
                effective_enabled=effective_enabled,
                diagnostics=tuple(diagnostics),
                status="invalid"
                if any(item.severity == "error" for item in diagnostics)
                else plugin.status,
            )
        )
    return tuple(resolved)


def _pack_mod_root(environment: EnvironmentSnapshot, pack: dict[str, Any]) -> Path:
    if pack.get("enabled", True) is False:
        return environment.path("runtime_dir") / "disabled-packs" / str(pack["id"]) / "mod"
    return environment.path("game_dir") / "mod"


def _is_manifest_candidate(relative_path: str) -> bool:
    normalized = relative_path.replace("\\", "/")
    return (
        normalized.startswith(PLUGIN_MANIFEST_DIRECTORY)
        and Path(normalized).name.casefold() == PLUGIN_MANIFEST_FILE_NAME
    )


def _relative_to_mod_root(mod_root: Path, relative_path: str, prefix: str) -> Path:
    normalized = relative_path.replace("\\", "/")
    if not normalized.startswith(prefix):
        raise ProtocolError(f"插件清单必须位于 {prefix} 下：{relative_path}")
    return mod_root / normalized[len(prefix) :]


def _check_owned_path(
    diagnostics: list[PluginDiagnostic],
    owned_paths: set[str],
    relative_path: str,
    *,
    label: str,
    required: bool,
) -> None:
    normalized = relative_path.replace("\\", "/")
    ledger_path = f"mod/{normalized}"
    if ledger_path not in owned_paths:
        diagnostics.append(
            PluginDiagnostic(
                "error" if required else "warning",
                "file.unowned",
                f"{label}未登记在当前插件包账本中：{ledger_path}",
                ledger_path,
            )
        )


def _utc_now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
