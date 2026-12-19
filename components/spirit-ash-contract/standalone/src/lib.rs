//! Standalone Multiple Spirit Ashes: DllMain reads MultipleSpiritAshes.ini
//! next to the DLL and starts the shared code (`multiple_spirit_ashes`, the
//! same code NativeTweaks.dll links in). An optional key dismisses every Ash.

use std::{
    ffi::{OsString, c_void},
    fs,
    os::windows::ffi::OsStringExt,
    path::PathBuf,
    thread,
    time::Duration,
};

use multiple_spirit_ashes::{
    FREE_FIGHTING_BOSSES, FREE_FIGHTING_EVERYWHERE, FREE_FIGHTING_OFF, NtMsaSettings,
    mark_standalone, nt_msa_dismiss_all, nt_msa_engine_patches, nt_msa_set_ash_cost_percent,
    nt_msa_set_auto_revive_cooldown_ms, nt_msa_set_auto_revive_on_death,
    nt_msa_set_buddy_stone_rules, nt_msa_set_free_fighting, nt_msa_set_noncombat_support_distance,
    nt_msa_set_persistent_ash, nt_msa_set_solid_ashes, nt_msa_set_support_stationary,
    nt_msa_set_support_watchdog, nt_msa_start,
};
use windows::Win32::{
    Foundation::{HINSTANCE, HMODULE},
    System::{LibraryLoader::GetModuleFileNameW, Threading::GetCurrentProcessId},
    UI::{
        Input::KeyboardAndMouse::GetAsyncKeyState,
        WindowsAndMessaging::{GetForegroundWindow, GetWindowThreadProcessId},
    },
};

const DLL_PROCESS_ATTACH: u32 = 1;
const CONFIG_FILE_NAME: &str = "BetterExperience.SpiritAshes.ini";
const KEY_POLL: Duration = Duration::from_millis(50);

#[unsafe(no_mangle)]
/// # Safety
/// Called by Windows when this DLL is attached to the game process.
pub unsafe extern "system" fn DllMain(hmodule: HINSTANCE, reason: u32, _: *mut c_void) -> i32 {
    if reason == DLL_PROCESS_ATTACH {
        let module = hmodule.0 as isize;
        thread::spawn(move || run(module));
    }
    1
}

struct Config {
    enabled: bool,
    max_active_ashes: u32,
    ash_cost_percent: u32,
    extra_cost_percent: u32,
    damage_reduction_percent: u32,
    hud_rows: bool,
    summon_anywhere: bool,
    keep_ashes_after_boss: bool,
    resummon_without_rest: bool,
    repeat_same_ash: bool,
    suppress_prompts: bool,
    /// RepeatSameAsh=game: a summoned ash's item is left to the game.
    item_to_game: bool,
    max_regular_ashes: u32,
    max_renowned_ashes: u32,
    solid_ashes: bool,
    free_fighting: u8,
    dismiss_all_key: Option<i32>,
    log_enabled: bool,
    persistent_ash: bool,
    death_penalty_percent: u32,
    baldachin_blessing_speffect: i32,
    combat_teleport: bool,
    support_teleport: bool,
    support_distance: f32,
    support_noncombat_distance: f32,
    support_vertical_distance: f32,
    support_wait_ms: u32,
    support_stationary_ms: u32,
    auto_revive_on_death: bool,
    auto_revive_cooldown_seconds: u32,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            enabled: true,
            max_active_ashes: 0,
            ash_cost_percent: 0,
            extra_cost_percent: 0,
            damage_reduction_percent: 0,
            hud_rows: false,
            summon_anywhere: true,
            keep_ashes_after_boss: true,
            resummon_without_rest: true,
            repeat_same_ash: false,
            suppress_prompts: false,
            item_to_game: false,
            max_regular_ashes: 0,
            max_renowned_ashes: 0,
            solid_ashes: false,
            free_fighting: FREE_FIGHTING_OFF,
            dismiss_all_key: None,
            log_enabled: false,
            persistent_ash: true,
            death_penalty_percent: 40,
            baldachin_blessing_speffect: 503370,
            combat_teleport: true,
            support_teleport: true,
            support_distance: 38.0,
            support_noncombat_distance: 52.0,
            support_vertical_distance: 5.25,
            support_wait_ms: 2200,
            support_stationary_ms: 10_000,
            auto_revive_on_death: true,
            auto_revive_cooldown_seconds: 20,
        }
    }
}

fn run(module: isize) {
    let config = module_dir(module)
        .and_then(|dir| fs::read_to_string(dir.join(CONFIG_FILE_NAME)).ok())
        .map(|text| parse_config(&text))
        .unwrap_or_default();
    // Behaviour the Hub keeps always on is always on here too.
    let settings = NtMsaSettings {
        enabled: u8::from(config.enabled),
        max_active_ashes: config.max_active_ashes,
        log_enabled: u8::from(config.log_enabled),
        toggle_dismiss: u8::from(!config.item_to_game),
        suppress_prompts: u8::from(config.suppress_prompts),
        follow_areas: 1,
        fast_dismissal: 1,
        low_fp_dismissal: 1,
        hud_rows: u8::from(config.hud_rows),
        extra_cost_percent: config.extra_cost_percent,
        damage_reduction_percent: config.damage_reduction_percent,
        repeat_same_ash: u8::from(config.repeat_same_ash),
        max_regular_ashes: config.max_regular_ashes,
        max_renowned_ashes: config.max_renowned_ashes,
    };
    mark_standalone();
    nt_msa_set_ash_cost_percent(config.ash_cost_percent);
    nt_msa_set_free_fighting(config.free_fighting);
    nt_msa_set_buddy_stone_rules(
        u8::from(config.summon_anywhere),
        u8::from(config.keep_ashes_after_boss),
        u8::from(config.resummon_without_rest),
    );
    nt_msa_set_persistent_ash(
        u8::from(config.persistent_ash),
        config.death_penalty_percent,
        config.baldachin_blessing_speffect,
        u8::from(config.combat_teleport),
    );
    nt_msa_set_auto_revive_on_death(u8::from(config.auto_revive_on_death));
    nt_msa_set_auto_revive_cooldown_ms(config.auto_revive_cooldown_seconds.saturating_mul(1_000));
    nt_msa_set_support_watchdog(
        u8::from(config.support_teleport),
        config.support_distance,
        config.support_wait_ms,
    );
    nt_msa_set_noncombat_support_distance(config.support_noncombat_distance);
    nt_msa_set_support_stationary(
        config.support_vertical_distance,
        config.support_stationary_ms,
    );
    if unsafe { nt_msa_start(module as *mut c_void, &settings) } == 0 {
        return;
    }
    // Up to 500 spirits and Summon anywhere in every area: game code patches,
    // applied once (NativeTweaks applies the same ones from its Hub).
    nt_msa_engine_patches(u8::from(config.enabled), u8::from(config.summon_anywhere));
    nt_msa_set_solid_ashes(u8::from(config.solid_ashes));
    let Some(key) = config.dismiss_all_key else {
        return;
    };
    let mut was_down = false;
    loop {
        thread::sleep(KEY_POLL);
        let down = game_has_focus() && unsafe { GetAsyncKeyState(key) } as u16 & 0x8000 != 0;
        if down && !was_down {
            nt_msa_dismiss_all();
        }
        was_down = down;
    }
}

/// Only the game's own window counts, so the key is free in other programs.
fn game_has_focus() -> bool {
    let window = unsafe { GetForegroundWindow() };
    if window.is_invalid() {
        return false;
    }
    let mut process = 0u32;
    unsafe { GetWindowThreadProcessId(window, Some(&mut process)) };
    process == unsafe { GetCurrentProcessId() }
}

fn module_dir(module: isize) -> Option<PathBuf> {
    let mut buffer = [0u16; 1024];
    let len = unsafe { GetModuleFileNameW(Some(HMODULE(module as *mut _)), &mut buffer) };
    if len == 0 || len as usize >= buffer.len() {
        return None;
    }
    PathBuf::from(OsString::from_wide(&buffer[..len as usize]))
        .parent()
        .map(PathBuf::from)
}

fn parse_config(text: &str) -> Config {
    let mut config = Config::default();
    for line in text.lines() {
        let line = line.split([';', '#']).next().unwrap_or_default().trim();
        let Some((key, value)) = line.split_once('=') else {
            continue;
        };
        let value = value.trim();
        match key.trim().to_ascii_lowercase().as_str() {
            "enabled" => config.enabled = parse_bool(value).unwrap_or(config.enabled),
            "maxactiveashes" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    // 0 = no limit (the game's spirit set is the limit: 500 spirits).
                    config.max_active_ashes = if parsed == 0 { 0 } else { parsed.clamp(2, 500) };
                }
            }
            "ashcostpercent" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    config.ash_cost_percent = parsed.min(300);
                }
            }
            "extraashcostpercent" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    config.extra_cost_percent = parsed.min(200);
                }
            }
            "damagelossperextraashpercent" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    config.damage_reduction_percent = parsed.min(20);
                }
            }
            "hudrows" => config.hud_rows = parse_bool(value).unwrap_or(config.hud_rows),
            "summonanywhere" => {
                config.summon_anywhere = parse_bool(value).unwrap_or(config.summon_anywhere)
            }
            "keepashesafterboss" => {
                config.keep_ashes_after_boss =
                    parse_bool(value).unwrap_or(config.keep_ashes_after_boss)
            }
            "resummonwithoutrest" => {
                config.resummon_without_rest =
                    parse_bool(value).unwrap_or(config.resummon_without_rest)
            }
            "repeatsameash" => {
                if value.eq_ignore_ascii_case("game") {
                    config.repeat_same_ash = false;
                    config.item_to_game = true;
                } else if let Some(parsed) = parse_bool(value) {
                    config.repeat_same_ash = parsed;
                    config.item_to_game = false;
                }
            }
            "suppressprompts" => {
                config.suppress_prompts = parse_bool(value).unwrap_or(config.suppress_prompts)
            }
            "maxregularashes" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    config.max_regular_ashes = parsed.min(100);
                }
            }
            "maxrenownedashes" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    config.max_renowned_ashes = parsed.min(100);
                }
            }
            "solidashes" => config.solid_ashes = parse_bool(value).unwrap_or(config.solid_ashes),
            "freefighting" => {
                config.free_fighting = parse_free_fighting(value).unwrap_or(config.free_fighting)
            }
            "dismissallkey" => config.dismiss_all_key = parse_key(value),
            "logenabled" => config.log_enabled = parse_bool(value).unwrap_or(config.log_enabled),
            "persistentash" => {
                config.persistent_ash = parse_bool(value).unwrap_or(config.persistent_ash)
            }
            "deathpenaltypercent" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    config.death_penalty_percent = parsed.min(100);
                }
            }
            "baldachinblessingspeffect" => {
                if let Ok(parsed) = value.parse::<i32>() {
                    config.baldachin_blessing_speffect = parsed;
                }
            }
            "combatteleport" => {
                config.combat_teleport = parse_bool(value).unwrap_or(config.combat_teleport)
            }
            "supportteleport" => {
                config.support_teleport = parse_bool(value).unwrap_or(config.support_teleport)
            }
            "supportdistance" => {
                if let Ok(parsed) = value.parse::<f32>() {
                    config.support_distance = parsed.clamp(8.0, 100.0);
                }
            }
            "supportnoncombatdistance" => {
                if let Ok(parsed) = value.parse::<f32>() {
                    config.support_noncombat_distance = parsed.clamp(8.0, 120.0);
                }
            }
            "supportwaitms" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    config.support_wait_ms = parsed.clamp(500, 10_000);
                }
            }
            "supportverticaldistance" => {
                if let Ok(parsed) = value.parse::<f32>() {
                    config.support_vertical_distance = parsed.clamp(1.0, 30.0);
                }
            }
            "supportstationaryms" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    config.support_stationary_ms = parsed.clamp(2_000, 60_000);
                }
            }
            "autoreviveondeath" => {
                config.auto_revive_on_death =
                    parse_bool(value).unwrap_or(config.auto_revive_on_death)
            }
            "autorevivecooldownseconds" => {
                if let Ok(parsed) = value.parse::<u32>() {
                    config.auto_revive_cooldown_seconds = parsed.clamp(1, 120);
                }
            }
            _ => {}
        }
    }
    config
}

fn parse_bool(value: &str) -> Option<bool> {
    match value.to_ascii_lowercase().as_str() {
        "true" | "1" | "yes" | "on" => Some(true),
        "false" | "0" | "no" | "off" => Some(false),
        _ => None,
    }
}

/// FreeFighting: everywhere (2), bosses (1) or off (0).
fn parse_free_fighting(value: &str) -> Option<u8> {
    match value.to_ascii_lowercase().as_str() {
        "everywhere" | "2" | "true" | "on" => Some(FREE_FIGHTING_EVERYWHERE),
        "bosses" | "boss" | "1" => Some(FREE_FIGHTING_BOSSES),
        "off" | "0" | "false" | "no" => Some(FREE_FIGHTING_OFF),
        _ => None,
    }
}

/// F1-F24, a letter or digit, or a virtual-key code (0x74). Empty = no key.
fn parse_key(value: &str) -> Option<i32> {
    let value = value.trim().to_ascii_uppercase();
    if value.is_empty() || value == "NONE" {
        return None;
    }
    if let Some(number) = value.strip_prefix('F').and_then(|n| n.parse::<i32>().ok()) {
        return (1..=24).contains(&number).then_some(0x70 + number - 1);
    }
    if let Some(hex) = value.strip_prefix("0X") {
        return i32::from_str_radix(hex, 16)
            .ok()
            .filter(|code| (1..=0xFE).contains(code));
    }
    let mut chars = value.chars();
    match (chars.next(), chars.next()) {
        (Some(c), None) if c.is_ascii_alphanumeric() => Some(c as i32),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ini_values_are_read_and_clamped() {
        let config = parse_config(
            "[MultipleSpiritAshes]\nEnabled=true\nMaxActiveAshes=50\nAshCostPercent=400\nExtraAshCostPercent=50\n\
             DamageLossPerExtraAshPercent=99\nHudRows=false\nSummonAnywhere=no\n\
             KeepAshesAfterBoss=yes\nResummonWithoutRest=on\nSolidAshes=true\nFreeFighting=Bosses\n\
             DismissAllKey=F5\nLogEnabled=1\nPersistentAsh=false\nCombatTeleport=no\n\
             SupportTeleport=no\nSupportDistance=4\nSupportNonCombatDistance=999\nSupportWaitMs=99999\n\
             SupportVerticalDistance=0.5\nSupportStationaryMs=99999\n\
             DeathPenaltyPercent=140\nBaldachinBlessingSpEffect=12345\nAutoReviveOnDeath=no\n\
            AutoReviveCooldownSeconds=999\nSuppressPrompts=on\n",
        );
        assert!(config.enabled);
        assert_eq!(config.max_active_ashes, 50);
        assert_eq!(config.ash_cost_percent, 300);
        assert_eq!(config.extra_cost_percent, 50);
        assert_eq!(config.damage_reduction_percent, 20);
        assert!(!config.hud_rows);
        assert!(!config.summon_anywhere);
        assert!(config.keep_ashes_after_boss);
        assert!(config.resummon_without_rest);
        assert!(config.solid_ashes);
        assert_eq!(config.free_fighting, FREE_FIGHTING_BOSSES);
        assert_eq!(config.dismiss_all_key, Some(0x74));
        assert!(config.log_enabled);
        assert!(!config.persistent_ash);
        assert!(!config.combat_teleport);
        assert!(!config.support_teleport);
        assert_eq!(config.support_distance, 8.0);
        assert_eq!(config.support_noncombat_distance, 120.0);
        assert_eq!(config.support_wait_ms, 10_000);
        assert_eq!(config.support_vertical_distance, 1.0);
        assert_eq!(config.support_stationary_ms, 60_000);
        assert_eq!(config.death_penalty_percent, 100);
        assert_eq!(config.baldachin_blessing_speffect, 12345);
        assert!(!config.auto_revive_on_death);
        assert_eq!(config.auto_revive_cooldown_seconds, 120);
        assert!(config.suppress_prompts);
    }

    #[test]
    fn support_defaults_use_requested_ranges() {
        let config = Config::default();
        assert!(!config.repeat_same_ash);
        assert!(!config.suppress_prompts);
        assert!(!config.item_to_game);
        assert_eq!(config.support_distance, 38.0);
        assert_eq!(config.support_noncombat_distance, 52.0);
        assert_eq!(config.support_vertical_distance, 5.25);
        assert_eq!(config.support_stationary_ms, 10_000);
        assert_eq!(config.auto_revive_cooldown_seconds, 20);
    }

    #[test]
    fn free_fighting_parses() {
        assert_eq!(Config::default().free_fighting, FREE_FIGHTING_OFF);
        assert_eq!(
            parse_free_fighting("Everywhere"),
            Some(FREE_FIGHTING_EVERYWHERE)
        );
        assert_eq!(parse_free_fighting("off"), Some(FREE_FIGHTING_OFF));
        assert_eq!(parse_free_fighting("1"), Some(FREE_FIGHTING_BOSSES));
        assert_eq!(parse_free_fighting("sometimes"), None);
        let kept = parse_config("FreeFighting=sometimes\n");
        assert_eq!(kept.free_fighting, FREE_FIGHTING_OFF);
    }

    #[test]
    fn repeat_same_ash_accepts_game() {
        let game = parse_config("RepeatSameAsh=game\n");
        assert!(game.item_to_game && !game.repeat_same_ash);
        let again = parse_config("RepeatSameAsh=true\n");
        assert!(again.repeat_same_ash && !again.item_to_game);
        let off = parse_config("RepeatSameAsh=false\n");
        assert!(!off.repeat_same_ash && !off.item_to_game);
    }

    #[test]
    fn keys_parse() {
        assert_eq!(parse_key("f1"), Some(0x70));
        assert_eq!(parse_key("G"), Some('G' as i32));
        assert_eq!(parse_key("0x74"), Some(0x74));
        assert_eq!(parse_key(""), None);
        assert_eq!(parse_key("F25"), None);
    }
}
