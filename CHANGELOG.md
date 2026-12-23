# Changelog

All notable changes to this repository are documented here. Historical binary snapshots are described in [docs/historical-releases.md](docs/historical-releases.md).

## [1.04.0] - 2026-12-23

### Added

- Added the `v1.04.0` public six-component bundle and the adjacent `v1.03.0 -> v1.04.0` transaction update.
- Added Core ABI 1 session, chance, state, spawn, and notification services for independently managed modules.
- Added manager release verification, release installation, workspace path rebinding, workspace path auditing, and version-pinned public Rust path-remapping build tools.

### Changed

- Updated public components to Experience Core `1.1.0`, Enemy Health Balance `1.3.0`, Spirit Ash Contract `1.1.1`, Boss Reinforcements `2.1.0`, Boss Priority Plans `1.2.0`, and Ash Encounters `1.1.0`.
- Shared spawn modules now fail closed when Core, host authority, or a valid activation snapshot is unavailable; transitional and client states do not create shared-generation entities.
- Release and startup documentation now load Core first with `load_early = true` and preserve user configuration during adjacent upgrades.

### Fixed

- Corrected transactional updates so packages introduced by a release are installed, obsolete configuration keys are not reintroduced by schema defaults, repeated updates are idempotent, and rollback snapshots restore the prior ledger and managed profile.
- Corrected public Rust builds to compile from the specified frozen source snapshot instead of reusing the active workspace directory.

### Security

- Public archives are limited to the six approved components; restricted upstream packages, game-derived Cameo Intel data, saves, logs, installation ledgers, and developer paths are excluded.
- Release publication verifies downloaded asset digests through the GitHub API before the draft is promoted.

### Notes

- The fixed-save single-player L2 regression and the 5-minute map plus 5+3-minute fixed-scene performance samples were explicitly deferred to manual follow-up and are not claimed as passed by this release.
- Real two-player/three-player shared entity synchronization, ERSC six-axis validation, late join, reconnect, and cross-client performance remain in the 1.05 milestone.

## [1.03.0] - 2026-12-23

### Added

- Added the Experience Core runtime package and a unified protocol v2 lifecycle for the public Better Experience modules.
- Added the public six-component bundle and the `v1.02.0 -> v1.03.0` transactional update, with `release-verify`, `release-install`, workspace path rebinding, and source-root auditing commands in the optional manager.
- Added local-encounter and advanced boss-plan native packages while keeping Core, activation validation, dependencies, and effective profile generation authoritative.

### Changed

- Reorganized the public package set around Core `1.0.1`, Enemy Health Balance `1.2.1`, Spirit Ash Contract `1.1.1`, Boss Reinforcements `2.0.3`, Boss Priority Plans `1.1.3`, and Ash Encounters `1.0.2`.
- Split historical shared data out of public Core packages; the public channel ships only files authorized for redistribution.
- Updated manager source, schemas, examples, installation instructions, and the optional managed-profile workflow for release bundles and upgrades.

### Fixed

- Made transaction upgrades install packages newly introduced by an update, preserve user INI values and unknown keys, remove obsolete keys consistently, and treat repeated updates as idempotent.
- Hardened upgrade rollback snapshots, profile rebuild validation, activation snapshot checks, and source-root path auditing.

### Security

- Public Rust DLLs are rebuilt with path remapping and scanned so developer machine paths do not enter public archives.
- Excluded `PersistentBuffs`, `InfiniteWeaponBuffs`, game-derived Cameo Intel data, saves, logs, installation ledgers, and local configuration from the public bundle and repository.

## [1.02.0] - 2026-12-21

### Added

- Added the optional offline mod manager source under `manager/`, including the protocol v2 manifest/schema loader, activation snapshot checks, safe pack installation and rollback, launch-entry discovery, backup/archive management, and PySide6 desktop UI.
- Added protocol v2 manifests and declarative configuration schemas for Boss Reinforcements, Boss Priority Plans, and Spirit Ash Attraction so each package can be independently enabled, disabled, configured, upgraded, or removed by the manager.
- Added the public 1.02 bundle manifest, manager example configuration, and deterministic package builder.

### Changed

- Split the Boss Reinforcements runtime into independently managed core, priority-plan, and Spirit Ash attraction packages while keeping the manager optional and preserving standard me3 loading.
- Updated public documentation and release metadata for Worse Experience: Boss Reinforcements `1.2.17`, Worse Experience: Boss Priority Plans `1.0.1`, Worse Experience: Spirit Ash Attraction `1.0.13`, and Better Experience: Spirit Ash Contract `1.0.10`.
- Aligned the Spirit Ash Contract release asset with the `1.0.10` source already published in the repository.

### Fixed

- Corrected package activation so manager disable/remove operations no longer leave the three Boss Reinforcements packages active through stale files or snapshots.
- Added fail-closed handling for malformed protocol v2 activation snapshots and transactional rollback for failed upgrades and removals.
- Preserved user-edited INI configuration during manager operations while keeping local configuration, logs, ledgers, archives, and backups outside transaction deletion paths.
- Standardized the three protocol v2 archives under the “更坏的体验 / Worse Experience” series with portable ASCII filenames while preserving internal `better-exp-*` IDs and `BetterExperience.*` runtime paths.

### Security

- Kept local manager configuration, `MODLOG.md`, install ledgers, activation snapshots, logs, archives, backups, `.venv`, and build caches out of the public repository.
- Expanded repository validation to reject personal paths, private manager files, generated directories, runtime artifacts, secrets, and manager/local-data leakage.

## [0.98.0] - 2026-12-20

### Added

- Initial public repository for the Better Experience series with standard me3 release layout, `start-better-experience.cmd`, profile snippet, installation/compatibility documentation, maintenance issue templates, and a local repository validation script.
- Public native packages and documentation for Spirit Ash Contract, Boss Reinforcements, Boss Priority Plans, Spirit Ash Attraction, and Enemy Health Balance.
- Original source modules and hooks for Death Runes, Great Rune Lantern, Keep Statuses, and Bolus Status Rework without modified base game/Convergence files.
- AI-assisted development disclosure, upstream credits, third-party notices, and offline/Seamless compatibility boundaries.

### Changed

- Reorganized public release assets around plain me3 `--native`/profile loading; no custom mod manager is required.
- Documented the distinction between the bundle release version (`0.98.0`) and individual component versions.

### Fixed

- Removed manager-only installation wording from public component documentation.
- Added repository validation for game-data payloads, runtime binaries, secrets, and hardcoded personal paths.

### Security

- Withheld components whose upstream has no LICENSE or whose packaged payload contains modified game/Convergence data instead of publishing them with unclear rights.
- No game binaries, saves, logs, API keys, account tokens, or personal absolute paths are included.

[1.02.0]: https://github.com/kerahangrang-a11y/elden-ring-better-experience/compare/v0.98.0...v1.02.0
[1.03.0]: https://github.com/kerahangrang-a11y/elden-ring-better-experience/compare/v1.02.0...v1.03.0
[1.04.0]: https://github.com/kerahangrang-a11y/elden-ring-better-experience/compare/v1.03.0...v1.04.0
