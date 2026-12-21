from __future__ import annotations

import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

import er_mod_manager.services.managed_storage as storage_module
from er_mod_manager.services.environment import load_environment
from er_mod_manager.services.installer import (
    delete_disabled_pack,
    install_pack,
    set_pack_enabled,
)
from er_mod_manager.services.managed_storage import (
    StorageError,
    delete_managed_storage_item,
    scan_managed_storage,
)


def _make_environment(tmp_path: Path):
    game_dir = tmp_path / "Game"
    me3_dir = game_dir / "me3"
    mod_dir = game_dir / "mod"
    save_dir = tmp_path / "Saves"
    me3_dir.mkdir(parents=True)
    (mod_dir / "dll").mkdir(parents=True)
    save_dir.mkdir()
    (game_dir / "eldenring.exe").write_bytes(b"exe")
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
    return load_environment(config_path)


def _write_zip(path: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)


def _manifest_pair(tmp_path: Path) -> tuple[Path, Path]:
    archive_root = tmp_path / "输入归档Incomed"
    archive_manifest = archive_root / "_归档路径清单.md"
    human_manifest = archive_root / "人工阅读路径清单.md"
    archive_manifest.write_text(
        "# 输入归档与路径清单\n\n"
        "更新时间：2026-01-01\n\n"
        "## 保留章节\n\n"
        "### 待删除模组\n\n"
        "- 输入文件：`storage-pack.zip`\n"
        "- 归档路径：`输入归档Incomed/待评估输入/storage-pack.zip`\n\n"
        "## 末尾保留\n\n"
        "- 其他记录\n",
        encoding="utf-8",
    )
    human_manifest.write_text(
        "# 人工阅读路径清单\n\n"
        "更新时间：2026-01-01\n\n"
        "## 保留章节\n\n"
        "- 其他记录\n\n"
        "### 待删除模组\n\n"
        "| `storage-pack.zip` | `待评估输入/` | 待删除 |\n\n"
        "## 末尾保留\n",
        encoding="utf-8",
    )
    return archive_manifest, human_manifest


def test_storage_inventory_tracks_ledger_references_and_allows_cleanup_after_delete(
    tmp_path: Path,
) -> None:
    environment = _make_environment(tmp_path)
    game_dir = environment.path("game_dir")
    replaced_target = game_dir / "mod/dll/Storage.dll"
    replaced_target.write_bytes(b"base-dll")

    archive_root = tmp_path / "输入归档Incomed/待评估输入"
    archive_root.mkdir(parents=True)
    archive = archive_root / "storage-pack.zip"
    _write_zip(
        archive,
        {
            "pack/mod/dll/Storage.dll": b"pack-dll",
            "pack/mod/config/storage.ini": b"Enabled=true\n",
        },
    )
    extracted_dir = archive_root / "storage-pack"
    extracted_dir.mkdir()
    (extracted_dir / "payload.txt").write_text("payload", encoding="utf-8")
    archive_manifest, human_manifest = _manifest_pair(tmp_path)

    workspace_backup = tmp_path / "Archives备份/storage-pack/source.zip"
    workspace_backup.parent.mkdir(parents=True)
    workspace_backup.write_bytes(b"workspace-backup")
    runtime_dir = environment.path("runtime_dir")
    original_snapshot = runtime_dir / "pack-file-originals/storage-pack/original.ini"
    original_snapshot.parent.mkdir(parents=True)
    original_snapshot.write_text("original", encoding="utf-8")
    edit_backup = runtime_dir / "pack-file-backups/edit-run/edit.ini"
    edit_backup.parent.mkdir(parents=True)
    edit_backup.write_text("backup", encoding="utf-8")

    install_pack(
        environment,
        archive,
        pack_id="storage-pack",
        name="存储测试包",
        version="1.0.0",
        native_paths=["mod/dll/Storage.dll"],
        process_checker=lambda: (),
    )
    set_pack_enabled(
        environment,
        "storage-pack",
        False,
        process_checker=lambda: (),
    )

    inventory = scan_managed_storage(environment)
    by_path = {item.path: item for item in inventory.items}
    archive_item = by_path[archive.resolve()]
    extracted_item = by_path[extracted_dir.resolve()]
    original_item = by_path[original_snapshot.parent.resolve()]
    edit_backup_item = by_path[edit_backup.parent.resolve()]
    workspace_item = by_path[workspace_backup.parent.resolve()]
    install_backup_item = next(
        item for item in inventory.items if item.kind == "install_backup"
    )

    assert archive_item.in_use is True
    assert archive_item.deletable is False
    assert extracted_item.in_use is True
    assert extracted_item.deletable is False
    assert original_item.in_use is True
    assert install_backup_item.in_use is True
    assert edit_backup_item.in_use is False
    assert workspace_item.deletable is True

    with pytest.raises(StorageError, match="仍被已安装插件引用"):
        delete_managed_storage_item(
            environment,
            archive_item.item_id,
            process_checker=lambda: (),
        )
    assert archive.is_file()

    delete_disabled_pack(
        environment,
        "storage-pack",
        process_checker=lambda: (),
    )
    after_delete = scan_managed_storage(environment)
    by_path = {item.path: item for item in after_delete.items}
    assert by_path[archive.resolve()].deletable is True
    assert by_path[extracted_dir.resolve()].deletable is True
    assert by_path[original_snapshot.parent.resolve()].deletable is True
    assert all(
        item.deletable
        for item in after_delete.items
        if item.kind == "install_backup"
    )

    result = delete_managed_storage_item(
        environment,
        by_path[archive.resolve()].item_id,
        process_checker=lambda: (),
    )
    assert result.removed_path == archive.resolve()
    assert result.manifest_paths == (archive_manifest, human_manifest)
    assert not archive.exists()
    assert extracted_dir.is_dir()
    assert workspace_backup.is_file()

    archive_text = archive_manifest.read_text(encoding="utf-8")
    human_text = human_manifest.read_text(encoding="utf-8")
    today = datetime.now(UTC).date().isoformat()
    assert "storage-pack.zip" not in archive_text
    assert "storage-pack.zip" not in human_text
    assert "## 保留章节" in archive_text
    assert "## 末尾保留" in archive_text
    assert "## 保留章节" in human_text
    assert "## 末尾保留" in human_text
    assert f"更新时间：{today}" in archive_text
    assert f"更新时间：{today}" in human_text


def test_storage_delete_rejects_running_process_and_rolls_back_manifest_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = _make_environment(tmp_path)
    archive_root = tmp_path / "输入归档Incomed/待评估输入"
    archive_root.mkdir(parents=True)
    archive = archive_root / "storage-pack.zip"
    _write_zip(archive, {"pack/file.txt": b"payload"})
    archive_manifest, human_manifest = _manifest_pair(tmp_path)
    archive_before = archive.read_bytes()
    archive_manifest_before = archive_manifest.read_text(encoding="utf-8")
    human_manifest_before = human_manifest.read_text(encoding="utf-8")

    item = next(
        item
        for item in scan_managed_storage(environment).items
        if item.path == archive.resolve()
    )
    with pytest.raises(StorageError, match="运行中的进程"):
        delete_managed_storage_item(
            environment,
            item.item_id,
            process_checker=lambda: ("eldenring.exe",),
        )
    assert archive.read_bytes() == archive_before

    original_write = storage_module._write_text_atomic
    fail_human_manifest = True

    def fail_on_first_human_manifest(path: Path, text: str) -> None:
        nonlocal fail_human_manifest
        if path.name == "人工阅读路径清单.md" and fail_human_manifest:
            fail_human_manifest = False
            raise OSError("模拟清单写入失败")
        original_write(path, text)

    monkeypatch.setattr(
        storage_module,
        "_write_text_atomic",
        fail_on_first_human_manifest,
    )
    with pytest.raises(StorageError, match="模拟清单写入失败"):
        delete_managed_storage_item(
            environment,
            item.item_id,
            process_checker=lambda: (),
        )

    assert archive.read_bytes() == archive_before
    assert archive_manifest.read_text(encoding="utf-8") == archive_manifest_before
    assert human_manifest.read_text(encoding="utf-8") == human_manifest_before
    assert not list(archive.parent.glob(".*.er-mm-storage-*"))
