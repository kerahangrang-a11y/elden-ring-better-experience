# Changelog

Same entries as the [Nexus page](https://www.nexusmods.com/eldenring/mods/11158). Newest first.

## Better Experience 1.0.10-be.1

- Fixed: after a real Ash death, using a Spirit Ash item manually during the automatic-revive cooldown no longer bypasses the cooldown. The manual request is rejected until `AutoReviveCooldownSeconds` finishes.

## Better Experience 1.0.9-be.1

- Changed: automatic revival after a real Ash death now waits 20 seconds by default, up from 15 seconds. `AutoReviveCooldownSeconds` still supports 1-120 seconds.
- Kept: manual item dismissal and portal re-summon remain separate from the death contract, and the original dismissal confirmation is preserved by default.

## Better Experience 1.0.8-be.1

- Fixed: after Radahn's transporter or another cross-block portal, a living Ash still registered in the old block is dismissed silently and immediately re-summoned at the player's new position instead of repeatedly failing native warps across blocks.
- Added: explicit item dismissal is now recorded in the persistent layer, so recalling an Ash no longer triggers the 40% death contract or the 15-second automatic revive.
- Fixed: a fresh re-summon immediately after recall clears the previous dismissal request, preventing a HUD-only Ash state until the next grace rest.
- Changed: `SuppressPrompts=false` is the Better Experience default, preserving the original Elden Ring dismissal confirmation dialog. Set it to `true` only when confirmation-free summoning is desired.

## Better Experience 1.0.7-be.8

- Added: using an already-summoned spirit ash's item again recalls only that spirit, with the existing dismissal fade. Set `RepeatSameAsh=true` only when duplicate copies of the same ash are wanted.
- Fixed: Radahn transporter and other portal-scale jumps (120 m or more) are no longer ignored inside an active boss zone; living ashes are repositioned to the player, and a replacement manager transition spawns the remembered ash at the player's position.
- Kept: 15-second automatic revive cooldown, 38 m combat / 52 m out-of-combat support distance, and 10-second stationary rescue.

## 1.0.7

- Fixed: ashes stopped following you for the rest of the session (also through boss fog walls) after one failed warp, for example after a lift or a teleport trap.
- Fixed: after an internal error the mod now hands summons and dismissals fully back to the game, so no ash is left behind.
- Changed: the log (only written with logging on) starts a new file past 4 MB and no longer repeats the same line.
- Update: replace the DLL; your INI can stay.

## 1.0.6

- Fixed: an upgraded Ash of several spirits (+1 to +10) counts as one ash for the limits, and using its item again dismisses all of its spirits. Nexus report.
- Update: replace the DLL; your INI can stay.

## 1.0.5

- Fixed: every extra ash pays its FP or HP once and uses up consumable ashes, like the first one (Lord of Ashes boxes no longer stay full). Nexus report.
- Added: MaxRegularAshes and MaxRenownedAshes, the most ashes of each kind out at once (0 = no limit). Summoning one more of a full kind sends one of that kind away. Nexus request.
- Added: RepeatSameAsh=game leaves a summoned ash's item to the game, so Elden Ring Reforged's Spirit Fury can enrage it while several ashes are out. Lord of Ashes' Desummon dismisses its ash, also far from a monument (with SummonAnywhere=true the mod gives you the state a monument would).
- Fixed: HUD rows show the name of Reforged's and Convergence's own ashes instead of "Depleted ...". Seamless Co-op partners' ashes are left alone.
- Update: replace the DLL and add the two new lines (MaxRegularAshes, MaxRenownedAshes) from the new INI if you want a limit per kind; an INI without them means no limit.

## 1.0.4

- Changed: free fighting is now off by default (FreeFighting=Off), so nothing changes unless you turn it on in the INI: Bosses or Everywhere.
- Changed: with FreeFighting=Everywhere, when a fight on foot ends the ashes are warped back to your side about 2 s after the last blow, instead of standing far away; a new fight starts only near you.
- Update: replace the DLL. If you took the 1.0.3 INI and want free fighting, keep FreeFighting=Everywhere or Bosses; an INI without the line now means Off.

## 1.0.3

Includes 1.0.2, which was not released on its own.

- Added: at a boss fog gate your ashes come through with you and appear in front of you, instead of staying behind the wall.
- Added: free fighting (FreeFighting in the INI). In a boss fight the ashes fight freely until the boss is defeated, with no warp pulling them back (field bosses and on Torrent too); in other fights on foot they keep fighting even if you walk away, up to 100 m. Bosses = boss fights only, Off = the game's own following.
- Changed: on Torrent, outside boss fights, the ashes follow and warp to you as in the game.
- Fixed: a new ash appears a little in front of you, as in the game, not at your side.
- Fixed: safer changes to the game's code, and an error inside the mod no longer closes the game.
- Update: replace the DLL; your INI can stay (without the new FreeFighting line it works as Everywhere).

## 1.0.1

- Added: the Japanese 1.17.1 (2.7.1.1), where the mod did nothing.
- Added: the full mod on 1.17 (2.7.0.0): no confirmation boxes, dismissing one ash at a time and the HUD rows. Before, only part of it was active there.
- 1.17 and the Japanese 1.17.1 were only checked without running the game, so they are less tested.
- Update: replace the DLL; your INI can stay.

## 1.0.0

- Leaves alpha: no more Alpha in the name, and the version is now 1.0.0.
- Fixed: with Enabled=false the game closed a few seconds after starting (since 0.2.5). With Enabled=true, the default, nothing changes.
- Update: replace the DLL; your INI can stay.

## 0.1.9.0

- Fixed: SummonAnywhere, KeepAshesAfterBoss and ResummonWithoutRest did nothing with Enabled=false - with several ashes off you could not summon away from a monument (Roundtable Hold, Radahn). They now work on their own (Nexus report).
- Update: replace the DLL; your INI can stay (only the comment on Enabled was reworded).

## 0.1.8.0

- New: SolidAshes (off by default) - summoned ashes look solid, like normal characters, instead of the blue ghost look (player request).
- Update: replace the DLL and add the line SolidAshes=true to your INI if you want it (or take the new INI).

## 0.1.7.0

- Fixed: Seamless Co-op no longer stops at launch with "No such pattern" while this mod is loaded; the patch that makes room for 500 spirits now leaves the game code Seamless Co-op looks for untouched (Nexus report).
- Update: replace the DLL; the INI is unchanged from Alpha 6 (keep yours).

## 0.1.6.0

- Fixed: upgraded spirit ashes (+1 to +10) work with several ashes at once - they can be summoned beside others, and their item dismisses only that ash (Nexus report).
- Fixed: Summon anywhere works in every area of the game and the DLC, boss arenas included (Radahn's battlefield, Nexus report); ashes summoned away from a monument no longer stand frozen, and a refused summon no longer comes out later in place of the ash you chose.
- Fixed: after all your ashes die you can summon again at once (before, summoning stayed blocked until you rested).
- Fixed: summons past 10 spirits no longer spend the FP for nothing (the game keeps 10 spirits per player; Lone Wolf Ashes gave 1 wolf of 3).
- Changed: up to 500 spirits at once and no ash limit by default (MaxActiveAshes=0); the HUD shows 7 ash rows.
- New: RepeatSameAsh (off by default) - using a summoned ash's item summons it once more instead of dismissing it.
- Update: replace the DLL and the INI (MaxActiveAshes, SummonAnywhere and the new RepeatSameAsh changed).

## 0.1.5.9

- Fixed: summoning a new ash right after the current one died no longer dismisses every other living ash (found in the Godrick fight).
- Fixed: summoning the same ash again after it died no longer dismisses the other living ashes either.
- Fixed: using an ash's item could be taken as dismissing another living ash, so the summoning animation played but nobody came; items are now matched to their ash by the game's own item data.
- Fixed: fallen ashes are released two seconds after they die; they used to pile up until no new summon worked.
- Update: replace the DLL; the INI is unchanged from Alpha 4 (keep yours).
- Fixed: summoning a new ash right after the current one died no longer dismisses every other living ash (found in the Godrick fight).
- Fixed: summoning the same ash again after it died no longer dismisses the other living ashes either.
- Fixed: using an ash's item could be taken as dismissing another living ash, so the summoning animation played but nobody came; items are now matched to their ash by the game's own item data.
- Fixed: fallen ashes are released two seconds after they die; they used to pile up until no new summon worked.
- Update: replace the DLL; the INI is unchanged from Alpha 4 (keep yours).

## 0.1.5.8

- Several ashes at once is complete: different spirit ashes stay together up to MaxActiveAshes (2-20), each paying its FP (before, additional ashes were free).
- No confirmation boxes when summoning another ash or dismissing one (the game's own prompt check is handled; the old per-item text trick could still show it).
- Using a summoned ash's item again dismisses only that one with a short fade; it works even when your FP is below its cost, and the ash can be summoned again at the first try.
- Ashes follow you into new areas and through doors, fog walls and lifts (the game's own warp with fade), and an ash left behind while you travel is brought back.
- Summoning monuments (on by default, they work together): SummonAnywhere (no dismissal for walking away from the monument), KeepAshesAfterBoss, ResummonWithoutRest.
- Balance options: AshCostPercent, ExtraAshCostPercent, DamageLossPerExtraAshPercent. Optional DismissAllKey.
- HUD: one compact row per ash with its real name and HP (up to 6; "xN" for groups, "+N" when there are more). The rows now really show (the game copies the co-op rows every frame; they are written in that copy).
- Compatibility download (HudRows=false): the HUD is left alone, for Seamless Co-op and other HUD mods.
- Elden Ring 1.17.2 Japanese (eldenring.exe 2.7.2.1) supported, besides 1.17.2 (2.7.2.0) and 1.17.1 (2.7.1.0).
- The INI keys changed: replace the DLL and the INI when updating from Alpha 3 or older.
- NativeTweaks r135 includes this mod; use one or the other (if this DLL is loaded, the NativeTweaks copy stays off).

## 0.1.5.7

- 0.1.56 Alpha 3: support for Elden Ring 1.17.2 (eldenring.exe 2.7.2.0); 1.17.1 (2.7.1.0) keeps working with the same DLL.
- The package no longer contains menu/01_000_fe.gfx. The DLL applies its HUD changes in memory when the game loads the HUD, on top of whichever 01_000_fe.gfx is loaded, so it no longer conflicts with mods that ship their own HUD file.
- If the loaded HUD file lacks an element a change needs, that change is skipped and the HUD is left as loaded. New INI option PatchHudMovie (default true).
- If you installed Alpha 1, remove its menu/01_000_fe.gfx (reinstalling the mod in MO2 does this).
- The native hooks are checked against their verified signatures for the detected executable; other versions are left untouched. No other feature or setting changes.
