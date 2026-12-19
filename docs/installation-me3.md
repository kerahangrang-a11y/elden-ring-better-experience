# Installation With Plain me3

This repository does not publish a custom mod manager. Better Experience releases are standard me3 native mods/configurations and work with an existing Convergence or Convergence + Seamless profile.

## Bundle Layout

After extracting `BetterExperience-Bundle-v0.98.0.zip`, you should have:

```text
BetterExperience-v0.98.0/
  natives/
    BetterExperience.SpiritAshes.dll
    BetterExperience.SpiritAshes.ini
    BetterExperience.BossReinforcements.dll
    BetterExperience.BossReinforcements.ini
    BetterExperience.BossReinforcements.Plans.ini
    BetterExperience.SpiritAshAttraction.ini
    BetterExperience.EnemyHealthBalance.dll
    BetterExperience.EnemyHealthBalance.ini
  start-better-experience.cmd
  profile-snippet.me3
  README.md
  LICENSE
  THIRD_PARTY_NOTICES.md
```

Recommended location:

```text
ELDEN RING/Game/BetterExperience/
```

Rename the extracted folder to `BetterExperience` if you want to use the default paths in `start-better-experience.cmd` and `profile-snippet.me3`.

## Option A: One-Click Launcher

With the bundle at `Game\BetterExperience`, keep your existing `.me3` profile and run:

```cmd
start-better-experience.cmd
```

Defaults:

- `me3.exe`: `..\me3\Windows\me3.exe` relative to the bundle
- base profile: `..\me3\convergence - seamless.me3` relative to the bundle
- savefile: whatever your base profile specifies; if it does not specify one, pass `ER0000.co2` as the third argument when using Seamless Co-op

Custom layout:

```cmd
start-better-experience.cmd "<base-profile.me3>" "<path-to-me3.exe>" [savefile]
```

The launcher calls `me3.exe launch --profile ... --native ...` and does not modify your base profile. The `--native` entries are appended to the packages/natives compiled from that profile.

## Option B: Manual me3 CLI

```cmd
"<game>\me3\Windows\me3.exe" launch ^
  --profile "<game>\me3\convergence - seamless.me3" ^
  --native "<game>\BetterExperience\natives\BetterExperience.SpiritAshes.dll" ^
  --native "<game>\BetterExperience\natives\BetterExperience.BossReinforcements.dll" ^
  --native "<game>\BetterExperience\natives\BetterExperience.EnemyHealthBalance.dll"
```

`--package` and `--native` are repeatable options in me3 0.13.0. `--profile` may be a profile name in the me3 profile directory or a path to a `.me3` file. If the base profile does not set a savefile, add:

```cmd
--savefile ER0000.co2
```

For Seamless Co-op, use a base profile that already contains the user's normal Convergence + Seamless configuration. Use the single-player profile or a profile without Seamless when testing a minimal setup.

## Option C: Persistent Profile

Append the `[[natives]]` entries from [profile-snippet.me3](../profile-snippet.me3) to a copy of your existing base profile, or create a separate profile that includes your normal Convergence/Seamless configuration. Do not overwrite the only copy of your profile.

- Relative paths in a `.me3` file are resolved from the directory containing the `.me3` file.
- Absolute paths are supported but are less portable.
- `optional = false` makes a missing DLL a launch error; change it deliberately if you want a partial installation.
- `load_early` or `initializer` options should only be added when the component documentation explicitly says they are required.

## Disabling or Removing Components

- To temporarily disable a native component, remove its `--native` argument or its matching `[[natives]]` block.
- `BetterExperience.BossReinforcements.Plans.ini` and `BetterExperience.SpiritAshAttraction.ini` are optional companion files. They must remain next to `BetterExperience.BossReinforcements.dll`; remove or rename the optional INI to stop that sub-feature.
- To uninstall the whole bundle, exit the game, remove the Better Experience native arguments/profile entries, and delete the `BetterExperience` folder.
- Restore your saved `.me3` profile and save backup if you modified them.

## Source-Only Components

Death Runes, Great Rune Lantern, Keep Statuses, and Bolus Status Rework are source-only in this repository. Their historical ready-to-run overlays contain modified Convergence or game data and are intentionally not redistributed. See each component README for the original HKS module and hook files; build or patch them against your own legally installed Convergence files.

## Verification

- `me3.exe profile show -f "<profile>"` should parse the profile.
- Check the me3 launch log for loaded native paths and any missing-DLL errors.
- Verify one feature at a time in an offline test save before normal play.
- Restore your save snapshot after testing if you changed the test character.
