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
    "out",
    "%localappdata%",
    "__pycache__",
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
]

SECRET_PATTERNS = [
    re.compile(r"oc_sk_[A-Za-z0-9_]{16,}"),
    re.compile(r"gho_[A-Za-z0-9_]{16,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
PERSONAL_PATH_PATTERNS = [
    re.compile(r"[Dd]:[\\/]convergence modding"),
    re.compile(r"[Cc]:[\\/]Users[\\/]空想家"),
]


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

    manifest_path = ROOT / "manifest" / "bundle-v0.98.0.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest.get("bundle_version") != "0.98.0":
                errors.append("manifest bundle_version is not 0.98.0")
            if manifest.get("distribution", {}).get("custom_mod_manager_required") is not False:
                errors.append("manifest must state that no custom mod manager is required")
        except json.JSONDecodeError as exc:
            errors.append(f"manifest JSON is invalid: {exc}")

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
