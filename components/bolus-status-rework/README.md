# Better Experience: Bolus Status Rework

**Version:** `1.0.0`  
**Distribution:** source-only HKS module and hook snippet.

This component reworks consumable bolus behavior for Better Experience: the full private package also changes local difficulty values and item text in generated game/Convergence archives. Those generated archives are intentionally not included in the public repository or releases.

## Files

- [BolusPlugin.hks](BolusPlugin.hks): original HKS module.
- [Consumables.plugin-hook.hks](Consumables.plugin-hook.hks): hook snippet for a locally built Convergence consumables script.

## Boundary

No `regulation.bin`, `item_dlc02.msgbnd.dcx`, or modified `Consumables.hks` base script is distributed here. Build or patch only against your own legally installed game and Convergence files, with backups. Original Better Experience code is covered by the repository [MIT License](../../LICENSE). AI coding assistant Codex substantially assisted the source and documentation; see [AI_DISCLOSURE.md](../../AI_DISCLOSURE.md). Offline use only; back up saves.
