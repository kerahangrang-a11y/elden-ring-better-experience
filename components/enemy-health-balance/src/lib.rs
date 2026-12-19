use std::{
    collections::HashMap,
    ffi::c_void,
    fmt,
    fs::OpenOptions,
    io::Write,
    panic::AssertUnwindSafe,
    path::{Path, PathBuf},
    sync::{Mutex, OnceLock},
    thread,
    time::{Duration, Instant},
};

use eldenring::{
    cs::{CSTaskGroupIndex, CSTaskImp, NpcParam, SoloParamRepository},
    fd4::FD4TaskData,
};
use fromsoftware_shared::{FromStatic, SharedTaskImpExt};
use windows::Win32::{
    Foundation::{HINSTANCE, HMODULE},
    System::{LibraryLoader::GetModuleFileNameW, Threading::GetCurrentProcessId},
};

const INI_NAME: &str = "BetterExperience.EnemyHealthBalance.ini";
const LOG_NAME: &str = "BetterExperience.EnemyHealthBalance.log";
const DLL_PROCESS_ATTACH: u32 = 1;
const BUILD: &str = concat!(
    "BetterExperience.EnemyHealthBalance ",
    env!("CARGO_PKG_VERSION")
);
const ENEMY_TEAMS: [u8; 12] = [6, 7, 9, 11, 23, 24, 29, 33, 48, 50, 51, 60];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Config {
    enabled: bool,
    hp_percent: u32,
    exclude_bosses: bool,
    log_enabled: bool,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            enabled: true,
            hp_percent: 115,
            exclude_bosses: true,
            log_enabled: true,
        }
    }
}

impl Config {
    fn load(path: &Path) -> Self {
        std::fs::read_to_string(path)
            .map(|text| Self::parse(&text))
            .unwrap_or_default()
    }

    fn parse(text: &str) -> Self {
        let mut cfg = Self::default();
        for raw in text.lines() {
            let line = raw.split([';', '#']).next().unwrap_or_default().trim();
            let Some((key, value)) = line.split_once('=') else {
                continue;
            };
            let value = value.trim();
            match key.trim().to_ascii_lowercase().as_str() {
                "enabled" => {
                    if let Some(v) = parse_bool(value) {
                        cfg.enabled = v;
                    }
                }
                "enemyhppercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.hp_percent = v.clamp(100, 500);
                    }
                }
                "excludebosses" => {
                    if let Some(v) = parse_bool(value) {
                        cfg.exclude_bosses = v;
                    }
                }
                "logenabled" => {
                    if let Some(v) = parse_bool(value) {
                        cfg.log_enabled = v;
                    }
                }
                _ => {}
            }
        }
        cfg
    }
}

fn parse_bool(value: &str) -> Option<bool> {
    match value.to_ascii_lowercase().as_str() {
        "true" | "1" | "yes" | "on" => Some(true),
        "false" | "0" | "no" | "off" => Some(false),
        _ => None,
    }
}

fn is_enemy_team(team: u8) -> bool {
    ENEMY_TEAMS.contains(&team)
}

fn is_boss_row(npc_type: u8, is_soul_get_by_boss: bool) -> bool {
    npc_type == 1 || is_soul_get_by_boss
}

fn scaled_hp(original: u32, percent: u32) -> u32 {
    let value = (u64::from(original) * u64::from(percent) + 50) / 100;
    value.min(u64::from(u32::MAX)) as u32
}

struct Scaler {
    config: Config,
    next_config_check: Option<Instant>,
    next_scan: Option<Instant>,
    originals: HashMap<u32, u32>,
    applied: bool,
    last_logged_enabled: Option<bool>,
}

impl Default for Scaler {
    fn default() -> Self {
        Self {
            config: Config::default(),
            next_config_check: None,
            next_scan: None,
            originals: HashMap::new(),
            applied: false,
            last_logged_enabled: None,
        }
    }
}

static STATE: Mutex<Option<Scaler>> = Mutex::new(None);
static DLL_DIR: OnceLock<PathBuf> = OnceLock::new();
static STARTED: OnceLock<()> = OnceLock::new();

fn log_line(enabled: bool, args: fmt::Arguments<'_>) {
    if !enabled {
        return;
    }
    let Some(dir) = DLL_DIR.get() else {
        return;
    };
    if let Ok(mut file) = OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join(LOG_NAME))
    {
        let _ = writeln!(file, "{args}");
    }
}

#[unsafe(no_mangle)]
/// # Safety
/// Windows loader entry point.
pub unsafe extern "system" fn DllMain(hmodule: HINSTANCE, reason: u32, _: *mut c_void) -> i32 {
    if reason != DLL_PROCESS_ATTACH {
        return 1;
    }
    let mut buf = [0u16; 1024];
    let n = unsafe { GetModuleFileNameW(Some(HMODULE(hmodule.0)), &mut buf) } as usize;
    let path = PathBuf::from(String::from_utf16_lossy(&buf[..n]));
    if let Some(dir) = path.parent() {
        start(dir.to_path_buf());
    }
    1
}

fn start(dir: PathBuf) {
    if STARTED.set(()).is_err() {
        return;
    }
    let _ = DLL_DIR.set(dir.clone());
    let _ = std::fs::write(dir.join(LOG_NAME), "");
    log_line(
        true,
        format_args!(
            "{BUILD} loaded (pid {}) from {}",
            unsafe { GetCurrentProcessId() },
            dir.display()
        ),
    );

    thread::spawn(move || {
        let started = Instant::now();
        let mut last_error = String::new();
        let task = loop {
            match CSTaskImp::wait_for_instance(Duration::ZERO) {
                Ok(task) => break task,
                Err(error) => {
                    let error = format!("{error:?}");
                    if error != last_error {
                        log_line(true, format_args!("waiting for task scheduler: {error}"));
                        last_error = error;
                    }
                    if started.elapsed() > Duration::from_secs(180) {
                        log_line(
                            true,
                            format_args!("task scheduler unavailable after 180 s; mod inactive"),
                        );
                        return;
                    }
                    thread::sleep(Duration::from_millis(250));
                }
            }
        };
        std::mem::forget(
            task.run_recurring(frame as fn(&FD4TaskData), CSTaskGroupIndex::FrameBegin),
        );
        log_line(true, format_args!("frame task installed"));
    });
}

fn frame(_: &FD4TaskData) {
    if std::panic::catch_unwind(AssertUnwindSafe(frame_inner)).is_err() {
        log_line(true, format_args!("panic in frame task (caught)"));
    }
}

fn frame_inner() {
    let mut guard = STATE.lock().unwrap_or_else(|e| e.into_inner());
    let state = guard.get_or_insert_with(Scaler::default);
    let now = Instant::now();
    if state.next_config_check.is_none_or(|at| now >= at) {
        state.next_config_check = Some(now + Duration::from_secs(2));
        if let Some(dir) = DLL_DIR.get() {
            state.config = Config::load(&dir.join(INI_NAME));
        }
    }
    if state.last_logged_enabled != Some(state.config.enabled) {
        state.last_logged_enabled = Some(state.config.enabled);
        log_line(
            state.config.log_enabled,
            format_args!(
                "config: enabled={} enemy_hp_percent={} exclude_bosses={}",
                state.config.enabled, state.config.hp_percent, state.config.exclude_bosses
            ),
        );
    }
    if !state.config.enabled {
        if state.applied && params_ready() {
            restore_all(state);
        }
        return;
    }
    if state.applied && state.next_scan.is_some_and(|at| now < at) {
        return;
    }
    if !params_ready() {
        return;
    }
    state.next_scan = Some(now + Duration::from_secs(5));
    apply_all(state);
}

fn params_ready() -> bool {
    let Ok(repo) = (unsafe { SoloParamRepository::instance() }) else {
        return false;
    };
    repo.solo_param_holders
        .get(6)
        .and_then(|holder| holder.get_res_cap(0))
        .is_some()
}

fn apply_all(state: &mut Scaler) {
    let Ok(repo) = (unsafe { SoloParamRepository::instance_mut() }) else {
        return;
    };
    let mut scanned = 0usize;
    let mut matched = 0usize;
    let mut changed = 0usize;
    let mut skipped_boss = 0usize;
    let mut samples = Vec::new();
    let was_applied = state.applied;
    for (id, row) in repo.rows_mut::<NpcParam>() {
        scanned += 1;
        let hp = row.hp();
        if hp <= 1 || !is_enemy_team(row.team_type()) {
            continue;
        }
        if state.config.exclude_bosses && is_boss_row(row.npc_type(), row.is_soul_get_by_boss()) {
            skipped_boss += 1;
            continue;
        }
        matched += 1;
        let original = *state.originals.entry(id).or_insert(hp);
        let target = scaled_hp(original, state.config.hp_percent);
        if samples.len() < 8 {
            samples.push(format!(
                "id={id} name_id={} team={} hp={original}->{target}",
                row.name_id(),
                row.team_type()
            ));
        }
        if hp != target {
            row.set_hp(target);
            changed += 1;
        }
    }
    state.applied = true;
    if changed > 0 || !was_applied {
        log_line(
            state.config.log_enabled || changed > 0,
            format_args!(
                "scaled NpcParam.hp to {}%: scanned={} matched_enemies={} changed={} skipped_bosses={} tracked={}",
                state.config.hp_percent,
                scanned,
                matched,
                changed,
                skipped_boss,
                state.originals.len()
            ),
        );
        if !samples.is_empty() {
            log_line(
                state.config.log_enabled,
                format_args!("scaled samples: {}", samples.join(" | ")),
            );
        }
    }
}

fn restore_all(state: &mut Scaler) {
    let Ok(repo) = (unsafe { SoloParamRepository::instance_mut() }) else {
        return;
    };
    let mut restored = 0usize;
    for (id, row) in repo.rows_mut::<NpcParam>() {
        if let Some(original) = state.originals.get(&id)
            && row.hp() != *original
        {
            row.set_hp(*original);
            restored += 1;
        }
    }
    state.applied = false;
    state.next_scan = None;
    log_line(
        state.config.log_enabled,
        format_args!("enemy HP scaling disabled; restored {restored} NpcParam rows"),
    );
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn config_defaults_to_fifteen_percent_and_excludes_bosses() {
        let cfg = Config::default();
        assert!(cfg.enabled);
        assert_eq!(cfg.hp_percent, 115);
        assert!(cfg.exclude_bosses);

        let parsed =
            Config::parse("Enabled=false\nEnemyHpPercent=999\nExcludeBosses=no\nLogEnabled=0\n");
        assert!(!parsed.enabled);
        assert_eq!(parsed.hp_percent, 500);
        assert!(!parsed.exclude_bosses);
        assert!(!parsed.log_enabled);
    }

    #[test]
    fn hp_scaling_rounds_to_nearest_and_excludes_boss_flag() {
        assert_eq!(scaled_hp(100, 115), 115);
        assert_eq!(scaled_hp(101, 115), 116);
        assert_eq!(scaled_hp(1, 115), 1);
        assert!(is_boss_row(1, false));
        assert!(is_boss_row(0, true));
        assert!(!is_boss_row(0, false));
    }

    #[test]
    fn enemy_team_filter_is_explicit() {
        assert!(is_enemy_team(6));
        assert!(is_enemy_team(7));
        assert!(is_enemy_team(51));
        assert!(!is_enemy_team(0));
        assert!(!is_enemy_team(26));
        assert!(!is_enemy_team(47));
    }
}
