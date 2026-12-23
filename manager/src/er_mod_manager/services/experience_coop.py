from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_mod_manager.services.cache import ArtifactCache, artifact_cache_for
from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.ini_config import IniEntry, parse_ini_entries
from er_mod_manager.services.plugins import PluginDescriptor, PluginRegistry

ERSC_DIRECTORY = "SeamlessCoop"
ERSC_DLL_NAME = "ersc.dll"
ERSC_SETTINGS_NAME = "ersc_settings.ini"
ERSC_PACK_ID = "convergence-seamless"

_ERSC_AXES: tuple[tuple[str, str, str], ...] = (
    ("enemy_health_scaling", "普通敌人生命", "% / 每名额外玩家"),
    ("enemy_damage_scaling", "普通敌人输出伤害", "% / 每名额外玩家"),
    ("enemy_posture_scaling", "普通敌人躯干吸收", "% / 每名额外玩家"),
    ("boss_health_scaling", "Boss 生命", "% / 每名额外玩家"),
    ("boss_damage_scaling", "Boss 输出伤害", "% / 每名额外玩家"),
    ("boss_posture_scaling", "Boss 躯干吸收", "% / 每名额外玩家"),
)

_ERSC_FLAGS: tuple[tuple[str, str, str], ...] = (
    ("allow_invaders", "允许入侵者", "0/1"),
    ("death_debuffs", "死亡减益", "0/1"),
    ("allow_summons", "允许联机骨灰召唤", "0/1"),
    ("save_file_extension", "联机存档扩展名", "text"),
)

_SHARED_COOP_CAPABILITIES = frozenset(
    {
        "experience.coop.host-authoritative-spawn",
        "experience.coop.owner-local-shared-summon",
        "experience.coop.shared-numeric-param",
    }
)

_CAPABILITY_LABELS: tuple[tuple[str, str], ...] = (
    (
        "experience.coop.host-authoritative-spawn",
        "主机权威生成；客机不独立抽样或生成",
    ),
    (
        "experience.coop.owner-local-shared-summon",
        "玩家本地契约；共享召唤物由主机登记",
    ),
    ("experience.coop.shared-numeric-param", "共享数值参数"),
    ("experience.ersc.external-six-axis", "ERSC 外部负责六轴战斗数值"),
    ("experience.coop.local-every-peer", "各端本机玩家独立生效"),
    ("experience.coop.local-process-param", "各端进程本地 Param 生效"),
)

_LOCAL_ONLY_KEYS = frozenset(
    {
        "logenabled",
        "log_affected",
        "log_effects",
        "log_untracked",
        "debug_console",
        "dump",
        "promptstyle",
        "fallbacknotificationtextid",
        "fallbackmodaltextid",
        "cameoquote",
        "bossname",
        "promptnoncombat",
        "promptcombat",
        "promptpursuit",
        "promptcooldownms",
        "promptpriority",
        "promptdurationms",
        "showprompt",
        "cameorewardmessage",
        "hudrows",
        "dismissallkey",
        "suppressprompts",
    }
)

_SECRET_KEY_MARKERS = ("password", "secret", "token", "credential")


@dataclass(frozen=True)
class ErscSetting:
    key: str
    label: str
    value: str | None
    unit: str = ""
    included_in_fingerprint: bool = True

    @property
    def display_value(self) -> str:
        return self.value if self.value is not None else "缺失"


@dataclass(frozen=True)
class ErscSnapshot:
    dll_path: Path
    settings_path: Path
    dll_exists: bool
    settings_exists: bool
    dll_sha256: str | None
    dll_version: str | None
    settings_sha256: str | None
    axes: tuple[ErscSetting, ...]
    world_rules: tuple[ErscSetting, ...]
    issues: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return (
            self.dll_exists
            and self.settings_exists
            and self.dll_sha256 is not None
            and all(item.value is not None for item in self.axes)
            and not any(issue.startswith("错误") for issue in self.issues)
        )

    def value_for(self, key: str) -> str | None:
        for setting in (*self.axes, *self.world_rules):
            if setting.key == key:
                return setting.value
        return None


@dataclass(frozen=True)
class CoopModulePolicy:
    plugin_id: str
    name: str
    version: str
    enabled: bool
    effective_enabled: bool
    capabilities: tuple[str, ...]
    strategy: str
    requires_matching: bool
    note: str


@dataclass(frozen=True)
class ExperienceCoopSnapshot:
    ersc: ErscSnapshot
    modules: tuple[CoopModulePolicy, ...]
    network_fingerprint: str
    fingerprint_sources: tuple[tuple[str, str], ...]
    warnings: tuple[str, ...]
    runtime_handshake: bool = False


def build_experience_coop_snapshot(
    environment: EnvironmentSnapshot,
    registry: PluginRegistry | None,
    *,
    cache: ArtifactCache | None = None,
) -> ExperienceCoopSnapshot:
    resolved_cache = cache if cache is not None else artifact_cache_for(environment)
    ersc = inspect_ersc(environment, registry, cache=resolved_cache)
    modules = _module_policies(registry)
    fingerprint, sources = _network_fingerprint(
        environment,
        registry,
        ersc,
        resolved_cache,
    )
    resolved_cache.flush()

    warnings: list[str] = []
    warnings.extend(ersc.issues)
    warnings.append(
        "当前版本没有运行时握手通道；网络兼容指纹仅用于双方人工核对，管理器不能强制拒绝不一致会话。"
    )
    if registry is None:
        warnings.append("插件清单未加载，联机策略与共享配置未进入指纹。")
    if any(
        policy.effective_enabled
        and "experience.coop.host-authoritative-spawn" in policy.capabilities
        for policy in modules
    ):
        warnings.append(
            "主机权威生成模块尚未完成真实双端实体同步验收；验收通过前客机不得把本地未同步状态视为共享实体。"
        )
    if not any(
        policy.effective_enabled and policy.requires_matching for policy in modules
    ):
        warnings.append("当前没有生效的共享世界模块；指纹只覆盖环境与基础能力。")
    return ExperienceCoopSnapshot(
        ersc=ersc,
        modules=modules,
        network_fingerprint=fingerprint,
        fingerprint_sources=tuple(sources),
        warnings=tuple(warnings),
    )


def inspect_ersc(
    environment: EnvironmentSnapshot,
    registry: PluginRegistry | None,
    *,
    cache: ArtifactCache,
) -> ErscSnapshot:
    directory = environment.path("game_dir") / ERSC_DIRECTORY
    dll_path = directory / ERSC_DLL_NAME
    settings_path = directory / ERSC_SETTINGS_NAME
    issues: list[str] = []

    dll_exists = dll_path.is_file()
    settings_exists = settings_path.is_file()
    dll_sha256: str | None = None
    dll_version: str | None = None
    settings_sha256: str | None = None

    if dll_exists:
        try:
            dll_sha256 = cache.sha256(dll_path)
        except OSError as exc:
            issues.append(f"错误：无法读取 ERSC DLL 哈希：{exc}")
        dll_version = _pe_file_version(dll_path)
    else:
        issues.append(f"错误：未找到 ERSC DLL：{dll_path}")

    seamless_plugin = registry.by_pack_id(ERSC_PACK_ID) if registry is not None else None
    if dll_version is None and seamless_plugin is not None:
        dll_version = seamless_plugin.version

    if settings_exists:
        try:
            settings_bytes = settings_path.read_bytes()
            settings_sha256 = hashlib.sha256(settings_bytes).hexdigest()
            settings_text = _decode_text(settings_bytes)
        except OSError as exc:
            settings_text = None
            issues.append(f"错误：无法读取 ERSC 设置：{exc}")
    else:
        settings_text = None
        issues.append(f"错误：未找到 ERSC 设置：{settings_path}")

    entries = parse_ini_entries(settings_text) if settings_text is not None else ()
    axes = tuple(
        _inspect_ersc_setting(entries, "SCALING", key, label, unit, numeric=True, issues=issues)
        for key, label, unit in _ERSC_AXES
    )
    world_rules = tuple(
        _inspect_ersc_setting(
            entries,
            "GAMEPLAY" if key != "save_file_extension" else "SAVE",
            key,
            label,
            unit,
            numeric=False,
            issues=issues,
        )
        for key, label, unit in _ERSC_FLAGS
    )

    return ErscSnapshot(
        dll_path=dll_path,
        settings_path=settings_path,
        dll_exists=dll_exists,
        settings_exists=settings_exists,
        dll_sha256=dll_sha256,
        dll_version=dll_version,
        settings_sha256=settings_sha256,
        axes=axes,
        world_rules=world_rules,
        issues=tuple(dict.fromkeys(issues)),
    )


def _inspect_ersc_setting(
    entries: tuple[IniEntry, ...],
    section: str,
    key: str,
    label: str,
    unit: str,
    *,
    numeric: bool,
    issues: list[str],
) -> ErscSetting:
    entry = _find_entry(entries, section, key)
    if entry is None:
        issues.append(f"警告：ERSC 缺少 {section}.{key}")
        return ErscSetting(key=key, label=label, value=None, unit=unit)
    value = _normalize_ersc_value(key, entry.value)
    if numeric and _parse_number(value) is None:
        issues.append(f"错误：ERSC {key} 不是数值：{entry.value}")
        return ErscSetting(key=key, label=label, value=entry.value.strip(), unit=unit)
    if key in {"allow_invaders", "death_debuffs", "allow_summons"}:
        parsed = _parse_boolean(value)
        if parsed is None:
            issues.append(f"错误：ERSC {key} 不是 0/1：{entry.value}")
        else:
            value = "1" if parsed else "0"
    return ErscSetting(key=key, label=label, value=value, unit=unit)


def _find_entry(entries: tuple[IniEntry, ...], section: str, key: str) -> IniEntry | None:
    section_folded = section.casefold()
    key_folded = key.casefold()
    for entry in reversed(entries):
        if (
            entry.section.casefold() == section_folded
            and entry.key.casefold() == key_folded
        ):
            return entry
    return None


def _normalize_ersc_value(key: str, value: str) -> str:
    stripped = value.strip()
    if key in {"allow_invaders", "death_debuffs", "allow_summons"}:
        parsed = _parse_boolean(stripped)
        if parsed is not None:
            return "1" if parsed else "0"
    if key in {item[0] for item in _ERSC_AXES}:
        parsed_number = _parse_number(stripped)
        if parsed_number is not None:
            return f"{parsed_number:g}"
    if key == "save_file_extension":
        return stripped.casefold().lstrip(".")
    return stripped


def _parse_number(value: str) -> float | None:
    try:
        number = float(value)
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    return number


def _parse_boolean(value: str) -> bool | None:
    normalized = value.strip().casefold()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return None


def _module_policies(registry: PluginRegistry | None) -> tuple[CoopModulePolicy, ...]:
    if registry is None:
        return ()
    modules: list[CoopModulePolicy] = []
    for descriptor in sorted(registry.plugins, key=lambda item: item.pack_id.casefold()):
        if descriptor.series != "experience":
            continue
        capabilities = tuple(sorted(set(descriptor.capabilities)))
        labels = [label for capability, label in _CAPABILITY_LABELS if capability in capabilities]
        requires_matching = bool(_SHARED_COOP_CAPABILITIES.intersection(capabilities))
        if labels:
            strategy = "；".join(labels)
        elif capabilities:
            strategy = "仅基础能力"
        else:
            strategy = "未声明联机能力"
        if requires_matching:
            note = "共享世界结果必须使用一致版本、ABI 与共享配置"
        elif capabilities:
            note = "本机生效；仍建议保持同一版本和原始资源一致"
        else:
            note = "未声明 1.04 联机策略"
        modules.append(
            CoopModulePolicy(
                plugin_id=descriptor.plugin_id or descriptor.pack_id,
                name=descriptor.name,
                version=descriptor.version,
                enabled=descriptor.enabled,
                effective_enabled=descriptor.effective_enabled,
                capabilities=capabilities,
                strategy=strategy,
                requires_matching=requires_matching,
                note=note,
            )
        )
    return tuple(modules)


def _network_fingerprint(
    environment: EnvironmentSnapshot,
    registry: PluginRegistry | None,
    ersc: ErscSnapshot,
    cache: ArtifactCache,
) -> tuple[str, list[tuple[str, str]]]:
    game_exe = environment.path("game_exe")
    game_version = _pe_file_version(game_exe) if game_exe.is_file() else None
    game_component: dict[str, Any] = {
        "version": game_version or "unknown",
        "available": game_exe.is_file(),
    }
    if game_version is None and game_exe.is_file():
        try:
            game_component["exe_sha256"] = cache.sha256(game_exe)
        except OSError:
            game_component["exe_sha256"] = "unreadable"

    ersc_component = {
        "dll_version": ersc.dll_version or "unknown",
        "dll_sha256": ersc.dll_sha256,
        "settings": {
            item.key: item.value
            for item in (*ersc.axes, *ersc.world_rules)
            if item.included_in_fingerprint
        },
    }

    experience_modules: list[dict[str, Any]] = []
    for descriptor in _active_experience_modules(registry):
        experience_modules.append(
            {
                "id": descriptor.plugin_id or descriptor.pack_id,
                "version": descriptor.version,
                "abi_version": descriptor.abi_version,
                "capabilities": sorted(set(descriptor.capabilities)),
                "runtime_sha256": descriptor.runtime_sha256,
                "manifest_sha256": descriptor.manifest_sha256,
                "configs": _shared_config_payload(descriptor),
            }
        )
    experience_modules.sort(key=lambda item: str(item["id"]))

    document = {
        "schema": "experience-network-fingerprint-v1",
        "game": game_component,
        "ersc": ersc_component,
        "experience": experience_modules,
    }
    encoded = json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    sources = [
        ("游戏", str(game_component["version"])),
        ("ERSC", ersc.dll_version or "unknown"),
        ("ERSC 哈希", (ersc.dll_sha256 or "缺失")[:16]),
        ("体验模块", str(len(experience_modules))),
        ("ERSC 六轴", "已纳入" if all(item.value is not None for item in ersc.axes) else "不完整"),
    ]
    return digest, sources


def _active_experience_modules(registry: PluginRegistry | None) -> list[PluginDescriptor]:
    if registry is None:
        return []
    return [
        descriptor
        for descriptor in registry.plugins
        if descriptor.series == "experience" and descriptor.effective_enabled
    ]


def _shared_config_payload(descriptor: PluginDescriptor) -> list[dict[str, Any]]:
    if not _SHARED_COOP_CAPABILITIES.intersection(descriptor.capabilities):
        return []
    payloads: list[dict[str, Any]] = []
    for config in sorted(descriptor.config_files, key=lambda item: item.id.casefold()):
        if not config.exists:
            payloads.append({"id": config.id, "missing": True})
            continue
        try:
            text = _read_text(config.location)
        except (OSError, UnicodeError):
            payloads.append({"id": config.id, "unreadable": True})
            continue
        entries: list[list[str]] = []
        for entry in parse_ini_entries(text):
            if not _include_config_entry(entry):
                continue
            key = f"{entry.section.casefold()}.{entry.key.casefold()}"
            match = config.schema.match(entry) if config.schema is not None else None
            value = (
                _normalize_config_value(match.spec.kind, entry.value)
                if match is not None
                else entry.value.strip()
            )
            entries.append([key, value])
        entries.sort()
        payloads.append({"id": config.id, "entries": entries})
    return payloads


def _include_config_entry(entry: IniEntry) -> bool:
    key = entry.key.strip().casefold()
    if key in _LOCAL_ONLY_KEYS:
        return False
    return not any(marker in key for marker in _SECRET_KEY_MARKERS)


def _normalize_config_value(kind: str, value: str) -> str:
    stripped = value.strip()
    if kind == "bool":
        parsed = _parse_boolean(stripped)
        if parsed is not None:
            return "true" if parsed else "false"
    if kind in {"int", "float"}:
        number = _parse_number(stripped)
        if number is not None:
            return f"{number:g}"
    return stripped


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeError:
            continue
    return data.decode("cp1252", errors="replace")


def _read_text(path: Path) -> str:
    return _decode_text(path.read_bytes())


def _pe_file_version(path: Path) -> str | None:
    if os.name != "nt" or not path.is_file():
        return None
    try:
        from ctypes import wintypes

        class VsFixedFileInfo(ctypes.Structure):
            _fields_ = [
                ("dwSignature", wintypes.DWORD),
                ("dwStrucVersion", wintypes.DWORD),
                ("dwFileVersionMS", wintypes.DWORD),
                ("dwFileVersionLS", wintypes.DWORD),
                ("dwProductVersionMS", wintypes.DWORD),
                ("dwProductVersionLS", wintypes.DWORD),
                ("dwFileFlagsMask", wintypes.DWORD),
                ("dwFileFlags", wintypes.DWORD),
                ("dwFileOS", wintypes.DWORD),
                ("dwFileType", wintypes.DWORD),
                ("dwFileSubtype", wintypes.DWORD),
                ("dwFileDateMS", wintypes.DWORD),
                ("dwFileDateLS", wintypes.DWORD),
            ]

        version = ctypes.WinDLL("version")
        get_size = version.GetFileVersionInfoSizeW
        get_size.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        get_size.restype = wintypes.DWORD
        get_info = version.GetFileVersionInfoW
        get_info.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        get_info.restype = wintypes.BOOL
        query = version.VerQueryValueW
        query.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.UINT),
        ]
        query.restype = wintypes.BOOL

        ignored_handle = wintypes.DWORD()
        size = get_size(str(path), ctypes.byref(ignored_handle))
        if not size:
            return None
        buffer = ctypes.create_string_buffer(size)
        if not get_info(str(path), 0, size, buffer):
            return None
        pointer = ctypes.c_void_p()
        length = wintypes.UINT()
        if not query(buffer, "\\", ctypes.byref(pointer), ctypes.byref(length)):
            return None
        if not pointer.value or length.value < ctypes.sizeof(VsFixedFileInfo):
            return None
        info = ctypes.cast(
            pointer,
            ctypes.POINTER(VsFixedFileInfo),
        ).contents
        if info.dwSignature != 0xFEEF04BD:
            return None
        file_parts = (
            (info.dwFileVersionMS >> 16) & 0xFFFF,
            info.dwFileVersionMS & 0xFFFF,
            (info.dwFileVersionLS >> 16) & 0xFFFF,
            info.dwFileVersionLS & 0xFFFF,
        )
        product_parts = (
            (info.dwProductVersionMS >> 16) & 0xFFFF,
            info.dwProductVersionMS & 0xFFFF,
            (info.dwProductVersionLS >> 16) & 0xFFFF,
            info.dwProductVersionLS & 0xFFFF,
        )
        if any(file_parts):
            return ".".join(str(part) for part in file_parts)
        return ".".join(str(part) for part in product_parts)
    except (AttributeError, OSError, ValueError):
        return None
