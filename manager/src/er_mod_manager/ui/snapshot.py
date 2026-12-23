from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_mod_manager.adapters.me3 import Me3Profile, scan_profile_dirs
from er_mod_manager.protocols import ProtocolError
from er_mod_manager.services.environment import (
    EnvironmentSnapshot,
    SettingsError,
    load_environment,
)
from er_mod_manager.services.experience_coop import (
    ExperienceCoopSnapshot,
    build_experience_coop_snapshot,
)
from er_mod_manager.services.installer import (
    PackDeletionResult,
    PackInstallError,
    delete_disabled_pack,
    load_pack_ledger,
    set_pack_enabled,
)
from er_mod_manager.services.launch_entries import (
    LaunchEntrySnapshot,
    scan_launch_entries,
)
from er_mod_manager.services.managed_storage import (
    StorageDeleteResult,
    StorageInventory,
    delete_managed_storage_item,
    scan_managed_storage,
)
from er_mod_manager.services.plugins import PluginRegistry, build_plugin_registry


@dataclass(frozen=True)
class WindowSnapshot:
    """Immutable data loaded off the UI thread before a window update."""

    config_path: Path
    environment: EnvironmentSnapshot | None = None
    profiles: tuple[Me3Profile, ...] = ()
    pack_ledger: dict[str, Any] | None = None
    plugin_registry: PluginRegistry | None = None
    coop_snapshot: ExperienceCoopSnapshot | None = None
    launch_entries: LaunchEntrySnapshot | None = None
    storage_inventory: StorageInventory | None = None
    fatal_error: str | None = None
    ledger_error: str | None = None
    plugin_error: str | None = None
    coop_error: str | None = None
    launch_error: str | None = None
    storage_error: str | None = None


def load_window_snapshot(config_path: Path) -> WindowSnapshot:
    config_path = Path(config_path).resolve()
    try:
        environment = load_environment(config_path)
    except ProtocolError as exc:
        return WindowSnapshot(config_path=config_path, fatal_error=str(exc))
    except SettingsError as exc:
        return WindowSnapshot(
            config_path=config_path,
            fatal_error="；".join(exc.errors[:4]),
        )

    ledger_error: str | None = None
    pack_ledger: dict[str, Any] | None = None
    try:
        pack_ledger = load_pack_ledger(environment)
    except PackInstallError as exc:
        ledger_error = str(exc)

    plugin_registry: PluginRegistry | None = None
    plugin_error: str | None = None
    if pack_ledger is not None:
        try:
            plugin_registry = build_plugin_registry(environment, pack_ledger)
        except (OSError, ValueError) as exc:
            plugin_error = str(exc)

    coop_snapshot: ExperienceCoopSnapshot | None = None
    coop_error: str | None = None
    try:
        coop_snapshot = build_experience_coop_snapshot(
            environment,
            plugin_registry,
        )
    except (OSError, ValueError) as exc:
        coop_error = str(exc)

    launch_entries: LaunchEntrySnapshot | None = None
    launch_error: str | None = None
    try:
        launch_entries = scan_launch_entries(environment)
        launch_error = launch_entries.error
    except (OSError, ValueError) as exc:
        launch_error = str(exc)

    storage_inventory: StorageInventory | None = None
    storage_error: str | None = None
    try:
        storage_inventory = scan_managed_storage(environment, pack_ledger)
    except (OSError, ValueError) as exc:
        storage_error = str(exc)

    profiles_path = environment.status("me3_profiles_dir").path
    generated_path = environment.status("generated_profiles_dir").path
    profiles = scan_profile_dirs((profiles_path, generated_path))
    return WindowSnapshot(
        config_path=config_path,
        environment=environment,
        profiles=profiles,
        pack_ledger=pack_ledger,
        plugin_registry=plugin_registry,
        coop_snapshot=coop_snapshot,
        launch_entries=launch_entries,
        storage_inventory=storage_inventory,
        ledger_error=ledger_error,
        plugin_error=plugin_error,
        coop_error=coop_error,
        launch_error=launch_error,
        storage_error=storage_error,
    )


def toggle_pack_and_snapshot(
    config_path: Path,
    environment: EnvironmentSnapshot,
    pack_id: str,
    enabled: bool,
    process_checker,
) -> WindowSnapshot:
    """Apply a pack toggle and return the resulting snapshot without touching widgets."""

    set_pack_enabled(
        environment,
        pack_id,
        enabled,
        process_checker=process_checker,
    )
    return load_window_snapshot(config_path)


def delete_pack_and_snapshot(
    config_path: Path,
    environment: EnvironmentSnapshot,
    pack_id: str,
    process_checker,
) -> tuple[WindowSnapshot, PackDeletionResult]:
    """Delete a disabled pack and return the refreshed UI snapshot."""

    result = delete_disabled_pack(
        environment,
        pack_id,
        process_checker=process_checker,
    )
    return load_window_snapshot(config_path), result


def delete_storage_and_snapshot(
    config_path: Path,
    environment: EnvironmentSnapshot,
    item_id: str,
    process_checker,
) -> tuple[WindowSnapshot, StorageDeleteResult]:
    """Delete one unreferenced archive or backup and refresh the window snapshot."""

    result = delete_managed_storage_item(
        environment,
        item_id,
        process_checker=process_checker,
    )
    return load_window_snapshot(config_path), result
