#!/usr/bin/env python3
"""Validate public Better Experience repository boundaries and disclosures."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_SUFFIXES = {
    ".dll",
    ".exe",
    ".pdb",
    ".bin",
    ".dcx",
    ".bnd",
    ".sl2",
    ".co2",
    ".zip",
    ".7z",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".log",
}
FORBIDDEN_DIRS = {
    ".git",
    "target",
    "obj",
    "build",
    "out",
    "dist",
    "%localappdata%",
    "__pycache__",
    ".venv",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "release-staging",
}
TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".toml",
    ".json",
    ".yml",
    ".yaml",
    ".rs",
    ".py",
    ".cmd",
    ".ps1",
    ".ini",
}
REQUIRED_FILES = [
    "README.md",
    "README.en.md",
    "AI_DISCLOSURE.md",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "CHANGELOG.md",
    "SECURITY.md",
    "docs/installation-me3.md",
    "docs/compatibility.md",
    "docs/historical-releases.md",
    "docs/not-published.md",
    "profile-snippet.me3",
    "start-better-experience.cmd",
    "manifest/bundle-v0.98.0.json",
    "manifest/bundle-v1.02.0.json",
    "manager/.gitignore",
    "manager/README.md",
    "manager/pyproject.toml",
    "manager/config/manager.example.toml",
    "manager/docs/architecture.md",
    "manager/docs/data-protocols.md",
    "manager/schemas/plugin-manifest.schema.json",
    "manager/schemas/plugin-config.schema.json",
    "manager/src/er_mod_manager/cli.py",
    "manager/src/er_mod_manager/services/activations.py",
    "manager/src/er_mod_manager/ui/app.py",
    "manager/启动管理器.cmd",
]

FORBIDDEN_RELATIVE_PATHS = {
    "manager/config/manager.toml",
    "manager/MODLOG.md",
    "manager/tools/verify_all_packs.py",
}

SECRET_PATTERNS = [
    re.compile(r"oc_sk_[A-Za-z0-9_]{16,}"),
    re.compile(r"gho_[A-Za-z0-9_]{16,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
PERSONAL_PATH_PATTERNS = [
    re.compile(r"[Dd]:[\\/]convergence modding"),
    re.compile(r"[Dd]:[\\/]convergence1\.0"),
    re.compile(r"[Cc]:[\\/]Users[\\/]空想家"),
    re.compile(r"76561199483879698"),
    re.compile(r"\b(?:BYDBoy|RUNBoy)\b", re.IGNORECASE),
]


def read_json_object(path: Path, errors: list[str]) -> dict[str, object] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"invalid JSON file {path.relative_to(ROOT)}: {exc}")
        return None
    if not isinstance(data, dict):
        errors.append(f"JSON root is not an object: {path.relative_to(ROOT)}")
        return None
    return data


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)


def main() -> int:
    errors: list[str] = []
    total_bytes = 0
    file_count = 0

    for relative in REQUIRED_FILES:
        if not (ROOT / relative).is_file():
            errors.append(f"missing required file: {relative}")

    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        parts_lower = {part.lower() for part in relative.parts}
        if ".git" in parts_lower:
            continue
        file_count += 1
        total_bytes += path.stat().st_size
        if any(part.lower() in FORBIDDEN_DIRS for part in relative.parts[:-1]):
            errors.append(f"forbidden generated directory in repository: {relative}")
        if relative.as_posix() in FORBIDDEN_RELATIVE_PATHS:
            errors.append(f"forbidden private/local manager file: {relative}")
        suffix = path.suffix.lower()
        if suffix in FORBIDDEN_SUFFIXES:
            errors.append(f"forbidden runtime/game/binary artifact: {relative}")
        if path.name.lower() == ".env":
            errors.append(f"forbidden env file: {relative}")
        if path.stat().st_size > 10 * 1024 * 1024:
            errors.append(f"file exceeds 10 MiB public-repo limit: {relative}")

        if suffix in TEXT_SUFFIXES and relative.as_posix() != "scripts/validate_repo.py":
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                text = path.read_text(encoding="utf-8", errors="ignore")
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    errors.append(f"possible secret/token pattern: {relative}")
            for pattern in PERSONAL_PATH_PATTERNS:
                if pattern.search(text):
                    errors.append(f"hardcoded personal path: {relative}")

    historical_manifest_path = ROOT / "manifest" / "bundle-v0.98.0.json"
    if historical_manifest_path.is_file():
        manifest = read_json_object(historical_manifest_path, errors)
        if manifest is not None:
            if manifest.get("bundle_version") != "0.98.0":
                errors.append("historical manifest bundle_version is not 0.98.0")
            if manifest.get("distribution", {}).get("custom_mod_manager_required") is not False:
                errors.append("historical manifest must state that no custom mod manager is required")

    current_manifest_path = ROOT / "manifest" / "bundle-v1.02.0.json"
    if current_manifest_path.is_file():
        manifest = read_json_object(current_manifest_path, errors)
        if manifest is not None:
            if manifest.get("bundle_version") != "1.02.0":
                errors.append("current manifest bundle_version is not 1.02.0")
            if manifest.get("distribution", {}).get("custom_mod_manager_required") is not False:
                errors.append("current manifest must state that no custom mod manager is required")

            manager = manifest.get("optional_manager")
            if not isinstance(manager, dict):
                errors.append("current manifest is missing optional_manager metadata")
            else:
                if manager.get("included") is not True:
                    errors.append("optional manager must be marked as included")
                if manager.get("source_path") != "manager/":
                    errors.append("optional manager source_path must be manager/")
                if manager.get("version") != "0.1.0":
                    errors.append("optional manager version must be 0.1.0")
                if manager.get("source_only") is not True:
                    errors.append("optional manager must be marked source_only")
                if manager.get("runtime_dependency") is not False:
                    errors.append("optional manager must not be a runtime dependency")
                if manager.get("requires_me3") is not True:
                    errors.append("optional manager must document its me3 runtime dependency")
                if manager.get("bundled_me3") is not False:
                    errors.append("optional manager must state that me3 is not bundled")
                if manager.get("requires_python") != ">=3.12":
                    errors.append("optional manager must document Python 3.12 or newer")
                if manager.get("requires_uv") is not True:
                    errors.append("optional manager must document its uv requirement")

            components = manifest.get("components")
            if not isinstance(components, list):
                errors.append("current manifest components must be a list")
            else:
                component_versions = {
                    item.get("id"): item.get("version")
                    for item in components
                    if isinstance(item, dict)
                }
                expected_versions = {
                    "better-exp-spirit-ash-contract": "1.0.10",
                    "better-exp-boss-reinforcements": "1.2.17",
                    "better-exp-boss-priority-plans": "1.0.1",
                    "better-exp-spirit-ash-attraction": "1.0.13",
                    "better-exp-enemy-health-balance": "1.1.0",
                }
                for component_id, expected_version in expected_versions.items():
                    if component_versions.get(component_id) != expected_version:
                        errors.append(
                            f"current manifest version mismatch for {component_id}: "
                            f"expected {expected_version}"
                        )

            main_release = manifest.get("main_release")
            assets = main_release.get("assets") if isinstance(main_release, dict) else None
            if not isinstance(assets, list):
                errors.append("current manifest main_release.assets must be a list")
            else:
                expected_assets = {
                    "WorseExperience-BossReinforcements-v1.2.17.zip",
                    "WorseExperience-BossPriorityPlans-v1.0.1.zip",
                    "WorseExperience-SpiritAshAttraction-v1.0.13.zip",
                    "BetterExperience-SpiritAshContract-v1.0.10.zip",
                    "package-index.json",
                    "SHA256SUMS.txt",
                }
                missing_assets = sorted(expected_assets - set(assets))
                if missing_assets:
                    errors.append(f"current manifest is missing release assets: {missing_assets}")

    readme = ROOT / "README.md"
    if readme.is_file() and "Codex" not in readme.read_text(encoding="utf-8"):
        errors.append("README.md is missing AI development disclosure")

    cmd = ROOT / "start-better-experience.cmd"
    if cmd.is_file() and b"\r\n" not in cmd.read_bytes():
        errors.append("start-better-experience.cmd must use CRLF line endings")

    print(f"files={file_count} total_mib={total_bytes / (1024 ** 2):.2f}")
    if errors:
        for error in errors:
            print(f"FAIL: {error}")
        return 1
    print("PASS: Better Experience public repository validation succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
