# Historical Releases

Historical packages are binary snapshots for compatibility rollback and comparison. They are not a complete source history, may not support the current game/Convergence/me3 baseline, and may contain bugs fixed in later versions. Prefer `v0.98.0` unless you specifically need an older milestone.

## Main Release: `v0.98.0`

Releases assets:

- `BetterExperience-Bundle-v0.98.0.zip`
- `BetterExperience-SpiritAshContract-v1.0.9.zip`
- `BetterExperience-BossReinforcements-v1.2.13.zip`
- `BetterExperience-BossPriorityPlans-v1.0.0.zip`
- `BetterExperience-SpiritAshAttraction-v1.0.12.zip`
- `BetterExperience-EnemyHealthBalance-v1.1.0.zip`
- `SHA256SUMS.txt`

The `Boss Reinforcements` release contains `BetterExperience.BossReinforcements.dll`, its base INI, and the companion `BetterExperience.BossReinforcements.Plans.ini` / `BetterExperience.SpiritAshAttraction.ini` files. Individual config assets are also provided for users who manage those options separately.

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
