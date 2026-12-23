# Compatibility and Offline Boundaries

## Tested Baseline

| Item | Tested value |
|---|---|
| ELDEN RING | 1.17.2 / `eldenring.exe` 2.7.2.0 |
| Convergence | 3.x |
| me3 | 0.13.0 |
| Seamless Co-op | 2.0.3, local/friends-only testing |
| Operating system | Windows x64, offline mode |

Other game, Convergence, me3, or operating-system versions are untested. A game or overhaul update can move native RVAs, Param layouts, HKS paths, or script entry points.

## Manager Requirements

The ER Mod Manager is optional and source-only. It depends on a user-installed, working `me3` 0.13.0 executable and an existing `.me3` profile; it does not bundle `me3.exe`, replace me3, or launch through `start_protected_game.exe`. Running the manager requires Windows x64, Python 3.12+, and `uv`; install GUI dependencies with `uv sync --extra gui`. Without Python/uv, use a plain me3 profile instead.

## Offline and Seamless Co-op

- These mods are **offline only**. Keep Easy Anti-Cheat disabled and do not use them in official online mode or an EAC-protected session.
- Seamless Co-op support means local/private host-and-friends sessions using Seamless Co-op, not official matchmaking. Back up saves and test without Seamless first.
- This repository does not distribute me3, Seamless Co-op, game executables, original game archives, or saves.

## Load Order and Known Boundaries

- Add Better Experience native entries on top of an existing Convergence profile; use your own single-player or test profile first.
- Do not load two native plugins that claim the same hook or function unless their compatibility is documented.
- Do not place original-game `regulation.bin` files in the repository or overwrite the root `Game/regulation.bin`; script/Param overlays must be built against the user's own files and tested in isolation.
- Load `BetterExperience.Core.dll` first with `load_early = true`; public modules require Core and fail closed when it is unavailable. In plain me3 mode, keep the public DLLs and their INI files in one directory and start from [profile-snippet.me3](../profile-snippet.me3).
- `AshEncounters` and `BossPriorityPlans` are independent protocol v2 packages. The legacy `better-exp-spirit-ash-attraction` package is retired and migrated to `better-exp-ash-encounters` by the manager.
- Protocol v2 packages validate `mod/plugins/activation.json` when present. Missing snapshots preserve legacy behavior; malformed, unknown-version, or mismatched snapshots fail closed. The optional manager rebuilds the snapshot from the effective package state.
- The public channel excludes `PersistentBuffs`, `InfiniteWeaponBuffs`, game-derived Cameo Intel data, saves, logs, local configuration, and developer paths.
- Version 1.04 is a single-player release baseline with fail-closed host-authority infrastructure. Fixed-save single-player L2 and 5+3-minute single-player performance samples were explicitly deferred to manual follow-up and are not claimed as passed; full shared Co-op remains in 1.05.
- Legacy HKS source modules (Great Rune Lantern, Keep Statuses, Death Runes, Bolus Status Rework) depend on the user's local Convergence script layout and are provided without modified base scripts.

## Current Public Component Versions (v1.04.0)

| Component | Version | Distribution |
|---|---:|---|
| Experience Core | 1.1.0 | Public native release |
| Enemy Health Balance | 1.3.0 | Public native release |
| Spirit Ash Contract | 1.1.1 | Public native release |
| Worse Experience: Boss Reinforcements | 2.1.0 | Public native release |
| Worse Experience: Boss Priority Plans | 1.2.0 | Public native release |
| Worse Experience: Ash Encounters | 1.1.0 | Public native release |
| ER Mod Manager | 0.1.0 | Optional source under `manager/`; depends on me3, Python 3.12+, and uv |
| Death Runes | 1.0.0 | Source-only HKS module/hook |
| Great Rune Lantern | 1.0.0 | Source-only legacy HKS module/hook |
| Keep Statuses | 1.0.0 | Source-only legacy HKS module/hook |
| Bolus Status Rework | 1.0.0 | Source-only HKS module/hook |

Withheld components and reasons are listed in [not-published.md](not-published.md).
