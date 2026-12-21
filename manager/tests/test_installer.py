from __future__ import annotations

import codecs
import hashlib
import json
import tomllib
import zipfile
from pathlib import Path

import pytest

import er_mod_manager.services.installer as installer_module
from er_mod_manager.adapters.me3 import load_me3_profile
from er_mod_manager.protocols import ProtocolKind, load_document, validate_data
from er_mod_manager.services.environment import load_environment
from er_mod_manager.services.installer import (
    PackDependencyError,
    PackInstallError,
    build_install_plan,
    delete_disabled_pack,
    install_pack,
    load_pack_ledger,
    set_pack_enabled,
)
from er_mod_manager.services.pack_files import (
    list_pack_files,
    read_pack_text_file,
    restore_pack_file_original,
    save_pack_text_file,
)
from er_mod_manager.services.profile_builder import file_sha256


def _write_zip(path: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)


def _make_environment(tmp_path: Path):
    game_dir = tmp_path / "Game"
    me3_dir = game_dir / "me3"
    mod_dir = game_dir / "mod"
    save_dir = tmp_path / "Saves"
    me3_dir.mkdir(parents=True)
    (mod_dir / "dll").mkdir(parents=True)
    (mod_dir / "menu").mkdir(parents=True)
    save_dir.mkdir()
    (game_dir / "eldenring.exe").write_bytes(b"exe")
    (me3_dir / "me3.exe").write_bytes(b"me3")
    (mod_dir / "dll" / "Base.dll").write_bytes(b"base")
    (me3_dir / "convergence.me3").write_text(
        """
profileVersion = "v1"
savefile = "ER0000.cnv"

[[supports]]
game = "eldenring"

[[package]]
id = "base-pack"
path = "./../mod"

[[natives]]
path = "./../mod/dll/Base.dll"
optional = true
""".strip(),
        encoding="utf-8",
    )
    (me3_dir / "convergence - seamless.me3").write_text(
        """
profileVersion = "v1"

[[supports]]
game = "eldenring"

[[package]]
id = "base-pack"
path = "./../mod"

[[natives]]
path = "./../SeamlessCoop/ersc.dll"

[[natives]]
path = "./../mod/dll/Base.dll"
optional = true
""".strip(),
        encoding="utf-8",
    )

    root = tmp_path.as_posix()
    config_path = tmp_path / "manager.toml"
    config_path.write_text(
        f"""
schema_version = 1

[paths]
workspace_dir = "{root}"
game_dir = "{game_dir.as_posix()}"
game_exe = "{(game_dir / "eldenring.exe").as_posix()}"
me3_exe = "{(me3_dir / "me3.exe").as_posix()}"
me3_profiles_dir = "{me3_dir.as_posix()}"
mod_library_dir = "{(tmp_path / "library").as_posix()}"
runtime_dir = "{(tmp_path / "runtime").as_posix()}"
generated_profiles_dir = "{(tmp_path / "runtime" / "generated").as_posix()}"
logs_dir = "{(tmp_path / "logs").as_posix()}"
save_source_dir = "{save_dir.as_posix()}"
save_backup_dir = "{(tmp_path / "backups").as_posix()}"

[launch]
offline_only = true
snapshot_before_launch = true
snapshot_after_clean_exit = true

[retention]
auto_snapshots_keep = 20
manual_snapshots_keep = 0
never_delete_crash_preserved = true

[git]
enabled = true
manual_commit_only = true
""".strip(),
        encoding="utf-8",
    )
    return load_environment(config_path)


def test_plan_only_maps_mod_payload_under_archive_wrapper(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "pack.zip"
    _write_zip(
        archive,
        {
            "wrapper/config_eldenring.toml": b"ignored",
            "wrapper/使用说明.txt": b"ignored",
            "wrapper/mod/dll/RadialMenu.dll": b"dll",
            "wrapper/mod/menu/01_000_fe.gfx": b"gfx",
            "wrapper/mod/dll/RadialMenu.ini": b"ini",
        },
    )

    plan = build_install_plan(
        environment,
        archive,
        pack_id="test-radialmenu",
        name="测试轮盘",
        version="1.4.1",
        native_paths=["mod/dll/RadialMenu.dll"],
        delay_ms=15000,
    )

    assert [item.relative_path for item in plan.files] == [
        "mod/dll/RadialMenu.dll",
        "mod/dll/RadialMenu.ini",
        "mod/menu/01_000_fe.gfx",
    ]
    assert plan.natives[0].path == "mod/dll/RadialMenu.dll"
    assert plan.natives[0].delay_ms == 15000
    assert not (environment.path("game_dir") / "mod/dll/RadialMenu.dll").exists()


def test_install_applies_payload_backup_ledger_and_profile(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "radialmenu.zip"
    _write_zip(
        archive,
        {
            "RadialMenu/config_eldenring.toml": b"ignored",
            "RadialMenu/mod/dll/RadialMenu.dll": b"new-dll",
            "RadialMenu/mod/menu/01_000_fe.gfx": b"new-gfx",
        },
    )
    gfx_path = environment.path("game_dir") / "mod/menu/01_000_fe.gfx"
    gfx_path.write_bytes(b"old-gfx")

    result = install_pack(
        environment,
        archive,
        pack_id="test-radialmenu",
        name="测试轮盘",
        version="1.4.1",
        native_paths=["mod/dll/RadialMenu.dll"],
        delay_ms=15000,
        process_checker=lambda: (),
    )

    assert (environment.path("game_dir") / "mod/dll/RadialMenu.dll").read_bytes() == b"new-dll"
    assert gfx_path.read_bytes() == b"new-gfx"
    assert result.backup_run_dir is not None
    backup = result.backup_run_dir / "mod/menu/01_000_fe.gfx"
    assert backup.read_bytes() == b"old-gfx"

    ledger = load_document(result.ledger_path)
    assert validate_data(ledger, ProtocolKind.INSTALL_LEDGER) == []
    assert ledger["packs"][0]["id"] == "test-radialmenu"
    gfx_record = next(
        item for item in ledger["packs"][0]["files"] if item["path"] == "mod/menu/01_000_fe.gfx"
    )
    assert gfx_record["action"] == "replaced"
    assert gfx_record["backup"].endswith("mod/menu/01_000_fe.gfx")
    assert ledger["generated_profile"]["sha256"] == file_sha256(result.generated_profile_path)

    profile = load_me3_profile(result.generated_profile_path)
    assert profile.valid
    assert [entry.identifier for entry in profile.natives] == ["Base", "RadialMenu"]
    raw_profile = tomllib.loads(result.generated_profile_path.read_text(encoding="utf-8"))
    assert raw_profile["natives"][1]["initializer"]["delay"]["ms"] == 15000
    profile_dir = result.generated_profile_path.parent
    package_path = Path(raw_profile["package"][0]["path"])
    native_path = Path(raw_profile["natives"][1]["path"])
    assert not package_path.is_absolute()
    assert not native_path.is_absolute()
    assert (profile_dir / package_path).resolve() == (
        environment.path("game_dir") / "mod"
    ).resolve()
    assert (profile_dir / native_path).resolve() == (
        environment.path("game_dir") / "mod/dll/RadialMenu.dll"
    ).resolve()

    with pytest.raises(PackInstallError, match="已存在"):
        install_pack(
            environment,
            archive,
            pack_id="test-radialmenu",
            name="测试轮盘",
            version="1.4.1",
            process_checker=lambda: (),
        )

    upgraded_archive = tmp_path / "radialmenu-v2.zip"
    _write_zip(
        upgraded_archive,
        {
            "RadialMenu/mod/dll/RadialMenu.dll": b"v2-dll",
            "RadialMenu/mod/menu/01_000_fe.gfx": b"v2-gfx",
        },
    )
    upgraded = install_pack(
        environment,
        upgraded_archive,
        pack_id="test-radialmenu",
        name="测试轮盘",
        version="1.5.0",
        native_paths=["mod/dll/RadialMenu.dll"],
        replace=True,
        process_checker=lambda: (),
    )
    upgraded_ledger = load_document(upgraded.ledger_path)
    assert validate_data(upgraded_ledger, ProtocolKind.INSTALL_LEDGER) == []
    assert [pack["id"] for pack in upgraded_ledger["packs"]] == ["test-radialmenu"]
    assert upgraded_ledger["packs"][0]["version"] == "1.5.0"
    assert (environment.path("game_dir") / "mod/dll/RadialMenu.dll").read_bytes() == b"v2-dll"
    assert upgraded.backup_run_dir is not None
    assert (upgraded.backup_run_dir / "mod/dll/RadialMenu.dll").read_bytes() == b"new-dll"
    upgraded_files = {
        item["path"]: item for item in upgraded_ledger["packs"][0]["files"]
    }
    original_gfx = next(
        item for item in ledger["packs"][0]["files"] if item["path"] == "mod/menu/01_000_fe.gfx"
    )
    assert upgraded_files["mod/dll/RadialMenu.dll"]["action"] == "created"
    assert upgraded_files["mod/menu/01_000_fe.gfx"]["action"] == "replaced"
    assert upgraded_files["mod/menu/01_000_fe.gfx"]["backup"] == original_gfx["backup"]

    set_pack_enabled(
        environment,
        "test-radialmenu",
        False,
        process_checker=lambda: (),
    )
    game_dir = environment.path("game_dir")
    assert not (game_dir / "mod/dll/RadialMenu.dll").exists()
    assert (game_dir / "mod/menu/01_000_fe.gfx").read_bytes() == b"old-gfx"
    hidden_root = environment.path("runtime_dir") / "disabled-packs/test-radialmenu"
    assert (hidden_root / "mod/dll/RadialMenu.dll").read_bytes() == b"v2-dll"
    assert (hidden_root / "mod/menu/01_000_fe.gfx").read_bytes() == b"v2-gfx"

    set_pack_enabled(
        environment,
        "test-radialmenu",
        True,
        process_checker=lambda: (),
    )
    assert (game_dir / "mod/dll/RadialMenu.dll").read_bytes() == b"v2-dll"
    assert (game_dir / "mod/menu/01_000_fe.gfx").read_bytes() == b"v2-gfx"


def test_replace_prunes_removed_files_from_enabled_pack(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    game_dir = environment.path("game_dir")
    base_script = game_dir / "mod/scripts/base.hks"
    base_script.parent.mkdir(parents=True)
    base_script.write_bytes(b"base-script")
    v1_archive = tmp_path / "prune-v1.zip"
    _write_zip(
        v1_archive,
        {
            "pack/mod/dll/Prune.dll": b"dll-v1",
            "pack/mod/scripts/base.hks": b"override-v1",
            "pack/mod/scripts/obsolete.hks": b"obsolete",
        },
    )
    install_pack(
        environment,
        v1_archive,
        pack_id="test-prune",
        name="清理测试",
        version="1.0.0",
        native_paths=["mod/dll/Prune.dll"],
        process_checker=lambda: (),
    )

    v2_archive = tmp_path / "prune-v2.zip"
    _write_zip(
        v2_archive,
        {
            "pack/mod/config/new.ini": b"new-config",
            "pack/mod/dll/Prune.dll": b"dll-v2",
        },
    )
    upgraded = install_pack(
        environment,
        v2_archive,
        pack_id="test-prune",
        name="清理测试",
        version="1.1.0",
        native_paths=["mod/dll/Prune.dll"],
        replace=True,
        process_checker=lambda: (),
    )

    ledger = load_document(upgraded.ledger_path)
    assert [item["path"] for item in ledger["packs"][0]["files"]] == [
        "mod/config/new.ini",
        "mod/dll/Prune.dll",
    ]
    assert not (game_dir / "mod/scripts/obsolete.hks").exists()
    assert base_script.read_bytes() == b"base-script"
    assert (game_dir / "mod/config/new.ini").read_bytes() == b"new-config"
    assert (game_dir / "mod/dll/Prune.dll").read_bytes() == b"dll-v2"
    assert upgraded.backup_run_dir is not None
    assert (upgraded.backup_run_dir / "mod/scripts/base.hks").read_bytes() == b"override-v1"
    assert (upgraded.backup_run_dir / "mod/scripts/obsolete.hks").read_bytes() == b"obsolete"


def test_replace_preserves_disabled_pack_state_and_hidden_files(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    game_dir = environment.path("game_dir")
    base_script = game_dir / "mod/scripts/base.hks"
    base_script.parent.mkdir(parents=True)
    base_script.write_bytes(b"base-script")
    v1_archive = tmp_path / "disabled-v1.zip"
    _write_zip(
        v1_archive,
        {
            "pack/mod/dll/Disabled.dll": b"dll-v1",
            "pack/mod/scripts/base.hks": b"override-v1",
            "pack/mod/scripts/obsolete.hks": b"obsolete",
        },
    )
    install_pack(
        environment,
        v1_archive,
        pack_id="test-disabled-upgrade",
        name="停用升级测试",
        version="1.0.0",
        native_paths=["mod/dll/Disabled.dll"],
        process_checker=lambda: (),
    )
    set_pack_enabled(
        environment,
        "test-disabled-upgrade",
        False,
        process_checker=lambda: (),
    )

    v2_archive = tmp_path / "disabled-v2.zip"
    _write_zip(
        v2_archive,
        {
            "pack/mod/config/new.ini": b"new-config",
            "pack/mod/dll/Disabled.dll": b"dll-v2",
        },
    )
    upgraded = install_pack(
        environment,
        v2_archive,
        pack_id="test-disabled-upgrade",
        name="停用升级测试",
        version="1.1.0",
        native_paths=["mod/dll/Disabled.dll"],
        replace=True,
        process_checker=lambda: (),
    )

    ledger = load_document(upgraded.ledger_path)
    pack = ledger["packs"][0]
    assert pack["version"] == "1.1.0"
    assert pack["enabled"] is False
    hidden_root = (
        environment.path("runtime_dir")
        / "disabled-packs/test-disabled-upgrade"
    )
    assert not (game_dir / "mod/dll/Disabled.dll").exists()
    assert not (game_dir / "mod/config/new.ini").exists()
    assert base_script.read_bytes() == b"base-script"
    assert (hidden_root / "mod/config/new.ini").read_bytes() == b"new-config"
    assert (hidden_root / "mod/dll/Disabled.dll").read_bytes() == b"dll-v2"
    assert not (hidden_root / "mod/scripts/base.hks").exists()
    assert not (hidden_root / "mod/scripts/obsolete.hks").exists()
    assert upgraded.backup_run_dir is not None

    set_pack_enabled(
        environment,
        "test-disabled-upgrade",
        True,
        process_checker=lambda: (),
    )
    assert (game_dir / "mod/config/new.ini").read_bytes() == b"new-config"
    assert (game_dir / "mod/dll/Disabled.dll").read_bytes() == b"dll-v2"
    assert base_script.read_bytes() == b"base-script"
    assert not (game_dir / "mod/scripts/obsolete.hks").exists()


def test_failed_replace_rolls_back_pruned_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = _make_environment(tmp_path)
    game_dir = environment.path("game_dir")
    base_script = game_dir / "mod/scripts/base.hks"
    base_script.parent.mkdir(parents=True)
    base_script.write_bytes(b"base-script")
    v1_archive = tmp_path / "rollback-v1.zip"
    _write_zip(
        v1_archive,
        {
            "pack/mod/dll/Rollback.dll": b"dll-v1",
            "pack/mod/scripts/base.hks": b"override-v1",
            "pack/mod/scripts/obsolete.hks": b"obsolete",
        },
    )
    install_pack(
        environment,
        v1_archive,
        pack_id="test-rollback-upgrade",
        name="回滚测试",
        version="1.0.0",
        native_paths=["mod/dll/Rollback.dll"],
        process_checker=lambda: (),
    )

    v2_archive = tmp_path / "rollback-v2.zip"
    _write_zip(
        v2_archive,
        {
            "pack/mod/config/new.ini": b"new-config",
            "pack/mod/dll/Rollback.dll": b"dll-v2",
        },
    )

    def fail_profile_output(*_args, **_kwargs):
        raise OSError("profile build failed")

    monkeypatch.setattr(installer_module, "_write_profile_outputs", fail_profile_output)
    with pytest.raises(OSError, match="profile build failed"):
        install_pack(
            environment,
            v2_archive,
            pack_id="test-rollback-upgrade",
            name="回滚测试",
            version="1.1.0",
            native_paths=["mod/dll/Rollback.dll"],
            replace=True,
            process_checker=lambda: (),
        )

    assert (game_dir / "mod/dll/Rollback.dll").read_bytes() == b"dll-v1"
    assert base_script.read_bytes() == b"override-v1"
    assert (game_dir / "mod/scripts/obsolete.hks").read_bytes() == b"obsolete"
    assert not (game_dir / "mod/config/new.ini").exists()


def test_refuses_install_while_game_or_me3_is_running(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "pack.zip"
    _write_zip(archive, {"pack/mod/dll/addon.dll": b"dll"})

    with pytest.raises(PackInstallError, match="运行中的进程"):
        install_pack(
            environment,
            archive,
            pack_id="test-addon",
            name="测试",
            version="1.0.0",
            process_checker=lambda: ("eldenring.exe",),
        )

    assert not (environment.path("game_dir") / "mod/dll/addon.dll").exists()
    assert not (environment.path("workspace_dir") / "state/installed-packs.json").exists()


def test_rejects_path_traversal_in_archive(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "evil.zip"
    _write_zip(archive, {"wrapper/mod/../evil.dll": b"evil"})

    with pytest.raises(PackInstallError, match="不安全路径"):
        build_install_plan(
            environment,
            archive,
            pack_id="test-evil",
            name="测试",
            version="1.0.0",
        )


def test_installs_seamless_payload_and_switches_base_profile(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    addon_zip = tmp_path / "addon.zip"
    _write_zip(addon_zip, {"pack/mod/dll/Addon.dll": b"addon"})
    install_pack(
        environment,
        addon_zip,
        pack_id="test-addon",
        name="测试附加",
        version="1.0.0",
        native_paths=["mod/dll/Addon.dll"],
        process_checker=lambda: (),
    )

    seamless_zip = tmp_path / "seamless.zip"
    _write_zip(
        seamless_zip,
        {
            "ersc_launcher.exe": b"skip",
            "SeamlessCoop/ersc.dll": b"ersc",
            "SeamlessCoop/ersc_settings.ini": b"save_file_extension = co2",
            "SeamlessCoop/locale/english.json": b"{}",
        },
    )
    result = install_pack(
        environment,
        seamless_zip,
        pack_id="test-seamless",
        name="测试无缝",
        version="2.0.3",
        extra_roots=["SeamlessCoop"],
        base_profile="convergence - seamless.me3",
        switch_base_profile=True,
        process_checker=lambda: (),
    )

    game_dir = environment.path("game_dir")
    assert (game_dir / "SeamlessCoop/ersc.dll").read_bytes() == b"ersc"
    assert not (game_dir / "ersc_launcher.exe").exists()
    ledger = load_document(result.ledger_path)
    assert ledger["base_profile"] == "convergence - seamless.me3"
    assert ledger["generated_profile"]["file_name"] == "convergence - seamless-managed.me3"

    profile = load_me3_profile(result.generated_profile_path)
    assert profile.valid
    assert [entry.identifier for entry in profile.natives] == [
        "ersc",
        "Base",
        "Addon",
    ]


def test_installs_dlss_reshade_addon_with_early_load(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "dlss.zip"
    _write_zip(
        archive,
        {
            "wrapper/EldenRingDLSS/ReShade64.asi": b"reshade",
            "wrapper/EldenRingDLSS/EldenRingDLSS.addon64": b"addon",
            "wrapper/EldenRingDLSS/EldenRingDLSS.ini": b"Enabled=1",
            "wrapper/INSTALL.txt": b"ignored",
        },
    )

    result = install_pack(
        environment,
        archive,
        pack_id="test-dlss",
        name="测试 DLSS",
        version="0.4.1",
        native_paths=["EldenRingDLSS/ReShade64.asi"],
        load_early=True,
        extra_roots=["EldenRingDLSS"],
        process_checker=lambda: (),
    )

    game_dir = environment.path("game_dir")
    assert (game_dir / "EldenRingDLSS/ReShade64.asi").read_bytes() == b"reshade"
    assert (game_dir / "EldenRingDLSS/EldenRingDLSS.addon64").read_bytes() == b"addon"
    assert not (game_dir / "INSTALL.txt").exists()

    ledger = load_document(result.ledger_path)
    assert validate_data(ledger, ProtocolKind.INSTALL_LEDGER) == []
    assert ledger["packs"][0]["natives"] == [
        {
            "path": "EldenRingDLSS/ReShade64.asi",
            "optional": True,
            "load_early": True,
        }
    ]

    raw_profile = tomllib.loads(result.generated_profile_path.read_text(encoding="utf-8"))
    dlss_native = raw_profile["natives"][-1]
    assert dlss_native["load_early"] is True
    assert dlss_native["optional"] is True
    assert not Path(dlss_native["path"]).is_absolute()
    assert (result.generated_profile_path.parent / dlss_native["path"]).resolve() == (
        game_dir / "EldenRingDLSS/ReShade64.asi"
    ).resolve()

    profile = load_me3_profile(result.generated_profile_path)
    assert profile.valid
    assert profile.natives[-1].load_early is True

    with pytest.raises(PackInstallError, match="native 必须"):
        build_install_plan(
            environment,
            archive,
            pack_id="test-bad-native",
            name="测试非法 native",
            version="0.4.1",
            native_paths=["mod/misc/not-allowed.dll"],
            extra_roots=["EldenRingDLSS"],
        )


def test_maps_custom_root_and_function_initializer(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "unlock-fps.zip"
    _write_zip(
        archive,
        {
            "UnlockTheFps/docs/README.md": b"docs",
            "UnlockTheFps/natives/UnlockTheFps.dll": b"dll",
            "UnlockTheFps/natives/UnlockTheFps.ini": b"target_framerate = 144",
            "UnlockTheFps/UnlockTheFps.me3": b"ignored",
        },
    )

    result = install_pack(
        environment,
        archive,
        pack_id="unlock-the-fps",
        name="UnlockTheFps",
        version="0.4.4",
        native_paths=["mod/dll/UnlockTheFps.dll"],
        root_mappings=["natives=mod/dll"],
        load_early=True,
        initializer_function="unlock_the_fps_init",
        process_checker=lambda: (),
    )

    game_dir = environment.path("game_dir")
    assert (game_dir / "mod/dll/UnlockTheFps.dll").read_bytes() == b"dll"
    assert (game_dir / "mod/dll/UnlockTheFps.ini").read_bytes() == b"target_framerate = 144"
    assert not (game_dir / "mod/dll/README.md").exists()

    ledger = load_document(result.ledger_path)
    assert validate_data(ledger, ProtocolKind.INSTALL_LEDGER) == []
    assert ledger["packs"][0]["enabled"] is True
    assert ledger["packs"][0]["natives"] == [
        {
            "path": "mod/dll/UnlockTheFps.dll",
            "optional": True,
            "load_early": True,
            "initializer_function": "unlock_the_fps_init",
        }
    ]
    raw_profile = tomllib.loads(result.generated_profile_path.read_text(encoding="utf-8"))
    native = raw_profile["natives"][-1]
    assert native["load_early"] is True
    assert native["initializer"] == {"function": "unlock_the_fps_init"}

    with pytest.raises(PackInstallError, match="不能同时设置"):
        build_install_plan(
            environment,
            archive,
            pack_id="test-conflict",
            name="冲突初始化",
            version="1.0.0",
            native_paths=["mod/dll/UnlockTheFps.dll"],
            root_mappings=["natives=mod/dll"],
            delay_ms=100,
            initializer_function="unlock_the_fps_init",
        )


def test_toggle_created_pack_moves_files_and_updates_profile(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "map.zip"
    _write_zip(
        archive,
        {
            "pack/mod/dll/MapForGoblins.dll": b"dll",
            "pack/mod/dll/MapForGoblins.ini": b"ini",
        },
    )
    result = install_pack(
        environment,
        archive,
        pack_id="map-for-goblins",
        name="哥布林地图",
        version="2.1.6",
        native_paths=["mod/dll/MapForGoblins.dll"],
        process_checker=lambda: (),
    )
    game_dir = environment.path("game_dir")
    installed_dll = game_dir / "mod/dll/MapForGoblins.dll"

    ledger, profile_path, _ = set_pack_enabled(
        environment,
        "map-for-goblins",
        False,
        process_checker=lambda: (),
    )
    assert not installed_dll.exists()
    hidden_dll = (
        environment.path("runtime_dir") / "disabled-packs/map-for-goblins/mod/dll/MapForGoblins.dll"
    )
    assert hidden_dll.read_bytes() == b"dll"
    assert ledger["packs"][0]["enabled"] is False
    assert [entry.identifier for entry in load_me3_profile(profile_path).natives] == ["Base"]
    activation_path = game_dir / "mod/plugins/activation.json"
    activation = json.loads(activation_path.read_text(encoding="utf-8"))
    disabled_pack = next(
        item for item in activation["plugins"] if item["pack_id"] == "map-for-goblins"
    )
    assert disabled_pack["effective_enabled"] is False
    assert activation["profile_sha256"] == file_sha256(profile_path)

    ledger, profile_path, _ = set_pack_enabled(
        environment,
        "map-for-goblins",
        True,
        process_checker=lambda: (),
    )
    assert installed_dll.read_bytes() == b"dll"
    assert not hidden_dll.exists()
    assert ledger["packs"][0]["enabled"] is True
    assert [entry.identifier for entry in load_me3_profile(profile_path).natives] == [
        "Base",
        "MapForGoblins",
    ]
    activation = json.loads(activation_path.read_text(encoding="utf-8"))
    enabled_pack = next(
        item for item in activation["plugins"] if item["pack_id"] == "map-for-goblins"
    )
    assert enabled_pack["effective_enabled"] is True
    assert activation["profile_sha256"] == file_sha256(profile_path)
    assert result.generated_profile_path.exists()


def test_toggle_replaced_pack_restores_base_and_dlss_stays_locked(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    game_dir = environment.path("game_dir")
    gfx_path = game_dir / "mod/menu/01_000_fe.gfx"
    gfx_path.write_bytes(b"base-gfx")
    archive = tmp_path / "statusbar.zip"
    _write_zip(archive, {"pack/mod/menu/01_000_fe.gfx": b"mod-gfx"})
    install_pack(
        environment,
        archive,
        pack_id="convergence-statusbar",
        name="状态条",
        version="1.1.0",
        process_checker=lambda: (),
    )

    set_pack_enabled(environment, "convergence-statusbar", False, process_checker=lambda: ())
    assert gfx_path.read_bytes() == b"base-gfx"
    set_pack_enabled(environment, "convergence-statusbar", True, process_checker=lambda: ())
    assert gfx_path.read_bytes() == b"mod-gfx"

    dlss_archive = tmp_path / "dlss-lock.zip"
    _write_zip(
        dlss_archive,
        {
            "pack/EldenRingDLSS/ReShade64.asi": b"reshade",
            "pack/EldenRingDLSS/EldenRingDLSS.addon64": b"addon",
        },
    )
    install_pack(
        environment,
        dlss_archive,
        pack_id="eldenring-dlss",
        name="DLSS",
        version="0.4.1",
        native_paths=["EldenRingDLSS/ReShade64.asi"],
        extra_roots=["EldenRingDLSS"],
        process_checker=lambda: (),
    )
    with pytest.raises(PackInstallError, match="固定启用"):
        set_pack_enabled(
            environment,
            "eldenring-dlss",
            False,
            process_checker=lambda: (),
        )


def test_disabled_pack_suppresses_matching_base_native(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "seamless.zip"
    _write_zip(archive, {"pack/SeamlessCoop/ersc.dll": b"ersc"})
    result = install_pack(
        environment,
        archive,
        pack_id="test-seamless",
        name="无缝",
        version="2.0.3",
        native_paths=["SeamlessCoop/ersc.dll"],
        extra_roots=["SeamlessCoop"],
        base_profile="convergence - seamless.me3",
        switch_base_profile=True,
        process_checker=lambda: (),
    )

    enabled_profile = load_me3_profile(result.generated_profile_path)
    assert [entry.identifier for entry in enabled_profile.natives] == ["ersc", "Base"]

    _ledger, profile_path, _ = set_pack_enabled(
        environment,
        "test-seamless",
        False,
        process_checker=lambda: (),
    )
    disabled_profile = load_me3_profile(profile_path)
    assert [entry.identifier for entry in disabled_profile.natives] == ["Base"]

    _ledger, profile_path, _ = set_pack_enabled(
        environment,
        "test-seamless",
        True,
        process_checker=lambda: (),
    )
    reenabled_profile = load_me3_profile(profile_path)
    assert [entry.identifier for entry in reenabled_profile.natives] == ["ersc", "Base"]


def test_native_can_be_declared_required(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "seamless.zip"
    _write_zip(archive, {"pack/SeamlessCoop/ersc.dll": b"ersc"})

    result = install_pack(
        environment,
        archive,
        pack_id="test-seamless-required",
        name="无缝",
        version="2.0.3",
        native_paths=["SeamlessCoop/ersc.dll"],
        native_optional=False,
        extra_roots=["SeamlessCoop"],
        base_profile="convergence - seamless.me3",
        switch_base_profile=True,
        process_checker=lambda: (),
    )

    ledger = load_document(result.ledger_path)
    assert ledger["packs"][0]["natives"] == [
        {
            "path": "SeamlessCoop/ersc.dll",
            "optional": False,
        }
    ]
    profile = load_me3_profile(result.generated_profile_path)
    assert profile.natives[0].optional is False


def test_delete_disabled_pack_cleans_pack_and_preserves_archive_backup_manifests(
    tmp_path: Path,
) -> None:
    environment = _make_environment(tmp_path)
    game_dir = environment.path("game_dir")
    replaced_target = game_dir / "mod/dll/DeleteMe.dll"
    replaced_target.write_bytes(b"base-dll")

    archive_root = tmp_path / "输入归档Incomed/待评估输入"
    archive_root.mkdir(parents=True)
    archive = archive_root / "delete-pack.zip"
    _write_zip(
        archive,
        {
            "pack/mod/dll/DeleteMe.dll": b"pack-dll",
            "pack/mod/config/delete.ini": b"Enabled=true\n",
        },
    )
    extracted_dir = archive_root / "delete-pack"
    extracted_dir.mkdir()
    (extracted_dir / "payload.txt").write_text("payload", encoding="utf-8")
    duplicate_archive = archive_root / "旧版本" / archive.name
    duplicate_archive.parent.mkdir()
    _write_zip(duplicate_archive, {"pack/old.txt": b"old-version"})
    workspace_backup = tmp_path / "Archives备份/delete-me/source.zip"
    workspace_backup.parent.mkdir(parents=True)
    workspace_backup.write_bytes(b"workspace-backup")
    runtime_dir = environment.path("runtime_dir")
    original_snapshot = (
        runtime_dir / "pack-file-originals/delete-me/original.ini"
    )
    original_snapshot.parent.mkdir(parents=True)
    original_snapshot.write_text("original", encoding="utf-8")
    edit_backup = runtime_dir / "pack-file-backups/delete-me/edit.ini"
    edit_backup.parent.mkdir(parents=True)
    edit_backup.write_text("backup", encoding="utf-8")

    archive_manifest = tmp_path / "输入归档Incomed/_归档路径清单.md"
    archive_manifest.write_text(
        "# 输入归档与路径清单\n\n"
        "更新时间：2026-01-01\n\n"
        "## 保留章节\n\n"
        "### 待删除模组\n\n"
        "- 输入文件：`delete-pack.zip`\n"
        "- 归档路径：`输入归档Incomed/待评估输入/delete-pack.zip`\n\n"
        "## 末尾保留\n\n"
        "- 其他记录\n",
        encoding="utf-8",
    )
    human_manifest = tmp_path / "输入归档Incomed/人工阅读路径清单.md"
    human_manifest.write_text(
        "# 人工阅读路径清单\n\n"
        "更新时间：2026-01-01\n\n"
        "## 保留章节\n\n"
        "- 其他记录\n\n"
        "### 待删除模组\n\n"
        "| `delete-pack.zip` | `待评估输入/` | 待删除 |\n\n"
        "## 末尾保留\n",
        encoding="utf-8",
    )
    archive_manifest_before = archive_manifest.read_text(encoding="utf-8")
    human_manifest_before = human_manifest.read_text(encoding="utf-8")

    install_pack(
        environment,
        archive,
        pack_id="delete-me",
        name="待删除模组",
        version="1.0.0",
        native_paths=["mod/dll/DeleteMe.dll"],
        process_checker=lambda: (),
    )
    installed_ledger = load_pack_ledger(environment)
    assert installed_ledger is not None
    installed_pack = next(
        pack for pack in installed_ledger["packs"] if pack["id"] == "delete-me"
    )
    backup_rel = next(
        item["backup"] for item in installed_pack["files"] if "backup" in item
    )
    backup_path = environment.path("runtime_dir") / "install-backups" / backup_rel
    assert backup_path.is_file()

    set_pack_enabled(
        environment,
        "delete-me",
        False,
        process_checker=lambda: (),
    )
    hidden_root = (
        environment.path("runtime_dir") / "disabled-packs/delete-me"
    )
    assert hidden_root.is_dir()
    assert replaced_target.read_bytes() == b"base-dll"
    profile_before = next(
        environment.path("generated_profiles_dir").glob("*.me3")
    ).read_text(encoding="utf-8")

    result = delete_disabled_pack(
        environment,
        "delete-me",
        process_checker=lambda: (),
    )

    assert result.pack_id == "delete-me"
    assert result.name == "待删除模组"
    assert hidden_root in result.removed_paths
    assert backup_path not in result.removed_paths
    assert archive not in result.removed_paths
    assert extracted_dir not in result.removed_paths
    assert result.generated_profile_path.is_file()
    assert not hidden_root.exists()
    assert backup_path.is_file()
    assert archive.is_file()
    assert extracted_dir.is_dir()
    assert (extracted_dir / "payload.txt").read_text(encoding="utf-8") == "payload"
    assert duplicate_archive.is_file()
    assert workspace_backup.read_bytes() == b"workspace-backup"
    assert original_snapshot.read_text(encoding="utf-8") == "original"
    assert edit_backup.read_text(encoding="utf-8") == "backup"
    assert replaced_target.read_bytes() == b"base-dll"

    ledger = load_pack_ledger(environment)
    assert ledger is not None
    assert ledger["packs"] == []
    profile_after = result.generated_profile_path.read_text(encoding="utf-8")
    assert "DeleteMe" not in profile_after
    assert profile_after == profile_before
    activation = json.loads(
        (game_dir / "mod/plugins/activation.json").read_text(encoding="utf-8")
    )
    assert not any(
        plugin["pack_id"] == "delete-me" for plugin in activation["plugins"]
    )

    archive_manifest_text = archive_manifest.read_text(encoding="utf-8")
    human_manifest_text = human_manifest.read_text(encoding="utf-8")
    assert archive_manifest_text == archive_manifest_before
    assert human_manifest_text == human_manifest_before
    assert "delete-pack.zip" in archive_manifest_text
    assert "delete-pack.zip" in human_manifest_text


def test_delete_disabled_pack_rejects_enabled_running_and_incomplete_pack(
    tmp_path: Path,
) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "protected.zip"
    _write_zip(
        archive,
        {
            "pack/mod/dll/Protected.dll": b"protected",
        },
    )
    install_pack(
        environment,
        archive,
        pack_id="protected-pack",
        name="受保护插件",
        version="1.0.0",
        native_paths=["mod/dll/Protected.dll"],
        process_checker=lambda: (),
    )

    with pytest.raises(PackInstallError, match="启用中的插件不能删除"):
        delete_disabled_pack(
            environment,
            "protected-pack",
            process_checker=lambda: (),
        )
    assert load_pack_ledger(environment)["packs"][0]["enabled"] is True
    assert (environment.path("game_dir") / "mod/dll/Protected.dll").is_file()

    set_pack_enabled(
        environment,
        "protected-pack",
        False,
        process_checker=lambda: (),
    )
    with pytest.raises(PackInstallError, match="运行中的进程"):
        delete_disabled_pack(
            environment,
            "protected-pack",
            process_checker=lambda: ("me3.exe",),
        )
    hidden_root = (
        environment.path("runtime_dir") / "disabled-packs/protected-pack"
    )
    assert hidden_root.is_dir()
    assert archive.is_file()

    hidden_file = hidden_root / "mod/dll/Protected.dll"
    hidden_file.unlink()
    with pytest.raises(PackInstallError, match="停用区文件缺失"):
        delete_disabled_pack(
            environment,
            "protected-pack",
            process_checker=lambda: (),
        )
    assert load_pack_ledger(environment)["packs"][0]["enabled"] is False
    assert archive.is_file()


def test_delete_disabled_pack_rolls_back_staged_changes_on_profile_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = _make_environment(tmp_path)
    archive_root = tmp_path / "输入归档Incomed/待评估输入"
    archive_root.mkdir(parents=True)
    archive = archive_root / "rollback-delete.zip"
    _write_zip(
        archive,
        {
            "pack/mod/dll/RollbackDelete.dll": b"rollback",
        },
    )
    extracted_dir = archive_root / "rollback-delete"
    extracted_dir.mkdir()
    install_pack(
        environment,
        archive,
        pack_id="rollback-delete",
        name="回滚删除测试",
        version="1.0.0",
        native_paths=["mod/dll/RollbackDelete.dll"],
        process_checker=lambda: (),
    )
    set_pack_enabled(
        environment,
        "rollback-delete",
        False,
        process_checker=lambda: (),
    )
    hidden_root = (
        environment.path("runtime_dir") / "disabled-packs/rollback-delete"
    )
    real_write_profile_outputs = installer_module._write_profile_outputs
    calls = 0

    def fail_once(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("profile write failed")
        return real_write_profile_outputs(*args, **kwargs)

    monkeypatch.setattr(
        installer_module,
        "_write_profile_outputs",
        fail_once,
    )
    with pytest.raises(PackInstallError, match="profile write failed"):
        delete_disabled_pack(
            environment,
            "rollback-delete",
            process_checker=lambda: (),
        )

    assert calls == 2
    assert hidden_root.is_dir()
    assert archive.is_file()
    assert extracted_dir.is_dir()
    ledger = load_pack_ledger(environment)
    assert ledger is not None
    assert any(pack["id"] == "rollback-delete" for pack in ledger["packs"])


def test_installs_and_toggles_package_overlay_pack(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "bolus.zip"
    _write_zip(
        archive,
        {
            "payload/bolus_patch/regulation.bin": b"regulation",
            "payload/bolus_patch/action/script/modules/bolus_plugin/BolusPlugin.hks": b"hks",
        },
    )
    result = install_pack(
        environment,
        archive,
        pack_id="bolus-status-rework",
        name="苔药插件",
        version="1.0.0",
        extra_roots=["bolus_patch"],
        package_specs=["bolus-status-rework=bolus_patch"],
        process_checker=lambda: (),
    )
    game_dir = environment.path("game_dir")
    assert (game_dir / "bolus_patch/regulation.bin").read_bytes() == b"regulation"
    ledger = load_document(result.ledger_path)
    assert validate_data(ledger, ProtocolKind.INSTALL_LEDGER) == []
    assert ledger["packs"][0]["packages"] == [{"id": "bolus-status-rework", "path": "bolus_patch"}]
    raw_profile = tomllib.loads(result.generated_profile_path.read_text(encoding="utf-8"))
    assert [item["id"] for item in raw_profile["package"]] == [
        "base-pack",
        "bolus-status-rework",
    ]
    assert (
        result.generated_profile_path.parent / raw_profile["package"][-1]["path"]
    ).resolve() == (game_dir / "bolus_patch").resolve()

    _ledger, profile_path, _ = set_pack_enabled(
        environment,
        "bolus-status-rework",
        False,
        process_checker=lambda: (),
    )
    raw_profile = tomllib.loads(profile_path.read_text(encoding="utf-8"))
    assert [item["id"] for item in raw_profile["package"]] == ["base-pack"]
    assert not (game_dir / "bolus_patch/regulation.bin").exists()

    _ledger, profile_path, _ = set_pack_enabled(
        environment,
        "bolus-status-rework",
        True,
        process_checker=lambda: (),
    )
    raw_profile = tomllib.loads(profile_path.read_text(encoding="utf-8"))
    assert [item["id"] for item in raw_profile["package"]] == [
        "base-pack",
        "bolus-status-rework",
    ]
    assert (game_dir / "bolus_patch/regulation.bin").read_bytes() == b"regulation"


def test_rejects_package_outside_controlled_root(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "bad-package.zip"
    _write_zip(archive, {"bolus_patch/regulation.bin": b"regulation"})

    with pytest.raises(PackInstallError, match="受控根目录"):
        build_install_plan(
            environment,
            archive,
            pack_id="test-package",
            name="测试资源包",
            version="1.0.0",
            extra_roots=["bolus_patch"],
            package_specs=["test-package=outside"],
        )


def test_edit_pack_text_file_preserves_crlf_updates_ledger_and_restores(
    tmp_path: Path,
) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "configurable.zip"
    original = b"[plugin]\r\nvalue=1\r\n"
    _write_zip(archive, {"pack/mod/config/Plugin.ini": original})
    install_pack(
        environment,
        archive,
        pack_id="configurable-pack",
        name="可配置插件",
        version="1.0.0",
        process_checker=lambda: (),
    )
    game_dir = environment.path("game_dir")
    config_path = game_dir / "mod/config/Plugin.ini"

    document = read_pack_text_file(
        environment,
        "configurable-pack",
        "mod/config/Plugin.ini",
    )
    assert document.text == "[plugin]\nvalue=1\n"
    assert document.newline == "\r\n"

    saved = save_pack_text_file(
        environment,
        "configurable-pack",
        "mod/config/Plugin.ini",
        "[plugin]\nvalue=2\n",
        process_checker=lambda: (),
    )
    assert config_path.read_bytes() == b"[plugin]\r\nvalue=2\r\n"
    assert saved.modified is True
    assert saved.ledger_matches is True

    ledger = load_pack_ledger(environment)
    assert ledger is not None
    record = ledger["packs"][0]["files"][0]
    assert record["original_sha256"] == hashlib.sha256(original).hexdigest()
    assert record["sha256"] == file_sha256(config_path)
    assert record["modified_at"].endswith("Z")
    snapshots = list((environment.path("runtime_dir") / "pack-file-originals").rglob("Plugin.ini"))
    assert len(snapshots) == 1
    assert snapshots[0].read_bytes() == original

    _ledger, _profile, _ = set_pack_enabled(
        environment,
        "configurable-pack",
        False,
        process_checker=lambda: (),
    )
    hidden = (
        environment.path("runtime_dir") / "disabled-packs/configurable-pack/mod/config/Plugin.ini"
    )
    assert hidden.read_bytes() == b"[plugin]\r\nvalue=2\r\n"
    _ledger, _profile, _ = set_pack_enabled(
        environment,
        "configurable-pack",
        True,
        process_checker=lambda: (),
    )
    assert config_path.read_bytes() == b"[plugin]\r\nvalue=2\r\n"

    restored = restore_pack_file_original(
        environment,
        "configurable-pack",
        "mod/config/Plugin.ini",
        process_checker=lambda: (),
    )
    assert config_path.read_bytes() == original
    assert restored.modified is False
    ledger = load_pack_ledger(environment)
    assert ledger is not None
    assert "original_sha256" not in ledger["packs"][0]["files"][0]


def test_mixed_newline_file_round_trip_restores_original_bytes(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "mixed-newlines.zip"
    original = b"; comment\n[plugin]\nenabled=1\nslots=1\r\n"
    _write_zip(archive, {"pack/mod/config/Plugin.ini": original})
    install_pack(
        environment,
        archive,
        pack_id="mixed-newline-pack",
        name="混合换行配置",
        version="1.0.0",
        process_checker=lambda: (),
    )

    document = read_pack_text_file(
        environment,
        "mixed-newline-pack",
        "mod/config/Plugin.ini",
    )
    unchanged = save_pack_text_file(
        environment,
        "mixed-newline-pack",
        "mod/config/Plugin.ini",
        document.text,
        process_checker=lambda: (),
    )
    assert unchanged.modified is False
    assert unchanged.location.read_bytes() == original

    changed_text = document.text + "\n"
    save_pack_text_file(
        environment,
        "mixed-newline-pack",
        "mod/config/Plugin.ini",
        changed_text,
        process_checker=lambda: (),
    )
    restored = save_pack_text_file(
        environment,
        "mixed-newline-pack",
        "mod/config/Plugin.ini",
        document.text,
        process_checker=lambda: (),
    )
    assert restored.modified is False
    assert restored.location.read_bytes() == original
    ledger = load_pack_ledger(environment)
    assert ledger is not None
    assert "original_sha256" not in ledger["packs"][0]["files"][0]


def test_delete_core_pack_rejects_installed_module_dependency(
    tmp_path: Path,
) -> None:
    environment = _make_environment(tmp_path)
    core_manifest = {
        "kind": "plugin-manifest",
        "schema_version": 2,
        "id": "test-core",
        "name": "测试核心",
        "version": "1.0.0",
        "description": "测试删除依赖保护。",
        "activation": {
            "kind": "core",
            "id": "test-core-runtime",
        },
        "runtime": {
            "path": "dll/Core.dll",
            "optional": True,
        },
    }
    module_manifest = {
        "kind": "plugin-manifest",
        "schema_version": 2,
        "id": "test-module",
        "name": "测试模块",
        "version": "1.0.0",
        "description": "依赖测试核心。",
        "activation": {
            "kind": "module",
            "id": "test-module-runtime",
            "requires_core": "test-core-runtime",
        },
        "dependencies": [
            {
                "id": "test-core",
                "min_version": "1.0.0",
                "optional": False,
            }
        ],
    }
    core_archive = tmp_path / "core.zip"
    _write_zip(
        core_archive,
        {
            "pack/mod/dll/Core.dll": b"core",
            "pack/mod/plugins/test-core/plugin.json": json.dumps(
                core_manifest
            ).encode("utf-8"),
        },
    )
    module_archive = tmp_path / "module.zip"
    _write_zip(
        module_archive,
        {
            "pack/mod/plugins/test-module/plugin.json": json.dumps(
                module_manifest
            ).encode("utf-8"),
        },
    )
    install_pack(
        environment,
        core_archive,
        pack_id="test-core-pack",
        name="测试核心",
        version="1.0.0",
        native_paths=["mod/dll/Core.dll"],
        process_checker=lambda: (),
    )
    install_pack(
        environment,
        module_archive,
        pack_id="test-module-pack",
        name="测试模块",
        version="1.0.0",
        process_checker=lambda: (),
    )
    set_pack_enabled(
        environment,
        "test-core-pack",
        False,
        process_checker=lambda: (),
    )

    with pytest.raises(PackDependencyError, match="test-module-pack"):
        delete_disabled_pack(
            environment,
            "test-core-pack",
            process_checker=lambda: (),
        )

    set_pack_enabled(
        environment,
        "test-module-pack",
        False,
        process_checker=lambda: (),
    )
    delete_disabled_pack(
        environment,
        "test-module-pack",
        process_checker=lambda: (),
    )
    delete_disabled_pack(
        environment,
        "test-core-pack",
        process_checker=lambda: (),
    )


def test_edit_disabled_pack_file_and_reject_when_process_is_running(
    tmp_path: Path,
) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "disabled-edit.zip"
    _write_zip(archive, {"pack/mod/scripts/plugin.hks": b"value = 1\n"})
    install_pack(
        environment,
        archive,
        pack_id="disabled-edit",
        name="停用编辑测试",
        version="1.0.0",
        process_checker=lambda: (),
    )
    game_path = environment.path("game_dir") / "mod/scripts/plugin.hks"
    with pytest.raises(PackInstallError, match="运行中的进程"):
        save_pack_text_file(
            environment,
            "disabled-edit",
            "mod/scripts/plugin.hks",
            "value = 2\n",
            process_checker=lambda: ("eldenring.exe",),
        )
    assert game_path.read_text(encoding="utf-8") == "value = 1\n"

    set_pack_enabled(
        environment,
        "disabled-edit",
        False,
        process_checker=lambda: (),
    )
    assert not game_path.exists()
    saved = save_pack_text_file(
        environment,
        "disabled-edit",
        "mod/scripts/plugin.hks",
        "value = 3\n",
        process_checker=lambda: (),
    )
    assert saved.exists is True
    assert saved.location.name == "plugin.hks"
    hidden = environment.path("runtime_dir") / "disabled-packs/disabled-edit/mod/scripts/plugin.hks"
    assert hidden.read_text(encoding="utf-8") == "value = 3\n"

    set_pack_enabled(
        environment,
        "disabled-edit",
        True,
        process_checker=lambda: (),
    )
    assert game_path.read_text(encoding="utf-8") == "value = 3\n"


def test_pack_file_editor_preserves_utf16_bom_and_rejects_binary(
    tmp_path: Path,
) -> None:
    environment = _make_environment(tmp_path)
    archive = tmp_path / "encoding.zip"
    original = codecs.BOM_UTF16_LE + "setting=1\r\n".encode("utf-16-le")
    _write_zip(
        archive,
        {
            "pack/mod/config/utf16.cfg": original,
            "pack/mod/dll/Plugin.dll": b"not-a-config",
        },
    )
    install_pack(
        environment,
        archive,
        pack_id="encoding-test",
        name="编码测试",
        version="1.0.0",
        process_checker=lambda: (),
    )

    document = read_pack_text_file(
        environment,
        "encoding-test",
        "mod/config/utf16.cfg",
    )
    assert document.encoding == "utf-16-le"
    assert document.bom == codecs.BOM_UTF16_LE
    save_pack_text_file(
        environment,
        "encoding-test",
        "mod/config/utf16.cfg",
        "setting=2\n",
        process_checker=lambda: (),
    )
    assert (
        environment.path("game_dir") / "mod/config/utf16.cfg"
    ).read_bytes() == codecs.BOM_UTF16_LE + "setting=2\r\n".encode("utf-16-le")

    with pytest.raises(PackInstallError, match="二进制文件类型"):
        read_pack_text_file(environment, "encoding-test", "mod/dll/Plugin.dll")
    infos = list_pack_files(environment, "encoding-test")
    assert next(info for info in infos if info.path.endswith(".dll")).editable is False
    with pytest.raises(PackInstallError, match="不安全"):
        read_pack_text_file(environment, "encoding-test", "../escape.txt")
