# Better Experience: Death Runes

**Version:** `1.0.0`  
**Distribution:** source-only HKS module and hook snippet.

This component preserves the `Twiggy Cracked Tear`-related effect after death by attaching an original Better Experience HKS module through the local Convergence `Position.hks` entry.

## Files

- [DeathRunes.hks](DeathRunes.hks): original Better Experience HKS module.
- [Position.plugin-hook.hks](Position.plugin-hook.hks): hook snippet to append to the user's local Convergence `Position.hks` during a local build.

## Important Boundary

The historical ready-to-run package is **not** published because it contains a modified copy of the Convergence base script. To use this component, patch your own legally installed `Game/mod/action/script/modules/convergence/Position.hks` with a backup, or build an overlay against your own files. Do not redistribute modified Convergence base scripts from this repository.

Original Better Experience code is covered by the repository [MIT License](../../LICENSE). AI coding assistant Codex substantially assisted the source and documentation; see [AI_DISCLOSURE.md](../../AI_DISCLOSURE.md). Offline use only; back up saves.
