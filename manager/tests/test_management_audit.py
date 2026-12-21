from __future__ import annotations

import zipfile
from pathlib import Path

from er_mod_manager.services.environment import EnvironmentSnapshot, PathStatus
from er_mod_manager.services.installer import install_pack
from er_mod_manager.services.management_audit import run_management_audit


def _write_zip(path: Path, entries: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)


def _environment(tmp_path: Path) -> EnvironmentSnapshot:
    workspace = tmp_path / "workspace"
    game_dir = workspace / "Game"
    me3_dir = game_dir / "me3"
    runtime_dir = workspace / "ModManagerData" / "runtime"
    generated_dir = workspace / "ModManagerData" / "profiles" / "generated"
    save_dir = tmp_path / "Saves"
    for path in (
        game_dir / "mod" / "dll",
        me3_dir,
        runtime_dir,
        generated_dir,
        save_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)
    (game_dir / "eldenring.exe").write_bytes(b"game")
    (me3_dir / "me3.exe").write_bytes(b"me3")
    (game_dir / "mod" / "dll" / "Base.dll").write_bytes(b"base")
    profile = (
        'profileVersion = "v1"\n\n'
        '[[supports]]\n'
        'game = "eldenring"\n\n'
        '[[package]]\n'
        'id = "base-pack"\n'
        'path = "./../mod"\n\n'
        '[[natives]]\n'
        'path = "./../mod/dll/Base.dll"\n'
        "optional = true\n"
    )
    (me3_dir / "convergence.me3").write_text(profile, encoding="utf-8")

    statuses = (
        PathStatus("workspace_dir", "工作区", workspace, True, True),
        PathStatus("game_dir", "游戏目录", game_dir, True, True),
        PathStatus("game_exe", "游戏主程序", game_dir / "eldenring.exe", True, True),
        PathStatus("me3_exe", "me3 主程序", me3_dir / "me3.exe", True, True),
        PathStatus("me3_profiles_dir", "me3 profile", me3_dir, True, True),
        PathStatus("save_source_dir", "存档", save_dir, True, True),
        PathStatus(
            "mod_library_dir",
            "模组库",
            workspace / "ModManagerData" / "library",
            False,
            False,
        ),
        PathStatus("runtime_dir", "运行目录", runtime_dir, True, False),
        PathStatus("generated_profiles_dir", "生成 profile", generated_dir, True, False),
        PathStatus("logs_dir", "日志", workspace / "ModManagerData" / "logs", False, False),
        PathStatus("save_backup_dir", "存档备份", workspace / "save-backups", False, False),
    )
    return EnvironmentSnapshot(
        config_path=workspace / "manager.toml",
        settings={},
        path_statuses=statuses,
        profile_count=1,
        save_file_count=0,
    )


def _prepare_installed_pack(tmp_path: Path) -> tuple[EnvironmentSnapshot, Path]:
    environment = _environment(tmp_path)
    baseline_archive = tmp_path / "convergence-baseline.zip"
    _write_zip(
        baseline_archive,
        {
            "mod/dll/Base.dll": b"base",
            "me3/convergence.me3": (
                environment.path("me3_profiles_dir") / "convergence.me3"
            ).read_bytes(),
            "me3/me3.exe": b"me3",
        },
    )

    archive_root = environment.path("workspace_dir") / "输入归档Incomed"
    source_archive = archive_root / "example-pack.zip"
    _write_zip(source_archive, {"mod/dll/Example.dll": b"example"})
    install_pack(
        environment,
        source_archive,
        pack_id="example-pack",
        name="示例插件",
        version="1.0.0",
        native_paths=["mod/dll/Example.dll"],
        process_checker=lambda: (),
    )
    (environment.path("workspace_dir") / "start-managed.cmd").write_text(
        "@echo off\nuv run er-mod-manager launch\n",
        encoding="utf-8",
    )
    return environment, baseline_archive


def test_audit_accepts_fully_managed_legacy_pack(tmp_path: Path) -> None:
    environment, baseline_archive = _prepare_installed_pack(tmp_path)

    report = run_management_audit(
        environment,
        baseline_archives=(baseline_archive,),
    )

    assert report.conclusion == "PASS"
    assert report.profile_ok
    assert report.activation_ok
    assert report.inventory.managed_file_count == 1
    assert report.inventory.managed_hash_match_count == 1
    assert report.inventory.unmanaged_count == 0
    assert report.packs[0].protocol == "legacy"
    assert report.packs[0].conclusion == "PASS"


def test_audit_blocks_unmanaged_file(tmp_path: Path) -> None:
    environment, baseline_archive = _prepare_installed_pack(tmp_path)
    (environment.path("game_dir") / "mod" / "dll" / "Rogue.dll").write_bytes(b"rogue")

    report = run_management_audit(
        environment,
        baseline_archives=(baseline_archive,),
    )

    assert report.conclusion == "BLOCKED"
    assert report.inventory.unmanaged_count == 1
    assert "mod/dll/Rogue.dll" in report.inventory.unmanaged_paths
    assert any(item.code == "file.unmanaged" for item in report.findings)


def test_audit_blocks_modified_baseline_file(tmp_path: Path) -> None:
    environment, baseline_archive = _prepare_installed_pack(tmp_path)
    report = run_management_audit(
        environment,
        baseline_archives=(baseline_archive,),
    )
    assert report.conclusion == "PASS"

    (environment.path("game_dir") / "mod" / "dll" / "Base.dll").write_bytes(b"changed")
    second = run_management_audit(environment)

    assert second.conclusion == "BLOCKED"
    assert any(item.code == "baseline.file.changed" for item in second.findings)


def test_audit_identifies_pre_existing_baseline_divergence(tmp_path: Path) -> None:
    environment, baseline_archive = _prepare_installed_pack(tmp_path)
    (environment.path("game_dir") / "mod" / "dll" / "Base.dll").write_bytes(b"diverged")

    report = run_management_audit(
        environment,
        baseline_archives=(baseline_archive,),
    )

    assert report.conclusion == "BLOCKED"
    assert report.inventory.baseline_diverged_count == 1
    assert "mod/dll/Base.dll" in report.inventory.baseline_diverged_paths
    assert report.inventory.unmanaged_count == 0
    assert any(item.code == "baseline.file.diverged" for item in report.findings)
