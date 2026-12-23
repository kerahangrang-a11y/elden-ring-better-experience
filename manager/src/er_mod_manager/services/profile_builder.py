from __future__ import annotations

import hashlib
import os
import tomllib
from pathlib import Path
from typing import Any

import tomli_w

from er_mod_manager.services.environment import EnvironmentSnapshot


class ProfileBuildError(ValueError):
    """Raised when the base profile or installed pack natives cannot be composed."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative_posix(target: Path, start_dir: Path) -> str:
    return Path(os.path.relpath(target.resolve(), start_dir.resolve())).as_posix()


def _rewrite_entries(
    raw_items: Any,
    base_dir: Path,
    output_dir: Path,
) -> list[dict[str, Any]]:
    if not isinstance(raw_items, list):
        raise ProfileBuildError("base profile 中的 package/natives 必须是数组表")

    rewritten: list[dict[str, Any]] = []
    for index, raw_item in enumerate(raw_items):
        if not isinstance(raw_item, dict):
            raise ProfileBuildError(f"base profile 条目 {index} 不是表对象")
        entry = dict(raw_item)
        raw_path = entry.get("path")
        if isinstance(raw_path, str) and raw_path:
            resolved = (base_dir / raw_path).resolve(strict=False)
            entry["path"] = _relative_posix(resolved, output_dir)
        rewritten.append(entry)
    return rewritten


def render_managed_profile(
    base_profile_path: Path,
    game_dir: Path,
    packs: list[dict[str, Any]],
    output_profile_dir: Path,
    *,
    require_existing: bool = True,
    effective_pack_ids: set[str] | None = None,
    pack_order: list[str] | tuple[str, ...] | None = None,
) -> str:
    base_profile_path = Path(base_profile_path).resolve()
    game_dir = Path(game_dir).resolve()
    output_profile_dir = Path(output_profile_dir).resolve()
    try:
        base = tomllib.loads(base_profile_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise ProfileBuildError(f"无法读取 base profile：{exc}") from exc

    profile: dict[str, Any] = {}
    for key, value in base.items():
        if key not in ("package", "natives"):
            profile[key] = value

    packages = _rewrite_entries(
        base.get("package", []),
        base_profile_path.parent,
        output_profile_dir,
    )
    package_id_owner: dict[str, str] = {
        str(entry["id"]): str((output_profile_dir / entry["path"]).resolve(strict=False)).casefold()
        for entry in packages
        if isinstance(entry.get("id"), str) and entry.get("id")
    }
    package_path_owner: dict[str, str] = {
        str((output_profile_dir / entry["path"]).resolve(strict=False)).casefold(): str(
            entry.get("id", entry.get("path", "unknown"))
        )
        for entry in packages
        if entry.get("path")
    }
    ordered_packs = list(packs)
    if pack_order is not None:
        order_index = {pack_id: index for index, pack_id in enumerate(pack_order)}
        ordered_packs.sort(
            key=lambda pack: order_index.get(str(pack.get("id", "")), len(order_index))
        )

    for pack in ordered_packs:
        if pack.get("enabled", True) is False:
            continue
        if effective_pack_ids is not None and str(pack.get("id", "")) not in effective_pack_ids:
            continue
        pack_id = str(pack.get("id", "unknown"))
        for package in pack.get("packages", []):
            package_id = package.get("id") if isinstance(package, dict) else None
            raw_path = package.get("path") if isinstance(package, dict) else None
            if not isinstance(package_id, str) or not package_id:
                raise ProfileBuildError(f"{pack_id} 的 package 缺少 id")
            if not isinstance(raw_path, str) or not raw_path:
                raise ProfileBuildError(f"{pack_id} 的 package 缺少 path")
            resolved = (game_dir / raw_path).resolve(strict=False)
            if require_existing and not resolved.is_dir():
                raise ProfileBuildError(f"资源包目录不存在：{resolved}")
            path_key = str(resolved).casefold()
            if package_id in package_id_owner:
                if package_id_owner[package_id] == path_key:
                    continue
                raise ProfileBuildError(f"重复的 package id：{package_id}")
            if path_key in package_path_owner:
                raise ProfileBuildError(
                    f"资源包路径重复：{resolved}（{package_path_owner[path_key]} 与 {pack_id}）"
                )
            packages.append(
                {
                    "id": package_id,
                    "path": _relative_posix(resolved, output_profile_dir),
                }
            )
            package_id_owner[package_id] = path_key
            package_path_owner[path_key] = package_id

    profile["package"] = packages
    base_natives = _rewrite_entries(
        base.get("natives", []),
        base_profile_path.parent,
        output_profile_dir,
    )
    suppressed_base_native_keys = {
        str((game_dir / native["path"]).resolve(strict=False)).casefold()
        for pack in packs
        if pack.get("enabled", True) is False
        for native in pack.get("natives", [])
        if isinstance(native, dict) and isinstance(native.get("path"), str)
    }
    natives = [
        entry
        for entry in base_natives
        if str((output_profile_dir / entry["path"]).resolve(strict=False)).casefold()
        not in suppressed_base_native_keys
    ]

    seen_native_paths = {
        str((output_profile_dir / entry["path"]).resolve(strict=False)).casefold()
        for entry in natives
        if isinstance(entry, dict) and entry.get("path")
    }
    seen_enabled_pack_owners: dict[str, str] = {}
    for pack in ordered_packs:
        if pack.get("enabled", True) is False:
            continue
        if effective_pack_ids is not None and str(pack.get("id", "")) not in effective_pack_ids:
            continue
        for native in pack.get("natives", []):
            raw_path = native.get("path")
            if not isinstance(raw_path, str) or not raw_path:
                raise ProfileBuildError(f"{pack.get('id', 'unknown')} 的 native 缺少 path")
            resolved = (game_dir / raw_path).resolve(strict=False)
            key = str(resolved).casefold()
            pack_id = str(pack.get("id", "unknown"))
            previous_owner = seen_enabled_pack_owners.get(key)
            if previous_owner is not None:
                raise ProfileBuildError(
                    f"重复激活 DLL：{resolved}（{previous_owner} 与 {pack_id}）"
                )
            seen_enabled_pack_owners[key] = pack_id

            # Base profiles already carry core natives such as Seamless Co-op.
            # Keep one entry while still allowing a disabled pack to suppress it.
            if key in seen_native_paths:
                continue
            if require_existing and not resolved.exists():
                raise ProfileBuildError(f"待激活 DLL 不存在：{resolved}")
            relative_path = _relative_posix(resolved, output_profile_dir)

            entry: dict[str, Any] = {
                "path": relative_path,
                "optional": bool(native.get("optional", True)),
            }
            delay_ms = native.get("delay_ms")
            initializer_function = native.get("initializer_function")
            if delay_ms is not None and initializer_function:
                raise ProfileBuildError(f"{pack_id} 的 native 不能同时设置延迟和初始化函数")
            if isinstance(delay_ms, int) and not isinstance(delay_ms, bool):
                entry["initializer"] = {"delay": {"ms": delay_ms}}
            elif isinstance(initializer_function, str) and initializer_function.strip():
                entry["initializer"] = {"function": initializer_function.strip()}
            if native.get("load_early") is True:
                entry["load_early"] = True
            natives.append(entry)
            seen_native_paths.add(key)

    profile["natives"] = natives
    header = "# Generated by ER Mod Manager. Manual edits will be overwritten.\n\n"
    return header + tomli_w.dumps(profile)


def write_managed_profile(
    environment: EnvironmentSnapshot,
    base_profile_name: str,
    packs: list[dict[str, Any]],
    *,
    effective_pack_ids: set[str] | None = None,
    pack_order: list[str] | tuple[str, ...] | None = None,
) -> tuple[Path, str]:
    base_profile = environment.path("me3_profiles_dir") / base_profile_name
    if not base_profile.is_file():
        raise ProfileBuildError(f"base profile 不存在：{base_profile}")

    output_dir = environment.path("generated_profiles_dir")
    text = render_managed_profile(
        base_profile,
        environment.path("game_dir"),
        packs,
        output_dir,
        require_existing=True,
        effective_pack_ids=effective_pack_ids,
        pack_order=pack_order,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{base_profile.stem}-managed.me3"
    temp_path = output_path.with_name(f"{output_path.name}.tmp")
    temp_path.write_text(text, encoding="utf-8", newline="\n")
    temp_path.replace(output_path)
    return output_path, file_sha256(output_path)
