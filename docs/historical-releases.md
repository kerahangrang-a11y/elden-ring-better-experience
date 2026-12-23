# Historical Releases

Historical packages are binary snapshots for compatibility rollback and comparison. They are not a complete source history, may not support the current game/Convergence/me3 baseline, and may contain bugs fixed in later versions. Prefer `v1.04.0` unless you specifically need an older milestone.

## Main Release: `v1.04.0`

Release assets:

- `BetterExperience-Public-Bundle-v1.04.0.zip`
- `BetterExperience-Public-Update-v1.04.0-from-v1.03.0.zip`
- Bundle and update `release-manifest.json` / `package-index.json` sidecars
- `LICENSE`, `THIRD_PARTY_NOTICES.md`, `AI_DISCLOSURE.md`, and `SHA256SUMS.txt`

The public bundle contains Core `1.1.0`, Enemy Health Balance `1.3.0`, Spirit Ash Contract `1.1.1`, Boss Reinforcements `2.1.0`, Boss Priority Plans `1.2.0`, and Ash Encounters `1.1.0`. The adjacent update is validated against the published `v1.03.0` package index. Fixed-save single-player L2 and 5+3-minute single-player performance samples remain explicitly deferred and are not claimed as passed.

## Previous Release: `v1.03.0`

Release assets:

- `BetterExperience-Public-Bundle-v1.03.0.zip`
- `BetterExperience-Public-Update-v1.03.0-from-v1.02.0.zip`
- Bundle and update `release-manifest.json` / `package-index.json` sidecars
- `LICENSE`, `THIRD_PARTY_NOTICES.md`, `AI_DISCLOSURE.md`, and `SHA256SUMS.txt`

The public bundle contains Core `1.0.1`, Enemy Health Balance `1.2.1`, Spirit Ash Contract `1.1.1`, Boss Reinforcements `2.0.3`, Boss Priority Plans `1.1.3`, and Ash Encounters `1.0.2`. The adjacent update is validated against the published `v1.02.0` package index and is installed through the optional manager's transaction path. Restricted upstream components and game-derived data remain excluded.

## Previous Release: `v1.02.0`

Release assets:

- `WorseExperience-BossReinforcements-v1.2.17.zip`
- `WorseExperience-BossPriorityPlans-v1.0.1.zip`
- `WorseExperience-SpiritAshAttraction-v1.0.13.zip`
- `BetterExperience-SpiritAshContract-v1.0.10.zip`
- `package-index.json`
- `SHA256SUMS.txt`

The three protocol v2 packages use the “更坏的体验 / Worse Experience” public series name. Their filenames are portable ASCII names, while manager display names remain Chinese; internal `better-exp-*` IDs and `BetterExperience.*` DLL/INI paths remain unchanged for protocol and profile compatibility. Each archive includes its own `plugin.json`, `config.schema.json`, and effective INI/DLL files; the manager can install, enable, disable, configure, and remove the packages independently. The package index records per-file and per-archive SHA-256 hashes. `SpiritAshContract` `1.0.10` is included to align the public binary asset with the source version already published in the repository.

## Historical Stable Release: `v0.98.0`

Releases assets:

- `BetterExperience-Bundle-v0.98.0.zip`
- `BetterExperience-SpiritAshContract-v1.0.9.zip`
- `BetterExperience-BossReinforcements-v1.2.13.zip`
- `BetterExperience-BossPriorityPlans-v1.0.0.zip`
- `BetterExperience-SpiritAshAttraction-v1.0.12.zip`
- `BetterExperience-EnemyHealthBalance-v1.1.0.zip`
- `SHA256SUMS.txt`

The `Boss Reinforcements` historical release contains `BetterExperience.BossReinforcements.dll`, its base INI, and the companion `BetterExperience.BossReinforcements.Plans.ini` / `BetterExperience.SpiritAshAttraction.ini` files. Individual config assets are also provided for users who manage those options separately.

## Historical Release: `v0.98.0-history`

This prerelease contains selected older, safely redistributable native/INI snapshots:

| Component | Historical versions |
|---|---|
| Spirit Ash Contract | `1.0.0`, `1.0.2`, `1.0.4`, `1.0.7` |
| Boss Reinforcements | `1.0.0`, `1.1.0`, `1.2.0`, `1.2.3`, `1.2.7`, `1.2.8`, `1.2.11` |
| Spirit Ash Attraction | `1.0.0`, `1.0.2`, `1.0.8`, `1.0.10` |
| Boss Priority Plans | `1.0.0` only; current asset is in `v0.98.0` |
| Enemy Health Balance | `1.0.0` |

Each asset is named `BetterExperience-<Component>-v<Version>.zip`, uses the standard me3 `natives/`/`config/` layout, includes a short component notice, and has its checksum listed in `SHA256SUMS-history.txt`.

## Historical Packages Not Uploaded

The following historical payloads are intentionally not attached:

- `PersistentBuffs` and `InfiniteWeaponBuffs`: upstream license missing.
- `CameoIntel`: historical packages contain modified `regulation.bin`/message data and the available tool source is not a clean public implementation.
- `DeathRunes`, `GreatRuneLantern`, `KeepStatuses`: historical packages contain modified Convergence base scripts; their original HKS modules/hooks are available as source in the repository.
- `BolusStatusRework`: historical package contains modified game/Convergence regulation, messages, and a base script; source modules/hooks are available in the repository.

These omissions are deliberate risk controls, not an assertion that the private development history does not exist.
