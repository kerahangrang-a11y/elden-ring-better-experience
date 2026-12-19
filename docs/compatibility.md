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

## Offline and Seamless Co-op

- These mods are **offline only**. Keep Easy Anti-Cheat disabled and do not use them in official online mode or an EAC-protected session.
- Seamless Co-op support means local/private host-and-friends sessions using Seamless Co-op, not official matchmaking. Back up saves and test without Seamless first.
- This repository does not distribute me3, Seamless Co-op, game executables, original game archives, or saves.

## Load Order and Known Boundaries

- Add Better Experience native entries on top of an existing Convergence profile; use your own single-player or test profile first.
- Do not load two native plugins that claim the same hook or function unless their compatibility is documented.
- Do not place original-game `regulation.bin` files in the repository or overwrite the root `Game/regulation.bin`; script/Param overlays must be built against the user's own files and tested in isolation.
- `BetterExperience.BossReinforcements.Plans.ini` and `BetterExperience.SpiritAshAttraction.ini` are optional companion files for `BetterExperience.BossReinforcements.dll`; keep them in the same directory.
- Legacy HKS source modules (Great Rune Lantern, Keep Statuses, Death Runes, Bolus Status Rework) depend on the user's local Convergence script layout and are provided without modified base scripts.

## Current Public Component Versions

| Component | Version | Distribution |
|---|---:|---|
| Spirit Ash Contract | 1.0.9 | Source + native release |
| Boss Reinforcements | 1.2.13 | Source + native release |
| Boss Priority Plans | 1.0.0 | Config source + release asset |
| Spirit Ash Attraction | 1.0.12 | Config source + release asset |
| Enemy Health Balance | 1.1.0 | Source + native release |
| Death Runes | 1.0.0 | Source-only HKS module/hook |
| Great Rune Lantern | 1.0.0 | Source-only legacy HKS module/hook |
| Keep Statuses | 1.0.0 | Source-only legacy HKS module/hook |
| Bolus Status Rework | 1.0.0 | Source-only HKS module/hook |

Withheld components and reasons are listed in [not-published.md](not-published.md).
