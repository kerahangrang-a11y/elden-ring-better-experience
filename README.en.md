# Better Experience for ELDEN RING / Convergence

[中文 README](README.md)

The **Better Experience** series and its challenge-focused **Worse Experience** branch contain gameplay and quality-of-life extensions for the ELDEN RING **Convergence** overhaul. The tested baseline is **ELDEN RING 1.17.2 (2.7.2.0) + Convergence 3.x + me3 0.13.0**. Some features target local/friends-only **Seamless Co-op 2.0.3** sessions.

This repository contains original source code, build scripts, configuration templates, protocol v2 release metadata, documentation, the optional manager source, and reviewed historical release assets. It does **not** include the game, original game data, saves, runtime logs, machine-specific configuration, or unlicensed third-party code. Native DLLs can still be loaded by a standard me3 profile without the manager. **The optional manager depends on a user-installed me3 0.13.0 executable and profile; it does not bundle `me3.exe`. It is source-only and requires Windows x64, Python 3.12+, and `uv`.**

## AI Disclosure

Requirements, constraints, tests, and acceptance criteria were provided by the project owner. Code, configuration notes, build scripts, text, and documentation were substantially assisted by the AI coding assistant **Codex** using the model/provider configured by the owner at the time. AI output may contain errors or omissions. Back up your complete save directory and test offline. See [AI_DISCLOSURE.md](AI_DISCLOSURE.md).

## Environment and Boundaries

- Tested against **ELDEN RING 1.17.2 / 2.7.2.0, Convergence 3.x, me3 0.13.0**; other versions are untested.
- **Offline only** (Easy Anti-Cheat disabled), or local/friends-only Seamless Co-op. Do not use in official online mode, EAC-protected mode, or competitive online services.
- Back up your save directory before installing. Do not overwrite the root `Game/regulation.bin`. Compatibility with every overhaul, native DLL, map, or graphics mod is not guaranteed.
- This project is not affiliated with FromSoftware, Bandai Namco, Convergence, me3, or Seamless Co-op.

## Public Components in v1.04.0

The `v1.04.0` release includes **Experience Core** `1.1.0`, **Enemy Health Balance** `1.3.0`, **Spirit Ash Contract** `1.1.1`, **Worse Experience: Boss Reinforcements** `2.1.0`, **Worse Experience: Boss Priority Plans** `1.2.0`, **Worse Experience: Ash Encounters** `1.1.0`, and the optional manager source under `manager/`. Internal `better-exp-*` IDs and `BetterExperience.*` runtime filenames remain unchanged for protocol and profile compatibility. The following components are intentionally withheld from this public repository:

- `better-exp-persistent-buffs` and `better-exp-infinite-weapon-buffs`: derived from `imCioco/EldenRing-Modding`, which currently provides no LICENSE file; no source or binaries are redistributed without permission or an independent rewrite.
- `better-exp-cameo-intel`: withheld until a clean, game-data-free tool and patch workflow is ready.
- Ready-to-run historical overlays that contain modified Convergence or game data are not published; original HKS modules and hooks are provided where appropriate.
- `expanded-talisman-slots` is outside the Better Experience series and is not included.

See [docs/not-published.md](docs/not-published.md) for details.

## Installation: v1.04.0 Public Release

`v1.04.0` publishes the six-component bundle `BetterExperience-Public-Bundle-v1.04.0.zip` and the adjacent `BetterExperience-Public-Update-v1.04.0-from-v1.03.0.zip` upgrade from the published `v1.03.0` baseline. Version 1.04 is a single-player baseline with host-authority and fail-closed infrastructure; real two/three-player shared generation, ERSC six-axis validation, and cross-client performance remain in 1.05.

The fixed-save single-player L2 regression and the 5-minute plus 5+3-minute performance samples were explicitly deferred to manual follow-up and are **not** claimed as passed by this release. No full Seamless Co-op claim is made.

Use the manager workflow below with the 1.04 bundle or update archive. Applied updates validate the v1.03 baseline, create a rollback snapshot, preserve user configuration, rebuild the managed profile and activation snapshot, roll back on failure, and treat repeated updates as a no-op.

## Previous Installation: v1.03.0 Public Release

`v1.03.0` publishes the six-component public bundle `BetterExperience-Public-Bundle-v1.03.0.zip` and the adjacent `BetterExperience-Public-Update-v1.03.0-from-v1.02.0.zip` upgrade from the official `v1.02.0` baseline. The public channel excludes `PersistentBuffs`, `InfiniteWeaponBuffs`, and game-derived Cameo Intel data.

With the optional manager:

```powershell
cd manager
uv sync --extra gui
uv run er-mod-manager release-verify "<zip>" --json
uv run er-mod-manager release-install "<zip>" --config "<manager.toml>" --apply --json
```

Without `--apply`, installation is a read-only preview. Applied updates validate the installed baseline, create a rollback snapshot, preserve user INI values, rebuild the managed profile and activation snapshot, roll back on failure, and treat an already-applied update as a no-op. Plain me3 users should follow [profile-snippet.me3](profile-snippet.me3), keeping `BetterExperience.Core.dll` first with `load_early = true`. `AshEncounters` replaces the legacy `SpiritAshAttraction` package.

## Historical Installation: v1.02.0 Packages

The manager is optional. Protocol v2 packages expose independent activation, dependency checks, and schema-backed configuration through `manager/`, while plain me3 users can still load the native DLLs directly.

1. Download the three protocol v2 packages, Spirit Ash Contract `1.0.10`, `package-index.json`, and `SHA256SUMS.txt` from the `v1.02.0` Release.
2. For manager-based installation, start `启动管理器.cmd` inside `manager/` and follow [manager/README.md](manager/README.md).
3. For plain me3, extract the required `mod/dll` files into one Better Experience directory and load the DLLs with `me3 --native`. Without a manager-generated `activation.json`, the runtime keeps legacy-compatible activation behavior.
4. If your `me3.exe` or base profile lives elsewhere:

```cmd
start-better-experience.cmd "<base-profile.me3>" "<path-to-me3.exe>" [savefile]
```

Minimal CLI form:

```cmd
me3.exe launch --profile "<base-profile.me3>" ^
  --native "<BetterExperience>\natives\BetterExperience.SpiritAshes.dll" ^
  --native "<BetterExperience>\natives\BetterExperience.BossReinforcements.dll" ^
  --native "<BetterExperience>\natives\BetterExperience.EnemyHealthBalance.dll"
```

`--profile`, `--package`, and `--native` are repeatable in me3 0.13.0. For a persistent profile, see [profile-snippet.me3](profile-snippet.me3) and [docs/installation-me3.md](docs/installation-me3.md). Relative paths in a `.me3` file are resolved from the `.me3` file's directory.

## Historical Releases

`v1.04.0` is the latest public release. `v1.03.0`, `v1.02.0`, `v0.98.0`, and the `v0.98.0-history` pre-release remain available as historical milestones. See [docs/historical-releases.md](docs/historical-releases.md).

Release records: [v1.04.0 notes](docs/releases/v1.04.0.md), [v1.04.0 manifest](manifest/bundle-v1.04.0.json), [v1.03.0 notes](docs/releases/v1.03.0.md), and [v1.03.0 manifest](manifest/bundle-v1.03.0.json).

## Licenses and Credits

Original code not covered by upstream licenses is provided under the MIT License in [LICENSE](LICENSE). Upstream licenses, copyright notices, and per-component third-party notices are preserved in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and component directories:

- Spirit Ash Contract: based on ArialSenki/Multiple Spirit Ashes (MIT OR Apache-2.0).
- Worse Experience: Boss Reinforcements / Boss Priority Plans / Spirit Ash Attraction: based on ArialSenki/NpcSpawner (MIT OR Apache-2.0), with Smithbox and `fromsoftware-rs` notices.
- Enemy Health Balance: Boss rule and `NpcParam.hp` approach informed by ArialSenki/NativeTweaks (MIT), with `fromsoftware-rs` notices.

See [docs/installation-me3.md](docs/installation-me3.md), [docs/compatibility.md](docs/compatibility.md), and [AI_DISCLOSURE.md](AI_DISCLOSURE.md).
