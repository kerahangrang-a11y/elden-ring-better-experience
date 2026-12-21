from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import pytest

from er_mod_manager import cli
from er_mod_manager.services.environment import load_environment
from er_mod_manager.services.launch_entries import (
    LaunchEntryError,
    register_manual_launch_entry,
    remove_manual_launch_entry,
    run_launch_entry,
    scan_launch_entries,
)


def _make_environment(tmp_path: Path, *, include_me3: bool = True):
    game_dir = tmp_path / "Game"
    me3_dir = game_dir / "me3"
    save_dir = tmp_path / "Saves"
    (game_dir / "mod").mkdir(parents=True)
    me3_dir.mkdir()
    save_dir.mkdir()
    (game_dir / "eldenring.exe").write_bytes(b"exe")
    if include_me3:
        (me3_dir / "me3.exe").write_bytes(b"me3")
    (me3_dir / "convergence.me3").write_text(
        """
profileVersion = "v1"

[[supports]]
game = "eldenring"

[[package]]
id = "base-pack"
path = "./../mod"
""".strip(),
        encoding="utf-8",
    )
    root = tmp_path.as_posix()
    config = tmp_path / "manager.toml"
    config.write_text(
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
generated_profiles_dir = "{(tmp_path / "runtime/generated").as_posix()}"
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
    return load_environment(config)


def _write_chain(root: Path) -> None:
    (root / "start-managed.cmd").write_text(
        '@echo off\npowershell.exe -NoProfile -File "%~dp0start-managed.ps1" %*\n',
        encoding="utf-8",
    )
    (root / "start-managed.ps1").write_text(
        "& $uvExe run er-mod-manager launch --config $configPath\n",
        encoding="utf-8",
    )
    (root / "wrapper.cmd").write_text(
        '@echo off\ncall "%~dp0start-managed.cmd" %*\n',
        encoding="utf-8",
    )
    (root / "wrapper.bat").write_text(
        '@call "%~dp0start-managed.cmd" %*\n',
        encoding="utf-8",
    )
    (root / "direct-me3.cmd").write_text(
        "@echo off\nme3.exe launch -e eldenring.exe -p managed.me3\n",
        encoding="utf-8",
    )
    (root / "unknown.cmd").write_text(
        '@echo off\npowershell.exe -File "%~dp0sync.ps1"\n',
        encoding="utf-8",
    )
    (root / "sync.ps1").write_text(
        '$me3Exe = "me3.exe"\nWrite-Host "Update before launching if needed"\n',
        encoding="utf-8",
    )


def test_scan_recognizes_cmd_chains_and_leaves_unknown_entries(tmp_path: Path) -> None:
    environment = _make_environment(tmp_path)
    _write_chain(tmp_path)

    snapshot = scan_launch_entries(environment)

    assert snapshot.error is None
    assert snapshot.total_count == 5
    assert snapshot.linked_count == 4
    by_name = {entry.name: entry for entry in snapshot.entries}
    for name in (
        "start-managed.cmd",
        "wrapper.cmd",
        "wrapper.bat",
        "direct-me3.cmd",
    ):
        entry = by_name[name]
        assert entry.linked is True
        assert entry.auto_recognized is True
        assert entry.status == "linked_auto"
        assert entry.source_label == "自动"
    unknown = by_name["unknown.cmd"]
    assert unknown.linked is False
    assert unknown.status == "unrecognized"
    assert unknown.status_label == "未识别"
    assert unknown.source_label == "待人工确认"


def test_manual_register_persists_relative_and_external_paths(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    environment = _make_environment(tmp_path)
    _write_chain(tmp_path)
    external_dir = tmp_path_factory.mktemp("external-launch-entry")
    external_helper = external_dir / "external-helper.bat"
    external_helper.write_text("@echo off\nrem manual helper\n", encoding="utf-8")

    snapshot = register_manual_launch_entry(environment, tmp_path / "unknown.cmd")
    unknown = snapshot.entry_for(tmp_path / "unknown.cmd")
    assert unknown is not None
    assert unknown.status == "linked_manual"
    assert unknown.status_label == "人工接入"
    assert unknown.source_label == "人工"
    assert unknown.linked is True

    snapshot = register_manual_launch_entry(environment, tmp_path / "start-managed.cmd")
    start_managed = snapshot.entry_for(tmp_path / "start-managed.cmd")
    assert start_managed is not None
    assert start_managed.status == "linked_both"
    assert start_managed.status_label == "已接入"
    assert start_managed.source_label == "自动 + 人工"

    snapshot = register_manual_launch_entry(environment, external_helper)
    external_entry = snapshot.entry_for(external_helper)
    assert external_entry is not None
    assert external_entry.status == "linked_manual"
    assert external_entry.in_workspace is False

    registry_path = environment.path("runtime_dir") / "launch-entries.json"
    document = json.loads(registry_path.read_text(encoding="utf-8"))
    assert document["schema_version"] == 1
    assert "unknown.cmd" in document["manual_entries"]
    assert "start-managed.cmd" in document["manual_entries"]
    assert any(
        item.replace("\\", "/").endswith("external-helper.bat")
        for item in document["manual_entries"]
    )

    snapshot = remove_manual_launch_entry(environment, tmp_path / "unknown.cmd")
    unknown = snapshot.entry_for(tmp_path / "unknown.cmd")
    assert unknown is not None
    assert unknown.status == "unrecognized"
    assert unknown.manual_registered is False
    snapshot = remove_manual_launch_entry(environment, tmp_path / "start-managed.cmd")
    start_managed = snapshot.entry_for(tmp_path / "start-managed.cmd")
    assert start_managed is not None
    assert start_managed.status == "linked_auto"

    external_helper.unlink()
    snapshot = scan_launch_entries(environment)
    missing = snapshot.entry_for(external_helper)
    assert missing is not None
    assert missing.status == "missing"
    assert missing.status_label == "文件缺失"
    assert missing.linked is False

    snapshot = remove_manual_launch_entry(environment, external_helper)
    assert snapshot.entry_for(external_helper) is None

    invalid = tmp_path / "notes.txt"
    invalid.write_text("not a cmd", encoding="utf-8")
    with pytest.raises(LaunchEntryError):
        register_manual_launch_entry(environment, invalid)
    with pytest.raises(LaunchEntryError):
        register_manual_launch_entry(environment, tmp_path / "missing.cmd")


def test_run_launch_entry_validates_and_spawns_with_audit_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = _make_environment(tmp_path)
    _write_chain(tmp_path)
    unknown = tmp_path / "unknown.cmd"
    with pytest.raises(LaunchEntryError, match="未识别"):
        run_launch_entry(environment, unknown, process_checker=lambda: ())
    with pytest.raises(LaunchEntryError, match="运行中的进程"):
        run_launch_entry(
            environment,
            tmp_path / "start-managed.cmd",
            process_checker=lambda: ("eldenring.exe",),
        )

    captured: dict[str, object] = {}

    class FakeProcess:
        pid = 4321

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return FakeProcess()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    result = run_launch_entry(
        environment,
        tmp_path / "start-managed.cmd",
        process_checker=lambda: (),
    )

    entry_path = tmp_path / "start-managed.cmd"
    assert result.pid == 4321
    assert result.path == entry_path.resolve()
    assert result.source_label == "自动"
    assert captured["command"] == [
        "cmd.exe",
        "/d",
        "/c",
        "call",
        str(entry_path.resolve()),
    ]
    assert captured["cwd"] == tmp_path.resolve()
    assert captured["env"]["ER_MOD_MANAGER_LAUNCH_ENTRY"] == str(entry_path.resolve())
    assert captured["stdin"] == subprocess.DEVNULL
    expected_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess,
        "CREATE_NEW_PROCESS_GROUP",
        0,
    )
    assert captured["creationflags"] == expected_flags
    log_text = result.log_path.read_text(encoding="utf-8")
    assert str(entry_path.resolve()) in log_text
    assert "source: 自动" in log_text

    missing_me3 = tmp_path / "missing-me3"
    missing_me3.mkdir()
    config_text = (
        environment.config_path.read_text(encoding="utf-8")
        .replace(
            tmp_path.joinpath("Game/me3/me3.exe").as_posix(),
            missing_me3.joinpath("me3.exe").as_posix(),
        )
    )
    config_path = tmp_path / "manager-missing-me3.toml"
    config_path.write_text(config_text, encoding="utf-8")
    broken_environment = load_environment(config_path)
    with pytest.raises(LaunchEntryError, match="缺少 me3.exe"):
        run_launch_entry(
            broken_environment,
            tmp_path / "start-managed.cmd",
            process_checker=lambda: (),
        )


def test_cli_launch_logs_launch_entry_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    environment = _make_environment(tmp_path)
    _write_chain(tmp_path)
    entry_path = str((tmp_path / "start-managed.cmd").resolve())
    generated_profile = tmp_path / "generated-managed.me3"
    generated_profile.write_text('profileVersion = "v1"\n', encoding="utf-8")

    monkeypatch.setenv("ER_MOD_MANAGER_LAUNCH_ENTRY", entry_path)
    monkeypatch.setattr(
        cli,
        "rebuild_managed_profile",
        lambda current_environment: (generated_profile, "profile-sha"),
    )
    monkeypatch.setattr(cli, "running_game_processes", lambda: ())
    monkeypatch.setattr(cli, "is_game_process_running", lambda: True)

    class FakeProcess:
        pid = 8765

        def poll(self) -> int | None:
            return None

    def fake_popen(command, **kwargs):
        assert kwargs["stdout"] is not None
        return FakeProcess()

    monkeypatch.setattr(cli.subprocess, "Popen", fake_popen)
    args = argparse.Namespace(
        config=str(environment.config_path),
        dry_run=False,
        wait_seconds=1,
    )
    assert cli.cmd_launch(args) == 0
    output = capsys.readouterr().out
    assert f"launch_entry: {entry_path}" in output
    launch_log = environment.path("logs_dir") / "me3-launch.log"
    log_text = launch_log.read_text(encoding="utf-8")
    assert f"launch_entry: {entry_path}" in log_text
