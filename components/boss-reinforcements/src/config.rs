use std::{fs, path::Path, time::Duration};

pub const INI_NAME: &str = "BetterExperience.BossReinforcements.ini";
pub const PLAN_INI_NAME: &str = "BetterExperience.BossReinforcements.Plans.ini";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Adaptive,
    Squad,
    Elites,
    MiniBoss,
}

impl Mode {
    pub fn label(self) -> &'static str {
        match self {
            Self::Adaptive => "Adaptive",
            Self::Squad => "Squad",
            Self::Elites => "Elites",
            Self::MiniBoss => "MiniBoss",
        }
    }
}

#[derive(Clone, Debug)]
pub struct ReinfConfig {
    pub enabled: bool,
    pub mode: Mode,
    pub squad_count: usize,
    pub elite_count: usize,
    pub miniboss_count: usize,
    pub max_field_units: u32,
    pub priority_plans_enabled: bool,
    pub mini_boss_cameo_chance_percent: u32,
    pub priority_cameo_chance_percent: u32,
    pub cameo_scale_percent: u32,
    pub cameo_hp_percent: u32,
    pub cameo_damage_taken_percent: u32,
    pub corrupt_size_percent: u32,
    pub corrupt_hp_percent: u32,
    pub corrupt_damage_taken_percent: u32,
    pub cameo_quote: String,
    pub prompt_style: String,
    pub fallback_modal_text_id: i32,
    pub fallback_notification_text_id: i32,
    pub squad_revives_per_minute: u32,
    pub elite_revives_per_minute: u32,
    pub miniboss_revive_seconds: u32,
    pub boss_search_radius: f32,
    pub fallback_boss_min_hp: u32,
    pub spawn_radius: f32,
    pub boss_spawn_delay_seconds: f32,
    pub player_near_spawn_delay_seconds: f32,
    pub player_exact_spawn_delay_seconds: f32,
    pub rotate_on_revive: bool,
    pub log_enabled: bool,
}

impl Default for ReinfConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            mode: Mode::Adaptive,
            squad_count: 5,
            elite_count: 2,
            miniboss_count: 1,
            max_field_units: 6,
            priority_plans_enabled: true,
            mini_boss_cameo_chance_percent: 4,
            priority_cameo_chance_percent: 12,
            cameo_scale_percent: 78,
            cameo_hp_percent: 35,
            cameo_damage_taken_percent: 150,
            corrupt_size_percent: 115,
            corrupt_hp_percent: 135,
            corrupt_damage_taken_percent: 75,
            cameo_quote: String::new(),
            prompt_style: "Auto".to_string(),
            fallback_modal_text_id: 22_230_009,
            fallback_notification_text_id: 20_600,
            squad_revives_per_minute: 3,
            elite_revives_per_minute: 1,
            miniboss_revive_seconds: 120,
            boss_search_radius: 100.0,
            fallback_boss_min_hp: 3000,
            spawn_radius: 5.2,
            boss_spawn_delay_seconds: 1.0,
            player_near_spawn_delay_seconds: 2.0,
            player_exact_spawn_delay_seconds: 3.0,
            rotate_on_revive: true,
            log_enabled: true,
        }
    }
}

impl ReinfConfig {
    pub fn load(path: &Path) -> Self {
        fs::read_to_string(path)
            .map(|text| Self::parse(&text))
            .unwrap_or_default()
    }

    pub fn parse(text: &str) -> Self {
        let mut cfg = Self::default();
        for raw in text.lines() {
            let line = raw.split([';', '#']).next().unwrap_or_default().trim();
            let Some((key, value)) = line.split_once('=') else {
                continue;
            };
            let key = key.trim().to_ascii_lowercase();
            let value = value.trim();
            match key.as_str() {
                "enabled" => {
                    if let Some(v) = parse_bool(value) {
                        cfg.enabled = v;
                    }
                }
                "mode" => {
                    cfg.mode = match value.to_ascii_lowercase().as_str() {
                        "squad" | "squad5" | "小兵" => Mode::Squad,
                        "elites" | "elite" | "精英" => Mode::Elites,
                        "miniboss" | "mini-boss" | "小boss" | "小首领" => Mode::MiniBoss,
                        _ => Mode::Adaptive,
                    };
                }
                "squadcount" => {
                    if let Ok(v) = value.parse::<usize>() {
                        cfg.squad_count = v.clamp(1, 10);
                    }
                }
                "elitecount" => {
                    if let Ok(v) = value.parse::<usize>() {
                        cfg.elite_count = v.clamp(1, 6);
                    }
                }
                "minibosscount" => {
                    if let Ok(v) = value.parse::<usize>() {
                        cfg.miniboss_count = v.clamp(1, 3);
                    }
                }
                "maxfieldunits" | "fieldunitlimit" | "g" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.max_field_units = v.clamp(1, 30);
                    }
                }
                "priorityplansenabled" | "priorityplans" => {
                    if let Some(v) = parse_bool(value) {
                        cfg.priority_plans_enabled = v;
                    }
                }
                "minibosscameochancepercent" | "cameochancepercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.mini_boss_cameo_chance_percent = v.clamp(0, 50);
                    }
                }
                "prioritycameochancepercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.priority_cameo_chance_percent = v.clamp(0, 60);
                    }
                }
                "cameoscalepercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.cameo_scale_percent = v.clamp(65, 90);
                    }
                }
                "cameohppercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.cameo_hp_percent = v.clamp(20, 100);
                    }
                }
                "cameodamagetakenpercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.cameo_damage_taken_percent = v.clamp(100, 300);
                    }
                }
                "corruptsizepercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.corrupt_size_percent = v.clamp(100, 160);
                    }
                }
                "corrupthppercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.corrupt_hp_percent = v.clamp(100, 200);
                    }
                }
                "corruptdamagetakenpercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.corrupt_damage_taken_percent = v.clamp(30, 100);
                    }
                }
                "cameoquote" => {
                    cfg.cameo_quote = value.to_string();
                }
                "promptstyle" => {
                    cfg.prompt_style = match value.to_ascii_lowercase().as_str() {
                        "modal" => "Modal",
                        "notification" => "Notification",
                        _ => "Auto",
                    }
                    .to_string();
                }
                "fallbackmodaltextid" => {
                    if let Ok(v) = value.parse::<i32>() {
                        cfg.fallback_modal_text_id = v.clamp(0, 2_000_000_000);
                    }
                }
                "fallbacknotificationtextid" => {
                    if let Ok(v) = value.parse::<i32>() {
                        cfg.fallback_notification_text_id = v.clamp(0, 2_000_000_000);
                    }
                }
                "squadrevivesperminute" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.squad_revives_per_minute = v.clamp(1, 60);
                    }
                }
                "eliterevivesperminute" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.elite_revives_per_minute = v.clamp(1, 30);
                    }
                }
                "minibossreviveseconds" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.miniboss_revive_seconds = v.clamp(10, 600);
                    }
                }
                "bosssearchradius" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.boss_search_radius = v.clamp(20.0, 200.0);
                    }
                }
                "fallbackbossminhp" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.fallback_boss_min_hp = v.clamp(500, 20_000);
                    }
                }
                "spawnradius" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.spawn_radius = v.clamp(2.8, 8.0);
                    }
                }
                "bossspawndelayseconds" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.boss_spawn_delay_seconds = v.clamp(0.0, 10.0);
                    }
                }
                "playernearspawndelayseconds" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.player_near_spawn_delay_seconds = v.clamp(0.0, 10.0);
                    }
                }
                "playerexactspawndelayseconds" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.player_exact_spawn_delay_seconds = v.clamp(0.0, 10.0);
                    }
                }
                "rotateonrevive" => {
                    if let Some(v) = parse_bool(value) {
                        cfg.rotate_on_revive = v;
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

    pub fn revive_interval(&self, mode: Mode) -> Duration {
        match mode {
            Mode::Squad | Mode::Adaptive => {
                Duration::from_millis(60_000 / u64::from(self.squad_revives_per_minute.max(1)))
            }
            Mode::Elites => {
                Duration::from_millis(60_000 / u64::from(self.elite_revives_per_minute.max(1)))
            }
            Mode::MiniBoss => Duration::from_secs(u64::from(self.miniboss_revive_seconds.max(1))),
        }
    }

    pub fn count_for(&self, mode: Mode) -> usize {
        match mode {
            Mode::Adaptive => 0,
            Mode::Squad => self.squad_count,
            Mode::Elites => self.elite_count,
            Mode::MiniBoss => self.miniboss_count,
        }
    }
}

fn parse_bool(value: &str) -> Option<bool> {
    match value.to_ascii_lowercase().as_str() {
        "true" | "1" | "yes" | "on" => Some(true),
        "false" | "0" | "no" | "off" => Some(false),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_reinforcement_settings_and_clamps() {
        let cfg = ReinfConfig::parse(
            "Enabled=false\nMode=Elites\nSquadCount=99\nEliteCount=0\nMiniBossCount=9\n\
             SquadRevivesPerMinute=0\nEliteRevivesPerMinute=99\nMiniBossReviveSeconds=1\n\
             MaxFieldUnits=99\nBossSearchRadius=999\nSpawnRadius=0\n\
             PriorityPlansEnabled=no\nMiniBossCameoChancePercent=99\n\
             PriorityCameoChancePercent=99\nCameoScalePercent=10\n\
             CameoHpPercent=5\nCameoDamageTakenPercent=500\n\
             CorruptSizePercent=250\nCorruptHpPercent=999\nCorruptDamageTakenPercent=1\n\
             BossSpawnDelaySeconds=99\nPlayerNearSpawnDelaySeconds=-1\n\
             PlayerExactSpawnDelaySeconds=4.5\nRotateOnRevive=no\nLogEnabled=no\n",
        );
        assert!(!cfg.enabled);
        assert_eq!(cfg.mode, Mode::Elites);
        assert_eq!(cfg.squad_count, 10);
        assert_eq!(cfg.elite_count, 1);
        assert_eq!(cfg.miniboss_count, 3);
        assert_eq!(cfg.max_field_units, 30);
        assert!(!cfg.priority_plans_enabled);
        assert_eq!(cfg.mini_boss_cameo_chance_percent, 50);
        assert_eq!(cfg.priority_cameo_chance_percent, 60);
        assert_eq!(cfg.cameo_scale_percent, 65);
        assert_eq!(cfg.cameo_hp_percent, 20);
        assert_eq!(cfg.cameo_damage_taken_percent, 300);
        assert_eq!(cfg.corrupt_size_percent, 160);
        assert_eq!(cfg.corrupt_hp_percent, 200);
        assert_eq!(cfg.corrupt_damage_taken_percent, 30);
        assert_eq!(cfg.squad_revives_per_minute, 1);
        assert_eq!(cfg.elite_revives_per_minute, 30);
        assert_eq!(cfg.miniboss_revive_seconds, 10);
        assert_eq!(cfg.boss_search_radius, 200.0);
        assert_eq!(cfg.spawn_radius, 2.8);
        assert_eq!(cfg.boss_spawn_delay_seconds, 10.0);
        assert_eq!(cfg.player_near_spawn_delay_seconds, 0.0);
        assert_eq!(cfg.player_exact_spawn_delay_seconds, 4.5);
        assert!(!cfg.rotate_on_revive);
        assert!(!cfg.log_enabled);
    }

    #[test]
    fn revive_cadence_is_tiered() {
        let cfg = ReinfConfig::default();
        assert_eq!(cfg.max_field_units, 6);
        assert!(cfg.priority_plans_enabled);
        assert_eq!(cfg.mini_boss_cameo_chance_percent, 4);
        assert_eq!(cfg.priority_cameo_chance_percent, 12);
        assert_eq!(cfg.cameo_scale_percent, 78);
        assert_eq!(cfg.cameo_hp_percent, 35);
        assert_eq!(cfg.cameo_damage_taken_percent, 150);
        assert_eq!(cfg.corrupt_size_percent, 115);
        assert_eq!(cfg.corrupt_hp_percent, 135);
        assert_eq!(cfg.corrupt_damage_taken_percent, 75);
        assert_eq!(cfg.boss_spawn_delay_seconds, 1.0);
        assert_eq!(cfg.player_near_spawn_delay_seconds, 2.0);
        assert_eq!(cfg.player_exact_spawn_delay_seconds, 3.0);
        assert_eq!(cfg.revive_interval(Mode::Squad), Duration::from_secs(20));
        assert_eq!(cfg.revive_interval(Mode::Elites), Duration::from_secs(60));
        assert_eq!(
            cfg.revive_interval(Mode::MiniBoss),
            Duration::from_secs(120)
        );
    }

    #[test]
    fn shipped_ini_has_documented_defaults() {
        let cfg = ReinfConfig::parse(include_str!("../BetterExperience.BossReinforcements.ini"));
        assert_eq!(cfg.max_field_units, 6);
        assert_eq!(cfg.boss_spawn_delay_seconds, 1.0);
        assert_eq!(cfg.player_near_spawn_delay_seconds, 2.0);
        assert_eq!(cfg.player_exact_spawn_delay_seconds, 3.0);
        assert_eq!(cfg.mini_boss_cameo_chance_percent, 4);
        assert_eq!(cfg.priority_cameo_chance_percent, 12);
        assert_eq!(cfg.cameo_scale_percent, 78);
        assert_eq!(cfg.corrupt_hp_percent, 135);
    }
}
