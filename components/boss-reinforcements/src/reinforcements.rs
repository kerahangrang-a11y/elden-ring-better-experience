use std::{
    collections::{HashMap, HashSet},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use eldenring::{
    cs::{BlockId, CSFeManImp, CSHavokMan, EnemyIns, GameDataMan, WorldChrMan},
    position::{HavokPosition, PositionDelta},
};
use fromsoftware_shared::{FromStatic, Superclass};
use npc_spawner::{
    arena::{Arena, OneAct, PlayerView},
    catalog::{self, Entry},
    config::{AiMode, Config as SpawnConfig, Formation, Placement, Team},
    formation::Lcg,
};

use crate::{
    activation,
    attraction::{
        ATTRACTION_INI_NAME, AttractionConfig, current_player_strength_region_level, region_curve,
        region_level_from_zone_ids,
    },
    config::{INI_NAME, Mode, PLAN_INI_NAME, ReinfConfig},
    log,
    priority::{PlanSlotSpec, PriorityPlan, PriorityPlanBook, Scheme},
    ui_prompt,
};

const MAP_COLLISION_FILTER: u32 = 0x0200_0058;
const OPEN_SPOT_ANGLES_DEG: [f32; 12] = [
    0.0, 30.0, -30.0, 60.0, -60.0, 90.0, -90.0, 120.0, -120.0, 150.0, -150.0, 180.0,
];
const OPEN_SPOT_CLEARANCE: f32 = 1.45;
const OPEN_SPOT_MIN_OPEN_RAYS: u8 = 6;
const OPEN_SPOT_MAX_HEIGHT_DELTA: f32 = 1.15;
const OPEN_SPOT_LOS_MARGIN: f32 = 0.85;
const OPEN_SPOT_MIN_SEPARATION: f32 = 0.8;
const PLAYER_MIN_SPAWN_DISTANCE: f32 = 2.5;
const COMBAT_CLASS_SCAN_RADIUS: f32 = 45.0;
const CAMEO_ANNOUNCEMENT_SECONDS: f32 = 4.5;
const CAMEO_TEXT_SLOT: usize = 0;
const FALLBACK_MAX_HORIZONTAL_DISTANCE: f32 = 45.0;
const FALLBACK_MAX_HEIGHT_DELTA: f32 = 12.0;
const FALLBACK_DISENGAGE_DISTANCE: f32 = 60.0;
const FALLBACK_DISENGAGE_HEIGHT: f32 = 18.0;
const FALLBACK_DISENGAGE_TIMEOUT: Duration = Duration::from_secs(15);
const LOCAL_ZONE_SCAN_RADIUS: f32 = 60.0;
const LOCAL_ZONE_SCAN_HEIGHT: f32 = 18.0;
const MAX_RELIABLE_ENTRY_ZONES: usize = 12;

const HOSTILE_ENEMY_TEAMS: [u8; 12] = [6, 7, 9, 11, 23, 24, 29, 33, 48, 50, 51, 60];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum SquadPosture {
    Vanguard,
    Heavy,
    Ranged,
}

impl SquadPosture {
    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Vanguard => "front",
            Self::Heavy => "mid",
            Self::Ranged => "rear",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum UnitRole {
    Squad(SquadPosture),
    Elite,
    MiniBoss,
}

impl UnitRole {
    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Squad(posture) => match posture {
                SquadPosture::Vanguard => "squad-front",
                SquadPosture::Heavy => "squad-mid",
                SquadPosture::Ranged => "squad-rear",
            },
            Self::Elite => "elite",
            Self::MiniBoss => "miniboss",
        }
    }

    pub(crate) fn weight(self) -> u32 {
        match self {
            Self::Squad(_) => 1,
            Self::Elite => 2,
            Self::MiniBoss => 4,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum NameRole {
    Vanguard,
    Heavy,
    Ranged,
    Generic,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub(crate) enum CombatClass {
    Warrior,
    Tank,
    Heavy,
    Archer,
    Mage,
    Priest,
    Other,
}

impl CombatClass {
    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Warrior => "warrior",
            Self::Tank => "tank",
            Self::Heavy => "heavy",
            Self::Archer => "archer",
            Self::Mage => "mage",
            Self::Priest => "priest",
            Self::Other => "other",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub(crate) enum SpawnSource {
    Boss,
    PlayerNear,
    #[default]
    PlayerExact,
}

impl SpawnSource {
    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Boss => "boss",
            Self::PlayerNear => "player-near",
            Self::PlayerExact => "player-exact",
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub(crate) struct SpawnPlacement {
    pub(crate) point: [f32; 3],
    pub(crate) source: SpawnSource,
    pub(crate) delay: Duration,
}

const SQUAD_PLANS: [[SquadPosture; 5]; 3] = [
    [
        SquadPosture::Vanguard,
        SquadPosture::Vanguard,
        SquadPosture::Heavy,
        SquadPosture::Ranged,
        SquadPosture::Ranged,
    ],
    [
        SquadPosture::Vanguard,
        SquadPosture::Vanguard,
        SquadPosture::Heavy,
        SquadPosture::Heavy,
        SquadPosture::Ranged,
    ],
    [
        SquadPosture::Vanguard,
        SquadPosture::Heavy,
        SquadPosture::Heavy,
        SquadPosture::Ranged,
        SquadPosture::Ranged,
    ],
];
const SQUAD_PLAN_LABELS: [&str; 3] = ["shield-heavy-ranged", "shieldwall", "skirmish"];

#[derive(Clone)]
pub(crate) struct Slot {
    pub(crate) entry: Entry,
    pub(crate) role: UnitRole,
    cameo: bool,
    cameo_quote: Option<String>,
    corrupt: bool,
    cameo_announced: bool,
    active_id: Option<u32>,
    pending_since: Option<Instant>,
    needs_spawn: bool,
    deaths: u32,
    spawn_delay: Duration,
    spawn_source: SpawnSource,
    activate_at: Option<Instant>,
}

impl Slot {
    pub(crate) fn new(entry: Entry, role: UnitRole) -> Self {
        Self {
            entry,
            role,
            cameo: false,
            cameo_quote: None,
            corrupt: false,
            cameo_announced: false,
            active_id: None,
            pending_since: None,
            needs_spawn: true,
            deaths: 0,
            spawn_delay: Duration::ZERO,
            spawn_source: SpawnSource::PlayerNear,
            activate_at: None,
        }
    }
}

#[derive(Clone)]
struct PriorityRuntime {
    plan: PriorityPlan,
    selected_scheme: Scheme,
}

struct Encounter {
    boss_npc_id: u32,
    zones: Vec<u16>,
    mode: Mode,
    pool_tier: usize,
    slots: Vec<Slot>,
    _started: Instant,
    initial_spawn: bool,
    next_revive_at: Option<Instant>,
    revive_serial: u64,
    plan_base: usize,
    seed: u64,
    cap_wait_logged: bool,
    priority: Option<PriorityRuntime>,
    announcement_until: Option<Instant>,
    fallback: bool,
    fallback_last_hp: i32,
    fallback_disengage_since: Option<Instant>,
}

pub struct Controller {
    config: ReinfConfig,
    cameo_strength: AttractionConfig,
    priority_book: PriorityPlanBook,
    activation_gate: activation::Gate,
    activation_active: bool,
    next_config_check: Option<Instant>,
    active: Option<Encounter>,
    fight_ended_since: Option<Instant>,
    #[cfg(feature = "boss-test-harness")]
    test_kill_round: u8,
}

impl Default for Controller {
    fn default() -> Self {
        Self {
            config: ReinfConfig::default(),
            cameo_strength: AttractionConfig::default(),
            priority_book: PriorityPlanBook::default(),
            activation_gate: activation::Gate::Legacy,
            activation_active: true,
            next_config_check: None,
            active: None,
            fight_ended_since: None,
            #[cfg(feature = "boss-test-harness")]
            test_kill_round: 0,
        }
    }
}

impl Controller {
    pub fn reset(&mut self) {
        ui_prompt::clear(CAMEO_TEXT_SLOT);
        self.active = None;
        self.fight_ended_since = None;
        #[cfg(feature = "boss-test-harness")]
        {
            self.test_kill_round = 0;
        }
    }

    pub fn is_active(&self) -> bool {
        self.active.is_some()
    }

    pub fn tick(
        &mut self,
        world: &mut WorldChrMan,
        arena: &mut Arena,
        player: &PlayerView,
        block_id: BlockId,
        player_dead: bool,
    ) {
        let now = Instant::now();
        if self.next_config_check.is_none_or(|at| now >= at) {
            self.next_config_check = Some(now + Duration::from_secs(1));
            let snapshot = log::dir()
                .map(activation::load)
                .unwrap_or(activation::SnapshotState::Missing);
            let gate = snapshot.gate(activation::CORE_ACTIVATION_ID);
            if self.activation_gate != gate {
                self.activation_gate = gate;
                let detail = match &snapshot {
                    activation::SnapshotState::Invalid(error) => {
                        format!("; invalid snapshot: {error}")
                    }
                    _ => String::new(),
                };
                log::line(
                    true,
                    format_args!("boss core activation gate: {gate:?}{detail}"),
                );
            }
            self.activation_active = gate != activation::Gate::Inactive;
            if self.activation_active
                && let Some(dir) = log::dir()
            {
                let ini_path = dir.join(INI_NAME);
                self.config = ReinfConfig::load(&ini_path);
                self.cameo_strength = if snapshot.allows(activation::ATTRACTION_ACTIVATION_ID) {
                    AttractionConfig::load(&dir.join(ATTRACTION_INI_NAME)).unwrap_or_default()
                } else {
                    AttractionConfig::default()
                };
                self.priority_book = if snapshot.allows(activation::PRIORITY_PLANS_ACTIVATION_ID) {
                    PriorityPlanBook::load(&dir.join(PLAN_INI_NAME))
                } else {
                    PriorityPlanBook::default()
                };
            } else {
                self.cameo_strength = AttractionConfig::default();
                self.priority_book = PriorityPlanBook::default();
            }
        }
        if !self.activation_active || !self.config.enabled {
            self.cleanup(world, arena, "disabled");
            return;
        }
        if !catalog::is_built() || arena.creator == 0 {
            self.cleanup(world, arena, "catalog or spawner unavailable");
            return;
        }
        if player_dead {
            self.cleanup(world, arena, "player dead");
            return;
        }

        #[cfg(feature = "boss-test-harness")]
        let (fight, fallback_boss, native_boss) = (true, None::<BossView>, false);
        #[cfg(not(feature = "boss-test-harness"))]
        let (fight, fallback_boss, native_boss) = {
            let vanilla_fight = boss_fight_active().unwrap_or(false);
            if vanilla_fight {
                (
                    true,
                    Some(
                        find_active_boss(world, player.pos, self.config.boss_search_radius)
                            .unwrap_or_else(game_boss_flag_fallback),
                    ),
                    true,
                )
            } else if let Some(boss) = find_boss_bar_boss(world) {
                (true, Some(boss), true)
            } else {
                let active_id = self.active.as_ref().map(|encounter| encounter.boss_npc_id);
                let boss = find_convergence_boss(world, player, &self.config, active_id);
                (boss.is_some(), boss, false)
            }
        };
        let active_fallback = self
            .active
            .as_ref()
            .is_some_and(|encounter| encounter.fallback);
        if active_fallback && !native_boss && fallback_boss.is_none() {
            self.track_fallback_disengagement(world, arena, player, now);
            return;
        }
        if !fight {
            if self.active.is_some() {
                let since = *self.fight_ended_since.get_or_insert(now);
                if now.saturating_duration_since(since) >= Duration::from_millis(1500) {
                    self.cleanup(world, arena, "boss fight ended");
                }
            }
            return;
        }
        self.fight_ended_since = None;

        if self.active.is_none() {
            let found_boss = fallback_boss
                .or_else(|| find_active_boss(world, player.pos, self.config.boss_search_radius));
            #[cfg(feature = "boss-test-harness")]
            let boss = found_boss.or_else(|| {
                let npc_id = 47500014u32;
                catalog::entry_of(npc_id).map(|entry| BossView {
                    npc_id,
                    hp: entry.hp as i32,
                    current_hp: entry.hp as i32,
                    source: "harness",
                })
            });
            #[cfg(not(feature = "boss-test-harness"))]
            let boss = found_boss;
            let Some(boss) = boss else {
                return;
            };
            let zones = boss_zones(world, &boss, player.pos, block_id);
            let world_classes = world_combat_classes(world, player.pos);
            let mut class_labels: Vec<&str> =
                world_classes.iter().map(|class| class.label()).collect();
            class_labels.sort_unstable();
            let max_cameo_size = cameo_space_available(
                world,
                player.pos,
                player.forward,
                self.config.spawn_radius,
                player.pos,
            );
            let Some((mode, pool_tier, slots, seed, plan_base, priority)) = select_initial(
                &self.config,
                &self.priority_book,
                boss.npc_id,
                boss.hp,
                &zones,
                &world_classes,
                max_cameo_size,
            ) else {
                log::line(
                    self.config.log_enabled,
                    format_args!(
                        "boss {}: no suitable local reinforcement pool found",
                        boss.npc_id
                    ),
                );
                return;
            };
            let priority_label = priority
                .as_ref()
                .map(|priority| {
                    format!(
                        " priority={}:{}",
                        priority.plan.key,
                        priority.selected_scheme.label()
                    )
                })
                .unwrap_or_default();
            log::line(
                self.config.log_enabled,
                format_args!(
                    "boss fight detected: npc={} hp={} source={} zones={:?} present_classes={:?} tier={} pool={} cadence={:.1}s;{} initial composition: {}",
                    boss.npc_id,
                    boss.hp,
                    boss.source,
                    zones,
                    class_labels,
                    mode.label(),
                    ["local", "area", "global"]
                        .get(pool_tier)
                        .copied()
                        .unwrap_or("unknown"),
                    self.config.revive_interval(mode).as_secs_f32(),
                    priority_label,
                    describe_slots(&slots, plan_base)
                ),
            );
            self.active = Some(Encounter {
                boss_npc_id: boss.npc_id,
                zones,
                mode,
                pool_tier,
                slots,
                _started: now,
                initial_spawn: true,
                next_revive_at: None,
                revive_serial: 0,
                plan_base,
                seed,
                cap_wait_logged: false,
                priority,
                announcement_until: None,
                fallback: is_fallback_source(boss.source),
                fallback_last_hp: boss.current_hp,
                fallback_disengage_since: None,
            });
        }

        self.update_active(world, arena, player, now);
    }

    fn update_active(
        &mut self,
        world: &mut WorldChrMan,
        arena: &mut Arena,
        player: &PlayerView,
        now: Instant,
    ) {
        let config = self.config.clone();
        let local_region = self
            .active
            .as_ref()
            .and_then(|encounter| region_level_from_zone_ids(&encounter.zones))
            .unwrap_or(1);
        let cameo_strength_curve = current_player_strength_region_level(
            local_region,
            &self.cameo_strength,
        )
        .map_or(0.0, |level| {
            region_curve(
                level + f32::from(self.cameo_strength.cameo_level_bonus),
                &self.cameo_strength,
            )
        });
        let cameo_hp_percent =
            player_scaled_cameo_hp_percent(&config, &self.cameo_strength, cameo_strength_curve);
        let world_classes = world_combat_classes(world, player.pos);
        let Some(encounter) = self.active.as_mut() else {
            return;
        };
        if encounter
            .announcement_until
            .is_some_and(|until| now >= until)
        {
            ui_prompt::clear(CAMEO_TEXT_SLOT);
            encounter.announcement_until = None;
        }

        #[cfg(feature = "boss-test-harness")]
        {
            let elapsed = now.saturating_duration_since(encounter._started);
            let kill_round = self.test_kill_round;
            if (kill_round == 0 && elapsed >= Duration::from_secs(5))
                || (kill_round == 1 && elapsed >= Duration::from_secs(25))
            {
                let handles: Vec<_> = arena
                    .spawned
                    .iter()
                    .filter(|spawned| !spawned.dead)
                    .map(|spawned| spawned.handle)
                    .collect();
                let mut killed = 0usize;
                for handle in handles {
                    if let Some(chr) = world.chr_ins_by_handle_mut(&handle) {
                        chr.modules.data.hp = 0;
                        killed += 1;
                    }
                }
                self.test_kill_round = kill_round + 1;
                log::line(
                    true,
                    format_args!(
                        "TEST harness: forced {} reinforcement death(s), round {}/2, elapsed={:.1}s",
                        killed,
                        self.test_kill_round,
                        elapsed.as_secs_f32()
                    ),
                );
            }
        }

        let mut assigned: HashSet<u32> = encounter
            .slots
            .iter()
            .filter_map(|slot| slot.active_id)
            .collect();
        for slot in &mut encounter.slots {
            if slot.active_id.is_some() {
                continue;
            }
            let Some(pending_since) = slot.pending_since else {
                continue;
            };
            let Some((spawned_id, spawned_handle)) = arena
                .spawned
                .iter()
                .find(|spawned| {
                    !assigned.contains(&spawned.id)
                        && !spawned.dead
                        && spawned.template.npc_param_id == slot.entry.id as i32
                })
                .map(|spawned| (spawned.id, spawned.handle))
            else {
                if now.saturating_duration_since(pending_since) >= Duration::from_secs(12) {
                    slot.pending_since = None;
                    slot.needs_spawn = true;
                    log::line(
                        config.log_enabled,
                        format_args!(
                            "reinforcement spawn timed out: npc={} ({})",
                            slot.entry.id,
                            display_name(&slot.entry)
                        ),
                    );
                }
                continue;
            };
            slot.active_id = Some(spawned_id);
            if slot.cameo || slot.corrupt {
                if let Some(chr) = world.chr_ins_by_handle_mut(&spawned_handle) {
                    chr.modules.data.hp = chr.modules.data.max_hp;
                }
            }
            slot.activate_at = Some(now + slot.spawn_delay);
            slot.pending_since = None;
            slot.needs_spawn = false;
            assigned.insert(spawned_id);
            let cameo_line = if slot.cameo && !slot.cameo_announced {
                slot.cameo_announced = true;
                encounter.announcement_until =
                    Some(now + Duration::from_secs_f32(CAMEO_ANNOUNCEMENT_SECONDS));
                let line = cameo_line(&slot.entry, &config, slot.cameo_quote.as_deref());
                let (shown, style, text_source) = ui_prompt::show_for(
                    CAMEO_TEXT_SLOT,
                    &line,
                    &config.prompt_style,
                    false,
                    config.fallback_modal_text_id,
                    config.fallback_notification_text_id,
                    config.log_enabled,
                );
                Some((line, shown, style, text_source))
            } else {
                None
            };
            log::line(
                config.log_enabled,
                format_args!(
                    "reinforcement spawned: slot={} npc={} c{:04} spawned_id={} team={:?} source={} ai_delay={:.1}s cameo={} corrupt={}{}",
                    slot.role.label(),
                    slot.entry.id,
                    slot.entry.chr,
                    spawned_id,
                    if slot.corrupt {
                        Team::Raw(29)
                    } else {
                        Team::Raw(6)
                    },
                    slot.spawn_source.label(),
                    slot.spawn_delay.as_secs_f32(),
                    slot.cameo,
                    slot.corrupt,
                    cameo_line
                        .as_ref()
                        .map(|(line, shown, style, source)| {
                            format!(
                                " quote=\"{line}\" ui_display={shown} prompt_style={style} prompt_text={source}"
                            )
                        })
                        .unwrap_or_default()
                ),
            );
        }

        let mut activated = Vec::new();
        for slot in &mut encounter.slots {
            let (Some(id), Some(activate_at)) = (slot.active_id, slot.activate_at) else {
                continue;
            };
            if ui_prompt::modal_open() {
                slot.activate_at = Some(now + slot.spawn_delay);
                continue;
            }
            if now < activate_at {
                continue;
            }
            if arena.set_ai_one(id, AiMode::Active, world) {
                slot.activate_at = None;
                activated.push((
                    slot.role.label(),
                    slot.entry.id,
                    display_name(&slot.entry).to_string(),
                    slot.spawn_delay.as_secs_f32(),
                    slot.spawn_source.label(),
                ));
            }
        }
        for (role, npc, name, delay, source) in activated {
            log::line(
                config.log_enabled,
                format_args!(
                    "reinforcement acting: role={role} npc={npc} ({name}) source={source} after={delay:.1}s"
                ),
            );
        }

        let mut died = Vec::new();
        for (index, slot) in encounter.slots.iter_mut().enumerate() {
            let Some(id) = slot.active_id else {
                continue;
            };
            let Some(spawned) = arena.spawned.iter().find(|s| s.id == id) else {
                slot.active_id = None;
                slot.needs_spawn = true;
                slot.deaths = slot.deaths.saturating_add(1);
                died.push((index, "spawned entry disappeared"));
                continue;
            };
            let gone = spawned.dead
                || world
                    .chr_ins_by_handle(&spawned.handle)
                    .is_none_or(|chr| chr.modules.data.hp <= 0);
            if gone {
                slot.active_id = None;
                slot.activate_at = None;
                slot.needs_spawn = true;
                slot.deaths = slot.deaths.saturating_add(1);
                died.push((index, "reinforcement died"));
            }
        }
        for (index, reason) in died {
            let old_id = arena
                .spawned
                .iter()
                .find(|spawned| {
                    spawned.template.npc_param_id == encounter.slots[index].entry.id as i32
                        && spawned.dead
                })
                .map(|spawned| spawned.id);
            if let Some(id) = old_id {
                arena.act_one(id, OneAct::Remove, world, player, false);
            }
            let cadence = config.revive_interval(encounter.mode);
            log::line(
                config.log_enabled,
                format_args!(
                    "reinforcement death #{}: role={} npc={} ({}) queued cadence={:.1}s ({})",
                    encounter.slots[index].deaths,
                    encounter.slots[index].role.label(),
                    encounter.slots[index].entry.id,
                    display_name(&encounter.slots[index].entry),
                    cadence.as_secs_f32(),
                    reason
                ),
            );
        }

        let boss_pos = find_boss_position_by_id(
            world,
            encounter.boss_npc_id,
            player.pos,
            config.boss_search_radius,
        );

        if encounter.initial_spawn {
            encounter.initial_spawn = false;
            let mut planned_weight = field_unit_weight(&encounter.slots, None);
            let mut blocked = 0usize;
            let indices: Vec<usize> = encounter
                .slots
                .iter()
                .enumerate()
                .filter_map(|(index, slot)| {
                    if !slot.needs_spawn {
                        return None;
                    }
                    let incoming = slot.role.weight();
                    if planned_weight + incoming <= config.max_field_units {
                        planned_weight += incoming;
                        Some(index)
                    } else {
                        blocked += 1;
                        None
                    }
                })
                .collect();
            if blocked > 0 && !encounter.cap_wait_logged {
                encounter.cap_wait_logged = true;
                log::line(
                    config.log_enabled,
                    format_args!(
                        "unit cap reached: current_weight={} planned_weight={} blocked_units={} cap={} (squad=1, elite=2, miniboss=4)",
                        field_unit_weight(&encounter.slots, None),
                        planned_weight,
                        blocked,
                        config.max_field_units
                    ),
                );
            }
            let failed = spawn_slot_batch(
                world,
                arena,
                player,
                &config,
                encounter,
                &indices,
                boss_pos,
                now,
                cameo_hp_percent,
                cameo_strength_curve,
            );
            if failed > 0 {
                encounter.next_revive_at = Some(now + Duration::from_secs(2));
            }
            return;
        }

        let waiting = encounter
            .slots
            .iter()
            .filter(|slot| slot.needs_spawn && slot.pending_since.is_none())
            .count();
        if waiting == 0 {
            encounter.next_revive_at = None;
            return;
        }
        if encounter.next_revive_at.is_none() {
            let at = now + config.revive_interval(encounter.mode);
            encounter.next_revive_at = Some(at);
            log::line(
                config.log_enabled,
                format_args!(
                    "revival queue armed: tier={} cadence={:.1}s waiting={} next={:.1}s",
                    encounter.mode.label(),
                    config.revive_interval(encounter.mode).as_secs_f32(),
                    waiting,
                    at.saturating_duration_since(now).as_secs_f32()
                ),
            );
            return;
        }
        if encounter.next_revive_at.is_some_and(|at| now < at) {
            return;
        }

        let current_weight = field_unit_weight(&encounter.slots, None);
        let Some(index) = encounter
            .slots
            .iter()
            .enumerate()
            .find_map(|(index, slot)| {
                (slot.needs_spawn
                    && slot.pending_since.is_none()
                    && current_weight + slot.role.weight() <= config.max_field_units)
                    .then_some(index)
            })
        else {
            if !encounter.cap_wait_logged {
                encounter.cap_wait_logged = true;
                log::line(
                    config.log_enabled,
                    format_args!(
                        "unit cap reached: current_weight={} cap={} waiting_units={} (squad=1, elite=2, miniboss=4)",
                        current_weight, config.max_field_units, waiting
                    ),
                );
            }
            return;
        };
        encounter.cap_wait_logged = false;
        if config.rotate_on_revive {
            refresh_slot_for_revival(encounter, index, &config, &world_classes);
        }
        let failed = spawn_slot_batch(
            world,
            arena,
            player,
            &config,
            encounter,
            &[index],
            boss_pos,
            now,
            cameo_hp_percent,
            cameo_strength_curve,
        );
        encounter.revive_serial = encounter.revive_serial.saturating_add(1);
        let remaining = encounter
            .slots
            .iter()
            .any(|slot| slot.needs_spawn && slot.pending_since.is_none());
        encounter.next_revive_at = if remaining {
            Some(
                now + if failed > 0 {
                    Duration::from_secs(2)
                } else {
                    config.revive_interval(encounter.mode)
                },
            )
        } else {
            None
        };
    }

    fn cleanup(&mut self, world: &mut WorldChrMan, arena: &mut Arena, reason: &str) {
        if let Some(encounter) = self.active.take() {
            if encounter.announcement_until.is_some() {
                ui_prompt::clear(CAMEO_TEXT_SLOT);
            }
            log::line(
                self.config.log_enabled,
                format_args!(
                    "reinforcements cleared: reason={reason}, boss_npc={}, zones={:?}, tier={}, slots={}",
                    encounter.boss_npc_id,
                    encounter.zones,
                    encounter.mode.label(),
                    encounter.slots.len()
                ),
            );
            arena.remove_all(world);
        }
        self.fight_ended_since = None;
    }

    fn track_fallback_disengagement(
        &mut self,
        world: &mut WorldChrMan,
        arena: &mut Arena,
        player: &PlayerView,
        now: Instant,
    ) {
        let cleanup = {
            let Some(encounter) = self.active.as_mut().filter(|encounter| encounter.fallback)
            else {
                return;
            };
            let snapshot = find_boss_snapshot_by_id(
                world,
                encounter.boss_npc_id,
                player.pos,
                self.config
                    .boss_search_radius
                    .max(FALLBACK_DISENGAGE_DISTANCE + 20.0),
            );
            let Some(snapshot) = snapshot else {
                return self.cleanup(world, arena, "fallback_disengaged");
            };
            let horizontal_distance = distance_2d(
                [snapshot.position[0], snapshot.position[2]],
                [player.pos[0], player.pos[2]],
            )
            .sqrt();
            let vertical_distance = (snapshot.position[1] - player.pos[1]).abs();
            if snapshot.current_hp != encounter.fallback_last_hp {
                encounter.fallback_last_hp = snapshot.current_hp;
                encounter.fallback_disengage_since = None;
            }
            let global_combat = player.target.is_some();
            let elapsed = if global_combat {
                encounter.fallback_disengage_since = None;
                None
            } else {
                let since = *encounter.fallback_disengage_since.get_or_insert(now);
                Some(now.saturating_duration_since(since))
            };
            fallback_should_clear(
                horizontal_distance,
                vertical_distance,
                global_combat,
                elapsed,
            )
        };
        if cleanup {
            self.cleanup(world, arena, "fallback_disengaged");
        }
    }
}

fn fallback_should_clear(
    horizontal_distance: f32,
    vertical_distance: f32,
    global_combat: bool,
    disengaged_for: Option<Duration>,
) -> bool {
    horizontal_distance > FALLBACK_DISENGAGE_DISTANCE
        || vertical_distance > FALLBACK_DISENGAGE_HEIGHT
        || (!global_combat
            && disengaged_for.is_some_and(|elapsed| elapsed >= FALLBACK_DISENGAGE_TIMEOUT))
}

fn field_unit_weight(slots: &[Slot], skip: Option<usize>) -> u32 {
    slots
        .iter()
        .enumerate()
        .filter(|(index, _)| Some(*index) != skip)
        .filter(|(_, slot)| {
            !slot.needs_spawn && (slot.active_id.is_some() || slot.pending_since.is_some())
        })
        .map(|(_, slot)| slot.role.weight())
        .sum()
}

fn spawn_slot_batch(
    world: &mut WorldChrMan,
    arena: &mut Arena,
    player: &PlayerView,
    config: &ReinfConfig,
    encounter: &mut Encounter,
    indices: &[usize],
    boss_pos: Option<[f32; 3]>,
    now: Instant,
    cameo_hp_percent: u32,
    cameo_strength_curve: f32,
) -> usize {
    if indices.is_empty() {
        return 0;
    }
    let placements =
        spawn_placements_for_slots(world, player, boss_pos, config, &encounter.slots, indices);
    let mut failed = 0usize;
    for (order, index) in indices.iter().copied().enumerate() {
        let Some(slot) = encounter.slots.get_mut(index) else {
            failed += 1;
            continue;
        };
        let placement = match placements.get(order).copied().flatten() {
            Some(placement) => placement,
            None if slot.cameo
                && cameo_profile(&slot.entry)
                    .is_some_and(|profile| profile.body_size > CameoBodySize::Medium) =>
            {
                slot.needs_spawn = false;
                slot.pending_since = None;
                log::line(
                    config.log_enabled,
                    format_args!(
                        "large cameo placement unavailable; skipped npc={} ({}) size={}",
                        slot.entry.id,
                        display_name(&slot.entry),
                        cameo_profile(&slot.entry)
                            .map_or("unknown", |profile| { profile.body_size.label() })
                    ),
                );
                continue;
            }
            None => SpawnPlacement {
                point: player.pos,
                source: SpawnSource::PlayerExact,
                delay: Duration::from_secs_f32(config.player_exact_spawn_delay_seconds),
            },
        };
        let point = placement.point;
        let forward = direction_2d(point, player.pos);
        let synthetic = PlayerView {
            ptr: player.ptr,
            pos: point,
            forward,
            target: None,
            team: player.team,
        };
        let mut spawn_cfg = SpawnConfig::default();
        spawn_cfg.npc_param_id = slot.entry.id as i32;
        spawn_cfg.chr_id = slot.entry.chr as i32;
        spawn_cfg.think_id = slot.entry.think.unwrap_or(slot.entry.id) as i32;
        spawn_cfg.chara_init_id = slot.entry.chara_init;
        spawn_cfg.count = 1;
        spawn_cfg.max_spawned = 16;
        spawn_cfg.placement = Placement::Player;
        spawn_cfg.distance = 0.0;
        spawn_cfg.formation = Formation::Line;
        spawn_cfg.face_player = false;
        spawn_cfg.ai = AiMode::Paused;
        spawn_cfg.team = if slot.corrupt {
            Team::Raw(29)
        } else {
            Team::Raw(6)
        };
        let runtime_hp_multiplier = if slot.cameo {
            cameo_hp_percent
        } else if slot.corrupt {
            config.corrupt_hp_percent
        } else {
            100
        };
        // Keep the native max_hp and apply our strength as a runtime
        // multiplier. NpcSpawner only writes the result after the game and
        // Seamless have finished their own HP scaling, so external NPcParam,
        // NG+, and co-op scaling remain intact.
        spawn_cfg.max_hp = 0;
        spawn_cfg.hp_multiplier_percent = runtime_hp_multiplier;
        spawn_cfg.hp_percent = 100;
        spawn_cfg.damage_taken = if slot.cameo {
            config.cameo_damage_taken_percent
        } else if slot.corrupt {
            config.corrupt_damage_taken_percent
        } else {
            100
        };
        spawn_cfg.size = if slot.cameo {
            config.cameo_scale_percent
        } else if slot.corrupt {
            config.corrupt_size_percent
        } else {
            100
        };
        spawn_cfg.buddy_ai = false;
        spawn_cfg.keep_bodies = false;
        spawn_cfg.destroy_removed = true;
        spawn_cfg.hotkeys_on = false;
        let seed = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(1, |d| d.as_nanos() as u64)
            .wrapping_add(encounter.seed)
            .wrapping_add(index as u64);
        let queued_before = arena.queued();
        arena.spawn_from_ini(spawn_cfg, world, &synthetic, seed);
        if arena.queued() > queued_before {
            slot.pending_since = Some(now);
            slot.needs_spawn = false;
            slot.spawn_delay = placement.delay;
            slot.spawn_source = placement.source;
            slot.activate_at = None;
            log::line(
                config.log_enabled,
                format_args!(
                    "reinforcement queued: role={} npc={} ({}) pos=({:.2},{:.2},{:.2}) source={} delay={:.1}s cameo={} corrupt={} runtime_hp_multiplier={}% size={}% damage_taken={}% cameo_hp_percent={}% cameo_strength_curve={:.3}",
                    slot.role.label(),
                    slot.entry.id,
                    display_name(&slot.entry),
                    point[0],
                    point[1],
                    point[2],
                    placement.source.label(),
                    placement.delay.as_secs_f32(),
                    slot.cameo,
                    slot.corrupt,
                    spawn_cfg.hp_multiplier_percent,
                    spawn_cfg.size,
                    spawn_cfg.damage_taken,
                    cameo_hp_percent,
                    cameo_strength_curve
                ),
            );
        } else {
            slot.pending_since = None;
            slot.needs_spawn = true;
            slot.activate_at = None;
            failed += 1;
            log::line(
                config.log_enabled,
                format_args!(
                    "reinforcement spawn rejected by arena: role={} npc={} ({})",
                    slot.role.label(),
                    slot.entry.id,
                    display_name(&slot.entry)
                ),
            );
        }
    }
    failed
}

#[derive(Clone, Copy)]
struct BossView {
    npc_id: u32,
    hp: i32,
    current_hp: i32,
    source: &'static str,
}

fn is_fallback_source(source: &str) -> bool {
    matches!(
        source,
        "boss_marker_fallback" | "locked_hp_fallback" | "scripted_boss_override"
    )
}

fn boss_fight_active() -> Option<bool> {
    let game_data = unsafe { GameDataMan::instance() }.ok()?;
    Some(game_data.boss_fight_active)
}

fn game_boss_flag_fallback() -> BossView {
    BossView {
        npc_id: 0,
        hp: 0,
        current_hp: 0,
        source: "game_boss_flag",
    }
}

fn find_active_boss(world: &WorldChrMan, player_pos: [f32; 3], radius: f32) -> Option<BossView> {
    let mut best: Option<((u8, i32, u32), BossView)> = None;
    let max_d2 = radius * radius;
    for block in world.world_block_chr.iter() {
        if block.chr_set.capacity == 0 {
            continue;
        }
        for chr in block.chr_set.characters() {
            if chr.as_subclass::<EnemyIns>().is_none() || chr.modules.data.hp <= 0 {
                continue;
            }
            let pos = chr.modules.physics.position;
            let d2 = distance_2d([pos.0, pos.2], [player_pos[0], player_pos[2]]);
            if d2 > max_d2 {
                continue;
            }
            let npc_id = chr.npc_param_id.max(0) as u32;
            let known_boss = catalog::is_boss(npc_id);
            let boss_like = known_boss || chr.team_type == 7;
            let rank = (u8::from(boss_like), chr.modules.data.max_hp, npc_id);
            if best.as_ref().is_none_or(|(current, _)| rank > *current) {
                best = Some((
                    rank,
                    BossView {
                        npc_id,
                        hp: chr.modules.data.max_hp,
                        current_hp: chr.modules.data.hp,
                        source: "vanilla_flag",
                    },
                ));
            }
        }
    }
    best.map(|(_, boss)| boss)
}

fn find_boss_bar_boss(world: &WorldChrMan) -> Option<BossView> {
    let fe_man = unsafe { CSFeManImp::instance() }.ok()?;
    for entry in &fe_man.boss_health_displays {
        if entry.fmg_id <= 0 || entry.field_ins_handle.is_empty() {
            continue;
        }
        let Some(chr) = world.chr_ins_by_handle(&entry.field_ins_handle) else {
            continue;
        };
        if chr.as_subclass::<EnemyIns>().is_none()
            || chr.modules.data.hp <= 0
            || chr.modules.data.max_hp <= 0
        {
            continue;
        }
        return Some(BossView {
            npc_id: chr.npc_param_id.max(0) as u32,
            hp: chr.modules.data.max_hp,
            current_hp: chr.modules.data.hp,
            source: "boss_bar",
        });
    }
    None
}

pub(crate) fn boss_bar_active(world: &WorldChrMan) -> bool {
    find_boss_bar_boss(world).is_some()
}

fn find_convergence_boss(
    world: &WorldChrMan,
    player: &PlayerView,
    config: &ReinfConfig,
    active_id: Option<u32>,
) -> Option<BossView> {
    let max_distance = config
        .boss_search_radius
        .min(FALLBACK_MAX_HORIZONTAL_DISTANCE);
    let mut best: Option<((u8, u8, u8, u8, i32, u32), BossView)> = None;
    for block in world.world_block_chr.iter() {
        if block.chr_set.capacity == 0 {
            continue;
        }
        for chr in block.chr_set.characters() {
            if chr.as_subclass::<EnemyIns>().is_none() || chr.modules.data.hp <= 4 {
                continue;
            }
            let pos = chr.modules.physics.position;
            let d2 = distance_2d([pos.0, pos.2], [player.pos[0], player.pos[2]]);
            let horizontal_distance = d2.sqrt();
            let vertical_distance = (pos.1 - player.pos[1]).abs();
            if horizontal_distance > max_distance {
                continue;
            }
            let npc_id = chr.npc_param_id.max(0) as u32;
            let max_hp = chr.modules.data.max_hp;
            let current_hp = chr.modules.data.hp;
            let locked = player
                .target
                .is_some_and(|target| distance_3d([pos.0, pos.1, pos.2], target) <= 3.0);
            let scripted_override = is_scripted_boss_override(npc_id);
            let boss_like = catalog::is_boss(npc_id) || chr.team_type == 7 || scripted_override;
            if !boss_candidate_eligible(
                active_id,
                npc_id,
                boss_like,
                max_hp,
                config.fallback_boss_min_hp as i32,
            ) {
                continue;
            }
            let evidence = FallbackEngagement {
                horizontal_distance,
                vertical_distance,
                current_hp,
                max_hp,
                locked_on: locked,
                hostile_ai_targeting_player: locked && player.target.is_some(),
                player_in_combat: player.target.is_some(),
                max_horizontal_distance: max_distance,
            };
            if !fallback_engaged(evidence) {
                continue;
            }
            let preferred = active_id == Some(npc_id);
            let rank = (
                u8::from(preferred),
                u8::from(locked),
                u8::from(current_hp < max_hp),
                u8::from(boss_like),
                max_hp,
                npc_id,
            );
            if best.as_ref().is_none_or(|(current, _)| rank > *current) {
                best = Some((
                    rank,
                    BossView {
                        npc_id,
                        hp: max_hp,
                        current_hp,
                        source: if scripted_override {
                            "scripted_boss_override"
                        } else if active_id == Some(npc_id) {
                            "active_boss"
                        } else {
                            "boss_marker_fallback"
                        },
                    },
                ));
            }
        }
    }
    best.map(|(_, boss)| boss)
}

#[derive(Clone, Copy, Debug)]
struct FallbackEngagement {
    horizontal_distance: f32,
    vertical_distance: f32,
    current_hp: i32,
    max_hp: i32,
    locked_on: bool,
    hostile_ai_targeting_player: bool,
    player_in_combat: bool,
    max_horizontal_distance: f32,
}

fn fallback_engaged(evidence: FallbackEngagement) -> bool {
    let max_distance = evidence
        .max_horizontal_distance
        .min(FALLBACK_MAX_HORIZONTAL_DISTANCE);
    if evidence.horizontal_distance > max_distance
        || evidence.vertical_distance > FALLBACK_MAX_HEIGHT_DELTA
    {
        return false;
    }
    let damaged = evidence.current_hp > 0 && evidence.current_hp < evidence.max_hp;
    let hostile_ai_engaged = evidence.hostile_ai_targeting_player && evidence.player_in_combat;
    let locked_in_range =
        evidence.locked_on && evidence.horizontal_distance <= FALLBACK_MAX_HORIZONTAL_DISTANCE;
    damaged || hostile_ai_engaged || locked_in_range
}

/// Convergence can promote a low-HP field row into a scripted boss without
/// setting `isSoulGetByBoss` or exposing a usable boss-bar entry. Keep these
/// encounters explicit so ordinary low-HP enemies do not become false bosses.
fn is_scripted_boss_override(npc_id: u32) -> bool {
    // Mt. Gelmir / Volcano Cave Demi-Human Chief: base row is 534 HP, team 6.
    matches!(npc_id, 41200032)
}

fn boss_candidate_eligible(
    active_id: Option<u32>,
    npc_id: u32,
    boss_like: bool,
    max_hp: i32,
    min_hp: i32,
) -> bool {
    active_id == Some(npc_id)
        || (boss_like && (max_hp >= min_hp || is_scripted_boss_override(npc_id)))
}

fn find_boss_position_by_id(
    world: &WorldChrMan,
    boss_npc_id: u32,
    player_pos: [f32; 3],
    radius: f32,
) -> Option<[f32; 3]> {
    find_boss_snapshot_by_id(world, boss_npc_id, player_pos, radius)
        .map(|snapshot| snapshot.position)
}

#[derive(Clone, Copy)]
struct EnemySnapshot {
    position: [f32; 3],
    current_hp: i32,
}

fn find_boss_snapshot_by_id(
    world: &WorldChrMan,
    boss_npc_id: u32,
    player_pos: [f32; 3],
    radius: f32,
) -> Option<EnemySnapshot> {
    let max_d2 = radius * radius;
    let mut best: Option<(f32, EnemySnapshot)> = None;
    for block in world.world_block_chr.iter() {
        if block.chr_set.capacity == 0 {
            continue;
        }
        for chr in block.chr_set.characters() {
            if chr.as_subclass::<EnemyIns>().is_none()
                || chr.modules.data.hp <= 0
                || chr.npc_param_id.max(0) as u32 != boss_npc_id
            {
                continue;
            }
            let pos = chr.modules.physics.position;
            let d2 = distance_2d([pos.0, pos.2], [player_pos[0], player_pos[2]]);
            if d2 > max_d2 {
                continue;
            }
            if best.as_ref().is_none_or(|(best_d2, _)| d2 < *best_d2) {
                best = Some((
                    d2,
                    EnemySnapshot {
                        position: [pos.0, pos.1, pos.2],
                        current_hp: chr.modules.data.hp,
                    },
                ));
            }
        }
    }
    best.map(|(_, snapshot)| snapshot)
}

pub(crate) fn world_combat_classes(
    world: &WorldChrMan,
    player_pos: [f32; 3],
) -> HashSet<CombatClass> {
    let mut classes = HashSet::new();
    for block in world.world_block_chr.iter() {
        if block.chr_set.capacity == 0 {
            continue;
        }
        for chr in block.chr_set.characters() {
            if chr.as_subclass::<EnemyIns>().is_none() || chr.modules.data.hp <= 0 {
                continue;
            }
            let pos = chr.modules.physics.position;
            let distance = distance_2d([pos.0, pos.2], [player_pos[0], player_pos[2]]);
            if distance > COMBAT_CLASS_SCAN_RADIUS {
                continue;
            }
            let Some(entry) = catalog::entry_of(chr.npc_param_id.max(0) as u32) else {
                continue;
            };
            if !is_summoned_spirit_entry(&entry) && entry.battle_goal.is_none_or(|goal| goal > 0) {
                classes.insert(combat_class(&entry));
            }
        }
    }
    classes
}

fn boss_zones(
    world: &WorldChrMan,
    boss: &BossView,
    player_pos: [f32; 3],
    block_id: BlockId,
) -> Vec<u16> {
    let declared = (boss.npc_id != 0)
        .then(|| catalog::entry_of(boss.npc_id))
        .flatten()
        .map_or(&[][..], |entry| entry.zones);
    let local = nearby_local_enemy_zones(world, player_pos, boss.npc_id);
    let block = map_block_zones(block_id);
    resolve_boss_zones(declared, &local, block)
}

fn resolve_boss_zones(declared: &[u16], local: &[u16], block: &[u16]) -> Vec<u16> {
    if !local.is_empty() {
        return unique_zones(local);
    }
    if !declared.is_empty() && declared.len() <= MAX_RELIABLE_ENTRY_ZONES {
        return unique_zones(declared);
    }
    if !block.is_empty() {
        return unique_zones(block);
    }
    Vec::new()
}

fn unique_zones(zones: &[u16]) -> Vec<u16> {
    let mut zones = zones.to_vec();
    zones.sort_unstable();
    zones.dedup();
    zones
}

pub(crate) fn local_zone_fallback(
    world: &WorldChrMan,
    player_pos: [f32; 3],
    block_id: BlockId,
) -> Vec<u16> {
    let local = nearby_local_enemy_zones(world, player_pos, 0);
    if !local.is_empty() {
        return local;
    }
    unique_zones(map_block_zones(block_id))
}

fn nearby_local_enemy_zones(
    world: &WorldChrMan,
    player_pos: [f32; 3],
    excluded_boss_id: u32,
) -> Vec<u16> {
    let mut zones = HashSet::new();
    for block in world.world_block_chr.iter() {
        if block.chr_set.capacity == 0 {
            continue;
        }
        for chr in block.chr_set.characters() {
            if chr.as_subclass::<EnemyIns>().is_none() || chr.modules.data.hp <= 0 {
                continue;
            }
            let npc_id = chr.npc_param_id.max(0) as u32;
            if npc_id == excluded_boss_id {
                continue;
            }
            let pos = chr.modules.physics.position;
            let distance = distance_2d([pos.0, pos.2], [player_pos[0], player_pos[2]]);
            if distance > LOCAL_ZONE_SCAN_RADIUS
                || (pos.1 - player_pos[1]).abs() > LOCAL_ZONE_SCAN_HEIGHT
            {
                continue;
            }
            let Some(entry) = catalog::entry_of(npc_id) else {
                continue;
            };
            if !HOSTILE_ENEMY_TEAMS.contains(&entry.team)
                || entry.battle_goal.is_some_and(|goal| goal <= 0)
                || entry.zones.is_empty()
                || entry.zones.len() > MAX_RELIABLE_ENTRY_ZONES
            {
                continue;
            }
            zones.extend(entry.zones.iter().copied());
        }
    }
    unique_zones(&zones.into_iter().collect::<Vec<_>>())
}

fn map_block_zones(block_id: BlockId) -> &'static [u16] {
    match (block_id.area(), block_id.block()) {
        (10, 0) => &[96],
        (10, 1) => &[79],
        (11, 0) => &[85],
        (11, 5) => &[84],
        (11, 10) => &[89],
        (12, 1 | 4) => &[77],
        (12, 2 | 7 | 8 | 9) => &[92],
        (12, 3) => &[81],
        (12, 5) => &[88],
        (13, 0) => &[80],
        (14, 0) => &[76],
        (15, 0) => &[87],
        (16, 0) => &[99],
        (18, 0) => &[97],
        (19, 0) => &[95],
        (20, 0) => &[78],
        (20, 1) => &[82],
        (21, 0) => &[91],
        (21, 1 | 2) => &[93],
        (22, 0) => &[94],
        (25, 0) => &[83],
        (28, 0) => &[86],
        (30, 0) => &[39],
        (30, 1) => &[33],
        (30, 2) => &[38],
        (30, 3) => &[36],
        (30, 4) => &[35],
        (30, 5) => &[24],
        (30, 6) => &[26],
        (30, 7) => &[42],
        (30, 8) => &[37],
        (30, 9) => &[29],
        (30, 10) => &[22],
        (30, 11) => &[28],
        (30, 12) => &[40],
        (30, 13) => &[23],
        (30, 14) => &[34],
        (30, 15) => &[25],
        (30, 16) => &[41],
        (30, 17) => &[30],
        (30, 18) => &[31],
        (30, 19) => &[27],
        (30, 20) => &[32],
        (31, 0) => &[53],
        (31, 1) => &[48],
        (31, 2) => &[60],
        (31, 3) => &[50],
        (31, 4) => &[59],
        (31, 5) => &[52],
        (31, 6) => &[44],
        (31, 7) => &[56],
        (31, 9) => &[61],
        (31, 10) => &[47],
        (31, 11) => &[57],
        (31, 12) => &[45],
        (31, 15) => &[46],
        (31, 17) => &[51],
        (31, 18) => &[54],
        (31, 19) => &[55],
        (31, 20) => &[43],
        (31, 21) => &[49],
        (31, 22) => &[58],
        (32, 0) => &[65],
        (32, 1) => &[64],
        (32, 2) => &[67],
        (32, 4) => &[66],
        (32, 5) => &[62],
        (32, 7) => &[63],
        (32, 8) => &[68],
        (32, 11) => &[69],
        (34, 10) => &[72],
        (34, 11) => &[73],
        (34, 12) => &[74],
        (34, 13) => &[70],
        (34, 14) => &[71],
        (34, 15) => &[75],
        (35, 0) => &[98],
        (39, 20) => &[90],
        (40, 0) => &[104],
        (40, 1) => &[109],
        (40, 2) => &[102],
        (41, 0) => &[100],
        (41, 1) => &[101],
        (41, 2) => &[105],
        (42, 0) => &[107],
        (42, 2) => &[108],
        (42, 3) => &[110],
        (43, 0) => &[106],
        (43, 1) => &[103],
        (45, 0) => &[113],
        (45, 1) => &[111],
        (45, 2) => &[112],
        (60, _) => &[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
        (61, _) => &[12, 13, 14, 15, 16, 17, 18, 19, 20, 21],
        _ => &[],
    }
}

fn select_initial(
    config: &ReinfConfig,
    priority_book: &PriorityPlanBook,
    boss_id: u32,
    boss_hp: i32,
    zones: &[u16],
    present_classes: &HashSet<CombatClass>,
    max_cameo_size: CameoBodySize,
) -> Option<(Mode, usize, Vec<Slot>, u64, usize, Option<PriorityRuntime>)> {
    let tiers = selection_tiers(zones);
    let seed = selection_seed(boss_id, zones);
    if config.priority_plans_enabled {
        if let Some(plan) =
            catalog::entry_of(boss_id).and_then(|entry| priority_book.find_for_entry(&entry))
        {
            let mut rng = Lcg(seed | 1);
            let selected_scheme = Scheme::from_index((rng.next_f32() * 3.0).floor() as usize);
            let has_cameo_slot = plan.schemes[selected_scheme.index()]
                .iter()
                .any(|slot| slot.cameo_slot);
            let cameo_triggered = has_cameo_slot
                && ((rng.next_f32() * 100.0).floor() as u32) < config.priority_cameo_chance_percent;
            let plan = plan.clone();
            if let Some(slots) =
                build_priority_slots(&plan, selected_scheme, cameo_triggered, config, |id| {
                    catalog::entry_of(id)
                })
            {
                let runtime = PriorityRuntime {
                    plan,
                    selected_scheme,
                };
                return Some((
                    Mode::Squad,
                    0,
                    slots,
                    seed,
                    selected_scheme.index(),
                    Some(runtime),
                ));
            }
            log::line(
                config.log_enabled,
                format_args!(
                    "priority plan could not resolve its scripted NpcParam rows; using generic pool"
                ),
            );
        }
    }
    let preferred = match config.mode {
        Mode::Adaptive => {
            let mut rng = Lcg(seed | 1);
            match (rng.next_f32() * 10.0).floor() as u8 {
                0..=4 => [Mode::Squad, Mode::Elites, Mode::MiniBoss],
                5..=7 => [Mode::Elites, Mode::MiniBoss, Mode::Squad],
                _ => [Mode::MiniBoss, Mode::Elites, Mode::Squad],
            }
        }
        fixed => [fixed, fixed, fixed],
    };
    let plan_base = ((seed >> 32) % SQUAD_PLANS.len() as u64) as usize;

    for (tier_index, tier) in tiers.iter().enumerate() {
        if tier.is_empty() {
            continue;
        }
        for mode in preferred {
            if let Some(slots) = try_select(
                config,
                mode,
                tier,
                boss_id,
                boss_hp,
                seed,
                plan_base,
                present_classes,
                max_cameo_size,
            ) {
                return Some((mode, tier_index, slots, seed, plan_base, None));
            }
        }
    }
    None
}

pub(crate) fn selection_tiers(zones: &[u16]) -> [Vec<Entry>; 3] {
    let exact = if zones.is_empty() {
        Vec::new()
    } else {
        catalog::entries_in_zones(zones)
    };
    let area_zones = same_area_zones(zones);
    let broader = if area_zones.is_empty() {
        Vec::new()
    } else {
        catalog::entries_in_zones(&area_zones)
    };
    [exact, broader, Vec::new()]
}

fn same_area_zones(zones: &[u16]) -> Vec<u16> {
    let all_zones = catalog::zones();
    let areas: HashSet<&str> = zones
        .iter()
        .filter_map(|z| all_zones.get(*z as usize))
        .map(|z| z.area)
        .collect();
    if areas.is_empty() {
        return Vec::new();
    }
    if areas.len() == 1
        && areas
            .iter()
            .any(|area| matches!(*area, "Legacy dungeons" | "Realm of Shadow dungeons"))
    {
        return unique_zones(zones);
    }
    all_zones
        .iter()
        .enumerate()
        .filter_map(|(i, z)| areas.contains(z.area).then_some(i as u16))
        .collect()
}

fn try_select(
    config: &ReinfConfig,
    mode: Mode,
    pool: &[Entry],
    active_boss_id: u32,
    boss_hp: i32,
    seed: u64,
    plan_base: usize,
    present_classes: &HashSet<CombatClass>,
    max_cameo_size: CameoBodySize,
) -> Option<Vec<Slot>> {
    let candidates = filtered_candidates(pool, active_boss_id);
    let target = config.count_for(mode).max(1);
    let selected = match mode {
        Mode::Adaptive => Vec::new(),
        Mode::Squad => {
            let plan = SQUAD_PLANS[plan_base % SQUAD_PLANS.len()];
            pick_squad(&candidates, target, &plan, seed, present_classes)
        }
        Mode::Elites => pick_elites(&candidates, target, seed, present_classes),
        Mode::MiniBoss => pick_miniboss(
            &candidates,
            target,
            boss_hp,
            seed,
            config,
            active_boss_id,
            present_classes,
            max_cameo_size,
        ),
    };
    (selected.len() >= target).then_some(selected)
}

pub(crate) fn filtered_candidates(pool: &[Entry], active_boss_id: u32) -> Vec<Entry> {
    let mut candidates: Vec<Entry> = pool
        .iter()
        .filter(|entry| {
            entry.id != active_boss_id
                && entry.think.is_some()
                && entry.fighter
                && entry.hp > 1
                && is_enemy_role(entry)
        })
        .cloned()
        .collect();
    candidates.sort_by_key(|entry| (entry.id, entry.chr));
    candidates
}

fn is_enemy_role(entry: &Entry) -> bool {
    HOSTILE_ENEMY_TEAMS.contains(&entry.team)
        && !is_summoned_spirit_entry(entry)
        && entry.battle_goal.is_none_or(|goal| goal > 0)
}

fn build_priority_slots<F>(
    plan: &PriorityPlan,
    scheme: Scheme,
    cameo_triggered: bool,
    config: &ReinfConfig,
    resolve: F,
) -> Option<Vec<Slot>>
where
    F: Fn(u32) -> Option<Entry>,
{
    let specs = &plan.schemes[scheme.index()];
    let mut slots = Vec::with_capacity(specs.len());
    for spec in specs {
        slots.push(slot_from_plan_spec(
            plan,
            spec,
            cameo_triggered,
            config,
            &resolve,
        )?);
    }
    Some(slots)
}

fn slot_from_plan_spec<F>(
    plan: &PriorityPlan,
    spec: &PlanSlotSpec,
    cameo_triggered: bool,
    _config: &ReinfConfig,
    resolve: &F,
) -> Option<Slot>
where
    F: Fn(u32) -> Option<Entry>,
{
    let mut entry = resolve(spec.npc_id)?;
    if !entry.fighter || entry.think.is_none() || entry.hp <= 1 {
        return None;
    }
    let mut role = role_for_weight(spec.weight, &entry)?;
    let mut cameo = false;
    if spec.cameo_slot && cameo_triggered {
        if let Some(cameo_entry) = plan.cameo_id.and_then(&resolve) {
            if !cameo_entry.fighter || cameo_entry.think.is_none() || cameo_entry.hp <= 1 {
                return None;
            }
            entry = cameo_entry;
            role = UnitRole::MiniBoss;
            cameo = true;
        }
    }
    let mut slot = Slot::new(entry, role);
    slot.cameo = cameo;
    if cameo {
        slot.cameo_quote = plan.cameo_quote.clone();
    }
    slot.corrupt = spec.corrupt;
    Some(slot)
}

fn role_for_weight(weight: u32, entry: &Entry) -> Option<UnitRole> {
    match weight {
        1 => Some(UnitRole::Squad(squad_posture(entry))),
        2 => Some(UnitRole::Elite),
        4 => Some(UnitRole::MiniBoss),
        _ => None,
    }
}

fn squad_posture(entry: &Entry) -> SquadPosture {
    match combat_class(entry) {
        CombatClass::Tank => SquadPosture::Vanguard,
        CombatClass::Heavy => SquadPosture::Heavy,
        CombatClass::Archer | CombatClass::Mage | CombatClass::Priest => SquadPosture::Ranged,
        CombatClass::Warrior | CombatClass::Other => SquadPosture::Vanguard,
    }
}

const STRONG_CAMEO_MIN_NATIVE_HP: u32 = 2_000;

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub(crate) enum CameoRank {
    Regular,
    Elite,
    Apex,
}

impl CameoRank {
    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Regular => "regular",
            Self::Elite => "elite",
            Self::Apex => "apex",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub(crate) enum CameoBodySize {
    Medium,
    Large,
    Colossal,
}

impl CameoBodySize {
    pub(crate) fn clearance(self) -> f32 {
        match self {
            Self::Medium => 0.0,
            Self::Large => 4.0,
            Self::Colossal => 6.0,
        }
    }

    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Medium => "medium",
            Self::Large => "large",
            Self::Colossal => "colossal",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct CameoProfile {
    pub(crate) key: &'static str,
    pub(crate) body_size: CameoBodySize,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct CameoPower {
    pub(crate) normalized: f32,
    pub(crate) multiplier: f32,
    pub(crate) rank: CameoRank,
}

pub(crate) fn is_summoned_spirit_entry(entry: &Entry) -> bool {
    let haystack = format!("{} {} {}", entry.name, entry.english, entry.kind).to_ascii_lowercase();
    entry.kind == "spirit ash"
        || entry.kind == "phantom"
        || contains_any(
            &haystack,
            &[
                "[spirit summon]",
                "spirit summon",
                "(spirit)",
                "(rennala)",
                "summoned",
                "phantom",
                "spectral",
                "spirit jellyfish",
            ],
        )
}

pub(crate) fn cameo_profile(entry: &Entry) -> Option<CameoProfile> {
    if !entry.boss
        || entry.id == 0
        || !entry.fighter
        || entry.think.is_none()
        || entry.hp < STRONG_CAMEO_MIN_NATIVE_HP
        || is_summoned_spirit_entry(entry)
    {
        return None;
    }
    let haystack = format!("{} {} {}", entry.name, entry.english, entry.kind).to_ascii_lowercase();
    let excluded = [
        "fire giant",
        "elden beast",
        "rykard",
        "fortissax",
        "placidusax",
        "greyoll",
        "twinbird",
        "twin bird",
        "metyr",
        "bayle",
        "hippopotamus",
        "scadutree avatar",
        "soldier",
        "footman",
        "scout",
        "archer",
        "sorcerer",
        "cleanrot",
        "exile",
        "banished knight",
        "haligtree",
        "godrick knight",
        "radahn soldier",
        "mausoleum knight",
        "troll",
        "serpent",
        "red wolf",
        "wolf",
        "midra - human",
        "head and torso",
        "crucified",
        "morgott - dead",
        "commoner (margit)",
        "godskin noble",
        "bell bearing hunter",
    ];
    if contains_any(&haystack, &excluded) {
        return None;
    }
    let profile = |key, _rank, body_size| CameoProfile { key, body_size };
    if haystack.contains("malenia") {
        Some(profile("malenia", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("radahn") {
        Some(profile("radahn", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("mohg") {
        Some(profile("mohg", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("morgott") {
        Some(profile("morgott", CameoRank::Elite, CameoBodySize::Medium))
    } else if haystack.contains("godrick") {
        Some(profile(
            "godrick",
            CameoRank::Regular,
            CameoBodySize::Medium,
        ))
    } else if haystack.contains("rennala") {
        Some(profile(
            "rennala",
            CameoRank::Regular,
            CameoBodySize::Medium,
        ))
    } else if haystack.contains("maliketh") {
        Some(profile("maliketh", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("hoarah loux") {
        Some(profile("hoarah", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("goldfrey") {
        Some(profile("goldfrey", CameoRank::Elite, CameoBodySize::Medium))
    } else if haystack.contains("godfrey") {
        Some(profile("godfrey", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("radagon") {
        Some(profile("radagon", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("rellana") {
        Some(profile("rellana", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("messmer") {
        Some(profile("messmer", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("romina") {
        Some(profile("romina", CameoRank::Elite, CameoBodySize::Medium))
    } else if haystack.contains("midra") {
        Some(profile("midra", CameoRank::Apex, CameoBodySize::Medium))
    } else if haystack.contains("margit") {
        Some(profile("margit", CameoRank::Regular, CameoBodySize::Medium))
    } else if haystack.contains("godskin apostle") {
        Some(profile(
            "godskin_apostle",
            CameoRank::Regular,
            CameoBodySize::Medium,
        ))
    } else if haystack.contains("ordovis") {
        Some(profile(
            "ordovis",
            CameoRank::Regular,
            CameoBodySize::Medium,
        ))
    } else if haystack.contains("elemer") {
        Some(profile("elemer", CameoRank::Elite, CameoBodySize::Medium))
    } else if haystack.contains("alecto") {
        Some(profile("alecto", CameoRank::Elite, CameoBodySize::Medium))
    } else if haystack.contains("vyke") {
        Some(profile("vyke", CameoRank::Elite, CameoBodySize::Medium))
    } else if haystack.contains("rakshasa") {
        Some(profile("rakshasa", CameoRank::Elite, CameoBodySize::Medium))
    } else if haystack.contains("draconic tree sentinel") {
        Some(profile(
            "draconic_tree_sentinel",
            CameoRank::Elite,
            CameoBodySize::Large,
        ))
    } else if haystack.contains("valiant gargoyle") {
        Some(profile(
            "valiant_gargoyle",
            CameoRank::Elite,
            CameoBodySize::Large,
        ))
    } else if haystack.contains("black blade kindred") {
        Some(profile(
            "black_blade_kindred",
            CameoRank::Elite,
            CameoBodySize::Large,
        ))
    } else if haystack.contains("erdtree avatar") {
        Some(profile(
            "erdtree_avatar",
            CameoRank::Elite,
            CameoBodySize::Large,
        ))
    } else if haystack.contains("magma wyrm") {
        Some(profile(
            "magma_wyrm",
            CameoRank::Elite,
            CameoBodySize::Large,
        ))
    } else if haystack.contains("divine beast dancing lion") {
        Some(profile(
            "dancing_lion",
            CameoRank::Elite,
            CameoBodySize::Large,
        ))
    } else if haystack.contains("tree spirit") {
        Some(profile(
            "tree_spirit",
            CameoRank::Regular,
            CameoBodySize::Large,
        ))
    } else if haystack.contains("astel") {
        Some(profile("astel", CameoRank::Apex, CameoBodySize::Colossal))
    } else if haystack.contains("lansseax") {
        Some(profile(
            "lansseax",
            CameoRank::Elite,
            CameoBodySize::Colossal,
        ))
    } else {
        None
    }
}

pub(crate) fn is_strong_cameo_boss(entry: &Entry) -> bool {
    cameo_profile(entry).is_some()
}

fn canonical_cameo_entries() -> Vec<(CameoProfile, Entry)> {
    let mut unique: HashMap<&'static str, (CameoProfile, Entry)> = HashMap::new();
    for entry in catalog::entries_all() {
        if !is_enemy_role(&entry) {
            continue;
        }
        let Some(profile) = cameo_profile(&entry) else {
            continue;
        };
        let replace = unique.get(profile.key).is_none_or(|(_, current)| {
            (entry.hp, std::cmp::Reverse(entry.id)) > (current.hp, std::cmp::Reverse(current.id))
        });
        if replace {
            unique.insert(profile.key, (profile, entry));
        }
    }
    let mut entries: Vec<(CameoProfile, Entry)> = unique.into_values().collect();
    entries.sort_by_key(|(_, entry)| (entry.id, entry.chr));
    entries
}

fn cameo_native_power_score(entry: &Entry) -> f32 {
    let hp = (entry.hp.max(1) as f32).ln();
    let runes = (entry.runes.max(1) as f32).ln();
    let threat = (entry.threat.max(1) as f32).ln();
    hp * 0.70 + runes * 0.20 + threat * 0.10
}

pub(crate) fn cameo_power_multiplier(normalized: f32, spread_percent: f32) -> f32 {
    let delta = normalized.clamp(0.0, 1.0) * 2.0 - 1.0;
    1.0 + spread_percent.clamp(0.0, 30.0) / 100.0 * delta
}

pub(crate) fn cameo_rank_from_normalized(normalized: f32) -> CameoRank {
    if normalized < 1.0 / 3.0 {
        CameoRank::Regular
    } else if normalized < 2.0 / 3.0 {
        CameoRank::Elite
    } else {
        CameoRank::Apex
    }
}

pub(crate) fn cameo_power(entry: &Entry, spread_percent: f32) -> Option<CameoPower> {
    cameo_profile(entry)?;
    let entries = canonical_cameo_entries();
    let (mut min, mut max) = (f32::INFINITY, f32::NEG_INFINITY);
    for (_, candidate) in &entries {
        let score = cameo_native_power_score(candidate);
        min = min.min(score);
        max = max.max(score);
    }
    let span = max - min;
    let normalized = if span > 0.0001 {
        ((cameo_native_power_score(entry) - min) / span).clamp(0.0, 1.0)
    } else {
        0.5
    };
    Some(CameoPower {
        normalized,
        multiplier: cameo_power_multiplier(normalized, spread_percent),
        rank: cameo_rank_from_normalized(normalized),
    })
}

pub(crate) fn pick_strong_cameo(
    rng: &mut Lcg,
    active_boss_id: u32,
    max_size: CameoBodySize,
    recent_ids: &[u32],
) -> Option<Entry> {
    let active_key = catalog::entry_of(active_boss_id)
        .and_then(|entry| cameo_profile(&entry))
        .map(|profile| profile.key);
    let all: Vec<Entry> = canonical_cameo_entries()
        .into_iter()
        .filter(|(profile, entry)| {
            Some(profile.key) != active_key
                && entry.id != active_boss_id
                && profile.body_size <= max_size
        })
        .map(|(_, entry)| entry)
        .collect();
    let fresh: Vec<Entry> = all
        .iter()
        .filter(|entry| !recent_ids.contains(&entry.id))
        .cloned()
        .collect();
    let mut pool = if fresh.is_empty() { all } else { fresh };
    if pool.is_empty() {
        return None;
    }
    pool.sort_by_key(|entry| (entry.id, entry.chr));
    let index = ((rng.next_f32() * pool.len() as f32).floor() as usize).min(pool.len() - 1);
    Some(pool[index].clone())
}

pub(crate) fn pick_squad(
    candidates: &[Entry],
    count: usize,
    plan: &[SquadPosture; 5],
    seed: u64,
    present_classes: &HashSet<CombatClass>,
) -> Vec<Slot> {
    let mut rng = Lcg(seed | 1);
    let mut used_ids = HashSet::new();
    let mut used_variants = HashSet::new();
    let mut present_classes = present_classes.clone();
    let mut chosen = Vec::new();
    for index in 0..count {
        let posture = plan[index % plan.len()];
        let Some(entry) = take_squad_candidate(
            candidates,
            posture,
            &mut rng,
            &used_ids,
            &mut used_variants,
            &present_classes,
        ) else {
            break;
        };
        used_ids.insert(entry.id);
        used_variants.insert(variant_key(&entry));
        present_classes.insert(combat_class(&entry));
        chosen.push(Slot::new(entry, UnitRole::Squad(posture)));
    }
    chosen
}

fn take_squad_candidate(
    candidates: &[Entry],
    posture: SquadPosture,
    rng: &mut Lcg,
    used_ids: &HashSet<u32>,
    used_variants: &mut HashSet<(u32, u32, i32)>,
    present_classes: &HashSet<CombatClass>,
) -> Option<Entry> {
    let unused_all: Vec<&Entry> = candidates
        .iter()
        .filter(|entry| !used_ids.contains(&entry.id) && is_non_boss_reinforcement(entry))
        .collect();
    let unused = prefer_missing_classes(unused_all, present_classes);
    if unused.is_empty() {
        return None;
    }
    let role_matches: Vec<&Entry> = unused
        .iter()
        .copied()
        .filter(|entry| name_role_matches_posture(name_role(entry), posture))
        .collect();
    let (mut pool, prefer_explicit) = if role_matches.is_empty() {
        let generic: Vec<&Entry> = unused
            .iter()
            .copied()
            .filter(|entry| name_role(entry) == NameRole::Generic)
            .collect();
        (
            if generic.is_empty() {
                unused.clone()
            } else {
                generic
            },
            false,
        )
    } else {
        (role_matches, true)
    };
    if prefer_explicit && posture != SquadPosture::Vanguard {
        let explicit: Vec<&Entry> = pool
            .iter()
            .copied()
            .filter(|entry| name_role(entry) != NameRole::Generic)
            .collect();
        if !explicit.is_empty() {
            pool = explicit;
        }
    }
    let unique: Vec<&Entry> = pool
        .iter()
        .copied()
        .filter(|entry| !used_variants.contains(&variant_key(entry)))
        .collect();
    let final_pool = if unique.is_empty() { pool } else { unique };
    let index =
        ((rng.next_f32() * final_pool.len() as f32).floor() as usize).min(final_pool.len() - 1);
    Some(final_pool[index].clone())
}

pub(crate) fn pick_elites(
    candidates: &[Entry],
    count: usize,
    seed: u64,
    present_classes: &HashSet<CombatClass>,
) -> Vec<Slot> {
    let mut pool: Vec<Entry> = candidates
        .iter()
        .filter(|entry| entry.npc_type != 1 && is_non_boss_reinforcement(entry))
        .filter(|entry| entry.team == 7 || entry.threat >= 2 || entry.hp >= 1_200)
        .cloned()
        .collect();
    if pool.len() < count {
        pool = candidates
            .iter()
            .filter(|entry| entry.npc_type != 1 && is_non_boss_reinforcement(entry))
            .cloned()
            .collect();
    }
    pick_unique_random(&pool, count, seed, UnitRole::Elite, present_classes)
}

fn is_non_boss_reinforcement(entry: &Entry) -> bool {
    !entry.boss && entry.team != 7 && !is_strong_cameo_boss(entry)
}

fn pick_miniboss(
    candidates: &[Entry],
    count: usize,
    boss_hp: i32,
    seed: u64,
    config: &ReinfConfig,
    active_boss_id: u32,
    present_classes: &HashSet<CombatClass>,
    max_cameo_size: CameoBodySize,
) -> Vec<Slot> {
    let target_hp = (boss_hp.max(1) as f64 * 0.55) as i64;
    let mut pool: Vec<Entry> = candidates
        .iter()
        .filter(|entry| entry.boss && !is_strong_cameo_boss(entry))
        .cloned()
        .collect();
    if pool.len() < count {
        pool = candidates
            .iter()
            .filter(|entry| {
                !is_strong_cameo_boss(entry) && (entry.boss || entry.team == 7 || entry.threat >= 3)
            })
            .cloned()
            .collect();
    }
    pool.sort_by(|a, b| {
        let da = (i64::from(a.hp) - target_hp).abs();
        let db = (i64::from(b.hp) - target_hp).abs();
        da.cmp(&db).then_with(|| a.id.cmp(&b.id))
    });
    let shortlist_len = pool.len().min((count * 6).max(8));
    pool.truncate(shortlist_len);
    let mut chosen = pick_unique_random(&pool, count, seed, UnitRole::MiniBoss, present_classes);
    if chosen.is_empty() && count > 0 {
        let safe_candidates: Vec<Entry> = candidates
            .iter()
            .filter(|entry| !is_strong_cameo_boss(entry))
            .cloned()
            .collect();
        chosen = pick_unique_random(
            &safe_candidates,
            count,
            seed,
            UnitRole::MiniBoss,
            present_classes,
        );
    }
    if !chosen.is_empty() {
        let mut rng = Lcg(seed.rotate_left(29) ^ 0xC6BC_2795_1D4A_9F3D);
        let roll = (rng.next_f32() * 100.0).floor() as u32;
        if roll < config.mini_boss_cameo_chance_percent {
            if let Some(cameo) = pick_strong_cameo(&mut rng, active_boss_id, max_cameo_size, &[]) {
                let mut slot = Slot::new(cameo, UnitRole::MiniBoss);
                slot.cameo = true;
                chosen[0] = slot;
            }
        }
    }
    chosen
}

fn pick_unique_random(
    pool: &[Entry],
    count: usize,
    seed: u64,
    role: UnitRole,
    present_classes: &HashSet<CombatClass>,
) -> Vec<Slot> {
    let mut remaining: Vec<&Entry> = pool.iter().collect();
    let mut used_ids = HashSet::new();
    let mut used_variants = HashSet::new();
    let mut present_classes = present_classes.clone();
    let mut chosen = Vec::new();
    let mut rng = Lcg(seed | 1);
    while chosen.len() < count {
        let candidates: Vec<&Entry> = remaining
            .iter()
            .copied()
            .filter(|entry| !used_ids.contains(&entry.id))
            .collect();
        if candidates.is_empty() {
            break;
        }
        let candidates = prefer_missing_classes(candidates, &present_classes);
        let unique: Vec<&Entry> = candidates
            .iter()
            .copied()
            .filter(|entry| !used_variants.contains(&variant_key(entry)))
            .collect();
        let pick_pool = if unique.is_empty() {
            candidates
        } else {
            unique
        };
        let index =
            ((rng.next_f32() * pick_pool.len() as f32).floor() as usize).min(pick_pool.len() - 1);
        let entry = pick_pool[index].clone();
        used_ids.insert(entry.id);
        used_variants.insert(variant_key(&entry));
        present_classes.insert(combat_class(&entry));
        remaining.retain(|candidate| candidate.id != entry.id);
        chosen.push(Slot::new(entry, role));
    }
    chosen
}

fn refresh_slot_for_revival(
    encounter: &mut Encounter,
    index: usize,
    config: &ReinfConfig,
    world_classes: &HashSet<CombatClass>,
) {
    let tiers = selection_tiers(&encounter.zones);
    let Some(pool) = tiers.get(encounter.pool_tier) else {
        return;
    };
    let candidates = filtered_candidates(pool, encounter.boss_npc_id);
    let active_ids: HashSet<u32> = encounter
        .slots
        .iter()
        .enumerate()
        .filter_map(|(slot_index, slot)| {
            (slot_index != index
                && (slot.active_id.is_some() || slot.pending_since.is_some())
                && !slot.needs_spawn)
                .then_some(slot.entry.id)
        })
        .collect();
    let Some(existing) = encounter.slots.get(index) else {
        return;
    };
    let previous_id = existing.entry.id;
    let mut present_classes = world_classes.clone();
    for (slot_index, slot) in encounter.slots.iter().enumerate() {
        if slot_index != index
            && (slot.active_id.is_some() || slot.pending_since.is_some())
            && !slot.needs_spawn
        {
            present_classes.insert(combat_class(&slot.entry));
        }
    }
    if let Some(priority) = encounter.priority.clone() {
        let mut rng = Lcg(encounter
            .seed
            .rotate_left(((encounter.revive_serial + 11) % 63) as u32)
            ^ encounter.revive_serial.wrapping_mul(0xA24B_AED4_963E_E407));
        for offset in 0..3usize {
            let scheme = Scheme::from_index(priority.selected_scheme.index() + offset);
            let Some(spec) = priority.plan.schemes[scheme.index()].get(index) else {
                continue;
            };
            let has_cameo_slot = priority.plan.schemes[scheme.index()]
                .iter()
                .any(|slot| slot.cameo_slot);
            let cameo_triggered = has_cameo_slot
                && ((rng.next_f32() * 100.0).floor() as u32) < config.priority_cameo_chance_percent;
            let Some(replacement) =
                slot_from_plan_spec(&priority.plan, spec, cameo_triggered, config, &|id| {
                    catalog::entry_of(id)
                })
            else {
                continue;
            };
            if active_ids.contains(&replacement.entry.id) {
                continue;
            }
            let old_name = display_name(&encounter.slots[index].entry).to_string();
            encounter.slots[index].entry = replacement.entry;
            encounter.slots[index].role = replacement.role;
            encounter.slots[index].cameo = replacement.cameo;
            encounter.slots[index].cameo_quote = replacement.cameo_quote;
            encounter.slots[index].corrupt = replacement.corrupt;
            encounter.slots[index].cameo_announced = false;
            let new_slot = &encounter.slots[index];
            log::line(
                config.log_enabled,
                format_args!(
                    "priority reinforcement reroll: slot={} {} ({}) -> {} ({}, scheme={}, role={}, cameo={}, corrupt={})",
                    index,
                    previous_id,
                    old_name,
                    new_slot.entry.id,
                    display_name(&new_slot.entry),
                    scheme.label(),
                    new_slot.role.label(),
                    new_slot.cameo,
                    new_slot.corrupt
                ),
            );
            return;
        }
    }
    let role = match encounter.mode {
        Mode::Squad => {
            let wave = (encounter.revive_serial / 5) as usize;
            let plan_index = if config.rotate_on_revive {
                (encounter.plan_base + wave) % SQUAD_PLANS.len()
            } else {
                encounter.plan_base % SQUAD_PLANS.len()
            };
            let plan = SQUAD_PLANS[plan_index];
            UnitRole::Squad(plan[(encounter.revive_serial % 5) as usize])
        }
        Mode::Elites => UnitRole::Elite,
        Mode::MiniBoss => UnitRole::MiniBoss,
        Mode::Adaptive => return,
    };
    let seed = encounter
        .seed
        .rotate_left((encounter.revive_serial % 63) as u32)
        ^ encounter.revive_serial.wrapping_mul(0x9E37_79B9_7F4A_7C15);
    let Some(entry) = choose_replacement_entry(
        &candidates,
        role,
        seed,
        &active_ids,
        previous_id,
        &present_classes,
    ) else {
        return;
    };
    let old_name = display_name(&encounter.slots[index].entry).to_string();
    let old_id = encounter.slots[index].entry.id;
    encounter.slots[index].entry = entry;
    encounter.slots[index].role = role;
    encounter.slots[index].cameo = false;
    encounter.slots[index].cameo_quote = None;
    encounter.slots[index].corrupt = false;
    encounter.slots[index].cameo_announced = false;
    let new_name = &encounter.slots[index].entry;
    log::line(
        config.log_enabled,
        format_args!(
            "reinforcement reroll: slot={} {} ({}) -> {} ({}, role={})",
            index,
            old_id,
            old_name,
            new_name.id,
            display_name(new_name),
            role.label()
        ),
    );
}

fn choose_replacement_entry(
    candidates: &[Entry],
    role: UnitRole,
    seed: u64,
    active_ids: &HashSet<u32>,
    previous_id: u32,
    present_classes: &HashSet<CombatClass>,
) -> Option<Entry> {
    let mut rng = Lcg(seed | 1);
    let posture = match role {
        UnitRole::Squad(posture) => Some(posture),
        _ => None,
    };
    let fresh: Vec<&Entry> = candidates
        .iter()
        .filter(|entry| !active_ids.contains(&entry.id) && entry.id != previous_id)
        .collect();
    if let Some(entry) = pick_replacement_from(&fresh, posture, &mut rng, present_classes) {
        return Some(entry);
    }
    let available: Vec<&Entry> = candidates
        .iter()
        .filter(|entry| !active_ids.contains(&entry.id))
        .collect();
    if let Some(entry) = pick_replacement_from(&available, posture, &mut rng, present_classes) {
        return Some(entry);
    }
    pick_replacement_from(
        &candidates.iter().collect::<Vec<_>>(),
        posture,
        &mut rng,
        present_classes,
    )
}

fn pick_replacement_from(
    candidates: &[&Entry],
    posture: Option<SquadPosture>,
    rng: &mut Lcg,
    present_classes: &HashSet<CombatClass>,
) -> Option<Entry> {
    if candidates.is_empty() {
        return None;
    }
    let candidates = prefer_missing_classes(candidates.to_vec(), present_classes);
    let matched: Vec<&Entry> = candidates
        .iter()
        .copied()
        .filter(|entry| {
            posture.is_none_or(|posture| name_role_matches_posture(name_role(entry), posture))
        })
        .collect();
    let pool = if matched.is_empty() {
        let generic: Vec<&Entry> = candidates
            .iter()
            .copied()
            .filter(|entry| name_role(entry) == NameRole::Generic)
            .collect();
        if generic.is_empty() {
            candidates
        } else {
            generic
        }
    } else {
        matched
    };
    let index = ((rng.next_f32() * pool.len() as f32).floor() as usize).min(pool.len() - 1);
    Some(pool[index].clone())
}

fn variant_key(entry: &Entry) -> (u32, u32, i32) {
    (entry.chr, entry.think.unwrap_or(entry.id), entry.chara_init)
}

fn combat_class(entry: &Entry) -> CombatClass {
    let haystack = format!("{} {}", entry.name, entry.english).to_ascii_lowercase();
    if contains_any(&haystack, &["archer", "crossbow", "ballista", "bow"]) {
        return CombatClass::Archer;
    }
    if contains_any(
        &haystack,
        &[
            "sorcer",
            "battlemage",
            "mage",
            "wizard",
            "astrologer",
            "staff",
        ],
    ) {
        return CombatClass::Mage;
    }
    if contains_any(
        &haystack,
        &[
            "priest",
            "prophet",
            "blackflame monk",
            "firemonk",
            "fire monk",
            "oracle envoy",
            "godskin",
            "black knife",
        ],
    ) {
        return CombatClass::Priest;
    }
    if contains_any(
        &haystack,
        &[
            "greatshield",
            "great shield",
            "shield",
            "spear",
            "lance",
            "halberd",
            "sentinel",
        ],
    ) {
        return CombatClass::Tank;
    }
    if contains_any(
        &haystack,
        &[
            "greatsword",
            "great sword",
            "greataxe",
            "great axe",
            "great hammer",
            "giant",
            "troll",
            "ogre",
            "golem",
            "gargoyle",
            "hammer",
            "club",
            "curved great",
        ],
    ) {
        return CombatClass::Heavy;
    }
    if contains_any(
        &haystack,
        &[
            "soldier",
            "knight",
            "sword",
            "mercenary",
            "assassin",
            "duelist",
            "samurai",
            "berserk",
            "bell bearing hunter",
            "banished",
            "exile",
            "godrick",
        ],
    ) {
        return CombatClass::Warrior;
    }
    CombatClass::Other
}

fn name_role(entry: &Entry) -> NameRole {
    match combat_class(entry) {
        CombatClass::Tank => NameRole::Vanguard,
        CombatClass::Heavy => NameRole::Heavy,
        CombatClass::Archer | CombatClass::Mage | CombatClass::Priest => NameRole::Ranged,
        CombatClass::Warrior | CombatClass::Other => NameRole::Generic,
    }
}

fn prefer_missing_classes<'a>(
    candidates: Vec<&'a Entry>,
    present: &HashSet<CombatClass>,
) -> Vec<&'a Entry> {
    let missing_classes: HashSet<CombatClass> = candidates
        .iter()
        .map(|entry| combat_class(entry))
        .filter(|class| *class != CombatClass::Other && !present.contains(class))
        .collect();
    if missing_classes.is_empty() {
        return candidates;
    }
    let missing: Vec<&'a Entry> = candidates
        .iter()
        .copied()
        .filter(|entry| missing_classes.contains(&combat_class(entry)))
        .collect();
    if missing.is_empty() {
        candidates
    } else {
        missing
    }
}

fn contains_any(haystack: &str, needles: &[&str]) -> bool {
    needles.iter().any(|needle| haystack.contains(needle))
}

fn name_role_matches_posture(role: NameRole, posture: SquadPosture) -> bool {
    match posture {
        SquadPosture::Vanguard => matches!(role, NameRole::Vanguard | NameRole::Generic),
        SquadPosture::Heavy => role == NameRole::Heavy,
        SquadPosture::Ranged => role == NameRole::Ranged,
    }
}

fn describe_slots(slots: &[Slot], plan_base: usize) -> String {
    let units = slots
        .iter()
        .map(|slot| {
            let mut tags = slot.role.label().to_string();
            if slot.cameo {
                tags.push_str(",cameo");
            }
            if slot.corrupt {
                tags.push_str(",corrupt");
            }
            format!("{}[{}]", display_name(&slot.entry), tags)
        })
        .collect::<Vec<_>>()
        .join(", ");
    format!(
        "plan={}({}), units={}",
        SQUAD_PLAN_LABELS
            .get(plan_base % SQUAD_PLAN_LABELS.len())
            .copied()
            .unwrap_or("custom"),
        slots
            .iter()
            .filter_map(|slot| match slot.role {
                UnitRole::Squad(posture) => Some(posture.label()),
                _ => None,
            })
            .collect::<Vec<_>>()
            .join(">"),
        units
    )
}

fn selection_seed(boss_id: u32, zones: &[u16]) -> u64 {
    let mut seed = u64::from(boss_id).wrapping_mul(0x9E37_79B9_7F4A_7C15);
    for zone in zones {
        seed ^= u64::from(*zone).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        seed = seed.rotate_left(17);
    }
    let runtime = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |duration| duration.as_nanos() as u64);
    seed ^ runtime.rotate_left(23)
}

fn display_name(entry: &Entry) -> &str {
    if !entry.name.is_empty() {
        &entry.name
    } else if !entry.english.is_empty() {
        &entry.english
    } else {
        "unnamed"
    }
}

fn direction_2d(from: [f32; 3], to: [f32; 3]) -> [f32; 2] {
    let dx = to[0] - from[0];
    let dz = to[2] - from[2];
    let len = (dx * dx + dz * dz).sqrt();
    if len > 0.001 {
        [dx / len, dz / len]
    } else {
        [0.0, 1.0]
    }
}

fn player_scaled_cameo_hp_percent(
    config: &ReinfConfig,
    strength: &AttractionConfig,
    strength_curve: f32,
) -> u32 {
    let curve_scale = 1.0
        + strength.cameo_curve_bonus_percent.clamp(0.0, 150.0) / 100.0 * strength_curve.max(0.0);
    (config.cameo_hp_percent as f32 * curve_scale)
        .round()
        .clamp(config.cameo_hp_percent as f32, 100.0) as u32
}

pub(crate) fn cameo_quotes(entry: &Entry) -> &'static [&'static str] {
    let name = format!("{} {}", entry.name, entry.english).to_ascii_lowercase();
    if name.contains("malenia") {
        &[
            "我乃米凯拉的锋刃，玛莲妮亚……此身不过一缕余威。",
            "腐败之花尚未凋尽，你仍要向前吗？",
            "若你执着于胜我，便再承受一次锋芒。",
        ]
    } else if name.contains("radahn") {
        &[
            "吾乃拉塔恩……纵只剩残影，亦当迎战。",
            "群星仍在脚下，拉塔恩不会退却。",
            "纵使狂乱吞没神智，战意仍指向强敌。",
        ]
    } else if name.contains("mohg") {
        &[
            "蒙格的鲜血，仍在此处低语……",
            "无上意志的恩赐尚未降临，且以血为证。",
            "污秽诅咒亦能成为王座，褪色者，献上你的血吧。",
        ]
    } else if name.contains("morgott") {
        &[
            "王城之王，岂容无礼之徒踏足！",
            "王城之王，即使仅余残影也守。",
            "咒血与王权，皆不容轻侮。",
        ]
    } else if name.contains("godrick") {
        &[
            "汝竟逼得本座以残躯现身！",
            "接肢之王，岂会吝惜百臂齐挥！",
            "跪伏吧，余威亦足以令汝仰望。",
        ]
    } else if name.contains("rennala") {
        &[
            "满月之辉，尚未熄灭……",
            "卡利亚王室的月光，仍会拥抱来者。",
            "星月流转，我不过其中一缕旧影。",
        ]
    } else if name.contains("maliketh") {
        &[
            "死亡，终须归还于世间……",
            "黑剑虽残，命数依旧可断。",
            "你身上的罪，仍逃不过这把黑剑。",
        ]
    } else if name.contains("godfrey") || name.contains("hoarah loux") {
        &[
            "褪色者啊，让我看看你的器量。",
            "战王之名不因残影而蒙尘。",
            "挺起兵刃，堂堂正正一战。",
        ]
    } else if name.contains("goldfrey") {
        &[
            "初代艾尔登之王，仍会为王座而战。",
            "黄金余辉之下，容不得怯懦。",
            "纵是旧日王者，也当正面迎敌。",
        ]
    } else if name.contains("rellana") {
        &[
            "双月仍在凝视，这一剑不会落空。",
            "双月交叠之处，便是我的剑锋。",
            "纵为残影，吾剑仍守卡利亚之誓。",
        ]
    } else if name.contains("messmer") {
        &[
            "以梅瑟莫之火，焚尽此身之敌。",
            "火中仍有蛇影，你听见它的嘶鸣了吗？",
            "来吧，让我看看你能否直面余灰中的烈焰。",
        ]
    } else if name.contains("radagon") {
        &[
            "黄金律法尚未终结……此身残影，仍守王座。",
            "律法与神性纵然破碎，王座前仍须有人持锤。",
            "黄金光辉虽裂，我的战意未折。",
        ]
    } else if name.contains("romina") {
        &[
            "圣女的舞步，不会因余烬而停歇。",
            "花蕾尚未绽放，蛛丝已缠上你的步伐。",
            "柔弱的舞者亦可为守护花蕾而战。",
        ]
    } else if name.contains("midra") {
        &[
            "狂火……终将吞没一切。",
            "纵是无首的理智，亦无法熄灭这簇灯焰。",
            "靠近些吧，让疯狂之火照亮你的归途。",
        ]
    } else if name.contains("margit") {
        &[
            "恶兆之痣，可不仅仅是个不祥的记号。",
            "褪色者啊，你为何偏要闯入王城之路？",
            "且让我以这柄拐杖，试试你的胆量。",
        ]
    } else if name.contains("godskin apostle") {
        &[
            "神皮的祷火，从不怜悯愚昧的挑战者。",
            "死亡会剥去血肉，只留下神皮可覆。",
            "来吧，让我看看你是否配成为下一张神皮。",
        ]
    } else if name.contains("ordovis") {
        &[
            "熔炉的百相，仍在我这柄剑中流转。",
            "以熔炉之翼起誓，此处不容亵渎。",
            "纵只余旧日残影，我亦不退半步。",
        ]
    } else if name.contains("elemer") {
        &[
            "以荆棘为甲，以猎咒为刃。",
            "你留下的罪，会化作追索你的荆棘。",
            "铃珠猎人的剑，从来只为审判而出鞘。",
        ]
    } else if name.contains("alecto") {
        &[
            "黑刀之夜无光，唯有命定之死长存。",
            "身为刺客，我不需要第二剑。",
            "别出声，死亡很快就会追上你。",
        ]
    } else if name.contains("vyke") {
        &[
            "癫火未能吞尽我的意志，余灰亦然。",
            "以龙雷为誓，我仍会站在王城之前。",
            "纵为败者残影，也当守住最后的荣耀。",
        ]
    } else if name.contains("rakshasa") {
        &[
            "吾以剑为道，只求痛快一战。",
            "你的招式，可值得我拔刀？",
            "来啊，让此剑记得你的名字。",
        ]
    } else if name.contains("draconic tree sentinel") {
        &[
            "王城门前，不容任何亵渎。",
            "龙雷已闻敌意，报上名来。",
            "越过这道关隘者，先胜过我。",
        ]
    } else if name.contains("valiant gargoyle") {
        &[
            "以石为骨，以翼为盾，我仍在守誓。",
            "双生者已逝，战意却未曾坠落。",
            "来吧，让你见识熔炉余孽的锋刃。",
        ]
    } else if name.contains("black blade kindred") {
        &[
            "命定之死，不因石身而失去锋芒。",
            "黑刃出鞘，你的名字当被记下。",
            "纵为守卫之影，也绝不辱没黑剑之名。",
        ]
    } else if name.contains("erdtree avatar") {
        &[
            "黄金树下的守卫，从未忘记使命。",
            "凡阻我者，皆需面对黄金之怒。",
            "落根于此，便当护此一方。",
        ]
    } else if name.contains("magma wyrm") {
        &[
            "岩浆在体内奔流，饥渴亦未止息。",
            "岩火之口，正适合吞下胆大之人。",
            "让我看看你的刀刃能否斩断熔岩。",
        ]
    } else if name.contains("divine beast dancing lion") {
        &[
            "风雷起于舞步，此狮只应战意而舞。",
            "鼓声未停，我的步伐便不会停。",
            "来吧，与我共舞一场血与雷的祭祀。",
        ]
    } else if name.contains("tree spirit") {
        &[
            "根须尚在，余威便未曾枯死。",
            "撕开地面而来的怒意，可不会轻易退去。",
            "你听见根下的嘶吼了吗？",
        ]
    } else if name.contains("astel") {
        &[
            "群星之辉，仍在此身回转。",
            "蜉蝣尘光，亦可吞没胆敢直视者。",
            "虚空并不遥远，它就在你的脚边。",
        ]
    } else if name.contains("lansseax") {
        &[
            "古龙之雷，不因形体残缺而熄灭。",
            "兰桑克斯尚在，天际便仍有审判。",
            "抬头吧，让古龙的红雷记下你的身影。",
        ]
    } else {
        &[
            "……余威未尽，竟被唤至此处。",
            "残留的意志尚在，敌意也未散。",
            "此身虽为旧影，仍会迎向挑战。",
        ]
    }
}

fn runtime_quote_index(len: usize) -> usize {
    if len <= 1 {
        return 0;
    }
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |duration| duration.as_nanos() as usize);
    (nanos ^ (nanos >> 7)) % len
}

fn cameo_line(entry: &Entry, config: &ReinfConfig, plan_quote: Option<&str>) -> String {
    let template = plan_quote
        .map(str::trim)
        .filter(|quote| !quote.is_empty())
        .or_else(|| {
            let quote = config.cameo_quote.trim();
            (!quote.is_empty()).then_some(quote)
        });
    match template {
        Some(template) => {
            let variants: Vec<&str> = template
                .split('|')
                .map(str::trim)
                .filter(|line| !line.is_empty())
                .collect();
            let selected = variants
                .get(runtime_quote_index(variants.len()))
                .copied()
                .unwrap_or(template);
            selected.replace("{name}", display_name(entry))
        }
        None => {
            let quotes = cameo_quotes(entry);
            quotes[runtime_quote_index(quotes.len())].replace("{name}", display_name(entry))
        }
    }
}

pub(crate) fn spawn_placements_for_slots(
    world: &WorldChrMan,
    player: &PlayerView,
    boss_pos: Option<[f32; 3]>,
    config: &ReinfConfig,
    slots: &[Slot],
    indices: &[usize],
) -> Vec<Option<SpawnPlacement>> {
    let mut placements = vec![None; indices.len()];
    let mut role_ordinals = [0usize; 4];
    if let Some(boss) = boss_pos {
        let facing = direction_2d(player.pos, boss);
        let todo: Vec<(usize, usize)> = indices
            .iter()
            .copied()
            .enumerate()
            .map(|(result_index, slot_index)| (slot_index, result_index))
            .collect();
        let candidates =
            spawn_candidates_avoiding_player(world, boss, facing, config.spawn_radius, player.pos);
        fill_spawn_placements(
            world,
            candidates,
            boss,
            facing,
            config.spawn_radius,
            slots,
            &todo,
            &mut placements,
            SpawnSource::Boss,
            spawn_delay(config.boss_spawn_delay_seconds),
            &mut role_ordinals,
        );
    }

    let missing: Vec<(usize, usize)> = indices
        .iter()
        .copied()
        .enumerate()
        .filter_map(|(result_index, slot_index)| {
            placements[result_index]
                .is_none()
                .then_some((slot_index, result_index))
        })
        .collect();
    if !missing.is_empty() {
        let candidates = spawn_candidates_avoiding_player(
            world,
            player.pos,
            player.forward,
            config.spawn_radius,
            player.pos,
        );
        fill_spawn_placements(
            world,
            candidates,
            player.pos,
            player.forward,
            config.spawn_radius,
            slots,
            &missing,
            &mut placements,
            SpawnSource::PlayerNear,
            spawn_delay(config.player_near_spawn_delay_seconds),
            &mut role_ordinals,
        );
    }

    placements
}

fn spawn_delay(seconds: f32) -> Duration {
    Duration::from_secs_f32(seconds.clamp(0.0, 10.0))
}

fn spawn_candidates_avoiding_player(
    world: &WorldChrMan,
    center: [f32; 3],
    facing: [f32; 2],
    radius: f32,
    player_pos: [f32; 3],
) -> Vec<[f32; 3]> {
    open_spawn_candidates(world, center, facing, radius)
        .into_iter()
        .filter(|point| {
            distance_2d([point[0], point[2]], [player_pos[0], player_pos[2]])
                >= PLAYER_MIN_SPAWN_DISTANCE
        })
        .collect()
}

#[allow(clippy::too_many_arguments)]
fn fill_spawn_placements(
    world: &WorldChrMan,
    candidates: Vec<[f32; 3]>,
    center: [f32; 3],
    facing: [f32; 2],
    radius: f32,
    slots: &[Slot],
    todo: &[(usize, usize)],
    placements: &mut [Option<SpawnPlacement>],
    source: SpawnSource,
    delay: Duration,
    role_ordinals: &mut [usize; 4],
) {
    let scale = (radius / 5.2).clamp(0.72, 1.45);
    let mut available = candidates;
    for &(slot_index, result_index) in todo {
        if placements[result_index].is_some() {
            continue;
        }
        let Some(slot) = slots.get(slot_index) else {
            continue;
        };
        if available.is_empty() {
            break;
        }
        let side = role_side(slot.role, role_ordinals);
        let ideal = ideal_point(center, facing, slot.role, side, scale);
        let required_clearance = if slot.cameo {
            cameo_profile(&slot.entry).map(|profile| profile.body_size.clearance())
        } else {
            None
        };
        let best_index = available
            .iter()
            .enumerate()
            .filter(|(_, point)| {
                required_clearance
                    .is_none_or(|clearance| cameo_point_has_clearance(world, **point, clearance))
            })
            .min_by(|(_, left), (_, right)| {
                distance_3d_squared(**left, ideal).total_cmp(&distance_3d_squared(**right, ideal))
            })
            .map(|(candidate_index, _)| candidate_index);
        let Some(best_index) = best_index else {
            continue;
        };
        let point = available.remove(best_index);
        placements[result_index] = Some(SpawnPlacement {
            point,
            source,
            delay,
        });
    }
}

fn role_side(role: UnitRole, role_ordinals: &mut [usize; 4]) -> f32 {
    match role {
        UnitRole::Squad(SquadPosture::Vanguard) => {
            let side = if role_ordinals[0] % 2 == 0 { -1.0 } else { 1.0 };
            role_ordinals[0] += 1;
            side
        }
        UnitRole::Squad(SquadPosture::Heavy) => {
            let side = if role_ordinals[1] % 2 == 0 { -0.9 } else { 0.9 };
            role_ordinals[1] += 1;
            side
        }
        UnitRole::Squad(SquadPosture::Ranged) => {
            let side = if role_ordinals[2] % 2 == 0 { -1.0 } else { 1.0 };
            role_ordinals[2] += 1;
            side
        }
        UnitRole::Elite => {
            let side = if role_ordinals[3] % 2 == 0 { -1.0 } else { 1.0 };
            role_ordinals[3] += 1;
            side
        }
        UnitRole::MiniBoss => 0.0,
    }
}

fn ideal_point(
    center: [f32; 3],
    facing: [f32; 2],
    role: UnitRole,
    side: f32,
    scale: f32,
) -> [f32; 3] {
    let (ahead, lateral) = match role {
        UnitRole::Squad(SquadPosture::Vanguard) => (4.6 * scale, 1.55 * scale * side),
        UnitRole::Squad(SquadPosture::Heavy) => (3.45 * scale, 0.0),
        UnitRole::Squad(SquadPosture::Ranged) => (1.25 * scale, 2.35 * scale * side),
        UnitRole::Elite => (3.9 * scale, 1.45 * scale * side),
        UnitRole::MiniBoss => (4.2 * scale, 0.0),
    };
    let right = [facing[1], -facing[0]];
    [
        center[0] + facing[0] * ahead + right[0] * lateral,
        center[1],
        center[2] + facing[1] * ahead + right[1] * lateral,
    ]
}

fn open_spawn_candidates(
    world: &WorldChrMan,
    center: [f32; 3],
    facing: [f32; 2],
    radius: f32,
) -> Vec<[f32; 3]> {
    let Some(player) = world.main_player.as_deref() else {
        return Vec::new();
    };
    let Ok(havok) = (unsafe { CSHavokMan::instance() }) else {
        return Vec::new();
    };
    let phys_world = havok.phys_world.as_ref();
    let outer = radius.clamp(2.8, 18.0);
    let inner = if outer > 8.0 {
        (outer * 0.68).max(6.0)
    } else {
        2.8
    };
    let middle_ratio = if outer > 8.0 { 0.84 } else { 0.77 };
    let middle = (outer * middle_ratio).clamp(inner, outer);
    let radii = [inner, middle, outer];
    let base_angle = facing[1].atan2(facing[0]);
    let mut points = Vec::new();
    for r in radii {
        for angle_deg in OPEN_SPOT_ANGLES_DEG {
            let angle = base_angle + angle_deg.to_radians();
            let x = center[0] + angle.cos() * r;
            let z = center[2] + angle.sin() * r;
            let down = HavokPosition(x, center[1] + 2.6, z, 0.0);
            let Some(ground) = phys_world.cast_ray(
                MAP_COLLISION_FILTER,
                &down,
                PositionDelta(0.0, -6.0, 0.0),
                player,
            ) else {
                continue;
            };
            if (ground.1 - center[1]).abs() > OPEN_SPOT_MAX_HEIGHT_DELTA {
                continue;
            }
            let los_origin = HavokPosition(center[0], center[1] + 1.1, center[2], 0.0);
            if let Some(hit) = phys_world.cast_ray(
                MAP_COLLISION_FILTER,
                &los_origin,
                PositionDelta(x - center[0], 0.0, z - center[2]),
                player,
            ) {
                let hit_d = distance_2d([center[0], center[2]], [hit.0, hit.2]);
                if hit_d < r * OPEN_SPOT_LOS_MARGIN {
                    continue;
                }
            }
            let probe_origin = HavokPosition(x, ground.1 + 0.9, z, 0.0);
            let mut open_rays = 0u8;
            for ray in 0..8 {
                let a = ray as f32 * std::f32::consts::FRAC_PI_4;
                match phys_world.cast_ray(
                    MAP_COLLISION_FILTER,
                    &probe_origin,
                    PositionDelta(
                        a.cos() * OPEN_SPOT_CLEARANCE,
                        0.0,
                        a.sin() * OPEN_SPOT_CLEARANCE,
                    ),
                    player,
                ) {
                    Some(hit) if distance_2d([x, z], [hit.0, hit.2]) < OPEN_SPOT_CLEARANCE => {}
                    _ => open_rays += 1,
                }
            }
            if open_rays < OPEN_SPOT_MIN_OPEN_RAYS {
                continue;
            }
            let spot = [x, ground.1, z];
            if points
                .iter()
                .any(|p: &[f32; 3]| distance_3d(*p, spot) < OPEN_SPOT_MIN_SEPARATION)
            {
                continue;
            }
            points.push(spot);
        }
    }
    points
}

pub(crate) fn cameo_space_available(
    world: &WorldChrMan,
    center: [f32; 3],
    facing: [f32; 2],
    radius: f32,
    player_pos: [f32; 3],
) -> CameoBodySize {
    let points = spawn_candidates_avoiding_player(world, center, facing, radius, player_pos);
    if points
        .iter()
        .any(|point| cameo_point_has_clearance(world, *point, CameoBodySize::Colossal.clearance()))
    {
        CameoBodySize::Colossal
    } else if points
        .iter()
        .any(|point| cameo_point_has_clearance(world, *point, CameoBodySize::Large.clearance()))
    {
        CameoBodySize::Large
    } else {
        CameoBodySize::Medium
    }
}

fn cameo_point_has_clearance(world: &WorldChrMan, point: [f32; 3], clearance: f32) -> bool {
    if clearance <= OPEN_SPOT_CLEARANCE {
        return true;
    }
    let Some(player) = world.main_player.as_deref() else {
        return false;
    };
    let Ok(havok) = (unsafe { CSHavokMan::instance() }) else {
        return false;
    };
    let phys_world = havok.phys_world.as_ref();
    for height in [0.9, 2.4] {
        let origin = HavokPosition(point[0], point[1] + height, point[2], 0.0);
        let mut open_rays = 0u8;
        for ray in 0..16 {
            let angle = ray as f32 * std::f32::consts::TAU / 16.0;
            let delta = PositionDelta(angle.cos() * clearance, 0.0, angle.sin() * clearance);
            match phys_world.cast_ray(MAP_COLLISION_FILTER, &origin, delta, player) {
                Some(hit) if distance_2d([point[0], point[2]], [hit.0, hit.2]) < clearance => {}
                _ => open_rays += 1,
            }
        }
        if open_rays < 14 {
            return false;
        }
    }
    true
}

fn distance_2d(a: [f32; 2], b: [f32; 2]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2)).sqrt()
}

fn distance_3d(a: [f32; 3], b: [f32; 3]) -> f32 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    (dx * dx + dy * dy + dz * dz).sqrt()
}

fn distance_3d_squared(a: [f32; 3], b: [f32; 3]) -> f32 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    dx * dx + dy * dy + dz * dz
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(
        id: u32,
        chr: u32,
        name: &str,
        team: u8,
        npc_type: u8,
        hp: u32,
        boss: bool,
        threat: u32,
    ) -> Entry {
        Entry {
            id,
            chr,
            chara_init: -1,
            boss,
            boss_name_id: -1,
            mask: 0,
            name: name.into(),
            name_source: "test",
            english: name.into(),
            think: Some(id),
            zones: &[],
            fighter: true,
            battle_goal: Some(1),
            useful: true,
            title: String::new(),
            kind: "enemy",
            team,
            npc_type,
            hp,
            runes: 1,
            threat,
            area: None,
        }
    }

    #[test]
    fn hostile_roles_are_restricted_to_enemy_teams() {
        let mut enemy = entry(1, 1, "Soldier", 6, 0, 300, false, 1);
        assert!(is_enemy_role(&enemy));
        enemy.team = 47;
        assert!(!is_enemy_role(&enemy));
        enemy.team = 6;
        enemy.battle_goal = Some(0);
        assert!(!is_enemy_role(&enemy));
        let mut summoned = entry(2, 4600, "Troll (Rennala) (Unscaled)", 7, 0, 2_186, true, 3);
        assert!(!is_enemy_role(&summoned));
        summoned.name = "Spiritcaller Snail".into();
        summoned.english = "Spiritcaller Snail".into();
        summoned.battle_goal = Some(1);
        assert!(is_enemy_role(&summoned));
    }

    #[test]
    fn squad_and_elite_roles_never_promote_boss_rows() {
        let entries = vec![
            entry(10, 100, "Godrick Soldier", 6, 0, 300, false, 1),
            entry(20, 200, "Godskin Noble (Unscaled)", 6, 0, 9_000, true, 4),
        ];
        let squad = pick_squad(&entries, 1, &SQUAD_PLANS[0], 7, &HashSet::new());
        assert_eq!(squad.len(), 1);
        assert_eq!(squad[0].entry.id, 10);
        assert!(!squad[0].entry.boss);

        let elites = pick_elites(&entries, 1, 7, &HashSet::new());
        assert_eq!(elites.len(), 1);
        assert_eq!(elites[0].entry.id, 10);
        assert!(!elites[0].entry.boss);
    }

    #[test]
    fn tactical_name_roles_are_classified() {
        assert_eq!(
            name_role(&entry(1, 1, "Greatshield Soldier", 6, 0, 300, false, 1)),
            NameRole::Vanguard
        );
        assert_eq!(
            name_role(&entry(2, 2, "Gargoyle (Greatsword)", 6, 0, 300, false, 2)),
            NameRole::Heavy
        );
        assert_eq!(
            name_role(&entry(
                3,
                3,
                "Large Skeleton (Crossbow)",
                6,
                0,
                300,
                false,
                1
            )),
            NameRole::Ranged
        );
        assert_eq!(
            name_role(&entry(4, 4, "Godrick Soldier", 6, 0, 300, false, 1)),
            NameRole::Generic
        );
    }

    #[test]
    fn squad_plan_uses_five_distinct_units_and_tactical_roles() {
        let entries = vec![
            entry(10, 100, "Greatshield Soldier", 6, 0, 300, false, 1),
            entry(11, 101, "Greatshield Soldier", 6, 0, 310, false, 1),
            entry(12, 102, "Gargoyle (Greatsword)", 6, 0, 900, false, 2),
            entry(13, 103, "Albinauric Archer", 6, 0, 300, false, 1),
            entry(14, 104, "Large Skeleton (Crossbow)", 6, 0, 300, false, 1),
            entry(15, 105, "Godrick Soldier", 6, 0, 300, false, 1),
        ];
        let picked = pick_squad(&entries, 5, &SQUAD_PLANS[0], 7, &HashSet::new());
        let ids: HashSet<u32> = picked.iter().map(|slot| slot.entry.id).collect();
        let roles: Vec<UnitRole> = picked.iter().map(|slot| slot.role).collect();
        assert_eq!(picked.len(), 5);
        assert_eq!(ids.len(), 5);
        assert_eq!(
            roles,
            vec![
                UnitRole::Squad(SquadPosture::Vanguard),
                UnitRole::Squad(SquadPosture::Vanguard),
                UnitRole::Squad(SquadPosture::Heavy),
                UnitRole::Squad(SquadPosture::Ranged),
                UnitRole::Squad(SquadPosture::Ranged),
            ]
        );
        assert_eq!(picked[2].entry.id, 12);
    }

    #[test]
    fn squad_layout_rotates_by_revival_wave() {
        assert_ne!(SQUAD_PLANS[0], SQUAD_PLANS[1]);
        assert_ne!(SQUAD_PLANS[1], SQUAD_PLANS[2]);
        assert_eq!(SQUAD_PLANS[0].len(), 5);
    }

    #[test]
    fn tactical_ideal_order_keeps_front_ahead_of_rear() {
        let center = [0.0, 0.0, 0.0];
        let facing = [0.0, 1.0];
        let front = ideal_point(
            center,
            facing,
            UnitRole::Squad(SquadPosture::Vanguard),
            -1.0,
            1.0,
        );
        let mid = ideal_point(
            center,
            facing,
            UnitRole::Squad(SquadPosture::Heavy),
            0.0,
            1.0,
        );
        let rear = ideal_point(
            center,
            facing,
            UnitRole::Squad(SquadPosture::Ranged),
            -1.0,
            1.0,
        );
        assert!(front[2] > mid[2]);
        assert!(mid[2] > rear[2]);
        assert!(rear[0].abs() > 2.0);
    }

    #[test]
    fn missing_specialist_classes_are_prioritized_over_repeats() {
        let soldier = entry(20, 200, "Godrick Soldier", 6, 0, 300, false, 1);
        let knight = entry(21, 201, "Banished Knight", 6, 0, 500, false, 2);
        let archer = entry(22, 202, "Albinauric Archer", 6, 0, 300, false, 1);
        let candidates = vec![&soldier, &knight, &archer];
        let present = HashSet::from([CombatClass::Warrior, CombatClass::Tank]);
        let preferred = prefer_missing_classes(candidates, &present);
        assert_eq!(preferred.len(), 1);
        assert_eq!(preferred[0].id, 22);
    }

    #[test]
    fn priority_script_keeps_faction_and_applies_corrupt_cameo() {
        let book = PriorityPlanBook::parse(
            "[PriorityPlan.Radahn]\n\
             BossName=Starscourge Radahn\n\
             CameoId=4\n\
             SchemeA=A:1, A:2, B:3:cameo:corrupt\n\
             SchemeB=A:1, A:2, B:3:cameo:corrupt\n\
             SchemeC=A:1, A:2, B:3:cameo:corrupt\n",
        );
        let plan = &book.plans()[0];
        let entries = vec![
            entry(1, 1, "Exile Soldier", 7, 1, 500, false, 1),
            entry(2, 2, "Exile Soldier", 7, 1, 500, false, 1),
            entry(3, 3, "Banished Knight", 7, 1, 800, false, 2),
            entry(4, 4, "Banished Knight (Niall Boss)", 7, 1, 1800, false, 3),
        ];
        let resolve = |id| entries.iter().find(|entry| entry.id == id).cloned();
        let cfg = ReinfConfig::default();
        let regular = build_priority_slots(plan, Scheme::A, false, &cfg, resolve).unwrap();
        assert_eq!(regular[2].entry.id, 3);
        assert!(regular[2].corrupt);
        let cameo = build_priority_slots(plan, Scheme::A, true, &cfg, resolve).unwrap();
        assert_eq!(cameo[2].entry.id, 4);
        assert!(cameo[2].cameo);
        assert!(cameo[2].corrupt);
        assert_eq!(cameo[2].role, UnitRole::MiniBoss);
    }

    #[test]
    fn cameo_pool_excludes_summons_and_relatives_but_allows_sized_bosses() {
        let malenia = entry(30, 300, "Malenia, Blade of Miquella", 7, 1, 18000, true, 4);
        assert_eq!(
            cameo_profile(&malenia).map(|profile| profile.body_size),
            Some(CameoBodySize::Medium)
        );
        assert!(!is_strong_cameo_boss(&entry(
            31,
            301,
            "Fire Giant",
            7,
            1,
            42000,
            true,
            4
        )));
        assert!(!is_strong_cameo_boss(&entry(
            32,
            302,
            "Cleanrot Knight (Boss)",
            7,
            1,
            1800,
            true,
            2
        )));
        assert!(!is_strong_cameo_boss(&entry(
            33,
            5830,
            "Messmer Soldier",
            6,
            0,
            221,
            true,
            1
        )));
        assert!(!is_strong_cameo_boss(&entry(
            34,
            4374,
            "Radahn Foot Soldier",
            6,
            0,
            310,
            true,
            1
        )));
        assert!(!is_strong_cameo_boss(&entry(
            35,
            4600,
            "Troll (Rennala) (Unscaled)",
            7,
            0,
            2_186,
            true,
            3
        )));
        assert!(!is_strong_cameo_boss(&entry(
            36,
            5140,
            "Messmer: Base Serpent",
            7,
            0,
            5_000,
            true,
            4
        )));
        assert!(!is_strong_cameo_boss(&entry(
            37,
            5050,
            "Midra - Human",
            7,
            0,
            2_500,
            true,
            3
        )));
        assert!(!is_strong_cameo_boss(&entry(
            38,
            3181,
            "Red Wolf of Radagon",
            7,
            0,
            2_500,
            true,
            3
        )));
        assert!(!is_strong_cameo_boss(&entry(
            39,
            4751,
            "Godrick - Head and Torso",
            7,
            0,
            5_000,
            true,
            4
        )));
        assert_eq!(
            cameo_profile(&entry(40, 4810, "Erdtree Avatar", 7, 0, 4_800, true, 4))
                .map(|profile| profile.body_size),
            Some(CameoBodySize::Large)
        );
        assert_eq!(
            cameo_profile(&entry(
                41,
                4620,
                "Astel, Stars of Darkness",
                7,
                0,
                6_500,
                true,
                4
            ))
            .map(|profile| profile.body_size),
            Some(CameoBodySize::Colossal)
        );
        assert_eq!(ReinfConfig::default().cameo_scale_percent, 78);

        let reinforcement = ReinfConfig::default();
        let strength = AttractionConfig::default();
        assert_eq!(
            player_scaled_cameo_hp_percent(&reinforcement, &strength, 0.0),
            35
        );
        assert_eq!(
            player_scaled_cameo_hp_percent(&reinforcement, &strength, 0.5),
            44
        );
        assert_eq!(
            player_scaled_cameo_hp_percent(&reinforcement, &strength, 1.0),
            53
        );
        assert_eq!(
            player_scaled_cameo_hp_percent(&reinforcement, &strength, 1.5),
            61
        );
    }

    #[test]
    fn native_power_controls_bounded_cameo_spread() {
        let mut weak = entry(50, 500, "Weak Boss", 7, 1, 2_000, true, 1);
        let mut strong = entry(51, 510, "Strong Boss", 7, 1, 18_000, true, 4);
        weak.runes = 1_000;
        strong.runes = 180_000;
        assert!(cameo_native_power_score(&weak) < cameo_native_power_score(&strong));

        assert!((cameo_power_multiplier(0.0, 15.0) - 0.85).abs() < 0.0001);
        assert!((cameo_power_multiplier(0.5, 15.0) - 1.0).abs() < 0.0001);
        assert!((cameo_power_multiplier(1.0, 15.0) - 1.15).abs() < 0.0001);
        assert_eq!(cameo_rank_from_normalized(0.1), CameoRank::Regular);
        assert_eq!(cameo_rank_from_normalized(0.5), CameoRank::Elite);
        assert_eq!(cameo_rank_from_normalized(0.9), CameoRank::Apex);
    }

    #[test]
    fn every_cameo_boss_has_two_or_three_targeted_lines() {
        for name in [
            "Malenia, Blade of Miquella",
            "Starscourge Radahn",
            "Mohg, Lord of Blood",
            "Morgott, the Omen King",
            "Godrick the Grafted",
            "Rennala, Queen of the Full Moon",
            "Maliketh, the Black Blade",
            "Godfrey, First Elden Lord",
            "Hoarah Loux, Warrior",
            "Goldfrey, First Elden Lord",
            "Rellana, Twin Moon Knight",
            "Messmer the Impaler",
            "Radagon of the Golden Order",
            "Romina, Saint of the Bud",
            "Midra, Lord of Frenzied Flame",
            "Margit, the Fell Omen",
            "Godskin Apostle",
            "Crucible Knight Ordovis",
            "Elemer of the Briar",
            "Alecto, Black Knife Ringleader",
            "Festering Fingerprint Vyke",
            "Rakshasa",
            "Draconic Tree Sentinel",
            "Valiant Gargoyle (Twinblade)",
            "Black Blade Kindred",
            "Erdtree Avatar",
            "Magma Wyrm Makar",
            "Divine Beast Dancing Lion",
            "Ulcerated Tree Spirit",
            "Putrid Tree Spirit",
            "Astel, Stars of Darkness",
            "Ancient Dragon Lansseax",
        ] {
            let quotes = cameo_quotes(&entry(40, 400, name, 7, 1, 3_000, true, 4));
            assert!(
                (2..=3).contains(&quotes.len()),
                "{name} has {} cameo lines",
                quotes.len()
            );
            assert!(quotes.iter().all(|line| !line.trim().is_empty()));
        }
    }

    #[test]
    fn locked_ordinary_enemy_does_not_become_a_boss_candidate() {
        // Lake of Rot custom row from the false-positive report: ordinary
        // high-HP enemy, no boss marker and no active native boss encounter.
        assert!(!boss_candidate_eligible(
            None, 44000001, false, 27_054, 3_000
        ));
    }

    #[test]
    fn scripted_low_hp_boss_does_not_require_lock_or_high_hp() {
        assert!(boss_candidate_eligible(None, 41200032, true, 534, 3_000));
        assert!(boss_candidate_eligible(
            Some(99999999),
            99999999,
            false,
            500,
            3_000
        ));
        assert!(boss_candidate_eligible(None, 99999998, true, 3_000, 3_000));
        assert!(!boss_candidate_eligible(
            None, 99999997, false, 20_000, 3_000
        ));
        assert!(!boss_candidate_eligible(None, 99999996, true, 2_999, 3_000));

        let fallback = game_boss_flag_fallback();
        assert_eq!(fallback.npc_id, 0);
        assert_eq!(fallback.hp, 0);
        assert_eq!(fallback.source, "game_boss_flag");
    }

    fn fallback_evidence() -> FallbackEngagement {
        FallbackEngagement {
            horizontal_distance: 20.0,
            vertical_distance: 2.0,
            current_hp: 1_000,
            max_hp: 1_000,
            locked_on: false,
            hostile_ai_targeting_player: false,
            player_in_combat: false,
            max_horizontal_distance: 100.0,
        }
    }

    #[test]
    fn fallback_requires_bounded_space_and_real_engagement() {
        let untouched = fallback_evidence();
        assert!(!fallback_engaged(untouched));

        let mut damaged = fallback_evidence();
        damaged.current_hp = 999;
        assert!(fallback_engaged(damaged));

        let mut locked = fallback_evidence();
        locked.locked_on = true;
        assert!(fallback_engaged(locked));

        let mut ai_combat = fallback_evidence();
        ai_combat.hostile_ai_targeting_player = true;
        assert!(!fallback_engaged(ai_combat));
        ai_combat.player_in_combat = true;
        assert!(fallback_engaged(ai_combat));

        let mut too_far = fallback_evidence();
        too_far.current_hp = 500;
        too_far.horizontal_distance = 45.1;
        assert!(!fallback_engaged(too_far));

        let mut wrong_height = fallback_evidence();
        wrong_height.current_hp = 500;
        wrong_height.vertical_distance = 12.1;
        assert!(!fallback_engaged(wrong_height));

        let mut configured_range = fallback_evidence();
        configured_range.current_hp = 500;
        configured_range.max_horizontal_distance = 30.0;
        configured_range.horizontal_distance = 31.0;
        assert!(!fallback_engaged(configured_range));
    }

    #[test]
    fn fallback_clears_on_distance_height_or_quiet_timeout() {
        assert!(!fallback_should_clear(60.0, 18.0, true, None));
        assert!(!fallback_should_clear(
            20.0,
            2.0,
            true,
            Some(Duration::from_secs(60))
        ));
        assert!(fallback_should_clear(60.1, 0.0, true, None));
        assert!(fallback_should_clear(0.0, 18.1, true, None));
        assert!(!fallback_should_clear(
            20.0,
            2.0,
            false,
            Some(Duration::from_secs(14))
        ));
        assert!(fallback_should_clear(
            20.0,
            2.0,
            false,
            Some(FALLBACK_DISENGAGE_TIMEOUT)
        ));
    }

    #[test]
    fn map_block_and_local_enemies_avoid_global_zone_pool() {
        let broad = (0u16..111).collect::<Vec<_>>();
        let ainsel = map_block_zones(BlockId::from_parts(12, 1, 0, 0));
        assert_eq!(ainsel, &[77]);
        assert_eq!(resolve_boss_zones(&broad, &[], ainsel), vec![77]);

        let leyndell = map_block_zones(BlockId::from_parts(11, 0, 0, 0));
        assert_eq!(leyndell, &[85]);
        assert_eq!(resolve_boss_zones(&broad, &[], leyndell), vec![85]);
        assert_eq!(resolve_boss_zones(&broad, &[92, 92], ainsel), vec![92]);
        assert_eq!(
            resolve_boss_zones(&[96], &[], ainsel),
            vec![96],
            "a narrow boss placement should remain authoritative"
        );
    }
}
