# Third-Party Notices / 第三方声明

The original Better Experience code is provided under the repository-level MIT License unless a file or component says otherwise. The following third-party projects, notices, and licenses apply to derived or referenced components. Full license texts are kept in the corresponding component directories.

## Spirit Ash Contract

- Upstream: [ArialSenki/Multiple Spirit Ashes](https://github.com/ArialSenki/MultipleSpiritAshes)
- License: MIT OR Apache-2.0
- Local baseline: derived from the upstream source snapshot associated with commit `2b76cc3fe18025a957e3c1fce9349b517549d0d0`; upstream project version at time of audit: 1.0.7.
- Public release status: `v1.03.0` and `v1.04.0` publish local version `1.1.1`; the `v1.02.0` asset remains aligned with local version `1.0.10`.
- Local changes are maintained in [components/spirit-ash-contract](components/spirit-ash-contract/).
- Preserved files: [LICENSE-MIT](components/spirit-ash-contract/LICENSE-MIT), [LICENSE-APACHE](components/spirit-ash-contract/LICENSE-APACHE), and [THIRD-PARTY-NOTICES.txt](components/spirit-ash-contract/THIRD-PARTY-NOTICES.txt).

## Worse Experience: Boss Reinforcements, Boss Priority Plans, and Spirit Ash Attraction

- Upstream character spawning, catalog, Boss fixes, and configuration code: [ArialSenki/NpcSpawner](https://github.com/ArialSenki/NpcSpawner) version 1.2.2-beta, commit `3fef5f8dc1753a86a67008e7a797d0ec6b08782d`, licensed under MIT OR Apache-2.0.
- NpcParam names and map-zone data included through the NpcSpawner source/data layout retain the upstream Smithbox and data notices.
- `fromsoftware-rs` is vendored under MIT OR Apache-2.0.
- Full notices and license texts: [components/boss-reinforcements/THIRD-PARTY-NOTICES.txt](components/boss-reinforcements/THIRD-PARTY-NOTICES.txt) and [components/boss-reinforcements/LICENSES](components/boss-reinforcements/LICENSES).

## Enemy Health Balance

- The Boss classification rule and in-memory `NpcParam.hp` scaling approach were informed by [ArialSenki/NativeTweaks](https://github.com/ArialSenki/NativeTweaks) r165, commit `3b1adc9a10dd63a86f71b19426dd6b13e9aff1cb`, licensed under MIT.
- `fromsoftware-rs` is vendored under MIT OR Apache-2.0.

## Optional Mod Manager

- The optional manager source under `manager/` is original Better Experience code and follows the repository-level MIT License.
- The manager depends on a user-installed `me3` runtime and existing `.me3` profile; `me3` is not vendored or redistributed in this repository.
- Runtime Python dependencies declared in `manager/pyproject.toml` include `jsonschema`, `tomli-w`, `PySide6-Essentials`, and `python-lucide`. They are installed from package indexes and are not vendored in this repository.
- Development dependencies such as `pytest` and `ruff` are likewise declared but not vendored.
- No local manager configuration, install ledger, activation snapshot, log, archive, backup, or save data is published.
- Full notices and license texts: [components/enemy-health-balance/THIRD-PARTY-NOTICES.txt](components/enemy-health-balance/THIRD-PARTY-NOTICES.txt) and [components/enemy-health-balance/LICENSES](components/enemy-health-balance/LICENSES).

## Experience Core and Ash Encounters

- Experience Core `1.0.1` and `1.1.0`, Ash Encounters `1.0.2` and `1.1.0`, and the shared release tooling are original Better Experience code under the repository MIT License unless a file states otherwise.
- The public Core package removes game-derived Cameo Intel data. Restricted `PersistentBuffs` and `InfiniteWeaponBuffs` payloads remain excluded for the license reasons recorded below.

## Withheld Upstream Components

- [imCioco/EldenRing-Modding](https://github.com/imCioco/EldenRing-Modding) is the upstream source of the withheld `PersistentBuffs` and `InfiniteWeaponBuffs` components.
- As of 2026-12-20, the repository root and the `PersistentBuffs`/`InfiniteWeaponBuffs` directories do not contain a LICENSE file. Attribution alone is not redistribution permission.
- No source code, DLL, historical package, or other redistributable payload from those two components is included in this repository or its releases. See [docs/not-published.md](docs/not-published.md).

## Runtime Dependencies

- **me3** by `garyttierney` and **Seamless Co-op** are runtime dependencies installed by the user. Their binaries are not redistributed in this repository or its release assets.
- **ELDEN RING** and its game data belong to FromSoftware / Bandai Namco. This repository ships no game executable, original game archive, original save, or unpacked game content.
