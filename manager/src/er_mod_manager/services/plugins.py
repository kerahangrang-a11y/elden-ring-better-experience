from __future__ import annotations

import heapq
from collections import Counter, defaultdict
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
from er_mod_manager.services.semver import SemVerError, satisfies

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
    series: str | None
    subseries: Literal["better", "worse"] | None
    abi_version: int | None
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
        name = str(pack.get("name", pack_id))
        series, subseries = _series_metadata(pack, manifest=None, name=name)
        return PluginDescriptor(
            pack_id=pack_id,
            name=name,
            version=str(pack.get("version", "0.0.0")),
            series=series,
            subseries=subseries,
            abi_version=None,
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
    name = str(pack.get("name", manifest["name"]))
    series, subseries = _series_metadata(pack, manifest=manifest, name=name)
    raw_abi_version = manifest.get("abi_version")
    abi_version = raw_abi_version if isinstance(raw_abi_version, int) else None
    status: Literal["plugin", "legacy", "invalid"] = (
        "invalid" if any(item.severity == "error" for item in diagnostics) else "plugin"
    )
    return PluginDescriptor(
        pack_id=pack_id,
        name=name,
        version=str(pack.get("version", manifest["version"])),
        series=series,
        subseries=subseries,
        abi_version=abi_version,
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
    name = str(pack.get("name", pack["id"]))
    series, subseries = _series_metadata(pack, manifest=None, name=name)
    return PluginDescriptor(
        pack_id=str(pack["id"]),
        name=name,
        version=str(pack.get("version", "0.0.0")),
        series=series,
        subseries=subseries,
        abi_version=None,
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
    plugin_id_counts = Counter(
        plugin.plugin_id for plugin in plugins if plugin.plugin_id is not None
    )
    activation_counts = Counter(
        plugin.activation_id
        for plugin in plugins
        if plugin.activation_kind != "legacy"
    )
    by_plugin_id: dict[str, list[int]] = defaultdict(list)
    cores_by_activation: dict[str, list[int]] = defaultdict(list)
    for index, plugin in enumerate(plugins):
        if plugin.plugin_id is not None:
            by_plugin_id[plugin.plugin_id].append(index)
        if plugin.status != "legacy" and plugin.activation_kind == "core":
            cores_by_activation[plugin.activation_id].append(index)

    diagnostics_by_index: dict[int, list[PluginDiagnostic]] = {
        index: list(plugin.diagnostics) for index, plugin in enumerate(plugins)
    }
    mandatory_dependencies: dict[int, set[int]] = {
        index: set() for index in range(len(plugins))
    }

    for index, plugin in enumerate(plugins):
        diagnostics = diagnostics_by_index[index]
        if plugin.plugin_id and plugin_id_counts[plugin.plugin_id] > 1:
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "plugin.duplicate",
                    f"多个插件包声明了相同 plugin id：{plugin.plugin_id}",
                )
            )
        if (
            plugin.activation_kind != "legacy"
            and activation_counts[plugin.activation_id] > 1
        ):
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "activation.duplicate",
                    f"多个插件声明了相同激活 ID：{plugin.activation_id}",
                )
            )
        if plugin.activation_kind == "module":
            core_plugin_id = _resolve_core_dependency(
                index,
                plugin,
                plugins,
                cores_by_activation.get(plugin.requires_core or "", []),
                diagnostics,
                mandatory_dependencies,
            )
        else:
            core_plugin_id = None
        for dependency in plugin.dependencies:
            if (
                dependency.get("optional") is not True
                and core_plugin_id is not None
                and str(dependency.get("id")) == core_plugin_id
            ):
                continue
            target_index = _resolve_manifest_dependency(
                plugin,
                dependency,
                plugins,
                by_plugin_id,
                diagnostics,
            )
            if target_index is not None and dependency.get("optional") is not True:
                mandatory_dependencies[index].add(target_index)

    ordered_indices = _topological_order(
        plugins,
        mandatory_dependencies,
        diagnostics_by_index,
    )

    effective_by_index: dict[int, bool] = {}
    resolved_by_index: dict[int, PluginDescriptor] = {}
    for index in ordered_indices:
        plugin = plugins[index]
        diagnostics = diagnostics_by_index[index]
        effective_enabled = (
            plugin.enabled
            and plugin.status != "invalid"
            and not any(item.severity == "error" for item in diagnostics)
        )
        for dependency_index in sorted(mandatory_dependencies[index]):
            dependency = plugins[dependency_index]
            if effective_by_index.get(dependency_index) is False:
                code = "core.disabled" if (
                    plugin.activation_kind == "module"
                    and dependency.activation_kind == "core"
                    and dependency.activation_id == plugin.requires_core
                ) else "dependency.blocked"
                if not any(item.code == code for item in diagnostics):
                    diagnostics.append(
                        PluginDiagnostic(
                            "warning" if plugin.enabled else "info",
                            code,
                            f"依赖项当前未生效：{dependency.name}",
                        )
                    )
                effective_enabled = False
        if any(item.severity == "error" for item in diagnostics):
            effective_enabled = False
        resolved_by_index[index] = replace(
            plugin,
            effective_enabled=effective_enabled,
            diagnostics=tuple(dict.fromkeys(diagnostics)),
            status="invalid"
            if any(item.severity == "error" for item in diagnostics)
            else plugin.status,
        )
        effective_by_index[index] = effective_enabled
    return tuple(resolved_by_index[index] for index in ordered_indices)


def _resolve_core_dependency(
    plugin_index: int,
    plugin: PluginDescriptor,
    plugins: tuple[PluginDescriptor, ...],
    core_indices: list[int],
    diagnostics: list[PluginDiagnostic],
    mandatory_dependencies: dict[int, set[int]],
) -> str | None:
    if plugin.requires_core is None:
        diagnostics.append(
            PluginDiagnostic(
                "error",
                "core.requires_missing",
                "module 清单必须声明 activation.requires_core",
            )
        )
        return None
    if not core_indices:
        diagnostics.append(
            PluginDiagnostic(
                "error",
                "core.missing",
                f"模块依赖的 core 激活项不存在：{plugin.requires_core}",
            )
        )
        return None
    if len(core_indices) > 1:
        diagnostics.append(
            PluginDiagnostic(
                "error",
                "core.ambiguous",
                f"多个 core 声明了相同激活 ID：{plugin.requires_core}",
            )
        )
        return None
    core_index = core_indices[0]
    core = plugins[core_index]
    mandatory_dependencies[plugin_index].add(core_index)
    if not core.enabled:
        diagnostics.append(
            PluginDiagnostic(
                "warning" if plugin.enabled else "info",
                "core.disabled",
                f"模块依赖的 core 当前已停用：{core.name}",
            )
        )
    if core.abi_version is not None:
        if plugin.abi_version is None:
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "core.abi_required",
                    f"模块必须声明 ABI 版本以匹配 Core ABI {core.abi_version}",
                )
            )
        elif plugin.abi_version != core.abi_version:
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "core.abi_mismatch",
                    f"模块 ABI {plugin.abi_version} 与 Core ABI {core.abi_version} 不兼容",
                )
            )
    elif plugin.abi_version is not None:
        diagnostics.append(
            PluginDiagnostic(
                "error",
                "core.abi_missing",
                f"Core 未声明模块 ABI {plugin.abi_version} 的兼容版本",
            )
        )
    if core.plugin_id:
        dependency = next(
            (
                item
                for item in plugin.dependencies
                if str(item.get("id")) == core.plugin_id and item.get("optional") is not True
            ),
            None,
        )
        if dependency is not None:
            _check_version_bounds(
                plugin,
                core,
                dependency,
                diagnostics,
                code_prefix="core",
            )
    return core.plugin_id


def _resolve_manifest_dependency(
    plugin: PluginDescriptor,
    dependency: dict[str, Any],
    plugins: tuple[PluginDescriptor, ...],
    by_plugin_id: dict[str, list[int]],
    diagnostics: list[PluginDiagnostic],
) -> int | None:
    dependency_id = str(dependency.get("id"))
    optional = dependency.get("optional") is True
    target_indices = by_plugin_id.get(dependency_id, [])
    if not target_indices:
        if not optional:
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "dependency.missing",
                    f"缺少必需依赖：{dependency_id}",
                )
            )
        return None
    if len(target_indices) > 1:
        diagnostics.append(
            PluginDiagnostic(
                "error" if not optional else "warning",
                "dependency.ambiguous",
                f"依赖的插件 ID 存在多个包：{dependency_id}",
            )
        )
        return None
    target_index = target_indices[0]
    target = plugins[target_index]
    _check_version_bounds(
        plugin,
        target,
        dependency,
        diagnostics,
        code_prefix="dependency",
        optional=optional,
    )
    if not optional:
        if target.status == "invalid":
            diagnostics.append(
                PluginDiagnostic(
                    "error",
                    "dependency.invalid",
                    f"必需依赖当前无效：{target.name}",
                )
            )
        elif not target.enabled:
            diagnostics.append(
                PluginDiagnostic(
                    "warning" if plugin.enabled else "info",
                    "dependency.disabled",
                    f"必需依赖当前已停用：{target.name}",
                )
            )
    return target_index


def _check_version_bounds(
    plugin: PluginDescriptor,
    target: PluginDescriptor,
    dependency: dict[str, Any],
    diagnostics: list[PluginDiagnostic],
    *,
    code_prefix: str,
    optional: bool = False,
) -> None:
    raw_minimum = dependency.get("min_version")
    raw_maximum = dependency.get("max_version")
    minimum = str(raw_minimum) if isinstance(raw_minimum, str) else None
    maximum = str(raw_maximum) if isinstance(raw_maximum, str) else None
    if minimum is None and maximum is None:
        return
    try:
        compatible = satisfies(target.version, minimum=minimum, maximum=maximum)
    except SemVerError as exc:
        diagnostics.append(
            PluginDiagnostic(
                "error",
                f"{code_prefix}.version_invalid",
                f"依赖版本约束无效：{exc}",
            )
        )
        return
    if compatible:
        return
    bounds = []
    if minimum is not None:
        bounds.append(f">= {minimum}")
    if maximum is not None:
        bounds.append(f"<= {maximum}")
    diagnostics.append(
        PluginDiagnostic(
            "warning" if optional else "error",
            f"{code_prefix}.version_mismatch",
            f"{target.name} {target.version} 不满足 {' '.join(bounds)}",
        )
    )


def _topological_order(
    plugins: tuple[PluginDescriptor, ...],
    mandatory_dependencies: dict[int, set[int]],
    diagnostics_by_index: dict[int, list[PluginDiagnostic]],
) -> list[int]:
    dependents: dict[int, set[int]] = defaultdict(set)
    indegree = {index: len(mandatory_dependencies[index]) for index in range(len(plugins))}
    for index, dependencies in mandatory_dependencies.items():
        for dependency_index in dependencies:
            dependents[dependency_index].add(index)
    ready = [(index, plugins[index].pack_id) for index, value in indegree.items() if value == 0]
    heapq.heapify(ready)
    ordered: list[int] = []
    while ready:
        index, _pack_id = heapq.heappop(ready)
        ordered.append(index)
        for dependent in sorted(dependents.get(index, ())):
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                heapq.heappush(ready, (dependent, plugins[dependent].pack_id))
    if len(ordered) == len(plugins):
        return ordered
    cycle_indices = [index for index, degree in indegree.items() if degree > 0]
    for index in cycle_indices:
        diagnostics_by_index[index].append(
            PluginDiagnostic(
                "error",
                "dependency.cycle",
                f"依赖图存在循环，无法确定加载顺序：{plugins[index].pack_id}",
            )
        )
    return ordered + sorted(
        cycle_indices,
        key=lambda index: plugins[index].pack_id,
    )


def _series_metadata(
    pack: dict[str, Any],
    *,
    manifest: dict[str, Any] | None,
    name: str,
) -> tuple[str | None, Literal["better", "worse"] | None]:
    raw = manifest.get("series") if isinstance(manifest, dict) else None
    if not isinstance(raw, dict):
        raw = pack.get("series") if isinstance(pack.get("series"), dict) else None
    if isinstance(raw, dict):
        series_id = raw.get("id")
        subseries = raw.get("subseries")
        if isinstance(series_id, str) and (
            subseries is None or subseries in ("better", "worse")
        ):
            return series_id, subseries
    series_id = pack.get("series") if isinstance(pack.get("series"), str) else None
    subseries = pack.get("subseries")
    if series_id is not None and subseries in ("better", "worse"):
        return series_id, subseries
    if name.startswith("更好的体验"):
        return "experience", "better"
    if name.startswith("更坏的体验"):
        return "experience", "worse"
    return None, None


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
