# Worse Experience: Boss Reinforcements

Dynamic Boss-fight reinforcements for offline Elden Ring / Convergence
(`2.7.2.0`).

- **Worse Experience version:** `1.2.17`
- **Companion packages:** Worse Experience: Boss Priority Plans (`better-exp-boss-priority-plans`,
  `1.0.1`) and Worse Experience: Spirit Ash Attraction
  (`better-exp-spirit-ash-attraction`, `1.0.13`)
- **Upstream:** NpcSpawner 1.2.2-beta (MIT OR Apache-2.0); see
  [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt) and [LICENSES](LICENSES/).
- **AI disclosure:** Code and documentation were substantially assisted by Codex; see
  the [repository AI disclosure](../../AI_DISCLOSURE.md). Offline use only; back up saves.

## Core Behavior

- Resolves the active Boss and chooses `Squad`, `Elites`, `MiniBoss`, or the
  adaptive rotation. Squad plans use front/mid/rear tactical roles.
- Reads the game's active Boss health-bar handles before using
  `boss_fight_active` fallbacks, so Convergence custom Bosses start their
  reinforcement encounter immediately instead of waiting for a later event.
- Tracks live combat classes (warrior, tank, heavy, archer, mage, priest) in
  the arena and prefers spawning a specialist class that is currently absent.
- Uses the user-configurable field weight cap `MaxFieldUnits` (default `G=6`):
  squad `A=1`, elite `B=2`, mini-Boss `C=4`. A new unit is queued only when
  `current weight + incoming weight <= G`.
- Spawns open-ground points in strict fallback order:
  1. near the active Boss, then starts AI after `BossSpawnDelaySeconds` (1 s);
  2. near the player, then starts AI after `PlayerNearSpawnDelaySeconds` (2 s);
  3. on the player, then starts AI after `PlayerExactSpawnDelaySeconds` (3 s).
- Revives by class tier and rotates troop choices. All reinforcements are
  removed when the Boss fight ends or the player dies.

## Priority Boss Scripts

`BetterExperience.BossReinforcements.Plans.ini` is delivered as an independent
toggleable patch and contains three ordered schemes (`SchemeA`, `SchemeB`,
`SchemeC`) for Malenia and Starscourge Radahn. A random scheme is selected per
fight, then rotates across the schemes on revival. Disabling that patch removes
the plans file and automatically falls back to the generic reinforcement pool.

- Malenia uses Cleanrot Knight rows. The optional cameo is Commander O'Neil,
  keeping the reinforcement theme within the Cleanrot legion.
- Radahn uses Exile Soldier and Banished Knight rows. Every scheme marks one
  slot `corrupt`; that unit spawns on `Team::Raw(29)`, attacks everyone, and
  receives configurable size/HP/damage-taken boosts.

## Rare Strong-Boss Cameo

Normal `MiniBoss` rolls can replace the ordinary mini-Boss with a rare
"afterimage" of a popular, reusable-animation Boss
(`MiniBossCameoChancePercent`, default 4%). Priority schemes use their marked
cameo slot at the higher `PriorityCameoChancePercent` (default 12%). These
probabilities stay deliberately low because the encounter already has its
main Boss and the dynamic reinforcement controller.

The pool is split into medium humanoids, large bosses (about 4 m open-space
clearance), and colossal bosses (about 6 m clearance). Large and colossal
candidates are only eligible when the local spawn geometry has the required
clearance; otherwise selection falls back to the medium pool. The expanded
pool includes Malenia, Radahn, Mohg, Morgott, Godrick, Rennala, Maliketh,
Godfrey/Hoarah Loux, Radagon, Rellana, Messmer, Romina, Midra, Margit,
Godskin Apostle, Crucible Knight Ordovis, Elemer, Alecto, Vyke, Rakshasa,
Draconic Tree Sentinel, Valiant Gargoyle, Black Blade Kindred, Erdtree Avatar,
Magma Wyrm, Divine Beast Dancing Lion, Tree Spirit, Astel, and Lansseax.
Summoned spirits, base serpents, partial corpse forms, human phases, ordinary
soldiers/knights, scripted set pieces, and shared-model false positives such as
`Troll (Rennala)` are excluded. Afterimages default to 78% size
(`CameoScalePercent`, minimum 65%), 35% base HP, and 150% damage taken, avoiding a
toy-like appearance or broken arena collision. Reduced-HP cameo/corrupt units
are normalized to full health on their first tracked frame so the HP bar does
not open in a visually partial state.

`PromptStyle=Auto` uses the native area-style notification during Boss combat
so it never interrupts the fight, and tries the game's interaction-key generic
dialog when a safe out-of-combat prompt is requested. `Notification` and
`Modal` can force either style; a failed modal invocation falls back to the
non-blocking notification. Each cameo uses its own line, with `{name}`
placeholder support in the general template and per-plan overrides.
Each strong Boss now carries three targeted lines; override values may separate
alternates with `|`, and one variant is selected for each appearance.

## Worse Experience: Spirit Ash Attraction

The optional `BetterExperience.SpiritAshAttraction.ini` companion is tuned for
the Worse Experience configuration (free, repeatable, persistent, auto-revive
Ash), not vanilla Ash economy. It is a standalone manager patch: removing or
disabling that INI disables the whole mechanic without changing Ash behavior
or Boss fights. Both the vanilla Boss flag and the game's live Boss health-bar
handles suppress attraction rolls and clear an already queued attraction wave,
so the balance patch never shares its prompt or enemies with a Boss encounter.

Every `RollIntervalSeconds` (default 60 s) while a living Ash follows the
player, the patch checks a Logistic region curve:

```text
S(R) = normalized_logistic((R-1)/11, midpoint, steepness)
p = clamp(BaseChancePercent + RegionMaxBonusPercent * S(R), 2% .. 8% at R=1..12)
combat chance = min(MaxChancePercent, p * CombatChanceMultiplier)
```

The shipped `CombatChanceMultiplier` is `3.0` with a `50%` hard cap, giving
about `6%` at region 1 and `24%` at region 12 per 60-second roll while an
ordinary combat lock is active. Although the per-roll probability is lower
than the old 120-second values, the hourly expectation stays approximately the
same while short combat windows are covered more reliably.
Boss fights remain suppressed unless `BossFightSuppression=false`.

Player progression is the primary modifier. Expected region level and
equipment are derived from `RegionExpectedPlayerLevelBase/Step`,
`RegionExpectedWeaponStep`, and `RegionExpectedAshStep`; actual player level,
`matching_weapon_level`, and `matchmaking_spirit_ashes_level` are read from
`PlayerGameData`. Weapon and Ash weights only add a capped ±secondary
adjustment. Over-region enemies receive a capped smooth `Y` curve (default 0%
below +8 effective levels, approaching +20% at +24), while a +30 over-level
threshold draws pursuers from the higher region matching the effective level.
`RegionStrengthLeverPercent` (default 75%) converts the player's continuous
power-derived region tier into an effective region level `E` without clipping
it to the map's 1-12 range. The default keeps 25% of the local region and 75%
of the over-level player-strength spread, so both area level and player power
continue to matter. Regular attraction enemies still cap their event HP curve
at region 12 plus `Y`; rare cameos use the full `E`.

Attraction enemies never include C-tier mini-Bosses, use a smaller weight
budget than Boss reinforcements, and keep a hard 110% HP / 115% base
damage-taken curve unless the configured caps say otherwise. The ordinary
Boss-reinforcement selection, counts, corruption, and non-cameo stats are not
affected by this progression system. Rare cameos in the Boss-reinforcement
module read the same player-strength lever from the attraction INI (or the
safe built-in defaults when that companion INI is absent) so a rare cameo
remains a player-scaled boss encounter even inside a lower-tier area.

The same medium/large/colossal cameo pool is reused with a separate probability
(`CameoChancePercent`, default 4%; multiplied by `OpenAreaCameoMultiplier`,
default 1.6, when the local geometry has at least large-cameo clearance, making
the open-area chance 6.4%) and a configurable level bonus
(`CameoLevelBonus`, default +1, no map-level cap). A cameo replaces one existing
slot and receives an absolute HP budget anchored to the event's local enemy
baseline rather than to the Boss's native HP. The budget follows the existing
Logistic main difficulty curve, whose extension beyond region 12 is soft-capped
at 1.5 so extreme over-level values remain bounded:

```text
Q = 1 + (effective_player_level - RegionExpectedPlayerLevelBase) / RegionExpectedPlayerLevelStep
E = region_level + max(0, Q - region_level) * RegionStrengthLeverPercent / 100
cameo_level = E + CameoLevelBonus
S = region_curve(cameo_level)
curve_scale = 1 + CameoCurveBonusPercent/100 * S
native_score = normalized(0.70*ln(hp) + 0.20*ln(runes) + 0.10*ln(threat)) in 0..1
native_delta = native_score * 2 - 1
power_scale = 1 + CameoPowerSpreadPercent/100 * native_delta
absolute_budget = CameoHpMultiplierPercent * curve_scale * power_scale
```

Boss-reinforcement cameos keep their smaller `CameoScalePercent` and configured
`CameoHpPercent`, but their HP percentage is multiplied by the same cameo-level
curve (`clamp(CameoHpPercent * curve_scale, CameoHpPercent, 100%)`). This makes
their health track the player's power without changing the milestone Boss's own
health or the ordinary reinforcement slots. All spawned HP adjustments use
NpcSpawner's runtime `hp_multiplier_percent` after the game finishes native
`max_hp` setup, so Seamless co-op scaling, NG+ multipliers, and external
NpcParam health mods remain intact.

The default values (`400%`, `50%`, `25%`) preserve bounded continuous
differences derived from each Boss's native HP, rune reward, and threat level:
native power now spans `0.75x..1.25x`, making the stronger source Boss produce
a noticeably stronger cameo while the area/player curve remains bounded. The
logged regular/elite/apex label is derived from that normalized native score
and no longer drives the budget by itself. The budget is applied as a runtime multiplier for compatibility with
region, New Game+, Convergence, Seamless, and enemy-HP mods; only the replaced
cameo slot receives it. Every sibling enemy in the same event keeps the normal
regional HP multiplier. Each cameo has its own line, overridable
per Boss keyword via `CameoQuote.<Keyword>=...`; `|` separates two or three
alternating lines for that Boss. The optional modal black
prompt is the game's native generic dialog (`OpenGenericDialog`), requiring the
interact key to dismiss; while it is open, spawned units remain held. Voice
audio is intentionally not synthesized: the current patch ships text only.

Unhandled units that become too far from the player without being the current
lock-on target are removed after a configurable delay
(`AbandonDespawnDistance=60 m`, `AbandonDespawnSeconds=20 s`). Avoidance uses
its own assault probability accumulator: units abandoned at distance or removed
by resting at a Site of Grace add `+1%` per ordinary enemy and `+8%` per cameo
(defaults, `15%` cap) directly to the event-trigger roll. This bonus persists
until the player fully annihilates the current attraction event, meaning every
unit is killed and none was abandoned or rest-cleared; full annihilation resets
the assault accumulator to zero.

Killed enemies build a separate cameo probability accumulator from their blood
aura and the player's killing intent: each mod-generated enemy killed adds `+1%`
by default, capped at `15%`, to subsequent cameo rolls. A player death removes a
configurable portion of the current cameo buildup (default `50%`, once per
death). A cameo actually spawning clears the entire cameo accumulator. Normal
kills never add to the assault accumulator.

Defeating a cameo rolls one of four equal-weight blessings for the living
Spirit Ashes and displays a top notification naming the blessing:

- `Warrior Blessing` (`战王赐福`): poise, stamina, and close-combat pressure;
- `Bulwark Blessing` (`坚壁赐福`): damage negation and continuous HP recovery;
- `Golden Blessing` (`黄金赐福`): an all-round Great Rune-style improvement;
- `Swift Blessing` (`迅影赐福`): faster stamina recovery and evade protection.

Only one blessing is active at a time. A new cameo defeat replaces the previous
blessing and refreshes the configurable real-time duration (default 1800 s / 30
min); effects do not stack. Player death and resting at a Grace do not clear
the blessing, and the controller reapplies the current blessing to a living
Spirit Ash if it is resummoned during the remaining duration. The toast template
supports `{blessing}` and `{effect}` placeholders.

To reduce repeated encounters, the controller remembers the latest 24 spawned
unit IDs, prefers other squads and cameos when enough valid candidates remain,
and excludes the most recently seen cameo from the next cameo roll when another
eligible candidate exists. The pursuit pool also merges the target region with
its immediate neighbours so high-level pursuit does not collapse to a tiny
fixed trio.

The first defeat of any enemy generated by this mod also grants the readable
note item `文件：关于残影与袭击` (Goods ID `9448`) once, if the companion Glorious
Merchant item patch is installed. The note explains the encounter rules, the
four blessings, their duration/replacement behavior, and both avoidance and
kill accumulators in in-world drafting style. The same item row has a free
ShopLineup entry for the Glorious Merchant ecosystem. If the Param/text patch
is absent, the runtime grant fails closed and writes nothing to the inventory.

## INI Reference

The Mt. Gelmir / Volcano Cave Demi-Human Chief encounter uses the low-HP row
`41200032` (base 534 HP, team 6), which Convergence promotes to a boss through
map scripting without setting `isSoulGetByBoss` or providing a usable boss-bar
entry. Version `1.2.10` recognizes this scripted boss explicitly so its opening
reinforcements and cadence start without requiring target lock or a 3000-HP
threshold. Version `1.2.11` additionally treats the game's active
`boss_fight_active` flag as a valid synthetic anchor when no nearby `EnemyIns`
can be located, so scripted arenas still schedule their opening wave and later
cadence instead of silently stopping.

Version `1.2.13` separates the two progression tracks: abandoned or rest-cleared
units build the next ordinary assault roll until the player fully annihilates an
event; killed enemies build cameo odds, player death removes part of that cameo
buildup, and the next generated cameo clears the remainder.

Version `1.2.14` keeps boss-class rows out of ordinary squad and elite candidate
pools. Previously a local/global fallback could place a full boss row such as
`Godskin Noble (Unscaled)` into a normal squad slot; boss-class units are now
reserved for the MiniBoss role.

Version `1.2.15` hardens the native prompt and afterimage reward paths. Modal
prompts now verify that the generic dialog actually opened, fall back to a
non-blocking notification after a short visibility grace period, and force-close
an overlong dialog; notification delivery tries the HUD system-announcement
channel before raw blinking-message fields. Defeating an afterimage now checks
each configured SpEffect independently, refreshes effects that are about to
expire, keeps active effects, applies maintenance every 750 ms, and targets only
the local player's summoned Ashes.

Version `1.2.16` tightens custom-Boss identification. Target lock alone no longer
qualifies an ordinary high-HP enemy as a Boss, so locking a field mob cannot
bypass the separate open-world attraction roll. Lock still ranks eligible Boss
candidates; first detection requires a native Boss bar or flag, an active Boss
ID, a Boss/team 7 marker above `FallbackBossMinHp`, or an explicit scripted-Boss
override.

Every option in `BetterExperience.BossReinforcements.ini` includes its value
range and practical difficulty meaning. The most important tunables are
`MaxFieldUnits`, the three spawn delay values, the three cameo/corruption
scaling groups, and the revival cadence fields. Configuration is reloaded every
second in game.

The low-level spawn/remove path, `NpcParam` catalog, map-zone placement data,
and safe character creation are vendored from
[ArialSenki/NpcSpawner](https://github.com/ArialSenki/NpcSpawner)
`3fef5f8dc1753a86a67008e7a797d0ec6b08782d` under MIT OR Apache-2.0. The
automatic Boss-fight controller, priority scripts, class/weight planner, audio
text announcement, and respawn state machine are specific to this plugin.

## Build

```cmd
build.cmd
```

The DLL is written to
`%LOCALAPPDATA%\BetterExperience-BossReinforcements-build\x86_64-pc-windows-msvc\release\better_experience_boss_reinforcements.dll`.

## Mod Manager Protocol v2 Packages

Version 1.02 splits the runtime into three manager-controlled packages:

- Worse Experience: Boss Reinforcements (`better-exp-boss-reinforcements`) `v1.2.17`:
  core runtime DLL and main INI.
- Worse Experience: Boss Priority Plans (`better-exp-boss-priority-plans`) `v1.0.1`:
  optional priority plan module. It requires the core package and falls back to the
  ordinary pool when disabled.
- Worse Experience: Spirit Ash Attraction (`better-exp-spirit-ash-attraction`) `v1.0.13`:
  optional Spirit Ash attraction module. It requires the core package and is fully
  disabled when turned off.

The public series and archive names use “更坏的体验 / Worse Experience”; the
`better-exp-*` internal IDs and `BetterExperience.*` runtime filenames remain
unchanged for protocol v2 and existing me3 profile compatibility.

Each package carries its own `plugin.json`, declarative config schema, and every INI
setting exposed by the manager. The manager writes the effective state to
`Game/mod/plugins/activation.json`; malformed protocol v2 snapshots fail closed, while
legacy packages without a snapshot keep compatibility mode.

Build the release DLL, then create deterministic UTF-8 ZIP packages:

```cmd
uv run --project "..\..\manager" python packaging\build_packages.py --force
```

Packages are written to the repository-adjacent `release-staging\1.02` directory by
default, together with `package-index.json` and SHA-256 hashes. Use `--output-dir`
to choose another directory outside the source tree. Packaging always reads the
repository's current tuned INI files so existing user settings are not replaced by
templates.

Run the public repository and manager regression checks from the repository root:

```cmd
python scripts\validate_repo.py
uv run --project manager --extra dev pytest
```
