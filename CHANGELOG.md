# Changelog

All notable changes to this repository are documented here. Historical binary snapshots are described in [docs/historical-releases.md](docs/historical-releases.md).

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
