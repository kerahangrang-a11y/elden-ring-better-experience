//! Better Experience persistent spirit-ash contract.
//!
//! This layer sits beside the upstream Multiple Spirit Ashes policy task:
//!
//! - the last spirit ash requested by the player is remembered and re-summoned
//!   after death, fast travel/loading, or resting at a grace;
//! - a new summon replaces the old ash without treating the replacement as a
//!   death;
//! - when combat begins, living ashes are moved to an open spot near the
//!   player (or to the player's exact coordinates when no open spot is found);
//! - when an ash truly dies, the player loses 40% of current HP/FP/stamina
//!   unless SpEffect 503370 (Baldachin's Blessing) is active, and the dead ash
//!   is revived at the player's exact coordinates.

use super::*;
use eldenring::{
    cs::{CSChrDataModule, CSHavokMan, FieldInsHandle, FieldInsType, PlayerIns},
    position::PositionDelta,
};

const REST_SP_EFFECT: i32 = 100690;
const DEFAULT_PENALTY_PERCENT: i32 = 40;
const DEFAULT_BLESSING_EFFECT: i32 = 503370;
const MAP_COLLISION_FILTER: u32 = 0x0200_0058;

const COMBAT_GRACE: Duration = Duration::from_millis(2200);
const COMBAT_REARM: Duration = Duration::from_millis(1800);
const COMBAT_WARP_TIMEOUT: Duration = Duration::from_secs(5);
const SUPPORT_WARP_TIMEOUT: Duration = Duration::from_millis(2500);
const WARP_ENTRY_WAIT: Duration = Duration::from_millis(1800);
const RESUMMON_DELAY: Duration = Duration::from_millis(900);
const RESUMMON_RETRY: Duration = Duration::from_millis(1200);
const DEFAULT_AUTO_REVIVE_COOLDOWN_MS: u32 = 20_000;
const TRANSITION_SUPPRESS: Duration = Duration::from_millis(1800);
const REQUEST_IN_FLIGHT_TIMEOUT: Duration = Duration::from_secs(3);

const WARP_STAGE_OFFSET: usize = 0x00;
const WARP_DESTINATION_OFFSET: usize = 0x10;
const WARP_STAGE_RETRY: Duration = Duration::from_millis(1200);
const WARP_STAGE_FINISH: Duration = Duration::from_millis(350);
const POSITION_TRANSITION_JUMP: f32 = area_follow::PORTAL_POSITION_JUMP;
const SUPPORT_COOLDOWN: Duration = Duration::from_secs(3);
const SUPPORT_VERTICAL_HORIZONTAL: f32 = 12.0;
const SUPPORT_VERTICAL_MIN_DISTANCE: f32 = 6.0;
const SUPPORT_VERTICAL_WAIT: Duration = Duration::from_millis(1400);
const SUPPORT_STATIONARY_MIN_DISTANCE: f32 = 12.0;
const SUPPORT_STATIONARY_MOVE: f32 = 1.0;

const OPEN_SPOT_RADII: [f32; 3] = [2.8, 4.0, 5.2];
const OPEN_SPOT_ANGLES_DEG: [f32; 12] = [
    0.0, 30.0, -30.0, 60.0, -60.0, 90.0, -90.0, 120.0, -120.0, 150.0, -150.0, 180.0,
];
const OPEN_SPOT_CLEARANCE: f32 = 1.45;
const OPEN_SPOT_MIN_OPEN_RAYS: u8 = 6;
const OPEN_SPOT_MAX_HEIGHT_DELTA: f32 = 1.15;
const OPEN_SPOT_LOS_MARGIN: f32 = 0.85;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct PersistentConfig {
    enabled: bool,
    penalty_percent: i32,
    blessing_effect: i32,
    combat_teleport: bool,
    auto_revive_on_death: bool,
}

static PERSISTENT_CONFIG: Mutex<PersistentConfig> = Mutex::new(PersistentConfig {
    enabled: false,
    penalty_percent: DEFAULT_PENALTY_PERCENT,
    blessing_effect: DEFAULT_BLESSING_EFFECT,
    combat_teleport: true,
    auto_revive_on_death: true,
});
static CLEAR_TARGET_REQUESTED: AtomicBool = AtomicBool::new(false);
static MANUAL_DISMISS_EFFECT: AtomicI32 = AtomicI32::new(-1);
static SUPPORT_WATCHDOG: AtomicBool = AtomicBool::new(true);
static SUPPORT_DISTANCE_MM: AtomicU32 = AtomicU32::new(38_000);
static SUPPORT_NONCOMBAT_DISTANCE_MM: AtomicU32 = AtomicU32::new(52_000);
static SUPPORT_VERTICAL_GAP_MM: AtomicU32 = AtomicU32::new(5_250);
static SUPPORT_WAIT_MS: AtomicU32 = AtomicU32::new(2_200);
static SUPPORT_STATIONARY_MS: AtomicU32 = AtomicU32::new(10_000);
static AUTO_REVIVE_COOLDOWN_MS: AtomicU32 = AtomicU32::new(DEFAULT_AUTO_REVIVE_COOLDOWN_MS);

fn config() -> PersistentConfig {
    match PERSISTENT_CONFIG.lock() {
        Ok(current) => *current,
        Err(poisoned) => *poisoned.into_inner(),
    }
}

/// Configures the Better Experience layer from the standalone INI.
#[unsafe(no_mangle)]
pub extern "C" fn nt_msa_set_persistent_ash(
    enabled: u8,
    penalty_percent: u32,
    blessing_effect: i32,
    combat_teleport: u8,
) {
    if let Ok(mut current) = PERSISTENT_CONFIG.lock() {
        let auto_revive_on_death = current.auto_revive_on_death;
        *current = PersistentConfig {
            enabled: enabled != 0,
            penalty_percent: (penalty_percent as i32).clamp(0, 100),
            blessing_effect,
            combat_teleport: combat_teleport != 0,
            auto_revive_on_death,
        };
    }
}

/// Enables automatic revival at the player's exact position after a real Ash
/// death. The death penalty still follows `penalty_percent` when this is off.
#[unsafe(no_mangle)]
pub extern "C" fn nt_msa_set_auto_revive_on_death(enabled: u8) {
    if let Ok(mut current) = PERSISTENT_CONFIG.lock() {
        current.auto_revive_on_death = enabled != 0;
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn nt_msa_set_auto_revive_cooldown_ms(milliseconds: u32) {
    AUTO_REVIVE_COOLDOWN_MS.store(milliseconds.clamp(1_000, 120_000), Ordering::Release);
}

/// Configures the timely-support watchdog. `distance_m` is the horizontal
/// distance an Ash may keep from the player before the watchdog starts its
/// timer; `wait_ms` is how long it may remain beyond that distance before an
/// open-spot reposition is queued.
#[unsafe(no_mangle)]
pub extern "C" fn nt_msa_set_support_watchdog(enabled: u8, distance_m: f32, wait_ms: u32) {
    SUPPORT_WATCHDOG.store(enabled != 0, Ordering::Release);
    if distance_m.is_finite() {
        let mm = (distance_m.clamp(8.0, 100.0) * 1000.0).round() as u32;
        SUPPORT_DISTANCE_MM.store(mm, Ordering::Release);
    }
    SUPPORT_WAIT_MS.store(wait_ms.clamp(500, 10_000), Ordering::Release);
}

#[unsafe(no_mangle)]
pub extern "C" fn nt_msa_set_noncombat_support_distance(distance_m: f32) {
    if distance_m.is_finite() {
        let mm = (distance_m.clamp(8.0, 120.0) * 1000.0).round() as u32;
        SUPPORT_NONCOMBAT_DISTANCE_MM.store(mm, Ordering::Release);
    }
}

/// Configures the fast vertical rescue and per-Ash stationary rescue.
pub extern "C" fn nt_msa_set_support_stationary(vertical_m: f32, stationary_ms: u32) {
    if vertical_m.is_finite() {
        let mm = (vertical_m.clamp(1.0, 30.0) * 1000.0).round() as u32;
        SUPPORT_VERTICAL_GAP_MM.store(mm, Ordering::Release);
    }
    SUPPORT_STATIONARY_MS.store(stationary_ms.clamp(2_000, 60_000), Ordering::Release);
}

pub(crate) fn support_watchdog_enabled() -> bool {
    SUPPORT_WATCHDOG.load(Ordering::Acquire)
}

pub(crate) fn support_distance() -> f32 {
    SUPPORT_DISTANCE_MM.load(Ordering::Acquire) as f32 / 1000.0
}

fn support_noncombat_distance() -> f32 {
    (SUPPORT_NONCOMBAT_DISTANCE_MM.load(Ordering::Acquire) as f32 / 1000.0).max(support_distance())
}

fn auto_revive_cooldown() -> Duration {
    Duration::from_millis(u64::from(AUTO_REVIVE_COOLDOWN_MS.load(Ordering::Acquire)))
}

fn support_wait() -> Duration {
    Duration::from_millis(u64::from(SUPPORT_WAIT_MS.load(Ordering::Acquire)))
}

fn support_vertical_gap() -> f32 {
    SUPPORT_VERTICAL_GAP_MM.load(Ordering::Acquire) as f32 / 1000.0
}

fn support_stationary_wait() -> Duration {
    Duration::from_millis(u64::from(SUPPORT_STATIONARY_MS.load(Ordering::Acquire)))
}

pub(crate) fn blessing_effect_id() -> i32 {
    let value = config().blessing_effect;
    (value > 0)
        .then_some(value)
        .unwrap_or(DEFAULT_BLESSING_EFFECT)
}

pub(crate) fn is_resting(player: &PlayerIns) -> bool {
    has_speffect(player, REST_SP_EFFECT)
}

pub(crate) fn has_speffect(player: &PlayerIns, effect_id: i32) -> bool {
    effect_id > 0
        && player
            .chr_ins
            .special_effect
            .as_ref()
            .entries()
            .any(|entry| entry.param_id == effect_id)
}

pub(crate) fn request_clear_target() {
    CLEAR_TARGET_REQUESTED.store(true, Ordering::Release);
}

pub(crate) fn note_manual_dismissal(effect: i32) {
    if effect > 0 {
        MANUAL_DISMISS_EFFECT.store(effect, Ordering::Release);
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct AshTarget {
    effect: i32,
    goods: i32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum WarpPurpose {
    CombatOpen,
    CombatExact,
    ReviveExact,
}

struct WarpPlan {
    purpose: WarpPurpose,
    target: [f32; 3],
    requested_at: Instant,
    stage_sent: bool,
    destination_written: bool,
}

#[derive(Clone, Copy)]
struct SupportWatch {
    since: Instant,
    best_distance: f32,
}

#[derive(Clone, Copy)]
struct StationaryWatch {
    position: [f32; 3],
    since: Instant,
}

#[derive(Clone, Copy)]
pub(crate) struct CombatProbe {
    pub(crate) active: bool,
    pub(crate) hit_by: Option<FieldInsHandle>,
}

pub(crate) struct FrameContext {
    pub(crate) player_position: Option<HavokPosition>,
    pub(crate) player_block: Option<eldenring::cs::BlockId>,
    pub(crate) player_data: Option<*mut CSChrDataModule>,
    pub(crate) player_dead: bool,
    pub(crate) player_resting: bool,
    pub(crate) player_has_blessing: bool,
    pub(crate) combat_probe: CombatProbe,
    pub(crate) combat_spots: Option<Vec<[f32; 3]>>,
    pub(crate) manual_request: Option<(i32, i32)>,
}

pub(crate) struct PersistentAshTracker {
    target: Option<AshTarget>,
    alive_handles: HashSet<FieldInsHandle>,
    auto_request: Option<(i32, Instant)>,
    request_in_flight: Option<Instant>,
    last_request_at: Option<Instant>,
    missing_since: Option<Instant>,
    revive_pending: bool,
    revive_due: Option<Instant>,
    revive_exact_after_spawn: bool,
    revive_attempts: u32,
    hold_after_death: bool,
    combat_spots_requested: bool,
    combat_teleport_pending: bool,
    transition_exact_pending: bool,
    portal_resummon: Option<(i32, Instant)>,
    warp_plans: HashMap<FieldInsHandle, WarpPlan>,
    manager_addr: usize,
    warp_manager_addr: usize,
    last_player_sample: Option<([f32; 3], Instant)>,
    last_hit_by: Option<FieldInsHandle>,
    combat_until: Option<Instant>,
    was_combat: bool,
    last_combat_trigger: Option<Instant>,
    support_watch: Option<SupportWatch>,
    support_stationary: HashMap<FieldInsHandle, StationaryWatch>,
    support_last_warp: Option<Instant>,
    suppress_deaths_until: Option<Instant>,
    initialized: bool,
}

impl Default for PersistentAshTracker {
    fn default() -> Self {
        Self {
            target: None,
            alive_handles: HashSet::new(),
            auto_request: None,
            request_in_flight: None,
            last_request_at: None,
            missing_since: None,
            revive_pending: false,
            revive_due: None,
            revive_exact_after_spawn: false,
            revive_attempts: 0,
            hold_after_death: false,
            combat_spots_requested: false,
            combat_teleport_pending: false,
            transition_exact_pending: false,
            portal_resummon: None,
            warp_plans: HashMap::new(),
            manager_addr: 0,
            warp_manager_addr: 0,
            last_player_sample: None,
            last_hit_by: None,
            combat_until: None,
            was_combat: false,
            last_combat_trigger: None,
            support_watch: None,
            support_stationary: HashMap::new(),
            support_last_warp: None,
            suppress_deaths_until: None,
            initialized: false,
        }
    }
}

impl PersistentAshTracker {
    fn clear_target(&mut self) {
        self.target = None;
        self.alive_handles.clear();
        self.missing_since = None;
        self.revive_pending = false;
        self.revive_due = None;
        self.revive_exact_after_spawn = false;
        self.revive_attempts = 0;
        self.hold_after_death = false;
        self.auto_request = None;
        self.request_in_flight = None;
        self.transition_exact_pending = false;
        self.portal_resummon = None;
        self.combat_spots_requested = false;
        self.combat_teleport_pending = false;
        self.warp_plans.clear();
        self.support_watch = None;
        self.support_stationary.clear();
    }

    pub(crate) fn take_combat_spots_request(&mut self) -> bool {
        std::mem::replace(&mut self.combat_spots_requested, false)
    }
}

/// Returns whether the player is near active combat. Boss fights are explicit;
/// field fights use nearby enemy/player attack animations. `hit_by` is handled
/// as a transition by the tracker because the game keeps the field populated.
pub(crate) fn combat_probe(world: &WorldChrMan, boss_fight: Option<bool>) -> CombatProbe {
    if boss_fight == Some(true) {
        return CombatProbe {
            active: true,
            hit_by: player_hit_by(world),
        };
    }
    let Some(player) = world.main_player.as_ref() else {
        return CombatProbe {
            active: false,
            hit_by: None,
        };
    };
    let player_animation = current_animation(&player.chr_ins).0.rem_euclid(1_000_000);
    let player_attacking = (2500..10_000).contains(&player_animation);
    let mut near_enemy = false;
    let mut enemy_attacking = false;
    let mut inspected = 0usize;
    for chr in world.open_field_chr_set.base.characters() {
        if inspect_enemy_for_combat(
            chr,
            &player.chr_ins,
            &mut near_enemy,
            &mut enemy_attacking,
            &mut inspected,
        ) {
            break;
        }
    }
    if !enemy_attacking {
        for block in world.world_block_chr.iter() {
            if block.chr_set.capacity == 0 {
                continue;
            }
            for chr in block.chr_set.characters() {
                if inspect_enemy_for_combat(
                    chr,
                    &player.chr_ins,
                    &mut near_enemy,
                    &mut enemy_attacking,
                    &mut inspected,
                ) {
                    break;
                }
            }
            if enemy_attacking || inspected >= 512 {
                break;
            }
        }
    }
    if !enemy_attacking {
        for set in world.chr_sets.iter().filter_map(|set| set.as_deref()) {
            for chr in set.characters() {
                if inspect_enemy_for_combat(
                    chr,
                    &player.chr_ins,
                    &mut near_enemy,
                    &mut enemy_attacking,
                    &mut inspected,
                ) {
                    break;
                }
            }
            if enemy_attacking || inspected >= 512 {
                break;
            }
        }
    }
    CombatProbe {
        active: near_enemy && (player_attacking || enemy_attacking),
        hit_by: player_hit_by(world),
    }
}

fn inspect_enemy_for_combat(
    chr: &ChrIns,
    player: &ChrIns,
    near_enemy: &mut bool,
    enemy_attacking: &mut bool,
    inspected: &mut usize,
) -> bool {
    if *inspected >= 512 {
        return true;
    }
    *inspected += 1;
    if std::ptr::eq(chr, player) || chr.as_subclass::<EnemyIns>().is_none() {
        return false;
    }
    if !chr_alive(chr) {
        return false;
    }
    let player_pos = player.modules.as_ref().physics.as_ref().position;
    let enemy_pos = chr.modules.as_ref().physics.as_ref().position;
    let dx = enemy_pos.0 - player_pos.0;
    let dy = enemy_pos.1 - player_pos.1;
    let dz = enemy_pos.2 - player_pos.2;
    if dx * dx + dy * dy + dz * dz > 28.0 * 28.0 {
        return false;
    }
    *near_enemy = true;
    let animation = current_animation(chr).0.rem_euclid(1_000_000);
    if (2500..10_000).contains(&animation) {
        *enemy_attacking = true;
        return true;
    }
    false
}

fn player_hit_by(world: &WorldChrMan) -> Option<FieldInsHandle> {
    let player = world.main_player.as_ref()?;
    let handle = player.chr_ins.last_hit_by;
    (handle.selector.field_ins_type() == Some(FieldInsType::Chr)).then_some(handle)
}

/// Samples open ground around the player using Havok map-collision raycasts.
/// Returned positions are sorted best-first; an empty list means the caller
/// must use the player's exact coordinates.
pub(crate) fn find_open_spots(
    player_ins: &PlayerIns,
    player_position: Option<HavokPosition>,
    player_orientation: Option<[f32; 4]>,
    max_results: usize,
) -> Vec<[f32; 3]> {
    let Some(player_pos) = player_position else {
        return Vec::new();
    };
    let Ok(havok) = (unsafe { CSHavokMan::instance() }) else {
        return Vec::new();
    };
    let phys_world = havok.phys_world.as_ref();
    let player_xyz = [player_pos.0, player_pos.1, player_pos.2];
    let forward = player_orientation.and_then(horizontal_forward);
    let base_angle = forward.map(|f| f[1].atan2(f[0])).unwrap_or(0.0);
    let mut candidates: Vec<(f32, [f32; 3], u8, f32, f32)> = Vec::new();
    for radius in OPEN_SPOT_RADII {
        for angle_deg in OPEN_SPOT_ANGLES_DEG {
            let angle = base_angle + angle_deg.to_radians();
            let dir = [angle.cos(), angle.sin()];
            let cx = player_xyz[0] + dir[0] * radius;
            let cz = player_xyz[2] + dir[1] * radius;

            let down_origin = HavokPosition(cx, player_xyz[1] + 2.6, cz, 0.0);
            let Some(ground) = phys_world.cast_ray(
                MAP_COLLISION_FILTER,
                &down_origin,
                PositionDelta(0.0, -6.0, 0.0),
                player_ins,
            ) else {
                continue;
            };
            if (ground.1 - player_xyz[1]).abs() > OPEN_SPOT_MAX_HEIGHT_DELTA {
                continue;
            }

            // The player must be able to see/step toward the spot without a
            // wall between them.
            let los_origin = HavokPosition(player_xyz[0], player_xyz[1] + 1.1, player_xyz[2], 0.0);
            let los_delta = PositionDelta(cx - player_xyz[0], 0.0, cz - player_xyz[2]);
            if let Some(hit) =
                phys_world.cast_ray(MAP_COLLISION_FILTER, &los_origin, los_delta, player_ins)
            {
                let hit_distance = distance_2d([player_xyz[0], player_xyz[2]], [hit.0, hit.2]);
                if hit_distance < radius * OPEN_SPOT_LOS_MARGIN {
                    continue;
                }
            }

            let probe_origin = HavokPosition(cx, ground.1 + 0.9, cz, 0.0);
            let mut open_rays = 0u8;
            for ray in 0..8 {
                let ray_angle = ray as f32 * std::f32::consts::FRAC_PI_4;
                let dx = ray_angle.cos() * OPEN_SPOT_CLEARANCE;
                let dz = ray_angle.sin() * OPEN_SPOT_CLEARANCE;
                match phys_world.cast_ray(
                    MAP_COLLISION_FILTER,
                    &probe_origin,
                    PositionDelta(dx, 0.0, dz),
                    player_ins,
                ) {
                    Some(hit) if distance_2d([cx, cz], [hit.0, hit.2]) < OPEN_SPOT_CLEARANCE => {
                        // Blocked.
                    }
                    _ => open_rays += 1,
                }
            }
            if open_rays < OPEN_SPOT_MIN_OPEN_RAYS {
                continue;
            }

            let forward_bonus = forward
                .map(|f| (f[0] * dir[0] + f[1] * dir[1]).clamp(-1.0, 1.0) * 0.8)
                .unwrap_or(0.0);
            let radius_penalty = (radius - 3.0).abs() * 0.5;
            let score = f32::from(open_rays) * 2.0 + forward_bonus - radius_penalty;
            let spot = [cx, ground.1, cz];
            if candidates
                .iter()
                .any(|(_, existing, _, _, _)| distance_3d(*existing, spot) < 0.8)
            {
                continue;
            }
            candidates.push((score, spot, open_rays, radius, angle_deg));
        }
    }
    candidates.sort_by(|a, b| b.0.total_cmp(&a.0).then_with(|| b.2.cmp(&a.2)));
    if let Some((score, spot, rays, radius, angle)) = candidates.first() {
        log_line(format_args!(
            "persistent ash open spot: best=({:.2},{:.2},{:.2}) score={:.2} open_rays={}/8 radius={:.1} angle={:.0} candidates={}",
            spot[0],
            spot[1],
            spot[2],
            score,
            rays,
            radius,
            angle,
            candidates.len()
        ));
    } else if player_position.is_some() {
        log_line("persistent ash open spot: none found; using exact player coordinates");
    }
    candidates
        .into_iter()
        .take(max_results)
        .map(|(_, spot, _, _, _)| spot)
        .collect()
}

fn horizontal_forward(q: [f32; 4]) -> Option<[f32; 2]> {
    let [x, y, z, w] = q;
    let fx = 2.0 * (x * z + w * y);
    let fz = 1.0 - 2.0 * (x * x + y * y);
    let length = (fx * fx + fz * fz).sqrt();
    (length > 0.1).then(|| [fx / length, fz / length])
}

fn distance_3d(left: [f32; 3], right: [f32; 3]) -> f32 {
    let dx = left[0] - right[0];
    let dy = left[1] - right[1];
    let dz = left[2] - right[2];
    (dx * dx + dy * dy + dz * dz).sqrt()
}

fn distance_2d(left: [f32; 2], right: [f32; 2]) -> f32 {
    let dx = left[0] - right[0];
    let dz = left[1] - right[1];
    (dx * dx + dz * dz).sqrt()
}

fn should_restore_active_goods(
    active_effect: i32,
    target_effect: i32,
    active_goods: i32,
    target_goods: i32,
) -> bool {
    active_effect > 0 && active_effect == target_effect && active_goods <= 0 && target_goods > 0
}

fn update_stationary_watch(
    watch: &mut Option<StationaryWatch>,
    eligible: bool,
    position: [f32; 3],
    now: Instant,
    wait: Duration,
) -> Option<Duration> {
    if !eligible {
        *watch = None;
        return None;
    }
    if let Some(current) = *watch {
        let elapsed = now.saturating_duration_since(current.since);
        if distance_3d(position, current.position) < SUPPORT_STATIONARY_MOVE {
            return (elapsed >= wait).then_some(elapsed);
        }
    }
    *watch = Some(StationaryWatch {
        position,
        since: now,
    });
    None
}

fn reduced_by_percent(current: i32, percent: i32) -> i32 {
    if current <= 0 {
        return current;
    }
    let percent = percent.clamp(0, 100);
    let loss = (i64::from(current) * i64::from(percent) + 50) / 100;
    (i64::from(current) - loss).max(0) as i32
}

fn death_contract_values(
    hp: i32,
    fp: i32,
    stamina: i32,
    percent: i32,
    waived: bool,
) -> Option<(i32, i32, i32)> {
    (!waived).then(|| {
        (
            reduced_by_percent(hp, percent),
            reduced_by_percent(fp, percent),
            reduced_by_percent(stamina, percent),
        )
    })
}

fn ash_death_reason(
    previously_alive: &HashSet<FieldInsHandle>,
    live: &HashSet<FieldInsHandle>,
    dead: &HashSet<FieldInsHandle>,
    suppressed: bool,
) -> Option<&'static str> {
    if suppressed || previously_alive.is_empty() || !live.is_empty() {
        return None;
    }
    if dead.iter().any(|handle| previously_alive.contains(handle)) {
        Some("observed_dead_group")
    } else {
        Some("previously_alive_group_vanished")
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct DeathFollowup {
    revive_pending: bool,
    revive_due: Option<Instant>,
    revive_exact_after_spawn: bool,
    hold_for_manual: bool,
}

fn death_followup(
    auto_revive_on_death: bool,
    revive_delay: Duration,
    now: Instant,
) -> DeathFollowup {
    DeathFollowup {
        revive_pending: auto_revive_on_death,
        revive_due: auto_revive_on_death.then(|| now + revive_delay),
        revive_exact_after_spawn: auto_revive_on_death,
        hold_for_manual: !auto_revive_on_death,
    }
}

fn apply_death_contract(
    player_data: Option<*mut CSChrDataModule>,
    percent: i32,
    player_has_blessing: bool,
    blessing_effect: i32,
) {
    if player_has_blessing {
        log_line(format_args!(
            "persistent ash death contract waived by Baldachin's Blessing SpEffect {blessing_effect}"
        ));
        return;
    }
    let Some(data_ptr) = player_data else {
        log_line("persistent ash death contract: player data unavailable; no deduction");
        return;
    };
    let data = unsafe { &mut *data_ptr };
    let hp_before = data.hp;
    let fp_before = data.fp;
    let stamina_before = data.stamina;
    let Some((hp_after, fp_after, stamina_after)) = death_contract_values(
        hp_before,
        fp_before,
        stamina_before,
        percent,
        player_has_blessing,
    ) else {
        return;
    };
    data.hp = hp_after;
    data.fp = fp_after;
    data.stamina = stamina_after;
    log_line(format_args!(
        "persistent ash death contract: deducted {}% of current HP/FP/stamina: HP {} -> {}, FP {} -> {}, stamina {} -> {}",
        percent, hp_before, data.hp, fp_before, data.fp, stamina_before, data.stamina
    ));
}

fn should_replace_group(
    old_effect: i32,
    requested_effect: i32,
    was_previous_instance: bool,
) -> bool {
    old_effect != requested_effect || was_previous_instance
}

impl PersistentAshTracker {
    fn reset_streams_after_transition(&mut self, now: Instant) {
        self.alive_handles.clear();
        self.warp_plans.clear();
        self.combat_teleport_pending = false;
        self.combat_spots_requested = false;
        self.transition_exact_pending = true;
        self.support_watch = None;
        self.support_stationary.clear();
        self.revive_attempts = 0;
        self.hold_after_death = false;
        self.suppress_deaths_until = Some(now + TRANSITION_SUPPRESS);
    }

    pub(crate) fn manual_summon_cooldown_remaining(&self, now: Instant) -> Option<Duration> {
        if !self.revive_pending {
            return None;
        }
        let due = self.revive_due?;
        let remaining = due.saturating_duration_since(now);
        (!remaining.is_zero()).then_some(remaining)
    }

    fn note_manual_request(
        &mut self,
        effect: i32,
        goods: i32,
        manager: &mut SummonBuddyManager,
        buddy_to_trigger: &HashMap<i32, i32>,
        dismissed_effects: &mut HashSet<i32>,
        now: Instant,
    ) {
        let is_auto = self
            .auto_request
            .take()
            .is_some_and(|(auto_effect, sent_at)| {
                auto_effect == effect
                    && now.saturating_duration_since(sent_at) < Duration::from_secs(5)
            });
        if is_auto {
            return;
        }
        if let Some((pending_effect, _)) = self.portal_resummon.take() {
            dismissed_effects.remove(&pending_effect);
        }
        let goods = if goods > 0 {
            goods
        } else {
            self.target
                .filter(|t| t.effect == effect && t.goods > 0)
                .map(|t| t.goods)
                .unwrap_or(effect)
        };
        let previous = self.target.replace(AshTarget { effect, goods });
        let previous_alive = std::mem::take(&mut self.alive_handles);
        self.transition_exact_pending = false;
        self.revive_pending = false;
        self.revive_due = None;
        self.revive_exact_after_spawn = false;
        self.revive_attempts = 0;
        self.hold_after_death = false;
        self.missing_since = None;
        self.request_in_flight = Some(now);
        self.last_request_at = Some(now);
        self.warp_plans.clear();
        self.support_watch = None;
        self.support_stationary.clear();
        let mut replaced = HashSet::new();
        for entry in manager.groups.iter_mut() {
            for group in entry.second.iter_mut() {
                if group.is_remote || !chr_alive(unsafe { group.chr_ins.as_ref() }) {
                    continue;
                }
                let Some(old_effect) = buddy_to_trigger.get(&group.buddy_param_id).copied() else {
                    continue;
                };
                let handle = unsafe { group.chr_ins.as_ref() }.field_ins_handle;
                let was_previous_instance = previous_alive.contains(&handle);
                if !should_replace_group(old_effect, effect, was_previous_instance) {
                    continue;
                }
                group.disappear_requested = true;
                group.disappear_delay_sec = 0.25;
                replaced.insert(old_effect);
            }
        }
        dismissed_effects.extend(replaced.iter().copied());
        log_line(format_args!(
            "persistent ash target: effect={} goods={} previous={:?}; replacement groups={:?} (not deaths)",
            effect, goods, previous, replaced
        ));
    }

    fn live_handles(
        &self,
        manager: &SummonBuddyManager,
        buddy_to_trigger: &HashMap<i32, i32>,
    ) -> (HashSet<FieldInsHandle>, HashSet<FieldInsHandle>) {
        let Some(target) = self.target else {
            return (HashSet::new(), HashSet::new());
        };
        let mut live = HashSet::new();
        let mut dead = HashSet::new();
        for entry in manager.groups.iter() {
            for group in entry.second.iter() {
                if group.is_remote {
                    continue;
                }
                let Some(effect) = buddy_to_trigger.get(&group.buddy_param_id).copied() else {
                    continue;
                };
                if effect != target.effect {
                    continue;
                }
                let chr = unsafe { group.chr_ins.as_ref() };
                let handle = chr.field_ins_handle;
                if chr_alive(chr) {
                    if !group.disappear_requested {
                        live.insert(handle);
                    }
                } else {
                    dead.insert(handle);
                }
            }
        }
        (live, dead)
    }

    fn group_position(manager: &SummonBuddyManager, handle: FieldInsHandle) -> Option<[f32; 3]> {
        for entry in manager.groups.iter() {
            for group in entry.second.iter() {
                if group.is_remote {
                    continue;
                }
                let chr = unsafe { group.chr_ins.as_ref() };
                if chr.field_ins_handle == handle {
                    let position = chr.modules.as_ref().physics.as_ref().position;
                    return Some([position.0, position.1, position.2]);
                }
            }
        }
        None
    }

    fn has_warp_entry(manager: &SummonBuddyManager, handle: FieldInsHandle) -> bool {
        manager
            .warp_manager
            .as_ref()
            .entries
            .iter()
            .any(|pair| pair.first == handle)
    }

    fn queue_warp(
        &mut self,
        manager: &mut SummonBuddyManager,
        handle: FieldInsHandle,
        target: [f32; 3],
        purpose: WarpPurpose,
        now: Instant,
        player_position: Option<HavokPosition>,
        player_block: Option<eldenring::cs::BlockId>,
    ) {
        if !Self::has_warp_entry(manager, handle) {
            if let Some(player_pos) = player_position
                && player_block
                    .is_some_and(|block| Self::group_block(manager, handle) == Some(block))
            {
                if Self::direct_teleport(manager, handle, target) {
                    log_line(format_args!(
                        "persistent ash warp fallback: direct teleport handle={handle} target=({:.2},{:.2},{:.2}) purpose={purpose:?} player=({:.2},{:.2},{:.2})",
                        target[0], target[1], target[2], player_pos.0, player_pos.1, player_pos.2
                    ));
                }
            } else {
                log_line(format_args!(
                    "persistent ash warp queued without entry: handle={handle} purpose={purpose:?}"
                ));
                self.warp_plans.insert(
                    handle,
                    WarpPlan {
                        purpose,
                        target,
                        requested_at: now,
                        stage_sent: false,
                        destination_written: false,
                    },
                );
            }
            return;
        }
        self.warp_plans.insert(
            handle,
            WarpPlan {
                purpose,
                target,
                requested_at: now,
                stage_sent: false,
                destination_written: false,
            },
        );
    }

    fn group_block(
        manager: &SummonBuddyManager,
        handle: FieldInsHandle,
    ) -> Option<eldenring::cs::BlockId> {
        for entry in manager.groups.iter() {
            for group in entry.second.iter() {
                let chr = unsafe { group.chr_ins.as_ref() };
                if chr.field_ins_handle == handle {
                    return Some(chr.block_id);
                }
            }
        }
        None
    }

    fn direct_teleport(
        manager: &mut SummonBuddyManager,
        handle: FieldInsHandle,
        target: [f32; 3],
    ) -> bool {
        for entry in manager.groups.iter_mut() {
            for group in entry.second.iter_mut() {
                if group.is_remote {
                    continue;
                }
                let chr = unsafe { group.chr_ins.as_mut() };
                if chr.field_ins_handle != handle || !chr_alive(chr) {
                    continue;
                }
                let physics = chr.modules.as_mut().physics.as_mut();
                physics.position = HavokPosition::from_xyz(target[0], target[1], target[2]);
                physics.last_update_position = physics.position;
                physics.chr_proxy_pos_update_requested = true;
                chr.chr_ctrl
                    .as_mut()
                    .chr_proxy_flags
                    .set_position_sync_requested(true);
                return true;
            }
        }
        false
    }

    fn process_warp_plans(
        &mut self,
        manager: &mut SummonBuddyManager,
        player_position: Option<HavokPosition>,
        player_block: Option<eldenring::cs::BlockId>,
        now: Instant,
    ) {
        if self.warp_plans.is_empty() {
            return;
        }
        if let Some(player) = player_position {
            for plan in self.warp_plans.values_mut() {
                if matches!(
                    plan.purpose,
                    WarpPurpose::ReviveExact | WarpPurpose::CombatExact
                ) && !plan.destination_written
                {
                    plan.target = [player.0, player.1, player.2];
                }
            }
        }
        let mut finished = Vec::new();
        let mut fallback = Vec::new();
        for (handle, plan) in self.warp_plans.iter_mut() {
            let age = now.saturating_duration_since(plan.requested_at);
            let timeout = if matches!(plan.purpose, WarpPurpose::ReviveExact) {
                COMBAT_WARP_TIMEOUT
            } else {
                SUPPORT_WARP_TIMEOUT
            };
            if age > timeout {
                fallback.push((*handle, plan.target, plan.purpose));
                finished.push((*handle, false));
                continue;
            }
            let Some(pair) = manager
                .warp_manager
                .as_ref()
                .entries
                .iter()
                .find(|pair| pair.first == *handle)
            else {
                if age > WARP_ENTRY_WAIT {
                    fallback.push((*handle, plan.target, plan.purpose));
                    finished.push((*handle, false));
                }
                continue;
            };
            let base = std::ptr::from_ref(&pair.second).cast::<u8>().cast_mut();
            let stage = unsafe { base.add(WARP_STAGE_OFFSET).cast::<u8>().read_volatile() };
            if stage == 0
                && !plan.destination_written
                && (!plan.stage_sent || age >= WARP_STAGE_RETRY)
            {
                unsafe { base.add(WARP_STAGE_OFFSET).cast::<u8>().write_volatile(1) };
                plan.stage_sent = true;
                log_line(format_args!(
                    "persistent ash warp raised: handle={handle} purpose={:?} target=({:.2},{:.2},{:.2}) age_ms={}",
                    plan.purpose,
                    plan.target[0],
                    plan.target[1],
                    plan.target[2],
                    age.as_millis()
                ));
            } else if stage == 2 && !plan.destination_written {
                let destination = unsafe {
                    base.add(WARP_DESTINATION_OFFSET)
                        .cast::<[f32; 4]>()
                        .read_unaligned()
                };
                unsafe {
                    base.add(WARP_DESTINATION_OFFSET)
                        .cast::<[f32; 4]>()
                        .write_unaligned([
                            plan.target[0],
                            plan.target[1],
                            plan.target[2],
                            destination[3],
                        ])
                };
                plan.destination_written = true;
                log_line(format_args!(
                    "persistent ash warp destination: handle={handle} purpose={:?} target=({:.2},{:.2},{:.2}) game=({:.2},{:.2},{:.2})",
                    plan.purpose,
                    plan.target[0],
                    plan.target[1],
                    plan.target[2],
                    destination[0],
                    destination[1],
                    destination[2]
                ));
            } else if plan.destination_written && stage == 0 && age >= WARP_STAGE_FINISH {
                finished.push((*handle, true));
            }
        }
        for (handle, completed) in finished {
            let plan = self.warp_plans.remove(&handle);
            if completed && let Some(plan) = plan {
                if let Some(actual) = Self::group_position(manager, handle) {
                    let residual = distance_3d(actual, plan.target);
                    log_line(format_args!(
                        "persistent ash warp finished: handle={handle} purpose={:?} actual=({:.2},{:.2},{:.2}) target=({:.2},{:.2},{:.2}) residual={:.2}",
                        plan.purpose,
                        actual[0],
                        actual[1],
                        actual[2],
                        plan.target[0],
                        plan.target[1],
                        plan.target[2],
                        residual
                    ));
                } else {
                    log_line(format_args!(
                        "persistent ash warp finished: handle={handle} purpose={:?} group_missing=true",
                        plan.purpose
                    ));
                }
            }
        }
        for (handle, target, purpose) in fallback {
            let released_stage = manager
                .warp_manager
                .as_ref()
                .entries
                .iter()
                .find(|pair| pair.first == handle)
                .and_then(|pair| {
                    let stage = std::ptr::from_ref(&pair.second).cast::<u8>().cast_mut();
                    let before = unsafe { stage.read_volatile() };
                    if before == 1 {
                        unsafe { stage.write_volatile(0) };
                    }
                    (before == 1).then_some(before)
                });
            let same_block =
                player_block.is_some_and(|block| Self::group_block(manager, handle) == Some(block));
            if player_position.is_some() && Self::direct_teleport(manager, handle, target) {
                log_line(format_args!(
                    "persistent ash warp timeout fallback: direct teleport handle={handle} purpose={purpose:?} target=({:.2},{:.2},{:.2}) released_stage={:?} same_block={same_block}",
                    target[0], target[1], target[2], released_stage
                ));
            } else {
                log_line(format_args!(
                    "persistent ash warp timeout: handle={handle} purpose={purpose:?} target=({:.2},{:.2},{:.2}) released_stage={:?} same_block={same_block}",
                    target[0], target[1], target[2], released_stage
                ));
            }
        }
    }

    fn request_auto_summon(
        &mut self,
        manager: &mut SummonBuddyManager,
        target: AshTarget,
        player_position: Option<HavokPosition>,
        exact_spawn: bool,
        now: Instant,
    ) -> bool {
        if manager.buddy_stone_entity_id == 0 {
            return false;
        }
        // Force a fresh request transition even if the native manager kept the
        // same request id from the previous summon.
        if manager.request_summon_speffect_id == target.effect {
            manager.request_summon_speffect_id = 0;
            manager.requested_summon_goods_id = 0;
            return false;
        }
        manager.request_summon_speffect_id = target.effect;
        if target.goods > 0 {
            manager.requested_summon_goods_id = target.goods;
        }
        if let Some(pos) = player_position {
            if exact_spawn {
                manager.spawn_origin = pos;
            } else if distance_3d(
                [
                    manager.spawn_origin.0,
                    manager.spawn_origin.1,
                    manager.spawn_origin.2,
                ],
                [pos.0, pos.1, pos.2],
            ) > 12.0
            {
                manager.spawn_origin = pos;
            }
        }
        manager.item_use_cooldown_timer = 0.0;
        manager.player_has_alive_summon = false;
        manager.is_within_activation_range = true;
        manager.disappear_requested = false;
        if exact_spawn && self.revive_pending {
            self.revive_attempts = self.revive_attempts.saturating_add(1);
        }
        self.auto_request = Some((target.effect, now));
        self.request_in_flight = Some(now);
        self.last_request_at = Some(now);
        log_line(format_args!(
            "persistent ash auto summon: effect={} goods={} exact_spawn={} revive={} revive_attempt={}",
            target.effect, target.goods, exact_spawn, self.revive_pending, self.revive_attempts
        ));
        true
    }

    fn queue_transition_exact_repositions(
        &mut self,
        manager: &mut SummonBuddyManager,
        buddy_to_trigger: &HashMap<i32, i32>,
        target: AshTarget,
        player_position: Option<HavokPosition>,
        player_block: Option<eldenring::cs::BlockId>,
        dismissed_effects: &mut HashSet<i32>,
        now: Instant,
    ) {
        let Some(player) = player_position else {
            return;
        };
        let anchor = [player.0, player.1, player.2];
        let mut handles = Vec::new();
        let mut groups = 0usize;
        let mut other_block_groups = 0usize;
        for entry in manager.groups.iter() {
            for group in entry.second.iter() {
                if group.is_remote || group.disappear_requested {
                    continue;
                }
                let Some(effect) = buddy_to_trigger.get(&group.buddy_param_id).copied() else {
                    continue;
                };
                if effect != target.effect {
                    continue;
                }
                let chr = unsafe { group.chr_ins.as_ref() };
                if !chr_alive(chr) {
                    continue;
                }
                groups += 1;
                if player_block.is_some_and(|block| chr.block_id != block) {
                    other_block_groups += 1;
                    continue;
                }
                let position = chr.modules.as_ref().physics.as_ref().position;
                if distance_3d([position.0, position.1, position.2], anchor) > 2.0 {
                    handles.push(chr.field_ins_handle);
                }
            }
        }
        if groups == 0 {
            return;
        }
        if other_block_groups > 0 {
            for entry in manager.groups.iter_mut() {
                for group in entry.second.iter_mut() {
                    if group.is_remote || group.disappear_requested {
                        continue;
                    }
                    let Some(effect) = buddy_to_trigger.get(&group.buddy_param_id).copied() else {
                        continue;
                    };
                    if effect != target.effect || !chr_alive(unsafe { group.chr_ins.as_ref() }) {
                        continue;
                    }
                    group.disappear_requested = true;
                    group.disappear_delay_sec = 0.0;
                }
            }
            dismissed_effects.insert(target.effect);
            self.portal_resummon = Some((target.effect, now));
            self.suppress_deaths_until = Some(now + Duration::from_secs(3));
            self.alive_handles.clear();
            self.warp_plans.clear();
            self.combat_teleport_pending = false;
            self.combat_spots_requested = false;
            self.support_watch = None;
            self.support_stationary.clear();
            let requested = self.request_auto_summon(manager, target, player_position, true, now)
                || self.request_auto_summon(manager, target, player_position, true, now);
            self.transition_exact_pending = false;
            log_line(format_args!(
                "persistent ash portal resummon: groups={} old_block={} player_block={:?} request={} target=({:.2},{:.2},{:.2})",
                groups,
                other_block_groups,
                player_block,
                requested,
                anchor[0],
                anchor[1],
                anchor[2]
            ));
            return;
        }
        let warps = handles.len();
        for handle in handles {
            self.queue_warp(
                manager,
                handle,
                anchor,
                WarpPurpose::ReviveExact,
                now,
                player_position,
                player_block,
            );
        }
        self.transition_exact_pending = false;
        log_line(format_args!(
            "persistent ash portal follow: groups={} warps={} target=({:.2},{:.2},{:.2})",
            groups, warps, anchor[0], anchor[1], anchor[2]
        ));
    }

    fn queue_combat_teleports(
        &mut self,
        manager: &mut SummonBuddyManager,
        buddy_to_trigger: &HashMap<i32, i32>,
        spots: Option<Vec<[f32; 3]>>,
        player_position: Option<HavokPosition>,
        player_block: Option<eldenring::cs::BlockId>,
        now: Instant,
    ) {
        let Some(player) = player_position else {
            self.combat_teleport_pending = false;
            return;
        };
        let Some(spots_ready) = spots else {
            return;
        };
        let exact = [player.0, player.1, player.2];
        let mut live = Vec::new();
        for entry in manager.groups.iter() {
            for group in entry.second.iter() {
                if group.is_remote || group.disappear_requested {
                    continue;
                }
                let Some(effect) = buddy_to_trigger.get(&group.buddy_param_id).copied() else {
                    continue;
                };
                if self.target.is_some_and(|target| target.effect != effect) {
                    continue;
                }
                let chr = unsafe { group.chr_ins.as_ref() };
                if chr_alive(chr) {
                    live.push((
                        chr.field_ins_handle,
                        chr.modules.as_ref().physics.as_ref().position,
                    ));
                }
            }
        }
        let mut moved = 0usize;
        for (index, (handle, current)) in live.iter().enumerate() {
            let target = spots_ready.get(index).copied().unwrap_or(exact);
            let target_distance = distance_3d([current.0, current.1, current.2], target);
            if target_distance <= 0.75 {
                continue;
            }
            let purpose = if spots_ready.get(index).is_some() {
                WarpPurpose::CombatOpen
            } else {
                WarpPurpose::CombatExact
            };
            self.queue_warp(
                manager,
                *handle,
                target,
                purpose,
                now,
                player_position,
                player_block,
            );
            moved += 1;
        }
        self.combat_teleport_pending = false;
        log_line(format_args!(
            "persistent ash combat teleport: groups={} moved={} open_spots={} fallback_exact={}",
            live.len(),
            moved,
            spots_ready.len(),
            spots_ready.is_empty()
        ));
    }

    fn update_support_watchdog(
        &mut self,
        manager: &SummonBuddyManager,
        buddy_to_trigger: &HashMap<i32, i32>,
        dismissed_effects: &HashSet<i32>,
        player_position: Option<HavokPosition>,
        in_combat: bool,
        now: Instant,
    ) {
        if !support_watchdog_enabled() || !area_follow::support_watchdog_allowed() {
            self.support_watch = None;
            self.support_stationary.clear();
            return;
        }
        let (Some(target), Some(player)) = (self.target, player_position) else {
            self.support_watch = None;
            self.support_stationary.clear();
            return;
        };
        if !self.warp_plans.is_empty() || self.combat_teleport_pending {
            self.support_watch = None;
            self.support_stationary.clear();
            return;
        }

        let player_xyz = [player.0, player.1, player.2];
        let horizontal_threshold = if in_combat {
            support_distance()
        } else {
            support_noncombat_distance()
        };
        let stationary_wait = support_stationary_wait();
        let vertical_threshold = support_vertical_gap();
        let mut live = 0usize;
        let mut max_horizontal = 0.0f32;
        let mut max_vertical = 0.0f32;
        let mut vertical_gap = false;
        let mut stationary_due: Option<(Duration, f32, f32)> = None;
        let mut present = HashSet::new();
        for entry in manager.groups.iter() {
            for group in entry.second.iter() {
                if group.is_remote || group.disappear_requested {
                    continue;
                }
                let Some(effect) = buddy_to_trigger.get(&group.buddy_param_id).copied() else {
                    continue;
                };
                if effect != target.effect || dismissed_effects.contains(&effect) {
                    continue;
                }
                let chr = unsafe { group.chr_ins.as_ref() };
                if !chr_alive(chr) {
                    continue;
                }
                let pos = chr.modules.as_ref().physics.as_ref().position;
                let ash = [pos.0, pos.1, pos.2];
                let distance = distance_3d(ash, player_xyz);
                let vertical = (ash[1] - player_xyz[1]).abs();
                let horizontal = distance_2d([ash[0], ash[2]], [player_xyz[0], player_xyz[2]]);
                let handle = chr.field_ins_handle;
                let animation = current_animation(chr).0.rem_euclid(1_000_000);
                let combat_animation = (3000..10_000).contains(&animation);
                let free_fighting = chr
                    .special_effect
                    .as_ref()
                    .entries()
                    .any(|entry| entry.param_id == area_follow::BUDDY_NO_FOLLOW_SP_EFFECT);
                live += 1;
                present.insert(handle);
                max_horizontal = max_horizontal.max(horizontal);
                max_vertical = max_vertical.max(vertical);
                if vertical >= vertical_threshold
                    && horizontal <= SUPPORT_VERTICAL_HORIZONTAL
                    && distance >= SUPPORT_VERTICAL_MIN_DISTANCE
                {
                    vertical_gap = true;
                }

                let mut watch = self.support_stationary.get(&handle).copied();
                let eligible = distance >= SUPPORT_STATIONARY_MIN_DISTANCE
                    && !combat_animation
                    && !free_fighting;
                let waited =
                    update_stationary_watch(&mut watch, eligible, ash, now, stationary_wait);
                if let Some(watch) = watch {
                    self.support_stationary.insert(handle, watch);
                } else {
                    self.support_stationary.remove(&handle);
                }
                if let Some(waited) = waited
                    && stationary_due.is_none_or(|(best, _, _)| waited > best)
                {
                    stationary_due = Some((waited, horizontal, vertical));
                }
            }
        }
        self.support_stationary
            .retain(|handle, _| present.contains(handle));

        let far = max_horizontal >= horizontal_threshold;
        if live == 0 {
            self.support_watch = None;
            self.support_stationary.clear();
            return;
        }

        let (reason, waited, horizontal, vertical) = if far || vertical_gap {
            let wait = if vertical_gap {
                support_wait().min(SUPPORT_VERTICAL_WAIT)
            } else {
                support_wait()
            };
            let improved = self
                .support_watch
                .is_some_and(|watch| max_horizontal + 2.0 < watch.best_distance && !vertical_gap);
            if improved {
                self.support_watch = Some(SupportWatch {
                    since: now,
                    best_distance: max_horizontal,
                });
                return;
            }

            let watch = *self.support_watch.get_or_insert(SupportWatch {
                since: now,
                best_distance: max_horizontal,
            });
            if max_horizontal < watch.best_distance
                && let Some(current) = self.support_watch.as_mut()
            {
                current.best_distance = max_horizontal;
            }
            let waited = now.saturating_duration_since(watch.since);
            if waited < wait {
                return;
            }
            (
                if vertical_gap {
                    "vertical"
                } else {
                    "horizontal"
                },
                waited,
                max_horizontal,
                max_vertical,
            )
        } else {
            self.support_watch = None;
            let Some((waited, horizontal, vertical)) = stationary_due else {
                return;
            };
            ("stationary", waited, horizontal, vertical)
        };
        if self
            .support_last_warp
            .is_some_and(|last| now.saturating_duration_since(last) < SUPPORT_COOLDOWN)
        {
            return;
        }

        self.combat_teleport_pending = true;
        self.combat_spots_requested = true;
        self.support_last_warp = Some(now);
        self.support_watch = None;
        self.support_stationary.clear();
        log_line(format_args!(
            "support watchdog: queued reposition reason={reason} horizontal={horizontal:.1} vertical={vertical:.1} waited_ms={} horizontal_threshold={:.1} vertical_threshold={:.1} stationary_ms={}",
            waited.as_millis(),
            horizontal_threshold,
            support_vertical_gap(),
            support_stationary_wait().as_millis()
        ));
    }
}

pub(crate) fn update(
    state: &mut RuntimeState,
    manager: &mut SummonBuddyManager,
    buddy_to_trigger: &HashMap<i32, i32>,
    ctx: FrameContext,
) {
    let tracker = &mut state.persistent;
    let dismissed_effects = &mut state.dismissed_effects;
    let cfg = config();
    if !cfg.enabled {
        return;
    }
    let now = Instant::now();
    let manual_dismiss = MANUAL_DISMISS_EFFECT.swap(-1, Ordering::AcqRel);
    if manual_dismiss > 0
        && tracker
            .target
            .is_some_and(|target| target.effect == manual_dismiss)
    {
        tracker.clear_target();
        log_line(format_args!(
            "persistent ash target cleared by manual item dismissal: effect={manual_dismiss}"
        ));
    }
    if CLEAR_TARGET_REQUESTED.swap(false, Ordering::AcqRel) {
        tracker.clear_target();
        log_line("persistent ash target cleared by explicit dismissal");
    }
    let manager_addr = std::ptr::from_ref(manager) as usize;
    let warp_manager_addr = manager.warp_manager.as_ptr() as usize;
    if !tracker.initialized {
        tracker.initialized = true;
        tracker.manager_addr = manager_addr;
        tracker.warp_manager_addr = warp_manager_addr;
        tracker.suppress_deaths_until = Some(now + TRANSITION_SUPPRESS);
        if tracker.target.is_none() {
            let active_effect = i32::try_from(manager.active_summon_speffect_id).unwrap_or(0);
            let any_live = collect_live_effects(manager, buddy_to_trigger);
            if active_effect > 0 && any_live.contains(&active_effect) {
                tracker.target = Some(AshTarget {
                    effect: active_effect,
                    goods: manager.active_summon_goods_id,
                });
                log_line(format_args!(
                    "persistent ash adopted existing summon: effect={} goods={}",
                    active_effect, manager.active_summon_goods_id
                ));
            }
        }
    } else if tracker.manager_addr != manager_addr || tracker.warp_manager_addr != warp_manager_addr
    {
        log_line(format_args!(
            "persistent ash transition detected: manager 0x{manager_addr:x}->0x{:x}, warp_manager 0x{warp_manager_addr:x}->0x{:x}",
            tracker.manager_addr, tracker.warp_manager_addr
        ));
        tracker.manager_addr = manager_addr;
        tracker.warp_manager_addr = warp_manager_addr;
        tracker.reset_streams_after_transition(now);
    }
    if tracker
        .request_in_flight
        .is_some_and(|at| now.saturating_duration_since(at) >= REQUEST_IN_FLIGHT_TIMEOUT)
    {
        tracker.request_in_flight = None;
    }

    if let Some((effect, goods)) = ctx.manual_request {
        tracker.note_manual_request(
            effect,
            goods,
            manager,
            buddy_to_trigger,
            dismissed_effects,
            now,
        );
    }
    if let Some((effect, since)) = tracker.portal_resummon
        && now.saturating_duration_since(since) >= Duration::from_millis(1500)
    {
        dismissed_effects.remove(&effect);
        tracker.portal_resummon = None;
        log_line(format_args!(
            "persistent ash portal resummon settled: effect={effect}"
        ));
    }

    let player_pos = ctx.player_position.map(|p| [p.0, p.1, p.2]);
    let jumped = if let Some(pos) = player_pos {
        let jumped = tracker.last_player_sample.is_some_and(|(last, at)| {
            now.saturating_duration_since(at) <= Duration::from_secs(1)
                && distance_3d(last, pos) >= POSITION_TRANSITION_JUMP
        });
        tracker.last_player_sample = Some((pos, now));
        jumped
    } else {
        false
    };
    if jumped {
        log_line("persistent ash transition: large player position jump detected");
        tracker.reset_streams_after_transition(now);
    }

    let suppressed = ctx.player_dead
        || ctx.player_resting
        || tracker
            .suppress_deaths_until
            .is_some_and(|until| now < until);
    let fresh_hit =
        ctx.combat_probe.hit_by.is_some() && ctx.combat_probe.hit_by != tracker.last_hit_by;
    tracker.last_hit_by = ctx.combat_probe.hit_by;
    let combat_signal = ctx.combat_probe.active || fresh_hit;
    if ctx.player_dead || ctx.player_resting {
        tracker.alive_handles.clear();
        tracker.hold_after_death = false;
        tracker.combat_teleport_pending = false;
        tracker.combat_until = None;
        tracker.was_combat = false;
    }

    // Track real deaths before release_dead_groups marks them as disappearing.
    if let Some(target) = tracker.target {
        let (live, dead) = tracker.live_handles(manager, buddy_to_trigger);
        if !suppressed && tracker.alive_handles.is_empty() && !live.is_empty() {
            tracker.alive_handles = live.clone();
        }
        if let Some(reason) = ash_death_reason(&tracker.alive_handles, &live, &dead, suppressed) {
            log_line(format_args!(
                "persistent ash death detected: effect={} reason={} dead_groups={} previous_alive={}",
                target.effect,
                reason,
                dead.len(),
                tracker.alive_handles.len()
            ));
            apply_death_contract(
                ctx.player_data,
                cfg.penalty_percent,
                ctx.player_has_blessing,
                cfg.blessing_effect,
            );
            let revive_delay = auto_revive_cooldown();
            let followup = death_followup(cfg.auto_revive_on_death, revive_delay, now);
            tracker.alive_handles.clear();
            tracker.revive_pending = followup.revive_pending;
            tracker.revive_due = followup.revive_due;
            tracker.revive_exact_after_spawn = followup.revive_exact_after_spawn;
            tracker.revive_attempts = 0;
            tracker.hold_after_death = followup.hold_for_manual;
            tracker.auto_request = None;
            tracker.request_in_flight = None;
            tracker.warp_plans.clear();
            tracker.support_watch = None;
            tracker.support_stationary.clear();
            tracker.missing_since = None;
            log_line(format_args!(
                "persistent ash death followup: auto_revive={} revive_delay_ms={} hold_for_manual={}",
                followup.revive_pending,
                revive_delay.as_millis(),
                followup.hold_for_manual
            ));
        } else if !suppressed {
            tracker.alive_handles = live;
        }
    }

    // If no target was known yet, adopt the first local living ash.
    if tracker.target.is_none() {
        for entry in manager.groups.iter() {
            for group in entry.second.iter() {
                if group.is_remote || group.disappear_requested {
                    continue;
                }
                let effect = buddy_to_trigger
                    .get(&group.buddy_param_id)
                    .copied()
                    .unwrap_or(0);
                if effect > 0 && chr_alive(unsafe { group.chr_ins.as_ref() }) {
                    let goods = if effect
                        == i32::try_from(manager.active_summon_speffect_id).unwrap_or(0)
                    {
                        manager.active_summon_goods_id
                    } else {
                        0
                    };
                    tracker.target = Some(AshTarget { effect, goods });
                    log_line(format_args!(
                        "persistent ash adopted live group: effect={} goods={}",
                        effect, goods
                    ));
                    break;
                }
            }
            if tracker.target.is_some() {
                break;
            }
        }
    }

    // Persist the summons through death, loading/fast-travel and rest.
    if let Some(target) = tracker.target {
        let (live, _) = tracker.live_handles(manager, buddy_to_trigger);
        if !live.is_empty() {
            let active_effect = i32::try_from(manager.active_summon_speffect_id).unwrap_or(0);
            if should_restore_active_goods(
                active_effect,
                target.effect,
                manager.active_summon_goods_id,
                target.goods,
            ) {
                let previous_goods = manager.active_summon_goods_id;
                manager.active_summon_goods_id = target.goods;
                log_line(format_args!(
                    "persistent ash active goods restored: effect={} previous_goods={} active_goods={}",
                    target.effect, previous_goods, target.goods
                ));
            }
            if tracker.transition_exact_pending && !suppressed {
                tracker.queue_transition_exact_repositions(
                    manager,
                    buddy_to_trigger,
                    target,
                    ctx.player_position,
                    ctx.player_block,
                    dismissed_effects,
                    now,
                );
                if tracker.portal_resummon.is_some() {
                    return;
                }
            }
            tracker.missing_since = None;
            tracker.hold_after_death = false;
            tracker.revive_due = None;
            tracker.auto_request = None;
            tracker.request_in_flight = None;
            if tracker.revive_exact_after_spawn {
                let exact = player_pos;
                if let Some(exact) = exact {
                    let mut moved = 0usize;
                    let mut exact_handles = Vec::new();
                    for entry in manager.groups.iter() {
                        for group in entry.second.iter() {
                            if group.is_remote || group.disappear_requested {
                                continue;
                            }
                            let Some(effect) = buddy_to_trigger.get(&group.buddy_param_id).copied()
                            else {
                                continue;
                            };
                            if effect != target.effect {
                                continue;
                            }
                            let chr = unsafe { group.chr_ins.as_ref() };
                            if !chr_alive(chr) {
                                continue;
                            }
                            let pos = chr.modules.as_ref().physics.as_ref().position;
                            if distance_3d([pos.0, pos.1, pos.2], exact) <= 0.05 {
                                continue;
                            }
                            exact_handles.push(chr.field_ins_handle);
                        }
                    }
                    for handle in exact_handles {
                        tracker.queue_warp(
                            manager,
                            handle,
                            exact,
                            WarpPurpose::ReviveExact,
                            now,
                            ctx.player_position,
                            ctx.player_block,
                        );
                        moved += 1;
                    }
                    log_line(format_args!(
                        "persistent ash revive positioned: groups={} exact_warps={} attempts={} exact=({:.2},{:.2},{:.2})",
                        live.len(),
                        moved,
                        tracker.revive_attempts,
                        exact[0],
                        exact[1],
                        exact[2]
                    ));
                }
                tracker.revive_exact_after_spawn = false;
                tracker.revive_pending = false;
                tracker.revive_attempts = 0;
            }
        } else if tracker.hold_after_death {
            tracker.missing_since = None;
        } else if !ctx.player_dead && !ctx.player_resting && player_pos.is_some() {
            let transition_ready = tracker
                .suppress_deaths_until
                .is_none_or(|until| now >= until);
            if !transition_ready || tracker.request_in_flight.is_some() {
                tracker.missing_since = None;
            } else {
                if tracker.missing_since.is_none() {
                    tracker.missing_since = Some(now);
                }
                let due = if let Some(revive_due) = tracker.revive_due {
                    revive_due
                } else {
                    tracker.missing_since.unwrap_or(now) + RESUMMON_DELAY
                };
                let retry_ok = tracker
                    .last_request_at
                    .is_none_or(|last| now.saturating_duration_since(last) >= RESUMMON_RETRY);
                if now >= due && retry_ok {
                    let exact = tracker.revive_pending || tracker.transition_exact_pending;
                    let requested = tracker.request_auto_summon(
                        manager,
                        target,
                        ctx.player_position,
                        exact,
                        now,
                    );
                    if requested {
                        tracker.transition_exact_pending = false;
                    }
                    if !exact {
                        tracker.revive_due = None;
                    }
                    tracker.missing_since = Some(now);
                }
            }
        } else {
            tracker.missing_since = None;
        }
    }

    if !suppressed {
        let support_in_combat =
            combat_signal || tracker.combat_until.is_some_and(|until| now < until);
        tracker.update_support_watchdog(
            manager,
            buddy_to_trigger,
            &*dismissed_effects,
            ctx.player_position,
            support_in_combat,
            now,
        );
    }

    // Combat entry: reposition living ashes once, preferring an open spot, with
    // the player's exact coordinates as the strict fallback.
    if combat_signal {
        tracker.combat_until = Some(now + COMBAT_GRACE);
    }
    let in_combat = tracker.combat_until.is_some_and(|until| now < until)
        && !ctx.player_dead
        && !ctx.player_resting;
    if in_combat
        && !tracker.was_combat
        && tracker
            .last_combat_trigger
            .is_none_or(|last| now.saturating_duration_since(last) >= COMBAT_REARM)
        && cfg.combat_teleport
    {
        tracker.was_combat = true;
        tracker.combat_teleport_pending = true;
        tracker.combat_spots_requested = true;
        tracker.last_combat_trigger = Some(now);
        log_line("persistent ash combat entered: queued teleport near player");
    }
    if !in_combat && tracker.was_combat {
        tracker.was_combat = false;
    }
    if tracker.combat_teleport_pending {
        tracker.queue_combat_teleports(
            manager,
            buddy_to_trigger,
            ctx.combat_spots,
            ctx.player_position,
            ctx.player_block,
            now,
        );
    }

    if tracker.revive_pending
        && tracker.revive_due.is_none()
        && !ctx.player_dead
        && !ctx.player_resting
    {
        tracker.revive_due = Some(now + RESUMMON_DELAY);
    }

    tracker.process_warp_plans(manager, ctx.player_position, ctx.player_block, now);
    if suppressed {
        tracker.alive_handles.clear();
        tracker.support_watch = None;
        tracker.support_stationary.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn death_penalty_uses_current_values_and_rounding() {
        assert_eq!(reduced_by_percent(100, 40), 60);
        assert_eq!(reduced_by_percent(50, 40), 30);
        assert_eq!(reduced_by_percent(1, 40), 1);
        assert_eq!(reduced_by_percent(0, 40), 0);
        assert_eq!(reduced_by_percent(100, 0), 100);
        assert_eq!(
            death_contract_values(100, 80, 60, 40, false),
            Some((60, 48, 36))
        );
        assert_eq!(death_contract_values(100, 80, 60, 40, true), None);
    }

    #[test]
    fn replacement_never_treats_new_target_as_a_death() {
        assert!(should_replace_group(240000, 240010, false));
        assert!(!should_replace_group(240000, 240000, false));
        assert!(should_replace_group(240000, 240000, true));
    }

    #[test]
    fn manual_dismissal_clears_pending_revive_state() {
        let mut tracker = PersistentAshTracker::default();
        tracker.target = Some(AshTarget {
            effect: 403010,
            goods: 2430010,
        });
        tracker.revive_pending = true;
        tracker.revive_due = Some(Instant::now());
        tracker.portal_resummon = Some((403010, Instant::now()));
        tracker.clear_target();
        assert!(tracker.target.is_none());
        assert!(!tracker.revive_pending);
        assert!(tracker.revive_due.is_none());
        assert!(tracker.portal_resummon.is_none());
    }

    #[test]
    fn death_detection_handles_removed_group_and_ignores_transitions() {
        let handle = FieldInsHandle {
            selector: eldenring::cs::FieldInsSelector::from_parts(FieldInsType::Chr, 0, 1),
            block_id: eldenring::cs::BlockId::from(0),
        };
        let alive = HashSet::from([handle]);
        let dead = HashSet::from([handle]);
        let empty = HashSet::new();
        assert_eq!(
            ash_death_reason(&alive, &empty, &dead, false),
            Some("observed_dead_group")
        );
        assert_eq!(
            ash_death_reason(&alive, &empty, &empty, false),
            Some("previously_alive_group_vanished")
        );
        assert_eq!(ash_death_reason(&empty, &empty, &dead, false), None);
        assert_eq!(ash_death_reason(&alive, &dead, &empty, false), None);
        assert_eq!(ash_death_reason(&alive, &empty, &dead, true), None);
    }

    #[test]
    fn death_followup_schedules_exact_auto_revive() {
        let now = Instant::now();
        let delay = Duration::from_secs(15);
        let enabled = death_followup(true, delay, now);
        assert!(enabled.revive_pending);
        assert_eq!(enabled.revive_due, Some(now + delay));
        assert!(enabled.revive_exact_after_spawn);
        assert!(!enabled.hold_for_manual);

        let disabled = death_followup(false, delay, now);
        assert!(!disabled.revive_pending);
        assert_eq!(disabled.revive_due, None);
        assert!(!disabled.revive_exact_after_spawn);
        assert!(disabled.hold_for_manual);
    }

    #[test]
    fn manual_summon_is_blocked_only_during_auto_revive_cooldown() {
        let now = Instant::now();
        let delay = Duration::from_secs(20);
        let mut tracker = PersistentAshTracker::default();
        assert_eq!(tracker.manual_summon_cooldown_remaining(now), None);

        tracker.revive_pending = true;
        tracker.revive_due = Some(now + delay);
        assert_eq!(tracker.manual_summon_cooldown_remaining(now), Some(delay));
        assert_eq!(
            tracker.manual_summon_cooldown_remaining(now + Duration::from_secs(5)),
            Some(Duration::from_secs(15))
        );
        assert_eq!(tracker.manual_summon_cooldown_remaining(now + delay), None);

        tracker.revive_pending = false;
        assert_eq!(tracker.manual_summon_cooldown_remaining(now), None);
    }

    #[test]
    fn open_spot_angles_cover_all_directions() {
        assert_eq!(OPEN_SPOT_ANGLES_DEG.len(), 12);
        assert_eq!(OPEN_SPOT_ANGLES_DEG.iter().filter(|a| **a < 0.0).count(), 5);
        assert!(OPEN_SPOT_ANGLES_DEG.contains(&180.0));
        assert!(OPEN_SPOT_RADII.windows(2).all(|pair| pair[0] < pair[1]));
    }

    #[test]
    fn horizontal_forward_is_normalized() {
        let f = horizontal_forward([0.0, 0.0, 0.0, 1.0]).unwrap();
        assert!((f[0] * f[0] + f[1] * f[1] - 1.0).abs() < 1e-5);
    }

    #[test]
    fn live_ash_restores_missing_active_goods_for_vanilla_hud() {
        assert!(should_restore_active_goods(403010, 403010, -1, 2430010));
        assert!(!should_restore_active_goods(
            403010, 403010, 2430010, 2430010
        ));
        assert!(!should_restore_active_goods(403010, 257010, -1, 2430010));
        assert!(!should_restore_active_goods(403010, 403010, -1, 0));
    }

    #[test]
    fn stationary_watch_resets_after_combat_or_real_movement() {
        let start = Instant::now();
        let wait = Duration::from_secs(5);
        let position = [0.0, 0.0, 0.0];
        let mut watch = None;

        assert_eq!(
            update_stationary_watch(&mut watch, true, position, start, wait),
            None
        );
        assert_eq!(
            update_stationary_watch(
                &mut watch,
                true,
                position,
                start + Duration::from_secs(5),
                wait
            ),
            Some(Duration::from_secs(5))
        );

        assert_eq!(
            update_stationary_watch(
                &mut watch,
                false,
                position,
                start + Duration::from_secs(6),
                wait
            ),
            None
        );
        assert!(watch.is_none());

        let moved_start = start + Duration::from_secs(7);
        update_stationary_watch(&mut watch, true, position, moved_start, wait);
        assert_eq!(
            update_stationary_watch(
                &mut watch,
                true,
                [0.0, 0.0, 0.5],
                moved_start + Duration::from_secs(4),
                wait
            ),
            None
        );
        assert_eq!(
            update_stationary_watch(
                &mut watch,
                true,
                [0.0, 0.0, 1.1],
                moved_start + Duration::from_secs(5),
                wait
            ),
            None
        );
        assert_eq!(
            update_stationary_watch(
                &mut watch,
                true,
                [0.0, 0.0, 1.1],
                moved_start + Duration::from_secs(10),
                wait
            ),
            Some(Duration::from_secs(5))
        );
    }
}
