# Better Experience: Enemy Health Balance

Standalone offline Elden Ring / Convergence (`2.7.2.0`) plugin that increases
the maximum HP of regular enemies by 15% in the in-memory `NpcParam` table.

**Better Experience version:** `1.1.0`  
**Upstream reference:** ArialSenki/NativeTweaks (MIT), `fromsoftware-rs`
(MIT OR Apache-2.0); see [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt) and
[LICENSES](LICENSES/).  
**AI disclosure:** Code and documentation were substantially assisted by Codex;
see the [repository AI disclosure](../../AI_DISCLOSURE.md). Offline use only;
back up saves.

- `EnemyHpPercent=115` by default (valid range `100-500`).
- Boss rows are excluded by the same rule used by NativeTweaks:
  `npcType == 1` or `isSoulGetByBoss` (`NpcParam`).
- Only hostile enemy teams are scaled; neutral NPCs, summons, spirit ashes,
  invaders and non-combat rows are ignored.
- `regulation.bin` is never modified on disk.
- Disabling the setting in the INI restores the original HP values while the
  plugin is still loaded.
- The INI can be edited with any text editor while the game and `me3` are
  closed; the next launch loads the updated values.

The NpcParam boss rule and scaling approach were informed by
[ArialSenki/NativeTweaks](https://github.com/ArialSenki/NativeTweaks)
`3b1adc9a10dd63a86f71b19426dd6b13e9aff1cb` (MIT). The implementation here is a
small standalone plugin and does not require installing NativeTweaks.

Build:

```cmd
build.cmd
```
