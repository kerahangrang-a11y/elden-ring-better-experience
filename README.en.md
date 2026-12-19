# Better Experience for ELDEN RING / Convergence

[中文 README](README.md)

The **Better Experience** series contains gameplay and quality-of-life extensions for the ELDEN RING **Convergence** overhaul. The tested baseline is **ELDEN RING 1.17.2 (2.7.2.0) + Convergence 3.x + me3 0.13.0**. Some features target local/friends-only **Seamless Co-op 2.0.3** sessions.

This repository contains original source code, build scripts, configuration templates, documentation, and reviewed historical release assets. It does **not** publish a custom mod manager and does not include the game, original game data, saves, logs, or unlicensed third-party code. Users only need a legitimate copy of the game, their Convergence/me3 setup, and standard me3 loading.

## AI Disclosure

Requirements, constraints, tests, and acceptance criteria were provided by the project owner. Code, configuration notes, build scripts, text, and documentation were substantially assisted by the AI coding assistant **Codex** using the model/provider configured by the owner at the time. AI output may contain errors or omissions. Back up your complete save directory and test offline. See [AI_DISCLOSURE.md](AI_DISCLOSURE.md).

## Environment and Boundaries

- Tested against **ELDEN RING 1.17.2 / 2.7.2.0, Convergence 3.x, me3 0.13.0**; other versions are untested.
- **Offline only** (Easy Anti-Cheat disabled), or local/friends-only Seamless Co-op. Do not use in official online mode, EAC-protected mode, or competitive online services.
- Back up your save directory before installing. Do not overwrite the root `Game/regulation.bin`. Compatibility with every overhaul, native DLL, map, or graphics mod is not guaranteed.
- This project is not affiliated with FromSoftware, Bandai Namco, Convergence, me3, or Seamless Co-op.

## Public Components

The current release includes the MIT/Apache-compatible native components and original configuration/source modules documented in the Chinese README. The following components are intentionally withheld from this public repository:

- `better-exp-persistent-buffs` and `better-exp-infinite-weapon-buffs`: derived from `imCioco/EldenRing-Modding`, which currently provides no LICENSE file; no source or binaries are redistributed without permission or an independent rewrite.
- `better-exp-cameo-intel`: withheld until a clean, game-data-free tool and patch workflow is ready.
- Ready-to-run historical overlays that contain modified Convergence or game data are not published; original HKS modules and hooks are provided where appropriate.
- `expanded-talisman-slots` is outside the Better Experience series and is not included.

See [docs/not-published.md](docs/not-published.md) for details.

## Installation With Plain me3

No custom mod manager is required.

1. Download `BetterExperience-Bundle-v0.98.0.zip` and extract it to `Game\BetterExperience`.
2. Keep your existing Convergence or Convergence + Seamless `.me3` profile.
3. Run `start-better-experience.cmd`. It invokes `me3.exe launch --profile ... --native ...` and overlays only the Better Experience native DLLs on top of your base profile.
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

The `v0.98.0-history` pre-release preserves safe historical DLL/INI milestones for Spirit Ash Contract, Boss Reinforcements, Spirit Ash Attraction, Boss Priority Plans, and Enemy Health Balance. These are binary snapshots, not a complete source history; prefer the latest release. See [docs/historical-releases.md](docs/historical-releases.md).

## Licenses and Credits

Original code not covered by upstream licenses is provided under the MIT License in [LICENSE](LICENSE). Upstream licenses, copyright notices, and per-component third-party notices are preserved in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and component directories:

- Spirit Ash Contract: based on ArialSenki/Multiple Spirit Ashes (MIT OR Apache-2.0).
- Boss Reinforcements / Spirit Ash Attraction / Boss Priority Plans: based on ArialSenki/NpcSpawner (MIT OR Apache-2.0), with Smithbox and `fromsoftware-rs` notices.
- Enemy Health Balance: Boss rule and `NpcParam.hp` approach informed by ArialSenki/NativeTweaks (MIT), with `fromsoftware-rs` notices.

See [docs/installation-me3.md](docs/installation-me3.md), [docs/compatibility.md](docs/compatibility.md), and [AI_DISCLOSURE.md](AI_DISCLOSURE.md).
