# Better Experience: Spirit Ash Contract

**Current version:** `1.0.9`  
**License:** MIT OR Apache-2.0 for the upstream-derived code; original Better Experience additions are also available under the repository MIT license.  
**Upstream:** [ArialSenki/Multiple Spirit Ashes](https://github.com/ArialSenki/MultipleSpiritAshes) (MIT OR Apache-2.0; upstream project version 1.0.7; local baseline derived from commit `2b76cc3fe18025a957e3c1fce9349b517549d0d0`).

This component is a Better Experience fork/extension of Multiple Spirit Ashes for local offline play, persistent spirit ashes, optional combat teleportation, replacement-safe summoning, death-contract handling, and configurable auto-recovery. The original upstream README is preserved as [UPSTREAM_README.md](UPSTREAM_README.md); the Better Experience change history is in [CHANGELOG.md](CHANGELOG.md).

## Public Files

- `src/`, `vendor/`, `standalone/`, Cargo manifests, and `build.cmd` for source builds.
- Upstream and third-party license notices: [LICENSE-MIT](LICENSE-MIT), [LICENSE-APACHE](LICENSE-APACHE), [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt).
- Release DLL/INI are attached to the GitHub Releases, not committed into Git.

## Build

Requirements: Rust stable with `x86_64-pc-windows-msvc` and MSVC 2022 tools. From this component directory:

```cmd
build.cmd standalone
```

The standalone build output is written by Cargo to the user's configured/local build directory. See `build.cmd` for optional offline/target-directory environment variables. Some upstream HUD tests require user-supplied game test files and are not redistributed here.

## Use

Extract the release DLL and INI into the bundle `natives\` directory, then pass:

```cmd
me3.exe launch --profile "<base-profile.me3>" --native "<path>\BetterExperience.SpiritAshes.dll"
```

Only use offline mode or local/friends-only Seamless Co-op. Back up saves before testing. See [docs/installation-me3.md](../../docs/installation-me3.md) and [docs/compatibility.md](../../docs/compatibility.md).

## AI Disclosure

This fork and its documentation were substantially modified with AI coding assistant Codex; see [AI_DISCLOSURE.md](../../AI_DISCLOSURE.md).
