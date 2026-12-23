# Components and Artifacts Not Published

This file records the public-release boundary so users and downstream maintainers do not have to guess why an item in the private development lineup is absent.

## License Hold

### `better-exp-persistent-buffs` and `better-exp-infinite-weapon-buffs`

- Origin: [imCioco/EldenRing-Modding](https://github.com/imCioco/EldenRing-Modding) (`PersistentBuffs` and `InfiniteWeaponBuffs`).
- Status at audit: the upstream repository root and the two component directories contain no LICENSE file.
- Publication decision: no derived source, DLL, historical package, or binary is published here until the upstream author grants permission or the functionality is independently rewritten.
- Credit and origin are still documented in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md); attribution is not treated as permission.

## Game-Data / Patch-Payload Hold

The following current package formats contain files copied from or derived from Elden Ring/Convergence data, so they are not committed to Git or attached as raw historical assets:

- `bolus-status-rework`: packaged `regulation.bin`, `item_dlc02.msgbnd.dcx`, and patched `Consumables.hks`;
- `better-exp-cameo-intel`: packaged `regulation.bin` and `item_dlc02.msgbnd.dcx`;
- Public `v1.03.0` and `v1.04.0` Core archives remove `mod/cameo_intel/` and its resource-package declaration instead of shipping these files; users must prepare any local overlay from their own legally installed game and Convergence files.
- `better-exp-death-runes`, `better-exp-greatrune-lantern`, `better-exp-keep-statuses`: historical packages include patched Convergence base scripts.

Original HKS modules and hook snippets are kept under `components/` where appropriate. Users who want to build a local overlay must do so against their own legally installed game/Convergence files and must back up the target files first.

## Decompiler / Tooling Hold

`better-exp-cameo-intel` is not included in the first public source release. The available local generator source contains decompiler-generated naming and references to workspace-only dependencies/XML resources, so publishing it would violate the clean-source requirement. A future clean, data-free generator can be reviewed independently.

## Out of Scope

`expanded-talisman-slots` is not branded as part of the Better Experience manager series and is not included in this repository.

## Sensitive and Local Data Exclusions

The public repository and release assets do not include:

- `manager/config/manager.toml`, `manager/MODLOG.md`, install ledgers, activation snapshots, generated profiles, launch-entry registrations, or manager audit logs;
- `install-backups`, plugin-file snapshots, `输入归档Incomed`, `Archives备份`, or local storage catalogs;
- Python `.venv` directories, caches, build output, or private workspace verification tools;
- game executables, original game archives, unpacked game data, or original saves;
- logs containing local paths, character names, or private state;
- screenshots from private test sessions;
- API keys, OAuth tokens, cookies, `.env` files, or account credentials;
- personal absolute paths or `.git` history from the private development workspace.

The public `manager/config/manager.example.toml` contains placeholder paths only. Users must create their own local configuration and keep runtime data outside the repository.
