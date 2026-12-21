from __future__ import annotations

from pathlib import Path

from er_mod_manager.adapters.me3 import (
    EntryKind,
    EntryState,
    load_me3_profile,
    profile_to_dict,
    scan_me3_profiles,
    scan_profile_dirs,
)


def test_loads_package_and_native_flags(tmp_path: Path) -> None:
    game_dir = tmp_path / "Game"
    profiles_dir = game_dir / "me3"
    profiles_dir.mkdir(parents=True)
    mod_dir = game_dir / "mod"
    (mod_dir / "dll").mkdir(parents=True)
    (mod_dir / "dll" / "ErdTools.dll").write_bytes(b"dll")

    profile_path = profiles_dir / "convergence.me3"
    profile_path.write_text(
        """
profileVersion = "v1"
savefile = "ER0000.cnv"

[[supports]]
game = "eldenring"

[[package]]
id = "convergence-er"
path = "./../mod"

[[natives]]
path = "./../mod/dll/ErdTools.dll"
load_early = true
optional = false
""".strip(),
        encoding="utf-8",
    )

    profile = load_me3_profile(profile_path)

    assert profile.valid
    assert profile.profile_version == "v1"
    assert profile.save_file == "ER0000.cnv"
    assert profile.supported_games == ("eldenring",)
    assert len(profile.packages) == 1
    assert profile.packages[0].kind is EntryKind.PACKAGE
    assert profile.packages[0].identifier == "convergence-er"
    assert profile.packages[0].state is EntryState.OK
    assert profile.packages[0].resolved_path == mod_dir.resolve()
    assert profile.natives[0].identifier == "ErdTools"
    assert profile.natives[0].load_early is True
    assert profile.natives[0].state is EntryState.OK


def test_marks_missing_required_and_optional_entries(tmp_path: Path) -> None:
    profiles_dir = tmp_path / "Game" / "me3"
    profiles_dir.mkdir(parents=True)
    profile_path = profiles_dir / "missing.me3"
    profile_path.write_text(
        """
profileVersion = "v1"

[[supports]]
game = "eldenring"

[[package]]
id = "base"
path = "../missing-mod"

[[natives]]
path = "../SeamlessCoop/ersc.dll"

[[natives]]
path = "../optional.dll"
optional = true

[[natives]]
path = "../disabled.dll"
enabled = false
""".strip(),
        encoding="utf-8",
    )

    profile = load_me3_profile(profile_path)

    assert not profile.valid
    assert [entry.identifier for entry in profile.missing_required] == ["base", "ersc"]
    assert [entry.identifier for entry in profile.missing_optional] == ["optional"]
    assert profile.natives[2].state is EntryState.DISABLED
    assert [warning for warning in profile.warnings] == []


def test_parse_error_is_reported_instead_of_crashing(tmp_path: Path) -> None:
    profile_path = tmp_path / "broken.me3"
    profile_path.write_text('profileVersion = "v1"\n[[natives]\npath = 1', encoding="utf-8")

    profile = load_me3_profile(profile_path)

    assert not profile.valid
    assert profile.parse_error is not None
    assert profile.packages == ()
    assert profile.natives == ()


def test_scans_profiles_in_stable_order_and_serializes(tmp_path: Path) -> None:
    profiles_dir = tmp_path / "me3"
    profiles_dir.mkdir()
    for name in ("z-last.me3", "a-first.me3"):
        (profiles_dir / name).write_text('profileVersion = "v1"\n', encoding="utf-8")

    profiles = scan_me3_profiles(profiles_dir)

    assert [profile.path.name for profile in profiles] == ["a-first.me3", "z-last.me3"]
    payload = profile_to_dict(profiles[0])
    assert payload["name"] == "a-first"
    assert payload["valid"] is True


def test_scans_and_deduplicates_multiple_profile_directories(tmp_path: Path) -> None:
    static_dir = tmp_path / "static"
    generated_dir = tmp_path / "generated"
    static_dir.mkdir()
    generated_dir.mkdir()
    (static_dir / "convergence.me3").write_text('profileVersion = "v1"\n', encoding="utf-8")
    (generated_dir / "convergence-managed.me3").write_text(
        'profileVersion = "v1"\n', encoding="utf-8"
    )

    profiles = scan_profile_dirs((static_dir, generated_dir, static_dir))

    assert [profile.path.name for profile in profiles] == [
        "convergence-managed.me3",
        "convergence.me3",
    ]
