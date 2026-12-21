from __future__ import annotations

from pathlib import Path

from er_mod_manager.services.environment import load_environment


def test_environment_reports_required_and_pending_paths(tmp_path: Path) -> None:
    game_dir = tmp_path / "Game"
    me3_dir = game_dir / "me3"
    save_dir = tmp_path / "Saves"
    me3_dir.mkdir(parents=True)
    save_dir.mkdir()
    (game_dir / "eldenring.exe").write_bytes(b"exe")
    (me3_dir / "me3.exe").write_bytes(b"me3")
    (me3_dir / "a.me3").write_text('profileVersion = "v1"\n', encoding="utf-8")
    (me3_dir / "b.me3").write_text('profileVersion = "v1"\n', encoding="utf-8")
    (save_dir / "ER0000.cnv").write_bytes(b"save")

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
generated_profiles_dir = "{(tmp_path / "generated").as_posix()}"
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

    environment = load_environment(config_path)

    assert environment.ready
    assert environment.profile_count == 2
    assert environment.save_file_count == 1
    assert not environment.status("save_backup_dir").required
    assert environment.status("save_backup_dir").exists is False
