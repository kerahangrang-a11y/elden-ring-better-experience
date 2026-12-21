from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tomllib
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = REPO_ROOT.parents[2] / "release-staging" / "1.02"
DEFAULT_DLL = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local")))
    / "BetterExperience-BossReinforcements-build"
    / "x86_64-pc-windows-msvc"
    / "release"
    / "better_experience_boss_reinforcements.dll"
)
ZIP_UTF8_FLAG = 0x800


class Utf8ZipInfo(zipfile.ZipInfo):
    def _encodeFilenameFlags(self) -> tuple[bytes, int]:
        return self.filename.encode("utf-8"), self.flag_bits | ZIP_UTF8_FLAG


@dataclass(frozen=True)
class PackageSpec:
    package_id: str
    asset_stem: str
    config_sources: tuple[tuple[str, Path], ...]
    requires_dll: bool = False


PACKAGE_SPECS = (
    PackageSpec(
        package_id="better-exp-boss-reinforcements",
        asset_stem="BetterExperience-BossReinforcements",
        config_sources=(
            (
                "dll/BetterExperience.BossReinforcements.ini",
                REPO_ROOT / "BetterExperience.BossReinforcements.ini",
            ),
        ),
        requires_dll=True,
    ),
    PackageSpec(
        package_id="better-exp-boss-priority-plans",
        asset_stem="BetterExperience-BossPriorityPlans",
        config_sources=(
            (
                "dll/BetterExperience.BossReinforcements.Plans.ini",
                REPO_ROOT / "BetterExperience.BossReinforcements.Plans.ini",
            ),
        ),
    ),
    PackageSpec(
        package_id="better-exp-spirit-ash-attraction",
        asset_stem="BetterExperience-SpiritAshAttraction",
        config_sources=(
            (
                "dll/BetterExperience.SpiritAshAttraction.ini",
                REPO_ROOT / "BetterExperience.SpiritAshAttraction.ini",
            ),
        ),
    ),
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def cargo_version() -> str:
    with (REPO_ROOT / "Cargo.toml").open("rb") as stream:
        return str(tomllib.load(stream)["package"]["version"])


def build_entries(spec: PackageSpec, dll_path: Path) -> tuple[dict[str, bytes], dict[str, Any]]:
    manifest_path = (
        REPO_ROOT
        / "packaging"
        / spec.package_id
        / "mod"
        / "plugins"
        / spec.package_id
        / "plugin.json"
    )
    schema_path = manifest_path.with_name("config.schema.json")
    manifest = read_json(manifest_path)
    schema = read_json(schema_path)

    if manifest.get("id") != spec.package_id:
        raise ValueError(f"manifest id 不匹配：{manifest_path}")
    if schema.get("plugin_id") != spec.package_id:
        raise ValueError(f"schema plugin_id 不匹配：{schema_path}")

    entries: dict[str, bytes] = {
        f"plugins/{spec.package_id}/plugin.json": manifest_path.read_bytes(),
        f"plugins/{spec.package_id}/config.schema.json": schema_path.read_bytes(),
    }
    for relative_path, source_path in spec.config_sources:
        if not source_path.is_file():
            raise FileNotFoundError(f"配置源不存在：{source_path}")
        entries[relative_path] = source_path.read_bytes()

    if spec.requires_dll:
        if not dll_path.is_file():
            raise FileNotFoundError(f"发布 DLL 不存在：{dll_path}")
        runtime = manifest.get("runtime", {})
        runtime_path = runtime.get("path")
        if not isinstance(runtime_path, str) or not runtime_path:
            raise ValueError(f"core manifest 缺少 runtime.path：{manifest_path}")
        entries[runtime_path] = dll_path.read_bytes()

    declared_configs = {
        str(item["path"])
        for item in manifest.get("config_files", [])
        if isinstance(item, dict) and "path" in item
    }
    supplied_configs = {relative_path for relative_path, _ in spec.config_sources}
    if declared_configs != supplied_configs:
        raise ValueError(
            f"{spec.package_id} 配置源不一致：声明 {sorted(declared_configs)}，"
            f"实际 {sorted(supplied_configs)}"
        )

    for item in manifest.get("config_files", []):
        schema_relative = str(item["schema_path"])
        if schema_relative not in entries:
            raise ValueError(f"{spec.package_id} 缺少 schema 条目：{schema_relative}")

    zip_entries = {f"mod/{relative_path}": data for relative_path, data in entries.items()}
    file_index = [
        {
            "path": path,
            "size": len(data),
            "sha256": sha256_bytes(data),
        }
        for path, data in sorted(zip_entries.items())
    ]
    package_index = {
        "id": spec.package_id,
        "name": manifest["name"],
        "version": manifest["version"],
        "files": file_index,
    }
    return zip_entries, package_index


def write_zip(path: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name in sorted(entries):
            info = Utf8ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, entries[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

    with zipfile.ZipFile(path) as archive:
        written_names = sorted(archive.namelist())
        if written_names != sorted(entries):
            raise ValueError(f"ZIP 条目不一致：{path}")
        for info in archive.infolist():
            if not info.flag_bits & ZIP_UTF8_FLAG:
                raise ValueError(f"ZIP 条目缺少 UTF-8 标志：{path}:{info.filename}")


def package_all(output_dir: Path, dll_path: Path, force: bool) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    indexed_packages: list[dict[str, Any]] = []
    planned: list[tuple[Path, dict[str, bytes], dict[str, Any]]] = []

    for spec in PACKAGE_SPECS:
        entries, package = build_entries(spec, dll_path)
        version = str(package["version"])
        if spec.requires_dll and version != cargo_version():
            raise ValueError(
                f"core manifest 版本 {version} 与 Cargo.toml 版本 {cargo_version()} 不一致"
            )
        destination = output_dir / f"{spec.asset_stem}-v{version}.zip"
        if destination.exists() and not force:
            raise FileExistsError(f"目标包已存在，使用 --force 覆盖：{destination}")
        planned.append((destination, entries, package))

    for destination, entries, package in planned:
        write_zip(destination, entries)
        archive_bytes = destination.read_bytes()
        indexed_packages.append(
            {
                **package,
                "file": destination.name,
                "size": len(archive_bytes),
                "sha256": sha256_bytes(archive_bytes),
            }
        )

    index = {
        "schema_version": 1,
        "release": "1.02",
        "packages": indexed_packages,
    }
    index_path = output_dir / "package-index.json"
    index_path.write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return index


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="构建 1.02 协议 v2 增量包")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--dll", type=Path, default=DEFAULT_DLL)
    parser.add_argument("--force", action="store_true", help="覆盖已存在的 ZIP")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        index = package_all(args.output_dir.resolve(), args.dll.resolve(), args.force)
    except (FileExistsError, FileNotFoundError, OSError, ValueError) as exc:
        print(f"[FAIL] {exc}")
        return 1

    for package in index["packages"]:
        print(
            f"[OK] {package['file']} | {package['id']} {package['version']} | "
            f"{package['sha256']}"
        )
    print(f"[OK] {args.output_dir.resolve() / 'package-index.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
