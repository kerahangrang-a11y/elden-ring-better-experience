# NPC Spawner 1.2.2-beta

> **Beta.** It works, but it is still being finished: expect rough edges. If something goes wrong, a report with `NpcSpawner.log` helps.

Spawn any enemy, boss or NPC of Elden Ring wherever you are, to test builds, settings and mods.

Works on **Elden Ring 1.17, 1.17.1 and 1.17.2, worldwide and Japanese, PC** (eldenring.exe 2.7.0.0, 2.7.1.0, 2.7.1.1, 2.7.2.0 and 2.7.2.1). Tested in game on 1.17.2 worldwide; on the others every piece of the game it uses was found in their executables, but they have not been tested in game.
**Offline only**, with Easy Anti-Cheat disabled. It uses the game's own debug character creator.

## What it does

- **Spawn anything:** every NpcParam row of the game and the DLC, by name (the game's language or English) or by ID.
- **Ordered lists:** by type (bosses, enemies, invaders and hostile NPCs, spirit ashes and allies, other NPCs) and by the zone of the game's maps where each one is placed (114 zones in 9 areas).
- **Where and how strong:** each row of the lists shows the health a character spawns with and the first zone where the game places it ("+2": two more), the game's area scaling included (Margit: 4174). In the spawned characters' list, a character's page shows every zone and its health: base, area scaling and attack.
- **One name per row:** rows show the game's name, in the game's language, with a phase or form as a short suffix ("(phase 2)") and the zone shortened when a row is too long for the F11 menu. The English community name, when it is another one, is on a spawned character's page ("Also called") and the search still finds it.
- **Each character as boss, enemy, ally or NPC:** every character is listed once per way to spawn it: **[boss]** for a boss, then **[enemy]** (or **[invader]**), **[ally]** and **[NPC]**. A way the game has its own row for uses that row on its own side (Millicent: her invader, her summon-sign version and her NPC); one it has not uses the character's best row put on that side. Choosing one sets Side to match. Without unnamed rows, dummies, corpses and the game's invisible stand-ins for things you talk to or use (bonfires, altars...). "Every row" shows all the game's rows, area variants included.
- **Their own AI:** a character spawns with the AI the game's maps give it.
- **How many, where and how:** up to 20 at once, in front of you, on you, on your lock-on target, on a saved point or at random; in a line, a circle or a grid.
- **Side:** as in the game, on your side, an enemy of you and your allies, or a neutral NPC: any character can be any of them. Changing it also changes the ones already spawned.
- **Allies follow you and fight as spirit ashes do (on by default):** a summon-sign NPC (Millicent, Nepheli...) spawns as its summon with its own AI and the game makes it one of your companions: it walks after you and fights for you. A human with no fighting version put on your side fights with a human spirit ash's AI. Off, an ally row spawns as its invader version on your side: it fights, but does not follow.
- **Allies left behind catch up (optional, off by default):** (`FollowDistance`, in metres) an ally farther than 6 m gets its home point behind you, so a boss or an enemy on your side, whose AI does not follow on its own, walks after you (slowly); one left farther behind than that distance is moved behind you, while it is behind you and out of sight.
- **AI:** active, paused, or still (animated, but it neither moves nor attacks).
- **Health:** health at spawn, infinite health, invulnerable.
- **Damage, NG+ scaling and size:** the damage they take (0 % to 400 % of the game's), one of the game's NG+ scaling effects (it multiplies health and attack; the menu shows by how much) and their size (looks only: their hits stay the game's).
- **Bosses as bosses:** bosses are found by the game's own boss mark, and a boss whose forms are separate characters gets each form under the name of its health bar: Malenia, Blade of Miquella and Malenia, Goddess of Rot (her second form, complete with her wings). Experimental: "Boss health bar" shows the game's boss bar for a spawned boss ([boss] only). Their arena events (phase changes, rewards) do not run; the mod does the few a boss cannot fight without: Starscourge Radahn comes down from his meteor leap, and the Tibia Mariner waits between teleports as on his map. Promised Consort Radahn stays in his first phase: his second one starts with his arena's event.
- **Humans with their gear:** human NPCs and invaders spawn with their body, face and equipment, as the game's maps give them. "Looks" picks one of the other looks the game gives a character (Millicent with or without her prosthesis...).
- **Equipment:** in the spawned characters' list, take pieces off a human (weapons, armour, face and hair, talismans, spells); it is spawned again in place without them.
- **Model parts:** in the spawned characters' list, show or hide each part of a character's model (Malenia's wings, her first form's clothes, her sword...); it is spawned again in place with them.
- **Spawned bodies stay (optional, off by default):** only for the characters it spawns, a dead one's body stays where it fell, frozen, with the parts it had alive, and without its death fade playing again and again (for NativeTweaks' Keep bodies). Off, they die as in the game and fade away.
- **Groups and fights:** put characters in group A or B and make them fight: A against B (both against you), A on your side against B, or everyone against everyone.
- **Spawned characters:** a list with each one's health, side and AI; bring one to you, heal it, change its AI, side or group, or remove it.
- **Favourites and presets:** keep the characters you use most, and save what and how to spawn under a name (NpcSpawner-favorites.ini, NpcSpawner-presets.ini).
- **Reset all** (heal and move back; the dead spawn again), **remove the last one**, **remove all**.
- **Active character limit:** the game keeps about 60 characters active and switches map enemies off for every spawned one. Raising the limit keeps them (experimental, it costs performance).

## Two menus

- **F11:** a talk menu, like a merchant's, with every action and setting and the lists by type and by zone. It needs no other mod. With NativeTweaks r157 or later (it needs the ERNativeUI that comes with it), this talk menu is the **NPC Spawner** row of NativeTweaks' shared talk menu (F11 by default) instead, and NPC Spawner's own F11 does nothing.
- **NativeTweaks:** with [NativeTweaks](https://www.nexusmods.com/eldenring/mods/11339) r155 or later installed, the full menu is in the System menu, NativeTweaks tab, entry NPC Spawner, with the name search and its filters. It uses the ERNativeUI that comes with NativeTweaks; with the official ERNativeUI the search results do not refresh.

## Hotkeys

You choose them: any key with Ctrl, Shift and / or Alt, or none, for each action. Set them in the talk menu (Hotkeys...: choose an action, then press the new keys), in the NativeTweaks tab (Hotkeys), or in `[Hotkeys]` of `NpcSpawner.ini`. Changes apply at once, without restarting. They work only while the game window is in front. The defaults:

| Keys | Action |
|---|---|
| F11 | Talk menu (with NativeTweaks r157+: its F11 menu, row NPC Spawner) |
| Ctrl+F6 | Spawn with the current settings |
| Ctrl+Shift+F6 | Spawn the last one again |
| Ctrl+F5 | Save your position as the spawn point |
| Ctrl+F7 | AI of all: active, paused, still |
| Ctrl+F8 | Side of all: as spawned or yours |
| Ctrl+F9 | Reset all |
| Ctrl+F10 | Remove the last one |
| Ctrl+Shift+F10 | Remove all |

## Installation

The archive has a `DLLs` folder with `NpcSpawner.dll` and `NpcSpawner.ini`. Keep them together.

- **Mod Organizer 2:** install the archive as a mod and enable it. Your MO2 needs Elden Ring support that loads DLL mods from a mod's DLLs folder.
- **Mod Engine 3:** add `DLLs/NpcSpawner.dll` to `[[natives]]` in your profile.
- **Mod Engine 2:** copy the DLLs folder into `mod` and add `mod\DLLs\NpcSpawner.dll` to `external_dlls` in `config_eldenring.toml`.

With NativeTweaks, load this DLL **after ERNativeUI.dll and before NativeTweaks.dll**: if it loads too late, the menu entry is missing (the log says "register_provider failed (8)") and the F11 menu still works.

## Settings and log

Every option is in `NpcSpawner.ini`, and each line is explained. It is read again on every spawn. "Save these settings" in the menu writes it.
Once a menu has changed a setting, the menu's settings are used instead of the INI's until the game closes (the hotkeys still follow the INI when it changes).
The active character limit and the update budgets (`MaxActive`, `UpdateNear`, `UpdateFar`) stay raised until the game closes, even after every spawned character is removed.
The log is `NpcSpawner.log`, next to the DLL (with MO2, in `overwrite\DLLs`). It starts fresh at every launch.

## Languages

The menu is in English, and in Simplified Chinese when the game is in Simplified Chinese (`NpcSpawner.schinese.txt` next to the DLL). Names of characters and zones always come from the game, in its language. To translate the menu, copy `NpcSpawner.lang-template.txt` to `NpcSpawner.<language>.txt` (the game's Steam language: `tchinese`, `japanese`, `koreana`, `french`, `german`, `spanish`, `latam`, `italian`, `polish`, `brazilian`, `russian`, `thai`, `arabic`) or to `NpcSpawner.lang.txt` (used whatever the game's language), and fill in each `tr:` line. Texts left empty stay in English. The file is read when the menu is built, at game start.

## Good to know

- Spawned characters are not saved: they go away at the next loading screen.
- Characters that only appear in cutscenes or as part of a bigger boss may stand still or look wrong, and some bosses depend on their arena's events.
- Up to 76 spawned characters at once (the game's debug list), 30 by default.
- Bosses and enemies on your side follow you only with "Allies left behind catch up", and slowly: their AI does not follow on its own.
- Many humans or big bosses at once lower performance (as they would in the game).
- Known issue: Malenia's body loses its parts for a few seconds after she dies (her death animation hides them; they come back when the body is frozen).
- Some characters only exist in one pose: Ranni's model is the one seated in her chair.

## Credits

- Names of NpcParam rows and of map zones: [Smithbox](https://github.com/vawser/Smithbox) by Vawser (MIT).
- fromsoftware-rs Elden Ring bindings by Vincent Swarte and contributors, pelite and Microsoft's windows-rs.

See `THIRD-PARTY-NOTICES.txt`.
