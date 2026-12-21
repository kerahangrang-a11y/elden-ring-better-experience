use std::{
    collections::HashSet,
    fs,
    path::Path,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use eldenring::cs::{
    BlockId, ChrIns, ChrInsExt, EnemyIns, EquipInventoryDataListEntry, EquipParamGoods,
    GaitemCategory, GaitemHandle, GameDataMan, ItemCategory, ItemId, LastAddItemResult,
    SoloParamRepository, SummonBuddyManager, WorldChrMan,
};
use fromsoftware_shared::{FromStatic, MaybeEmpty, Superclass};
use npc_spawner::{
    arena::{Arena, OneAct, PlayerView},
    catalog::{self, Entry},
    config::{AiMode, Config as SpawnConfig, Formation, Placement, Team},
    formation::Lcg,
};

use crate::{
    activation,
    config::ReinfConfig,
    log,
    reinforcements::{
        CameoBodySize, CameoRank, Slot, SpawnPlacement, SquadPosture, cameo_power, cameo_profile,
        cameo_quotes, cameo_space_available, filtered_candidates, local_zone_fallback, pick_elites,
        pick_squad, pick_strong_cameo, selection_tiers, spawn_placements_for_slots,
        world_combat_classes,
    },
    ui_prompt,
};

pub(crate) const ATTRACTION_INI_NAME: &str = "BetterExperience.SpiritAshAttraction.ini";
const ATTRACTION_TEXT_SLOT: usize = 1;
const ANNOUNCEMENT_SECONDS: f32 = 4.5;
const REGION_MAX_LEVEL: f32 = 12.0;
const RECENT_SPAWN_HISTORY: usize = 24;
const CAMEO_REWARD_TEXT_SLOT: usize = 2;
const CAMEO_INTEL_TEXT_SLOT: usize = 3;
const CAMEO_REWARD_REAPPLY_INTERVAL: Duration = Duration::from_millis(750);
const CAMEO_REWARD_REFRESH_MARGIN_SECONDS: f32 = 1.5;

#[derive(Clone, Copy)]
struct CameoBlessing {
    key: &'static str,
    name: &'static str,
    effect: &'static str,
    effects: &'static [i32],
}

const CAMEO_BLESSINGS: [CameoBlessing; 4] = [
    CameoBlessing {
        key: "warrior",
        name: "战王赐福",
        effect: "强韧、精力与近身压制得到强化",
        effects: &[1859, 1861],
    },
    CameoBlessing {
        key: "bulwark",
        name: "坚壁赐福",
        effect: "减伤与持续生命恢复得到强化",
        effects: &[1640, 1641],
    },
    CameoBlessing {
        key: "golden",
        name: "黄金赐福",
        effect: "攻防与生存获得大卢恩式的均衡提升",
        effects: &[620, 1861],
    },
    CameoBlessing {
        key: "swift",
        name: "迅影赐福",
        effect: "精力恢复加快，并获得灵巧的回避保护",
        effects: &[5601, 1540],
    },
];
const ATTRACTION_PLAN: [SquadPosture; 5] = [
    SquadPosture::Vanguard,
    SquadPosture::Vanguard,
    SquadPosture::Heavy,
    SquadPosture::Ranged,
    SquadPosture::Ranged,
];

#[derive(Clone, Debug)]
pub(crate) struct AttractionConfig {
    pub enabled: bool,
    pub roll_interval_seconds: u32,
    pub base_chance_percent: f32,
    pub region_max_bonus_percent: f32,
    pub curve_midpoint: f32,
    pub curve_steepness: f32,
    pub combat_chance_multiplier: f32,
    pub max_chance_percent: f32,
    pub region_level_override: u8,
    pub region_expected_player_level_base: f32,
    pub region_expected_player_level_step: f32,
    pub weapon_upgrade_weight: f32,
    pub ash_level_weight: f32,
    pub secondary_adjustment_cap: f32,
    pub region_expected_weapon_step: f32,
    pub region_expected_ash_step: f32,
    pub overlevel_boost_start_delta: f32,
    pub overlevel_boost_saturation_delta: f32,
    pub overlevel_boost_max_percent: f32,
    pub overlevel_boost_curve_midpoint: f32,
    pub overlevel_boost_curve_steepness: f32,
    pub region_strength_lever_percent: f32,
    pub pursuit_delta: f32,
    pub cameo_chance_percent: f32,
    pub open_area_cameo_multiplier: f32,
    pub cameo_level_bonus: u8,
    pub cameo_hp_multiplier_percent: u32,
    pub cameo_curve_bonus_percent: f32,
    pub cameo_power_spread_percent: f32,
    pub cameo_damage_taken_percent: u32,
    pub cameo_quote_overrides: Vec<(String, String)>,
    pub boss_fight_suppression: bool,
    pub non_combat_spawn_weight: u32,
    pub combat_spawn_weight: u32,
    pub max_active_weight: u32,
    pub base_enemy_hp_percent: f32,
    pub region_enemy_hp_bonus_percent: f32,
    pub max_enemy_hp_percent: f32,
    pub enemy_damage_taken_percent: u32,
    pub min_enemy_damage_taken_percent: u32,
    pub spawn_radius: f32,
    pub spawn_delay_seconds: f32,
    pub aggro_delay_near_seconds: f32,
    pub aggro_delay_far_seconds: f32,
    pub abandon_despawn_distance: f32,
    pub abandon_despawn_seconds: f32,
    pub avoided_enemy_assault_build_up_percent: f32,
    pub avoided_cameo_assault_build_up_percent: f32,
    pub assault_build_up_cap_percent: f32,
    pub killed_enemy_cameo_build_up_percent: f32,
    pub cameo_build_up_cap_percent: f32,
    pub cameo_build_up_death_loss_percent: f32,
    pub cameo_defeat_reward_enabled: bool,
    pub cameo_reward_duration_seconds: u32,
    pub cameo_reward_message: String,
    pub cameo_intel_reward_enabled: bool,
    pub cameo_intel_goods_id: u32,
    pub prompt_non_combat: String,
    pub prompt_combat: String,
    pub prompt_pursuit: String,
    pub prompt_style: String,
    pub fallback_modal_text_id: i32,
    pub fallback_notification_text_id: i32,
    pub show_prompt: bool,
    pub log_enabled: bool,
}

impl Default for AttractionConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            roll_interval_seconds: 60,
            base_chance_percent: 2.0,
            region_max_bonus_percent: 6.0,
            curve_midpoint: 0.55,
            curve_steepness: 4.0,
            combat_chance_multiplier: 3.0,
            max_chance_percent: 50.0,
            region_level_override: 0,
            region_expected_player_level_base: 10.0,
            region_expected_player_level_step: 16.0,
            weapon_upgrade_weight: 0.75,
            ash_level_weight: 1.0,
            secondary_adjustment_cap: 10.0,
            region_expected_weapon_step: 1.35,
            region_expected_ash_step: 0.9,
            overlevel_boost_start_delta: 8.0,
            overlevel_boost_saturation_delta: 24.0,
            overlevel_boost_max_percent: 20.0,
            overlevel_boost_curve_midpoint: 0.5,
            overlevel_boost_curve_steepness: 4.0,
            region_strength_lever_percent: 75.0,
            pursuit_delta: 30.0,
            cameo_chance_percent: 4.0,
            open_area_cameo_multiplier: 1.6,
            cameo_level_bonus: 1,
            cameo_hp_multiplier_percent: 400,
            cameo_curve_bonus_percent: 50.0,
            cameo_power_spread_percent: 25.0,
            cameo_damage_taken_percent: 100,
            cameo_quote_overrides: Vec::new(),
            boss_fight_suppression: true,
            non_combat_spawn_weight: 3,
            combat_spawn_weight: 6,
            max_active_weight: 10,
            base_enemy_hp_percent: 80.0,
            region_enemy_hp_bonus_percent: 20.0,
            max_enemy_hp_percent: 110.0,
            enemy_damage_taken_percent: 115,
            min_enemy_damage_taken_percent: 100,
            spawn_radius: 14.0,
            spawn_delay_seconds: 1.5,
            aggro_delay_near_seconds: 5.0,
            aggro_delay_far_seconds: 2.0,
            abandon_despawn_distance: 60.0,
            abandon_despawn_seconds: 20.0,
            avoided_enemy_assault_build_up_percent: 1.0,
            avoided_cameo_assault_build_up_percent: 8.0,
            assault_build_up_cap_percent: 15.0,
            killed_enemy_cameo_build_up_percent: 1.0,
            cameo_build_up_cap_percent: 15.0,
            cameo_build_up_death_loss_percent: 50.0,
            cameo_defeat_reward_enabled: true,
            cameo_reward_duration_seconds: 1_800,
            cameo_reward_message: "旧战落幕，战意未散——骨灰承接了「{blessing}」：{effect}。"
                .to_string(),
            cameo_intel_reward_enabled: true,
            cameo_intel_goods_id: 9_448,
            prompt_non_combat: "骨灰的微光在寂静中荡开——有东西，正循着你们的气息靠近。".to_string(),
            prompt_combat: "骨灰的余响在战尘中回荡——黑暗里，又有敌意循声逼近。".to_string(),
            prompt_pursuit: "旧日的仇家循着你的名声追来——此地，已不再是他们的界限。".to_string(),
            prompt_style: "Auto".to_string(),
            fallback_modal_text_id: 22_230_009,
            fallback_notification_text_id: 20_600,
            show_prompt: true,
            log_enabled: true,
        }
    }
}

impl AttractionConfig {
    pub(crate) fn load(path: &Path) -> Option<Self> {
        fs::read_to_string(path).ok().map(|text| Self::parse(&text))
    }

    pub(crate) fn parse(text: &str) -> Self {
        let mut cfg = Self::default();
        for raw in text.lines() {
            let line = raw.split([';', '#']).next().unwrap_or_default().trim();
            let Some((key, value)) = line.split_once('=') else {
                continue;
            };
            let value = value.trim();
            match key.trim().to_ascii_lowercase().as_str() {
                "enabled" => cfg.enabled = parse_bool(value).unwrap_or(cfg.enabled),
                "rollintervalseconds" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.roll_interval_seconds = v.clamp(30, 600);
                    }
                }
                "basechancepercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.base_chance_percent = v.clamp(0.0, 30.0);
                    }
                }
                "regionmaxbonuspercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.region_max_bonus_percent = v.clamp(0.0, 40.0);
                    }
                }
                "curvemidpoint" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.curve_midpoint = v.clamp(0.25, 0.80);
                    }
                }
                "curvesteepness" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.curve_steepness = v.clamp(1.0, 10.0);
                    }
                }
                "combatchancemultiplier" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.combat_chance_multiplier = v.clamp(1.0, 5.0);
                    }
                }
                "maxchancepercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.max_chance_percent = v.clamp(0.0, 60.0);
                    }
                }
                "regionleveloverride" => {
                    if let Ok(v) = value.parse::<u8>() {
                        cfg.region_level_override = v.min(12);
                    }
                }
                "regionexpectedplayerlevelbase" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.region_expected_player_level_base = v.clamp(1.0, 50.0);
                    }
                }
                "regionexpectedplayerlevelstep" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.region_expected_player_level_step = v.clamp(5.0, 30.0);
                    }
                }
                "weaponupgradeweight" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.weapon_upgrade_weight = v.clamp(0.0, 2.0);
                    }
                }
                "ashlevelweight" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.ash_level_weight = v.clamp(0.0, 3.0);
                    }
                }
                "secondaryadjustmentcap" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.secondary_adjustment_cap = v.clamp(0.0, 20.0);
                    }
                }
                "regionexpectedweaponstep" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.region_expected_weapon_step = v.clamp(0.0, 2.5);
                    }
                }
                "regionexpectedashstep" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.region_expected_ash_step = v.clamp(0.0, 1.2);
                    }
                }
                "overlevelbooststartdelta" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.overlevel_boost_start_delta = v.clamp(0.0, 30.0);
                    }
                }
                "overlevelboostsaturationdelta" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.overlevel_boost_saturation_delta = v.clamp(10.0, 60.0);
                    }
                }
                "overlevelboostmaxpercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.overlevel_boost_max_percent = v.clamp(0.0, 40.0);
                    }
                }
                "overlevelboostcurvemidpoint" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.overlevel_boost_curve_midpoint = v.clamp(0.25, 0.75);
                    }
                }
                "overlevelboostcurvesteepness" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.overlevel_boost_curve_steepness = v.clamp(1.0, 10.0);
                    }
                }
                "regionstrengthleverpercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.region_strength_lever_percent = v.clamp(0.0, 200.0);
                    }
                }
                "pursuitdelta" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.pursuit_delta = v.clamp(15.0, 60.0);
                    }
                }
                "cameochancepercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.cameo_chance_percent = v.clamp(0.0, 25.0);
                    }
                }
                "openareacameomultiplier" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.open_area_cameo_multiplier = v.clamp(1.0, 3.0);
                    }
                }
                "cameolevelbonus" => {
                    if let Ok(v) = value.parse::<u8>() {
                        cfg.cameo_level_bonus = v.min(3);
                    }
                }
                "cameohpmultiplierpercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.cameo_hp_multiplier_percent = v.clamp(150, 800);
                    }
                }
                "cameocurvebonuspercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.cameo_curve_bonus_percent = v.clamp(0.0, 150.0);
                    }
                }
                "cameopowerspreadpercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.cameo_power_spread_percent = v.clamp(0.0, 30.0);
                    }
                }
                "cameodamagetakenpercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.cameo_damage_taken_percent = v.clamp(50, 300);
                    }
                }
                "bossfightsuppression" => {
                    cfg.boss_fight_suppression =
                        parse_bool(value).unwrap_or(cfg.boss_fight_suppression)
                }
                "noncombatspawnweight" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.non_combat_spawn_weight = v.clamp(1, 6);
                    }
                }
                "combatspawnweight" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.combat_spawn_weight = v.clamp(1, 6);
                    }
                }
                "maxactiveweight" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.max_active_weight = v.clamp(1, 12);
                    }
                }
                "baseenemyhppercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.base_enemy_hp_percent = v.clamp(40.0, 120.0);
                    }
                }
                "regionenemyhpbonuspercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.region_enemy_hp_bonus_percent = v.clamp(0.0, 50.0);
                    }
                }
                "maxenemyhppercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.max_enemy_hp_percent = v.clamp(50.0, 150.0);
                    }
                }
                "enemydamagetakenpercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.enemy_damage_taken_percent = v.clamp(100, 200);
                    }
                }
                "minenemydamagetakenpercent" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.min_enemy_damage_taken_percent = v.clamp(50, 200);
                    }
                }
                "spawnradius" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.spawn_radius = v.clamp(6.0, 18.0);
                    }
                }
                "spawndelayseconds" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.spawn_delay_seconds = v.clamp(0.0, 10.0);
                    }
                }
                "aggrdelaynearseconds" | "aggrodelaynearseconds" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.aggro_delay_near_seconds = v.clamp(0.0, 15.0);
                    }
                }
                "aggrdelayfarseconds" | "aggrodelayfarseconds" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.aggro_delay_far_seconds = v.clamp(0.0, 15.0);
                    }
                }
                "abandondespawndistance" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.abandon_despawn_distance = v.clamp(30.0, 150.0);
                    }
                }
                "abandondespawnseconds" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.abandon_despawn_seconds = v.clamp(5.0, 120.0);
                    }
                }
                "avoidedenemyassaultbuilduppercent" | "ignoredenemycameobuilduppercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.avoided_enemy_assault_build_up_percent = v.clamp(0.0, 10.0);
                    }
                }
                "avoidedcameoassaultbuilduppercent" | "ignoredcameobuilduppercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.avoided_cameo_assault_build_up_percent = v.clamp(0.0, 25.0);
                    }
                }
                "assaultbuildupcappercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.assault_build_up_cap_percent = v.clamp(0.0, 50.0);
                    }
                }
                "killedenemycameobuilduppercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.killed_enemy_cameo_build_up_percent = v.clamp(0.0, 10.0);
                    }
                }
                "cameobuildupcappercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.cameo_build_up_cap_percent = v.clamp(0.0, 50.0);
                    }
                }
                "cameobuildupdeathlosspercent" => {
                    if let Ok(v) = value.parse::<f32>() {
                        cfg.cameo_build_up_death_loss_percent = v.clamp(0.0, 100.0);
                    }
                }
                "cameodefeatrewardenabled" => {
                    cfg.cameo_defeat_reward_enabled =
                        parse_bool(value).unwrap_or(cfg.cameo_defeat_reward_enabled);
                }
                "cameorewarddurationseconds" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.cameo_reward_duration_seconds = v.clamp(60, 7_200);
                    }
                }
                "cameorewardmessage" => {
                    if !value.is_empty() {
                        cfg.cameo_reward_message = value.to_string();
                    }
                }
                "cameointelrewardenabled" => {
                    cfg.cameo_intel_reward_enabled =
                        parse_bool(value).unwrap_or(cfg.cameo_intel_reward_enabled);
                }
                "cameointelgoodsid" => {
                    if let Ok(v) = value.parse::<u32>() {
                        cfg.cameo_intel_goods_id = v.clamp(1, 999_999);
                    }
                }
                "promptnoncombat" => {
                    if !value.is_empty() {
                        cfg.prompt_non_combat = value.to_string();
                    }
                }
                "promptcombat" => {
                    if !value.is_empty() {
                        cfg.prompt_combat = value.to_string();
                    }
                }
                "promptpursuit" => {
                    if !value.is_empty() {
                        cfg.prompt_pursuit = value.to_string();
                    }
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
                "showprompt" => cfg.show_prompt = parse_bool(value).unwrap_or(cfg.show_prompt),
                "logenabled" => cfg.log_enabled = parse_bool(value).unwrap_or(cfg.log_enabled),
                _ => {
                    let lower_key = key.trim().to_ascii_lowercase();
                    if let Some(keyword) = lower_key.strip_prefix("cameoquote.") {
                        let keyword = keyword.trim();
                        if !keyword.is_empty() && !value.is_empty() {
                            cfg.cameo_quote_overrides
                                .retain(|(existing, _)| existing != keyword);
                            cfg.cameo_quote_overrides
                                .push((keyword.to_string(), value.to_string()));
                        }
                    }
                }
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

#[derive(Clone, Copy, Debug, PartialEq)]
struct ThreatAssessment {
    player_level: u32,
    weapon_level: u32,
    ash_level: u32,
    expected_player_level: f32,
    expected_weapon_level: f32,
    expected_ash_level: f32,
    secondary_adjustment: f32,
    effective_level: f32,
    overlevel_delta: f32,
    boost_curve: f32,
    region_strength_lever: f32,
    effective_region_level: f32,
    y_boost_percent: f32,
    pursuit: bool,
    target_region_level: u8,
}

fn expected_player_level(region_level: u8, config: &AttractionConfig) -> f32 {
    config.region_expected_player_level_base
        + f32::from(region_level.clamp(1, 12) - 1) * config.region_expected_player_level_step
}

fn expected_weapon_level(region_level: u8, config: &AttractionConfig) -> f32 {
    ((f32::from(region_level.clamp(1, 12) - 1) * config.region_expected_weapon_step).round())
        .clamp(0.0, 25.0)
}

fn expected_ash_level(region_level: u8, config: &AttractionConfig) -> f32 {
    ((f32::from(region_level.clamp(1, 12) - 1) * config.region_expected_ash_step).round())
        .clamp(0.0, 10.0)
}

fn player_strength_region_level(effective_level: f32, config: &AttractionConfig) -> f32 {
    (1.0 + (effective_level - config.region_expected_player_level_base)
        / config.region_expected_player_level_step.max(1.0))
    .max(1.0)
}

fn assess_threat(
    region_level: u8,
    player_level: u32,
    weapon_level: u32,
    ash_level: u32,
    config: &AttractionConfig,
) -> ThreatAssessment {
    let expected_player = expected_player_level(region_level, config);
    let expected_weapon = expected_weapon_level(region_level, config);
    let expected_ash = expected_ash_level(region_level, config);
    let raw_adjustment = (weapon_level as f32 - expected_weapon) * config.weapon_upgrade_weight
        + (ash_level as f32 - expected_ash) * config.ash_level_weight;
    let secondary_adjustment = raw_adjustment.clamp(
        -config.secondary_adjustment_cap,
        config.secondary_adjustment_cap,
    );
    let effective_level = player_level as f32 + secondary_adjustment;
    let overlevel_delta = effective_level - expected_player;
    let boost_curve = if overlevel_delta <= config.overlevel_boost_start_delta {
        0.0
    } else {
        let span =
            (config.overlevel_boost_saturation_delta - config.overlevel_boost_start_delta).max(1.0);
        let t = ((overlevel_delta - config.overlevel_boost_start_delta) / span).clamp(0.0, 1.0);
        normalized_logistic(
            t,
            config.overlevel_boost_curve_midpoint,
            config.overlevel_boost_curve_steepness,
        )
    };
    let y_boost_percent = config.overlevel_boost_max_percent * boost_curve;
    let player_region_level =
        player_strength_region_level(effective_level, config).max(f32::from(region_level));
    let region_strength_lever = (player_region_level - f32::from(region_level))
        * config.region_strength_lever_percent
        / 100.0;
    let effective_region_level = f32::from(region_level) + region_strength_lever;
    let pursuit = overlevel_delta >= config.pursuit_delta;
    let target_region_level = if pursuit {
        region_level_for_effective_player_level(effective_level, config)
    } else {
        region_level
    };
    ThreatAssessment {
        player_level,
        weapon_level,
        ash_level,
        expected_player_level: expected_player,
        expected_weapon_level: expected_weapon,
        expected_ash_level: expected_ash,
        secondary_adjustment,
        effective_level,
        overlevel_delta,
        boost_curve,
        region_strength_lever,
        effective_region_level,
        y_boost_percent,
        pursuit,
        target_region_level,
    }
}

fn neutral_threat_assessment(region_level: u8, config: &AttractionConfig) -> ThreatAssessment {
    let expected_player = expected_player_level(region_level, config);
    let expected_weapon = expected_weapon_level(region_level, config);
    let expected_ash = expected_ash_level(region_level, config);
    ThreatAssessment {
        player_level: expected_player.round().max(1.0) as u32,
        weapon_level: expected_weapon.round().clamp(0.0, 25.0) as u32,
        ash_level: expected_ash.round().clamp(0.0, 10.0) as u32,
        expected_player_level: expected_player,
        expected_weapon_level: expected_weapon,
        expected_ash_level: expected_ash,
        secondary_adjustment: 0.0,
        effective_level: expected_player,
        overlevel_delta: 0.0,
        boost_curve: 0.0,
        region_strength_lever: 0.0,
        effective_region_level: f32::from(region_level),
        y_boost_percent: 0.0,
        pursuit: false,
        target_region_level: region_level,
    }
}

fn region_level_for_effective_player_level(effective_level: f32, config: &AttractionConfig) -> u8 {
    let index = ((effective_level - config.region_expected_player_level_base)
        / config.region_expected_player_level_step.max(1.0))
    .round() as i32;
    (index + 1).clamp(1, 12) as u8
}

pub(crate) fn current_player_strength_region_level(
    local_region: u8,
    config: &AttractionConfig,
) -> Option<f32> {
    let (player_level, weapon_level, ash_level) = read_player_progress()?;
    let nominal_region = player_strength_region_level(player_level as f32, config)
        .round()
        .clamp(1.0, 12.0) as u8;
    let expected_weapon = expected_weapon_level(nominal_region, config);
    let expected_ash = expected_ash_level(nominal_region, config);
    let secondary = ((weapon_level as f32 - expected_weapon) * config.weapon_upgrade_weight
        + (ash_level as f32 - expected_ash) * config.ash_level_weight)
        .clamp(
            -config.secondary_adjustment_cap,
            config.secondary_adjustment_cap,
        );
    let raw_region = player_strength_region_level(player_level as f32 + secondary, config);
    let lever_gap = (raw_region.max(f32::from(local_region)) - f32::from(local_region)).max(0.0);
    Some(
        f32::from(local_region)
            + lever_gap * config.region_strength_lever_percent.clamp(0.0, 200.0) / 100.0,
    )
}

fn read_player_progress() -> Option<(u32, u32, u32)> {
    let game_data = unsafe { GameDataMan::instance() }.ok()?;
    let player_data = game_data.main_player_game_data.as_ref();
    Some((
        player_data.level,
        u32::from(player_data.matching_weapon_level),
        u32::from(player_data.matchmaking_spirit_ashes_level),
    ))
}

fn normalized_logistic(value: f32, midpoint: f32, steepness: f32) -> f32 {
    let logistic = |x: f32| 1.0 / (1.0 + (-steepness * (x - midpoint)).exp());
    let low = logistic(0.0);
    let span = logistic(1.0) - low;
    if span.abs() < 1e-6 {
        0.0
    } else {
        ((logistic(value.max(0.0)) - low) / span).clamp(0.0, 1.5)
    }
}

struct TrackedUnit {
    id: u32,
    npc_id: u32,
    weight: u32,
    activate_at: Option<Instant>,
    aggro_delay: Duration,
    cameo: bool,
    force_full_hp: bool,
    abandoned_since: Option<Instant>,
}

struct PendingUnit {
    npc_id: u32,
    weight: u32,
    delay: Duration,
    cameo: bool,
    force_full_hp: bool,
}

struct CameoPlan {
    slot_index: usize,
    base_level: f32,
    cameo_level: f32,
    rank: CameoRank,
    body_size: CameoBodySize,
    open_area: bool,
    cameo_chance_percent: f32,
    native_power_score: f32,
    native_power_multiplier: f32,
    absolute_hp_budget_percent: f32,
    reference_hp: u32,
    cameo_native_hp: u32,
    target_hp: i32,
    hp_multiplier_percent: u32,
    quote: String,
}

fn event_slot_hp_multiplier(
    slot_index: usize,
    cameo: Option<&CameoPlan>,
    enemy_hp_percent: u32,
) -> u32 {
    cameo
        .filter(|plan| plan.slot_index == slot_index)
        .map_or(enemy_hp_percent, |plan| plan.hp_multiplier_percent)
}

struct AttractionEvent {
    units: Vec<TrackedUnit>,
    pending: Vec<PendingUnit>,
}

impl AttractionEvent {
    fn active_weight(&self) -> u32 {
        self.units.iter().map(|unit| unit.weight).sum::<u32>()
            + self.pending.iter().map(|unit| unit.weight).sum::<u32>()
    }

    fn is_empty(&self) -> bool {
        self.units.is_empty() && self.pending.is_empty()
    }
}

pub(crate) struct Controller {
    config: Option<AttractionConfig>,
    config_logged: bool,
    activation_gate: activation::Gate,
    next_config_check: Option<Instant>,
    next_roll_at: Option<Instant>,
    event: Option<AttractionEvent>,
    announcement_until: Option<Instant>,
    last_region_level: Option<u8>,
    assault_build_up_percent: f32,
    cameo_build_up_percent: f32,
    death_buildup_penalty_applied: bool,
    recent_spawn_ids: Vec<u32>,
    cameo_reward_index: Option<usize>,
    cameo_reward_until: Option<Instant>,
    cameo_reward_last_apply: Option<Instant>,
    reward_announcement_until: Option<Instant>,
    last_blessing_index: Option<usize>,
    intel_reward_attempted: bool,
    pending_intel_notice: Option<String>,
    intel_notice_until: Option<Instant>,
}

impl Default for Controller {
    fn default() -> Self {
        Self {
            config: None,
            config_logged: false,
            activation_gate: activation::Gate::Legacy,
            next_config_check: None,
            next_roll_at: None,
            event: None,
            announcement_until: None,
            last_region_level: None,
            assault_build_up_percent: 0.0,
            cameo_build_up_percent: 0.0,
            death_buildup_penalty_applied: false,
            recent_spawn_ids: Vec::new(),
            cameo_reward_index: None,
            cameo_reward_until: None,
            cameo_reward_last_apply: None,
            reward_announcement_until: None,
            last_blessing_index: None,
            intel_reward_attempted: false,
            pending_intel_notice: None,
            intel_notice_until: None,
        }
    }
}

impl Controller {
    pub(crate) fn reset(&mut self) {
        ui_prompt::clear(ATTRACTION_TEXT_SLOT);
        ui_prompt::clear(CAMEO_REWARD_TEXT_SLOT);
        ui_prompt::clear(CAMEO_INTEL_TEXT_SLOT);
        self.next_roll_at = None;
        self.event = None;
        self.announcement_until = None;
        self.reward_announcement_until = None;
        self.pending_intel_notice = None;
        self.intel_notice_until = None;
        self.last_region_level = None;
        self.death_buildup_penalty_applied = false;
    }

    pub(crate) fn is_active(&self) -> bool {
        self.event.is_some() || self.next_roll_at.is_some() || self.cameo_reward_until.is_some()
    }

    pub(crate) fn tick(
        &mut self,
        world: &mut WorldChrMan,
        arena: &mut Arena,
        player: &PlayerView,
        block_id: BlockId,
        player_dead: bool,
    ) {
        let now = Instant::now();
        if self.next_config_check.is_none_or(|next| now >= next) {
            self.next_config_check = Some(now + Duration::from_secs(1));
            let snapshot = log::dir()
                .map(activation::load)
                .unwrap_or(activation::SnapshotState::Missing);
            let gate = snapshot.gate(activation::ATTRACTION_ACTIVATION_ID);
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
                    format_args!("spirit ash attraction activation gate: {gate:?}{detail}"),
                );
            }
            self.config = if gate == activation::Gate::Inactive {
                None
            } else {
                log::dir().and_then(|dir| AttractionConfig::load(&dir.join(ATTRACTION_INI_NAME)))
            };
            if self.config.is_some() != self.config_logged {
                self.config_logged = self.config.is_some();
                log::line(
                    true,
                    format_args!(
                        "spirit ash attraction: {}",
                        if self.config_logged {
                            "config loaded"
                        } else {
                            "config missing or disabled"
                        }
                    ),
                );
            }
        }
        let Some(config) = self.config.clone().filter(|cfg| cfg.enabled) else {
            if self.cameo_reward_until.is_some() {
                self.clear_cameo_reward(world, "mod_disabled");
            }
            if self.event.is_some() {
                clear_event(world, arena, player, "config disabled", &mut self.event);
            }
            ui_prompt::clear(ATTRACTION_TEXT_SLOT);
            ui_prompt::clear(CAMEO_REWARD_TEXT_SLOT);
            ui_prompt::clear(CAMEO_INTEL_TEXT_SLOT);
            self.next_roll_at = None;
            self.announcement_until = None;
            self.reward_announcement_until = None;
            self.pending_intel_notice = None;
            self.intel_notice_until = None;
            return;
        };
        self.update_cameo_reward(world, &config, now);
        if self
            .reward_announcement_until
            .is_some_and(|until| now >= until)
        {
            ui_prompt::clear(CAMEO_REWARD_TEXT_SLOT);
            self.reward_announcement_until = None;
        }
        if self.intel_notice_until.is_some_and(|until| now >= until) {
            ui_prompt::clear(CAMEO_INTEL_TEXT_SLOT);
            self.intel_notice_until = None;
        }
        if self.reward_announcement_until.is_none()
            && self.intel_notice_until.is_none()
            && let Some(line) = self.pending_intel_notice.take()
        {
            if ui_prompt::show(
                CAMEO_INTEL_TEXT_SLOT,
                &line,
                config.fallback_notification_text_id,
            )
            .is_some()
            {
                self.intel_notice_until = Some(now + Duration::from_secs_f32(ANNOUNCEMENT_SECONDS));
            }
        }

        if self.announcement_until.is_some_and(|until| now >= until) {
            ui_prompt::clear(ATTRACTION_TEXT_SLOT);
            self.announcement_until = None;
        }

        if !player_dead {
            self.death_buildup_penalty_applied = false;
        }
        let resting = world
            .main_player
            .as_ref()
            .is_some_and(|player| player_resting(&player.chr_ins));
        if player_dead || resting {
            if player_dead && !self.death_buildup_penalty_applied {
                let before = self.cameo_build_up_percent;
                let after = decay_cameo_build_up(before, config.cameo_build_up_death_loss_percent);
                self.cameo_build_up_percent = after;
                self.death_buildup_penalty_applied = true;
                if after < before {
                    log::line(
                        config.log_enabled,
                        format_args!(
                            "spirit ash attraction cameo buildup decayed: source=player_death loss_percent={:.1}% total={:.1}%->{:.1}%",
                            config.cameo_build_up_death_loss_percent, before, after
                        ),
                    );
                }
            }
            if self.event.is_some() {
                let reason = if player_dead {
                    "player dead"
                } else {
                    "resting"
                };
                if resting && !player_dead {
                    let (cleared_enemies, cleared_cameos) =
                        self.event.as_ref().map_or((0, 0), |event| {
                            resting_cleared_counts(event, |id| {
                                arena
                                    .spawned
                                    .iter()
                                    .find(|spawned| spawned.id == id)
                                    .is_some_and(|spawned| {
                                        !spawned.dead
                                            && world
                                                .chr_ins_by_handle(&spawned.handle)
                                                .is_some_and(|chr| chr.modules.data.hp > 0)
                                    })
                            })
                        });
                    if cleared_enemies > 0 || cleared_cameos > 0 {
                        let added = cleared_enemies as f32
                            * config.avoided_enemy_assault_build_up_percent
                            + cleared_cameos as f32 * config.avoided_cameo_assault_build_up_percent;
                        let before = self.assault_build_up_percent;
                        self.assault_build_up_percent = accumulate_assault_build_up(
                            before,
                            cleared_enemies,
                            cleared_cameos,
                            &config,
                        );
                        log::line(
                            config.log_enabled,
                            format_args!(
                                "spirit ash attraction assault buildup: source=resting cleared_enemies={} cleared_cameos={} added={:.1}% total={:.1}%->{:.1}% cap={:.1}%",
                                cleared_enemies,
                                cleared_cameos,
                                added,
                                before,
                                self.assault_build_up_percent,
                                config.assault_build_up_cap_percent
                            ),
                        );
                    }
                }
                clear_event(world, arena, player, reason, &mut self.event);
            }
            self.next_roll_at = None;
            return;
        }

        if arena.creator == 0 || !catalog::is_built() {
            return;
        }

        let boss_fight =
            boss_fight_active().unwrap_or(false) || crate::reinforcements::boss_bar_active(world);
        if boss_fight && config.boss_fight_suppression {
            if self.event.is_some() {
                clear_event(
                    world,
                    arena,
                    player,
                    "boss fight suppression",
                    &mut self.event,
                );
            }
            if self.announcement_until.is_some() {
                ui_prompt::clear(ATTRACTION_TEXT_SLOT);
                self.announcement_until = None;
            }
            if self.next_roll_at.is_some_and(|deadline| now >= deadline) {
                self.next_roll_at =
                    Some(now + Duration::from_secs(u64::from(config.roll_interval_seconds)));
                log::line(
                    config.log_enabled,
                    format_args!(
                        "spirit ash attraction roll skipped: boss fight suppression next_check={}s",
                        config.roll_interval_seconds
                    ),
                );
            }
            return;
        }

        self.track_pending_and_activate(world, arena, &config, now);
        self.remove_dead_units(world, arena, player, &config, now);

        if !ash_following(world) {
            self.next_roll_at = None;
            return;
        }
        if self.next_roll_at.is_none() {
            let deadline = now + Duration::from_secs(u64::from(config.roll_interval_seconds));
            self.next_roll_at = Some(deadline);
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction timer armed: next_check={}s interval={}s",
                    config.roll_interval_seconds, config.roll_interval_seconds
                ),
            );
            return;
        }
        if self.next_roll_at.is_some_and(|deadline| now < deadline) {
            return;
        }

        self.next_roll_at =
            Some(now + Duration::from_secs(u64::from(config.roll_interval_seconds)));
        let in_combat = boss_fight || player.target.is_some();
        let (region_level, region_source) = detect_region_level(world, player.pos, &config);
        if self.last_region_level != Some(region_level) {
            self.last_region_level = Some(region_level);
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction region: level={} source={} zones_or_override",
                    region_level, region_source
                ),
            );
        }
        let curve = region_curve(f32::from(region_level), &config);
        let chance = effective_chance_percent(
            region_level,
            in_combat,
            self.assault_build_up_percent,
            &config,
        );
        let progress = read_player_progress();
        let threat = progress.map_or_else(
            || neutral_threat_assessment(region_level, &config),
            |(level, weapon, ash)| assess_threat(region_level, level, weapon, ash, &config),
        );
        let seed = runtime_seed(player.pos, region_level);
        let mut roll_rng = Lcg(seed | 1);
        let roll = roll_rng.next_f32() * 100.0;
        let success = roll < chance;
        log::line(
            config.log_enabled,
            format_args!(
                "spirit ash attraction roll: region={} curve={:.3} combat={} roll={:.2}% chance={:.2}% assault_buildup={:.1}% cameo_buildup={:.1}% result={} profile={} player_level={} weapon=+{} ash=+{} expected_player={:.1} expected_weapon=+{:.1} expected_ash=+{:.1} secondary_adjust={:+.1} effective_level={:.1} overlevel_delta={:+.1} region_strength_lever={:+.2} effective_region={:.2} Y={:.1}% pursuit={} target_region={}",
                region_level,
                curve,
                in_combat,
                roll,
                chance,
                self.assault_build_up_percent,
                self.cameo_build_up_percent,
                if success { "success" } else { "miss" },
                if progress.is_some() {
                    "live"
                } else {
                    "unavailable"
                },
                threat.player_level,
                threat.weapon_level,
                threat.ash_level,
                threat.expected_player_level,
                threat.expected_weapon_level,
                threat.expected_ash_level,
                threat.secondary_adjustment,
                threat.effective_level,
                threat.overlevel_delta,
                threat.region_strength_lever,
                threat.effective_region_level,
                threat.y_boost_percent,
                threat.pursuit,
                threat.target_region_level
            ),
        );
        if !success {
            return;
        }

        let desired_weight = if in_combat {
            config.combat_spawn_weight
        } else {
            config.non_combat_spawn_weight
        };
        let current_weight = self
            .event
            .as_ref()
            .map_or(0, AttractionEvent::active_weight);
        if current_weight + desired_weight > config.max_active_weight {
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction spawn deferred: weight={} + {} > max_active={}",
                    current_weight, desired_weight, config.max_active_weight
                ),
            );
            return;
        }

        let enemy_region_level = threat
            .effective_region_level
            .min(REGION_MAX_LEVEL)
            .max(f32::from(threat.target_region_level));
        let cameo_base_level = threat
            .effective_region_level
            .max(f32::from(threat.target_region_level));
        let mut slots = select_event_units(
            world,
            player.pos,
            block_id,
            desired_weight,
            seed.rotate_left(13) ^ 0xA5A5_5A5A_9E37_79B9,
            threat.pursuit.then_some(threat.target_region_level),
            &self.recent_spawn_ids,
        );
        if slots.is_empty() {
            log::line(
                config.log_enabled,
                format_args!("spirit ash attraction spawn failed: no local enemy candidates"),
            );
            return;
        }
        let cameo_plan = maybe_apply_cameo(
            world,
            player,
            &mut slots,
            cameo_base_level,
            threat.y_boost_percent,
            &config,
            seed.rotate_left(31) ^ 0xD6E8_FEB8_6659_FD93,
            self.cameo_build_up_percent,
            &self.recent_spawn_ids,
        );
        let enemy_hp_percent =
            event_hp_percent(enemy_region_level, threat.y_boost_percent, &config);
        let minimum_damage_taken = config
            .min_enemy_damage_taken_percent
            .min(config.enemy_damage_taken_percent);
        let enemy_damage_taken =
            ((config.enemy_damage_taken_percent as f32 - threat.y_boost_percent).round() as u32)
                .clamp(minimum_damage_taken, config.enemy_damage_taken_percent);
        let (queued, pending_units) = queue_event_spawns(
            world,
            arena,
            player,
            &config,
            &slots,
            enemy_hp_percent,
            enemy_damage_taken,
            cameo_plan.as_ref(),
            seed,
        );
        if queued > 0 {
            let queued_ids: Vec<u32> = pending_units.iter().map(|unit| unit.npc_id).collect();
            let event = self.event.get_or_insert_with(|| AttractionEvent {
                units: Vec::new(),
                pending: Vec::new(),
            });
            let cameo_queued = pending_units.iter().any(|unit| unit.cameo);
            event.pending.extend(pending_units);
            remember_spawned_ids(&mut self.recent_spawn_ids, &queued_ids);
            if cameo_queued && self.cameo_build_up_percent > 0.0 {
                log::line(
                    config.log_enabled,
                    format_args!(
                        "spirit ash attraction cameo buildup cleared: source=cameo_spawned value={:.1}% -> 0.0%",
                        self.cameo_build_up_percent
                    ),
                );
                self.cameo_build_up_percent = 0.0;
            }
            let line = cameo_plan
                .as_ref()
                .map_or_else(
                    || attraction_prompt(&config, in_combat, threat.pursuit),
                    |plan| plan.quote.as_str(),
                )
                .to_string();
            let (shown, style, text_source) = if config.show_prompt {
                ui_prompt::show_for(
                    ATTRACTION_TEXT_SLOT,
                    &line,
                    &config.prompt_style,
                    !in_combat,
                    config.fallback_modal_text_id,
                    config.fallback_notification_text_id,
                    config.log_enabled,
                )
            } else {
                (false, "disabled", "disabled")
            };
            if shown && style == "notification" {
                self.announcement_until = Some(now + Duration::from_secs_f32(ANNOUNCEMENT_SECONDS));
            }
            let cameo_log = cameo_plan.as_ref().map_or_else(
                || "none".to_string(),
                |plan| {
                    format!(
                        "slot={} rank={} size={} shape={} chance={:.2}% native_score={:.3} native_power={:.3}x base_level={:.2} cameo_level={:.2} absolute_budget={:.1}% reference_hp={} cameo_native_hp={} hp_multiplier={}% target_hp={}",
                        plan.slot_index,
                        plan.rank.label(),
                        plan.body_size.label(),
                        if plan.open_area { "open" } else { "constrained" },
                        plan.cameo_chance_percent,
                        plan.native_power_score,
                        plan.native_power_multiplier,
                        plan.base_level,
                        plan.cameo_level,
                        plan.absolute_hp_budget_percent,
                        plan.reference_hp,
                        plan.cameo_native_hp,
                        plan.hp_multiplier_percent,
                        plan.target_hp
                    )
                },
            );
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction spawned: units={} combat={} region={} enemy_region={:.2} region_strength_lever={:+.2} pursuit={} Y={:.1}% enemy_hp={}% enemy_damage_taken={}% cameo={} prompt_shown={} prompt_style={} prompt_text={} line=\"{}\"",
                    queued,
                    in_combat,
                    region_level,
                    enemy_region_level,
                    threat.region_strength_lever,
                    threat.pursuit,
                    threat.y_boost_percent,
                    enemy_hp_percent,
                    enemy_damage_taken,
                    cameo_log,
                    shown,
                    style,
                    text_source,
                    if config.show_prompt {
                        line.as_str()
                    } else {
                        ""
                    }
                ),
            );
        }
    }

    fn track_pending_and_activate(
        &mut self,
        world: &mut WorldChrMan,
        arena: &mut Arena,
        config: &AttractionConfig,
        now: Instant,
    ) {
        let Some(event) = self.event.as_mut() else {
            return;
        };
        let assigned: HashSet<u32> = event.units.iter().map(|unit| unit.id).collect();
        let mut unresolved = Vec::new();
        for pending in event.pending.drain(..) {
            let found = arena
                .spawned
                .iter()
                .find(|spawned| {
                    !assigned.contains(&spawned.id)
                        && !spawned.dead
                        && spawned.template.npc_param_id == pending.npc_id as i32
                })
                .map(|spawned| (spawned.id, spawned.handle));
            if let Some((id, handle)) = found {
                if pending.force_full_hp {
                    if let Some(chr) = world.chr_ins_by_handle_mut(&handle) {
                        chr.modules.data.hp = chr.modules.data.max_hp;
                    }
                }
                event.units.push(TrackedUnit {
                    id,
                    npc_id: pending.npc_id,
                    weight: pending.weight,
                    activate_at: Some(now + pending.delay),
                    aggro_delay: pending.delay,
                    cameo: pending.cameo,
                    force_full_hp: pending.force_full_hp,
                    abandoned_since: None,
                });
            } else {
                unresolved.push(pending);
            }
        }
        event.pending = unresolved;

        let mut activated = Vec::new();
        for unit in &mut event.units {
            let Some(activate_at) = unit.activate_at else {
                continue;
            };
            if ui_prompt::modal_open() {
                unit.activate_at = Some(now + Duration::from_secs_f32(config.spawn_delay_seconds));
                continue;
            }
            if now < activate_at {
                continue;
            }
            if unit.force_full_hp {
                if let Some(handle) = arena
                    .spawned
                    .iter()
                    .find(|spawned| spawned.id == unit.id)
                    .map(|spawned| spawned.handle)
                {
                    if let Some(chr) = world.chr_ins_by_handle_mut(&handle) {
                        let before = chr.modules.data.hp;
                        let max_hp = chr.modules.data.max_hp;
                        if before != max_hp {
                            chr.modules.data.hp = max_hp;
                            log::line(
                                config.log_enabled,
                                format_args!(
                                    "spirit ash attraction full hp realigned before activation: spawned_id={} npc={} hp={}->{}",
                                    unit.id, unit.npc_id, before, max_hp
                                ),
                            );
                        }
                    }
                }
            }
            if arena.set_ai_one(unit.id, AiMode::Active, world) {
                unit.activate_at = None;
                activated.push((unit.npc_id, unit.aggro_delay));
            }
        }
        for (npc_id, aggro_delay) in activated {
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction unit acting: npc={} aggro_delay={:.1}s",
                    npc_id,
                    aggro_delay.as_secs_f32()
                ),
            );
        }
    }

    fn remove_dead_units(
        &mut self,
        world: &mut WorldChrMan,
        arena: &mut Arena,
        player: &PlayerView,
        config: &AttractionConfig,
        now: Instant,
    ) {
        let mut abandoned_enemies = 0u32;
        let mut abandoned_cameos = 0u32;
        let mut defeated_cameos = 0u32;
        let mut defeated_generated_enemies = 0u32;
        let event_empty;
        {
            let Some(event) = self.event.as_mut() else {
                return;
            };
            let mut removed = Vec::new();
            let mut abandoned = Vec::new();
            event.units.retain_mut(|unit| {
                let Some(spawned) = arena.spawned.iter().find(|spawned| spawned.id == unit.id)
                else {
                    if unit.cameo {
                        abandoned_cameos += 1;
                    } else {
                        abandoned_enemies += 1;
                    }
                    removed.push(unit.id);
                    return false;
                };
                let Some(chr) = world.chr_ins_by_handle(&spawned.handle) else {
                    if unit.cameo {
                        abandoned_cameos += 1;
                    } else {
                        abandoned_enemies += 1;
                    }
                    removed.push(unit.id);
                    return false;
                };
                if spawned.dead || chr.modules.data.hp <= 0 {
                    defeated_generated_enemies += 1;
                    if unit.cameo {
                        defeated_cameos += 1;
                    }
                    removed.push(unit.id);
                    return false;
                }

                let pos = chr.modules.physics.position;
                let unit_pos = [pos.0, pos.1, pos.2];
                let distance = distance_3d(unit_pos, player.pos);
                let locked = player
                    .target
                    .is_some_and(|target| distance_3d(target, unit_pos) <= 3.0);
                let eligible = unit.activate_at.is_none()
                    && !locked
                    && distance >= config.abandon_despawn_distance;
                if eligible {
                    let since = *unit.abandoned_since.get_or_insert(now);
                    let elapsed = now.saturating_duration_since(since);
                    if elapsed >= Duration::from_secs_f32(config.abandon_despawn_seconds.max(0.1)) {
                        abandoned.push((
                            unit.id,
                            unit.npc_id,
                            unit.cameo,
                            distance,
                            elapsed.as_secs_f32(),
                        ));
                        if unit.cameo {
                            abandoned_cameos += 1;
                        } else {
                            abandoned_enemies += 1;
                        }
                        removed.push(unit.id);
                        return false;
                    }
                } else {
                    unit.abandoned_since = None;
                }
                true
            });
            for id in removed {
                arena.act_one(id, OneAct::Remove, world, player, false);
                log::line(
                    config.log_enabled,
                    format_args!("spirit ash attraction unit removed: spawned_id={}", id),
                );
            }
            for (id, npc_id, cameo, distance, elapsed) in abandoned {
                log::line(
                    config.log_enabled,
                    format_args!(
                        "spirit ash attraction unit abandoned: spawned_id={} npc={} cameo={} distance={:.1}m detached={:.1}s",
                        id, npc_id, cameo, distance, elapsed
                    ),
                );
            }
            event_empty = event.is_empty();
        }
        if event_empty {
            self.event = None;
        }
        if abandoned_enemies > 0 || abandoned_cameos > 0 {
            let added = abandoned_enemies as f32 * config.avoided_enemy_assault_build_up_percent
                + abandoned_cameos as f32 * config.avoided_cameo_assault_build_up_percent;
            let before = self.assault_build_up_percent;
            self.assault_build_up_percent =
                accumulate_assault_build_up(before, abandoned_enemies, abandoned_cameos, config);
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction assault buildup: source=abandoned cleared_enemies={} cleared_cameos={} added={:.1}% total={:.1}%->{:.1}% cap={:.1}%",
                    abandoned_enemies,
                    abandoned_cameos,
                    added,
                    before,
                    self.assault_build_up_percent,
                    config.assault_build_up_cap_percent
                ),
            );
        }
        if defeated_generated_enemies > 0 {
            let before = self.cameo_build_up_percent;
            self.cameo_build_up_percent =
                accumulate_cameo_build_up(before, defeated_generated_enemies, config);
            let added =
                defeated_generated_enemies as f32 * config.killed_enemy_cameo_build_up_percent;
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction cameo buildup: source=kill killed_enemies={} added={:.1}% total={:.1}%->{:.1}% cap={:.1}%",
                    defeated_generated_enemies,
                    added,
                    before,
                    self.cameo_build_up_percent,
                    config.cameo_build_up_cap_percent
                ),
            );
        }
        if event_fully_annihilated(
            event_empty,
            defeated_generated_enemies,
            abandoned_enemies,
            abandoned_cameos,
        ) && self.assault_build_up_percent > 0.0
        {
            let before = self.assault_build_up_percent;
            self.assault_build_up_percent = 0.0;
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction assault buildup cleared: source=full_annihilation value={:.1}% -> 0.0%",
                    before
                ),
            );
        }
        if defeated_cameos > 0 {
            self.grant_cameo_reward(world, config, now, defeated_cameos);
        }
        if defeated_generated_enemies > 0 {
            self.grant_intel_reward_if_first(world, config, now, defeated_generated_enemies);
        }
    }

    fn grant_cameo_reward(
        &mut self,
        world: &mut WorldChrMan,
        config: &AttractionConfig,
        now: Instant,
        defeated: u32,
    ) {
        if !config.cameo_defeat_reward_enabled {
            log::line(
                config.log_enabled,
                format_args!(
                    "cameo defeat reward skipped: defeated={} reason=disabled",
                    defeated
                ),
            );
            return;
        }
        if let Some(previous) = self.cameo_reward_index {
            remove_cameo_blessing_from_owned_ashes(world, &CAMEO_BLESSINGS[previous]);
        }
        let mut rng = Lcg(runtime_nonce() | 1);
        let index = choose_blessing_index(&mut rng, self.last_blessing_index);
        let blessing = &CAMEO_BLESSINGS[index];
        let duration = Duration::from_secs(u64::from(config.cameo_reward_duration_seconds));
        self.cameo_reward_index = Some(index);
        self.cameo_reward_until = Some(now + duration);
        self.cameo_reward_last_apply = Some(now);
        self.last_blessing_index = Some(index);
        let application = apply_cameo_blessing_to_living_ashes(world, blessing);
        let line = config
            .cameo_reward_message
            .replace("{blessing}", blessing.name)
            .replace("{effect}", blessing.effect);
        let shown = ui_prompt::show(
            CAMEO_REWARD_TEXT_SLOT,
            &line,
            config.fallback_notification_text_id,
        );
        if shown.is_some() {
            self.reward_announcement_until =
                Some(now + Duration::from_secs_f32(ANNOUNCEMENT_SECONDS));
        }
        log::line(
            config.log_enabled,
            format_args!(
                "cameo defeat reward granted: defeated={} blessing={} key={} duration={}s ash_targets={} effects_added={} effects_refreshed={} effects_active={} sp_effects={:?} toast_shown={} line=\"{}\"",
                defeated,
                blessing.name,
                blessing.key,
                config.cameo_reward_duration_seconds,
                application.targets,
                application.added,
                application.refreshed,
                application.active,
                blessing.effects,
                shown.is_some(),
                line
            ),
        );
    }

    fn grant_intel_reward_if_first(
        &mut self,
        world: &mut WorldChrMan,
        config: &AttractionConfig,
        now: Instant,
        defeated: u32,
    ) {
        if !config.cameo_intel_reward_enabled || self.intel_reward_attempted {
            return;
        }
        match grant_goods_once(world, config.cameo_intel_goods_id) {
            GoodsGrant::Granted => {
                self.intel_reward_attempted = true;
                let line =
                    "旧战落幕，一页未署名的手记落入行囊——「文件：关于残影与袭击」。".to_string();
                if self.reward_announcement_until.is_none() && self.intel_notice_until.is_none() {
                    if ui_prompt::show(
                        CAMEO_INTEL_TEXT_SLOT,
                        &line,
                        config.fallback_notification_text_id,
                    )
                    .is_some()
                    {
                        self.intel_notice_until =
                            Some(now + Duration::from_secs_f32(ANNOUNCEMENT_SECONDS));
                    }
                } else {
                    self.pending_intel_notice = Some(line);
                }
                log::line(
                    config.log_enabled,
                    format_args!(
                        "first generated-enemy defeat intel granted: defeated={} goods={}",
                        defeated, config.cameo_intel_goods_id
                    ),
                );
            }
            GoodsGrant::AlreadyOwned => {
                self.intel_reward_attempted = true;
                log::line(
                    config.log_enabled,
                    format_args!(
                        "first generated-enemy defeat intel skipped: goods={} already_owned",
                        config.cameo_intel_goods_id
                    ),
                );
            }
            other => {
                log::line(
                    config.log_enabled,
                    format_args!(
                        "first generated-enemy defeat intel deferred: goods={} result={}",
                        config.cameo_intel_goods_id,
                        other.label()
                    ),
                );
            }
        }
    }

    fn update_cameo_reward(
        &mut self,
        world: &mut WorldChrMan,
        config: &AttractionConfig,
        now: Instant,
    ) {
        let Some(until) = self.cameo_reward_until else {
            return;
        };
        let Some(index) = self.cameo_reward_index else {
            self.clear_cameo_reward(world, "missing_blessing");
            return;
        };
        let blessing = &CAMEO_BLESSINGS[index];
        if !config.cameo_defeat_reward_enabled || now >= until {
            let reason = if config.cameo_defeat_reward_enabled {
                "expired"
            } else {
                "disabled"
            };
            self.clear_cameo_reward(world, reason);
            log::line(
                config.log_enabled,
                format_args!(
                    "cameo defeat reward blessing ended: blessing={} reason={}",
                    blessing.name, reason
                ),
            );
            return;
        }
        if self
            .cameo_reward_last_apply
            .is_some_and(|last| now.saturating_duration_since(last) < CAMEO_REWARD_REAPPLY_INTERVAL)
        {
            return;
        }
        self.cameo_reward_last_apply = Some(now);
        apply_cameo_blessing_to_living_ashes(world, blessing);
    }

    fn clear_cameo_reward(&mut self, world: &mut WorldChrMan, reason: &str) {
        let (blessing, removed) = self.cameo_reward_index.map_or((None, 0), |index| {
            let blessing = &CAMEO_BLESSINGS[index];
            (
                Some(blessing),
                remove_cameo_blessing_from_owned_ashes(world, blessing),
            )
        });
        self.cameo_reward_index = None;
        self.cameo_reward_until = None;
        self.cameo_reward_last_apply = None;
        self.reward_announcement_until = None;
        ui_prompt::clear(CAMEO_REWARD_TEXT_SLOT);
        log::line(
            true,
            format_args!(
                "cameo defeat reward cleared: reason={} blessing={} ash_targets={}",
                reason,
                blessing.map_or("none", |value| value.key),
                removed
            ),
        );
    }
}

fn clear_event(
    world: &mut WorldChrMan,
    arena: &mut Arena,
    player: &PlayerView,
    reason: &str,
    event: &mut Option<AttractionEvent>,
) {
    if let Some(event) = event.take() {
        let mut ids: Vec<u32> = event.units.into_iter().map(|unit| unit.id).collect();
        ids.extend(arena.spawned.iter().map(|spawned| spawned.id));
        ids.sort_unstable();
        ids.dedup();
        for id in ids {
            arena.act_one(id, OneAct::Remove, world, player, false);
        }
        log::line(
            true,
            format_args!(
                "spirit ash attraction cleared: reason={} remaining={}",
                reason,
                event.pending.len()
            ),
        );
    }
}

fn resting_cleared_counts(
    event: &AttractionEvent,
    mut tracked_alive: impl FnMut(u32) -> bool,
) -> (u32, u32) {
    let mut cleared_enemies = 0u32;
    let mut cleared_cameos = 0u32;
    for unit in &event.units {
        if !tracked_alive(unit.id) {
            continue;
        }
        if unit.cameo {
            cleared_cameos += 1;
        } else {
            cleared_enemies += 1;
        }
    }
    for unit in &event.pending {
        if unit.cameo {
            cleared_cameos += 1;
        } else {
            cleared_enemies += 1;
        }
    }
    (cleared_enemies, cleared_cameos)
}

fn ash_following(world: &WorldChrMan) -> bool {
    let address = unsafe {
        std::ptr::addr_of!(world.summon_buddy_manager)
            .cast::<usize>()
            .read()
    };
    if address == 0 {
        return false;
    }
    let manager = unsafe { &*(address as *const SummonBuddyManager) };
    active_summon_state(
        manager.active_summon_speffect_id,
        manager.disappear_requested,
    )
}

fn active_summon_state(active_effect: u32, disappear_requested: bool) -> bool {
    !disappear_requested && (1..=i32::MAX as u32).contains(&active_effect)
}

fn owned_ash_chr_ptrs(world: &WorldChrMan) -> Vec<usize> {
    let address = unsafe {
        std::ptr::addr_of!(world.summon_buddy_manager)
            .cast::<usize>()
            .read()
    };
    if address == 0 {
        return Vec::new();
    }
    let manager = unsafe { &*(address as *const SummonBuddyManager) };
    let mut out = Vec::new();
    for owner_groups in manager.groups.iter() {
        for member in owner_groups.second.iter() {
            if member.is_remote {
                continue;
            }
            out.push(member.chr_ins.as_ptr() as usize);
        }
    }
    out
}

fn living_ash_chr_ptrs(world: &WorldChrMan) -> Vec<usize> {
    let address = unsafe {
        std::ptr::addr_of!(world.summon_buddy_manager)
            .cast::<usize>()
            .read()
    };
    if address == 0 {
        return Vec::new();
    }
    let manager = unsafe { &*(address as *const SummonBuddyManager) };
    let mut out = Vec::new();
    for owner_groups in manager.groups.iter() {
        for member in owner_groups.second.iter() {
            if member.is_remote || member.disappear_requested {
                continue;
            }
            let chr = unsafe { member.chr_ins.as_ref() };
            if chr.modules.data.hp > 0 && !chr.chr_flags1c5.death_flag() {
                out.push(member.chr_ins.as_ptr() as usize);
            }
        }
    }
    out
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum BlessingEffectAction {
    Add,
    Refresh,
    Keep,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
struct BlessingApplication {
    targets: usize,
    added: usize,
    refreshed: usize,
    active: usize,
}

fn blessing_effect_action(existing: Option<(f32, f32)>) -> BlessingEffectAction {
    match existing {
        None => BlessingEffectAction::Add,
        Some((duration, remaining))
            if duration > 0.0 && remaining <= CAMEO_REWARD_REFRESH_MARGIN_SECONDS =>
        {
            BlessingEffectAction::Refresh
        }
        Some(_) => BlessingEffectAction::Keep,
    }
}

fn apply_cameo_blessing_to_living_ashes(
    world: &mut WorldChrMan,
    blessing: &CameoBlessing,
) -> BlessingApplication {
    let mut total = BlessingApplication::default();
    for ptr in living_ash_chr_ptrs(world) {
        let Some(chr) = (unsafe { (ptr as *mut ChrIns).as_mut() }) else {
            continue;
        };
        let mut changed = false;
        for id in blessing.effects {
            let existing = chr
                .special_effect
                .as_ref()
                .entries()
                .find(|entry| entry.param_id == *id)
                .map(|entry| (entry.duration, entry.removal_timer));
            match blessing_effect_action(existing) {
                BlessingEffectAction::Add => {
                    chr.apply_speffect(*id, true);
                    total.added += 1;
                    changed = true;
                }
                BlessingEffectAction::Refresh => {
                    chr.apply_speffect(*id, true);
                    total.refreshed += 1;
                    changed = true;
                }
                BlessingEffectAction::Keep => {
                    total.active += 1;
                }
            }
        }
        if changed {
            total.targets += 1;
        }
    }
    total
}

fn remove_cameo_blessing_from_owned_ashes(
    world: &mut WorldChrMan,
    blessing: &CameoBlessing,
) -> usize {
    let mut removed = 0;
    for ptr in owned_ash_chr_ptrs(world) {
        let Some(chr) = (unsafe { (ptr as *mut ChrIns).as_mut() }) else {
            continue;
        };
        if !chr
            .special_effect
            .as_ref()
            .entries()
            .any(|entry| blessing.effects.contains(&entry.param_id))
        {
            continue;
        }
        for id in blessing.effects {
            chr.remove_speffect(*id);
        }
        removed += 1;
    }
    removed
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum GoodsGrant {
    Granted,
    AlreadyOwned,
    InventoryFull,
    ItemMissing,
    PlayerUnavailable,
    InvalidItem,
}

impl GoodsGrant {
    fn label(self) -> &'static str {
        match self {
            Self::Granted => "granted",
            Self::AlreadyOwned => "already_owned",
            Self::InventoryFull => "inventory_full",
            Self::ItemMissing => "item_row_missing",
            Self::PlayerUnavailable => "player_unavailable",
            Self::InvalidItem => "invalid_item",
        }
    }
}

fn grant_goods_once(world: &mut WorldChrMan, goods_id: u32) -> GoodsGrant {
    let item_row_exists = unsafe { SoloParamRepository::instance() }
        .ok()
        .and_then(|repository| repository.get::<EquipParamGoods>(goods_id))
        .is_some();
    if !item_row_exists {
        return GoodsGrant::ItemMissing;
    }
    let Ok(item_id) = ItemId::new(ItemCategory::Goods, goods_id) else {
        return GoodsGrant::InvalidItem;
    };
    let Some(player) = world.main_player.as_mut() else {
        return GoodsGrant::PlayerUnavailable;
    };
    let game_data = unsafe { player.player_game_data.as_mut() };
    let equipment = &mut game_data.equipment;
    let items = &mut equipment.equip_inventory_data.items_data;
    if items.find_item_idx(item_id).is_some() {
        return GoodsGrant::AlreadyOwned;
    }
    let Some(slot) = items
        .normal_entries()
        .iter()
        .position(|entry| entry.is_empty())
    else {
        return GoodsGrant::InventoryFull;
    };
    let Ok(slot_i16) = i16::try_from(slot) else {
        return GoodsGrant::InventoryFull;
    };
    let gaitem_handle = GaitemHandle::from_parts(goods_id, GaitemCategory::Goods);
    let sort_id = items
        .normal_entries()
        .iter()
        .filter_map(|entry| entry.as_option().map(|value| value.sort_id))
        .max()
        .unwrap_or(0)
        .saturating_add(1);
    let Some(slot_entry) = items.normal_entries_mut().get_mut(slot) else {
        return GoodsGrant::InventoryFull;
    };
    *slot_entry = MaybeEmpty::new(EquipInventoryDataListEntry {
        gaitem_handle,
        item_id,
        quantity: 1,
        sort_id,
        is_new: true,
        pot_group: -1,
    });
    items.update_item_id_mapping(item_id, slot_i16);
    equipment.last_add_item_result = LastAddItemResult::Success;
    GoodsGrant::Granted
}

fn choose_blessing_index(rng: &mut Lcg, last: Option<usize>) -> usize {
    if CAMEO_BLESSINGS.len() <= 1 {
        return 0;
    }
    let Some(avoid) = last.filter(|index| *index < CAMEO_BLESSINGS.len()) else {
        return ((rng.next_f32() * CAMEO_BLESSINGS.len() as f32).floor() as usize)
            .min(CAMEO_BLESSINGS.len() - 1);
    };
    let mut index = ((rng.next_f32() * (CAMEO_BLESSINGS.len() - 1) as f32).floor() as usize)
        .min(CAMEO_BLESSINGS.len() - 2);
    if index >= avoid {
        index += 1;
    }
    index
}

fn player_resting(player: &eldenring::cs::ChrIns) -> bool {
    player
        .special_effect
        .as_ref()
        .entries()
        .any(|entry| entry.param_id == 100_690)
}

fn boss_fight_active() -> Option<bool> {
    let game_data = unsafe { GameDataMan::instance() }.ok()?;
    Some(game_data.boss_fight_active)
}

fn detect_region_level(
    world: &WorldChrMan,
    player_pos: [f32; 3],
    config: &AttractionConfig,
) -> (u8, &'static str) {
    if (1..=12).contains(&config.region_level_override) {
        return (config.region_level_override, "override");
    }
    if let Some(level) = nearby_unique_region_level(world, player_pos, 70.0) {
        return (level, "nearby_zone");
    }
    (1, "fallback")
}

fn nearby_unique_region_level(
    world: &WorldChrMan,
    player_pos: [f32; 3],
    radius: f32,
) -> Option<u8> {
    let zones = catalog::zones();
    let mut best: Option<(f32, u8)> = None;
    for block in world.world_block_chr.iter() {
        if block.chr_set.capacity == 0 {
            continue;
        }
        for chr in block.chr_set.characters() {
            if chr.as_subclass::<EnemyIns>().is_none() || chr.modules.data.hp <= 0 {
                continue;
            }
            let pos = chr.modules.physics.position;
            let distance = distance_3d([pos.0, pos.1, pos.2], player_pos);
            if distance > radius {
                continue;
            }
            let Some(entry) = catalog::entry_of(chr.npc_param_id.max(0) as u32) else {
                continue;
            };
            if entry.zones.is_empty() {
                continue;
            }
            let mut level: Option<u8> = None;
            let mut consistent = true;
            for zone in entry.zones {
                let Some(zone) = zones.get(*zone as usize) else {
                    consistent = false;
                    break;
                };
                let Some(mapped) = region_level_from_zone(zone.area, zone.name) else {
                    consistent = false;
                    break;
                };
                if level.is_some_and(|current| current != mapped) {
                    consistent = false;
                    break;
                }
                level = Some(mapped);
            }
            if !consistent {
                continue;
            }
            if let Some(level) = level {
                if best.is_none_or(|(best_distance, _)| distance < best_distance) {
                    best = Some((distance, level));
                }
            }
        }
    }
    best.map(|(_, level)| level)
}

pub(crate) fn region_level_from_zone_ids(zone_ids: &[u16]) -> Option<u8> {
    let catalog_zones = catalog::zones();
    let mut level = None;
    for zone_id in zone_ids {
        let zone = catalog_zones.get(*zone_id as usize)?;
        let mapped = region_level_from_zone(zone.area, zone.name)?;
        if level.is_some_and(|current| current != mapped) {
            return None;
        }
        level = Some(mapped);
    }
    level
}

pub(crate) fn region_level_from_zone(area: &str, name: &str) -> Option<u8> {
    let text = format!("{area} {name}").to_ascii_lowercase();
    if contains_any(&text, &["finger birthing grounds", "enir-ilim"]) {
        return Some(12);
    }
    if contains_any(
        &text,
        &["abyssal woods", "ancient ruins of rauh", "jagged peak"],
    ) {
        return Some(11);
    }
    if contains_any(
        &text,
        &[
            "scadu altus",
            "shadow keep",
            "specimen storehouse",
            "rauh base",
        ],
    ) {
        return Some(10);
    }
    if text.contains("realm of shadow")
        || contains_any(
            &text,
            &[
                "gravesite plain",
                "belurat",
                "cerulean coast",
                "finger ruins",
                "stone coffin fissure",
            ],
        )
    {
        return Some(9);
    }
    if contains_any(&text, &["farum azula", "ashen capital"]) {
        return Some(8);
    }
    if contains_any(&text, &["haligtree", "mohgwyn"]) {
        return Some(7);
    }
    if contains_any(
        &text,
        &[
            "mountaintops",
            "consecrated snowfield",
            "giants' mountaintop",
            "giant-conquering",
            "isolated divine tower",
            "forge of the giants",
        ],
    ) {
        return Some(6);
    }
    if contains_any(
        &text,
        &[
            "leyndell",
            "capital outskirts",
            "subterranean shunning",
            "deeproot depths",
            "divine tower of east altus",
            "divine tower of west altus",
        ],
    ) {
        return Some(5);
    }
    if contains_any(
        &text,
        &[
            "altus",
            "mt. gelmir",
            "gelmir hero",
            "volcano",
            "seethewater",
            "spiritcaller",
            "perfumer's grotto",
            "ruin-strewn precipice",
        ],
    ) {
        return Some(4);
    }
    if contains_any(
        &text,
        &[
            "caelid",
            "gael tunnel",
            "sellia",
            "dragonbarrow",
            "abandoned cave",
            "gaol cave",
            "yelough",
            "war-dead",
        ],
    ) {
        return Some(3);
    }
    if contains_any(
        &text,
        &[
            "liurnia",
            "raya lucaria",
            "academy",
            "ainsel",
            "lake of rot",
            "siofra",
            "nokron",
            "stillwater",
            "lakeside crystal",
            "black knife",
            "cliffbottom",
            "sage's cave",
        ],
    ) {
        return Some(2);
    }
    if contains_any(
        &text,
        &[
            "limgrave",
            "weeping peninsula",
            "stormhill",
            "stormveil",
            "stormfoot",
            "murkwater",
            "coastal cave",
            "groveside",
            "highroad",
            "deathtouched",
            "tombsward",
            "earthbore",
            "morne tunnel",
            "chapel of anticipation",
            "stranded graveyard",
            "divine tower of limgrave",
        ],
    ) {
        return Some(1);
    }
    None
}

fn contains_any(haystack: &str, needles: &[&str]) -> bool {
    needles.iter().any(|needle| haystack.contains(needle))
}

pub(crate) fn region_curve(level: f32, config: &AttractionConfig) -> f32 {
    let u = (level.max(1.0) - 1.0) / (REGION_MAX_LEVEL - 1.0);
    normalized_logistic(u, config.curve_midpoint, config.curve_steepness)
}

fn effective_chance_percent(
    region_level: u8,
    in_combat: bool,
    assault_build_up_percent: f32,
    config: &AttractionConfig,
) -> f32 {
    let base = config.base_chance_percent
        + config.region_max_bonus_percent * region_curve(f32::from(region_level), config);
    let adjusted = if in_combat {
        base * config.combat_chance_multiplier
    } else {
        base
    };
    (adjusted + assault_build_up_percent.max(0.0)).clamp(0.0, config.max_chance_percent)
}

fn enemy_hp_percent(region_level: f32, config: &AttractionConfig) -> u32 {
    let curve = region_curve(region_level, config);
    (config.base_enemy_hp_percent + config.region_enemy_hp_bonus_percent * curve)
        .round()
        .clamp(20.0, config.max_enemy_hp_percent) as u32
}

fn runtime_nonce() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(1, |duration| duration.as_nanos() as u64)
}

fn runtime_seed(player_pos: [f32; 3], region_level: u8) -> u64 {
    runtime_nonce()
        ^ u64::from(player_pos[0].to_bits()).rotate_left(13)
        ^ u64::from(player_pos[2].to_bits()).rotate_left(29)
        ^ u64::from(region_level).wrapping_mul(0x9E37_79B9_7F4A_7C15)
}

fn is_attraction_enemy(entry: &Entry) -> bool {
    !entry.boss
        && entry.team != 7
        && entry.think.is_some()
        && entry.fighter
        && entry.hp > 1
        && entry.hp <= 2_500
        && entry.threat <= 2
        && !entry.name.to_ascii_lowercase().contains("spirit")
        && entry.battle_goal.is_none_or(|goal| goal > 0)
}

fn select_event_units(
    world: &WorldChrMan,
    player_pos: [f32; 3],
    block_id: BlockId,
    weight_budget: u32,
    seed: u64,
    pursuit_region_level: Option<u8>,
    recent_ids: &[u32],
) -> Vec<Slot> {
    let zones = local_zone_fallback(world, player_pos, block_id);
    let mut tiers = Vec::new();
    if let Some(level) = pursuit_region_level {
        let mut pursuit_pool = entries_for_region_level(level);
        if level > 1 {
            pursuit_pool.extend(entries_for_region_level(level - 1));
        }
        if level < 12 {
            pursuit_pool.extend(entries_for_region_level(level + 1));
        }
        tiers.push(pursuit_pool);
    }
    tiers.extend(selection_tiers(&zones));
    let present_classes = world_combat_classes(world, player_pos);
    for tier in tiers {
        let candidates: Vec<Entry> = filtered_candidates(&tier, 0)
            .into_iter()
            .filter(is_attraction_enemy)
            .collect();
        if candidates.is_empty() {
            continue;
        }
        let squad_count = weight_budget.min(4).max(1) as usize;
        let fresh: Vec<Entry> = candidates
            .iter()
            .filter(|entry| !recent_ids.contains(&entry.id))
            .cloned()
            .collect();
        let candidates = if fresh.len() >= squad_count && !fresh.is_empty() {
            fresh
        } else {
            candidates
        };
        let mut selected = pick_squad(
            &candidates,
            squad_count,
            &ATTRACTION_PLAN,
            seed,
            &present_classes,
        );
        let squad_weight: u32 = selected.iter().map(|slot| slot.role.weight()).sum();
        if squad_weight + 2 <= weight_budget && selected.len() < 5 {
            selected.extend(pick_elites(
                &candidates,
                1,
                seed.rotate_left(17) ^ 0xD1B5_4A32_D192_ED03,
                &present_classes,
            ));
        }
        if selected.iter().map(|slot| slot.role.weight()).sum::<u32>() > weight_budget {
            let mut used = 0;
            selected.retain(|slot| {
                let weight = slot.role.weight();
                if used + weight <= weight_budget {
                    used += weight;
                    true
                } else {
                    false
                }
            });
        }
        if !selected.is_empty() {
            return selected;
        }
    }
    Vec::new()
}

fn entries_for_region_level(level: u8) -> Vec<Entry> {
    let zones: Vec<u16> = catalog::zones()
        .iter()
        .enumerate()
        .filter_map(|(index, zone)| {
            (region_level_from_zone(zone.area, zone.name) == Some(level)).then_some(index as u16)
        })
        .collect();
    catalog::entries_in_zones(&zones)
}

fn event_hp_percent(region_level: f32, y_boost_percent: f32, config: &AttractionConfig) -> u32 {
    let regional = enemy_hp_percent(region_level, config) as f32;
    ((regional * (1.0 + y_boost_percent / 100.0)).round() as u32)
        .clamp(20, config.max_enemy_hp_percent.round() as u32)
}

fn scaled_hp(base_hp: u32, percent: u32) -> i32 {
    let scaled = (u64::from(base_hp) * u64::from(percent) + 50) / 100;
    scaled.clamp(1, i32::MAX as u64) as i32
}

fn cameo_level_for(base_level: f32, config: &AttractionConfig) -> f32 {
    (base_level + f32::from(config.cameo_level_bonus)).max(1.0)
}

fn cameo_target_hp(
    reference_hp: u32,
    cameo_native_hp: u32,
    base_level: f32,
    y_boost_percent: f32,
    native_power_multiplier: f32,
    config: &AttractionConfig,
) -> (f32, f32, u32, i32) {
    let cameo_level = cameo_level_for(base_level, config);
    let main_curve = region_curve(cameo_level, config);
    let curve_multiplier = 1.0 + config.cameo_curve_bonus_percent / 100.0 * main_curve;
    let absolute_hp_budget_percent =
        config.cameo_hp_multiplier_percent as f32 * curve_multiplier * native_power_multiplier;
    let level_curve = event_hp_percent(cameo_level, y_boost_percent, config) as f32 / 100.0;
    let target_budget = reference_hp as f32 * absolute_hp_budget_percent / 100.0 * level_curve;
    let hp_multiplier_percent = ((target_budget / cameo_native_hp.max(1) as f32) * 100.0)
        .round()
        .clamp(1.0, 1000.0) as u32;
    (
        cameo_level,
        absolute_hp_budget_percent,
        hp_multiplier_percent,
        scaled_hp(cameo_native_hp, hp_multiplier_percent),
    )
}

fn maybe_apply_cameo(
    world: &WorldChrMan,
    player: &PlayerView,
    slots: &mut [Slot],
    base_level: f32,
    y_boost_percent: f32,
    config: &AttractionConfig,
    seed: u64,
    build_up_percent: f32,
    recent_ids: &[u32],
) -> Option<CameoPlan> {
    if slots.is_empty() || config.cameo_chance_percent <= 0.0 {
        return None;
    }
    let max_size = cameo_space_available(
        world,
        player.pos,
        player.forward,
        config.spawn_radius,
        player.pos,
    );
    let open_area = max_size >= CameoBodySize::Large;
    let cameo_chance_percent = cameo_chance_for(max_size, config, build_up_percent);
    let mut rng = Lcg(seed | 1);
    if rng.next_f32() * 100.0 >= cameo_chance_percent {
        return None;
    }
    let cameo_entry = pick_strong_cameo(&mut rng, 0, max_size, recent_ids)?;
    let profile = cameo_profile(&cameo_entry)?;
    let power = cameo_power(&cameo_entry, config.cameo_power_spread_percent)?;
    let highest_weight = slots
        .iter()
        .map(|slot| slot.role.weight())
        .max()
        .unwrap_or(1);
    let candidates: Vec<usize> = slots
        .iter()
        .enumerate()
        .filter_map(|(index, slot)| (slot.role.weight() == highest_weight).then_some(index))
        .collect();
    if candidates.is_empty() {
        return None;
    }
    let pick_index =
        ((rng.next_f32() * candidates.len() as f32).floor() as usize).min(candidates.len() - 1);
    let slot_index = candidates[pick_index];
    let reference_hp = slots[slot_index].entry.hp;
    let cameo_native_hp = cameo_entry.hp;
    let (cameo_level, absolute_hp_budget_percent, hp_multiplier_percent, target_hp) =
        cameo_target_hp(
            reference_hp,
            cameo_native_hp,
            base_level,
            y_boost_percent,
            power.multiplier,
            config,
        );
    let quote = cameo_line_for(config, &cameo_entry, &mut rng);
    slots[slot_index].entry = cameo_entry;
    Some(CameoPlan {
        slot_index,
        base_level,
        cameo_level,
        rank: power.rank,
        body_size: profile.body_size,
        open_area,
        cameo_chance_percent,
        native_power_score: power.normalized,
        native_power_multiplier: power.multiplier,
        absolute_hp_budget_percent,
        reference_hp,
        cameo_native_hp,
        target_hp,
        hp_multiplier_percent,
        quote,
    })
}

fn cameo_chance_for(
    max_size: CameoBodySize,
    config: &AttractionConfig,
    build_up_percent: f32,
) -> f32 {
    let multiplier = if max_size >= CameoBodySize::Large {
        config.open_area_cameo_multiplier
    } else {
        1.0
    };
    config.cameo_chance_percent * multiplier + build_up_percent.max(0.0)
}

fn accumulate_assault_build_up(
    current_percent: f32,
    avoided_enemies: u32,
    avoided_cameos: u32,
    config: &AttractionConfig,
) -> f32 {
    let added = avoided_enemies as f32 * config.avoided_enemy_assault_build_up_percent
        + avoided_cameos as f32 * config.avoided_cameo_assault_build_up_percent;
    (current_percent + added).clamp(0.0, config.assault_build_up_cap_percent)
}

fn accumulate_cameo_build_up(
    current_percent: f32,
    killed_enemies: u32,
    config: &AttractionConfig,
) -> f32 {
    let added = killed_enemies as f32 * config.killed_enemy_cameo_build_up_percent;
    (current_percent + added).clamp(0.0, config.cameo_build_up_cap_percent)
}

fn decay_cameo_build_up(current_percent: f32, loss_percent: f32) -> f32 {
    let retained = (1.0 - loss_percent.clamp(0.0, 100.0) / 100.0).max(0.0);
    (current_percent.max(0.0) * retained).max(0.0)
}

fn event_fully_annihilated(
    event_empty: bool,
    defeated_enemies: u32,
    avoided_enemies: u32,
    avoided_cameos: u32,
) -> bool {
    event_empty && defeated_enemies > 0 && avoided_enemies == 0 && avoided_cameos == 0
}

fn remember_spawned_ids(history: &mut Vec<u32>, spawned: &[u32]) {
    for id in spawned {
        history.retain(|recent| recent != id);
        history.push(*id);
    }
    let overflow = history.len().saturating_sub(RECENT_SPAWN_HISTORY);
    if overflow > 0 {
        history.drain(..overflow);
    }
}

fn cameo_line_for(config: &AttractionConfig, entry: &Entry, rng: &mut Lcg) -> String {
    let haystack = format!("{} {}", entry.name, entry.english).to_ascii_lowercase();
    if let Some((_, template)) = config
        .cameo_quote_overrides
        .iter()
        .find(|(keyword, _)| haystack.contains(keyword))
    {
        let variants: Vec<&str> = template
            .split('|')
            .map(str::trim)
            .filter(|line| !line.is_empty())
            .collect();
        if !variants.is_empty() {
            let index =
                ((rng.next_f32() * variants.len() as f32).floor() as usize).min(variants.len() - 1);
            return variants[index].replace("{name}", display_name(entry));
        }
        return template.replace("{name}", display_name(entry));
    }
    let quotes = cameo_quotes(entry);
    let index = ((rng.next_f32() * quotes.len() as f32).floor() as usize).min(quotes.len() - 1);
    quotes[index].to_string()
}

#[allow(clippy::too_many_arguments)]
fn queue_event_spawns(
    world: &mut WorldChrMan,
    arena: &mut Arena,
    player: &PlayerView,
    config: &AttractionConfig,
    slots: &[Slot],
    enemy_hp_percent: u32,
    enemy_damage_taken_percent: u32,
    cameo: Option<&CameoPlan>,
    seed: u64,
) -> (usize, Vec<PendingUnit>) {
    let mut placement_config = ReinfConfig::default();
    placement_config.spawn_radius = config.spawn_radius;
    placement_config.boss_spawn_delay_seconds = config.spawn_delay_seconds;
    placement_config.player_near_spawn_delay_seconds = config.spawn_delay_seconds;
    placement_config.player_exact_spawn_delay_seconds = config.spawn_delay_seconds;
    let indices: Vec<usize> = (0..slots.len()).collect();
    let placements =
        spawn_placements_for_slots(world, player, None, &placement_config, slots, &indices);
    let mut queued = 0usize;
    let mut pending_units = Vec::new();
    for (order, index) in indices.into_iter().enumerate() {
        let Some(slot) = slots.get(index) else {
            continue;
        };
        let slot_cameo = cameo.filter(|plan| plan.slot_index == index);
        let placement = match placements.get(order).copied().flatten() {
            Some(placement) => placement,
            None if slot_cameo.is_some()
                && crate::reinforcements::cameo_profile(&slot.entry).is_some_and(|profile| {
                    profile.body_size > crate::reinforcements::CameoBodySize::Medium
                }) =>
            {
                log::line(
                    config.log_enabled,
                    format_args!(
                        "large cameo placement unavailable; skipped npc={} ({})",
                        slot.entry.id,
                        display_name(&slot.entry)
                    ),
                );
                continue;
            }
            None => SpawnPlacement {
                point: player.pos,
                source: crate::reinforcements::SpawnSource::PlayerExact,
                delay: Duration::from_secs_f32(config.spawn_delay_seconds),
            },
        };
        let point = placement.point;
        let spawn_distance = distance_3d(point, player.pos);
        let aggro_delay = aggro_delay(spawn_distance, config);
        let forward = horizontal_direction(point, player.pos);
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
        spawn_cfg.ai = AiMode::Still;
        spawn_cfg.team = Team::Raw(6);
        spawn_cfg.max_hp = 0;
        spawn_cfg.hp_multiplier_percent = event_slot_hp_multiplier(index, cameo, enemy_hp_percent);
        spawn_cfg.hp_percent = 100;
        spawn_cfg.damage_taken = if slot_cameo.is_some() {
            config.cameo_damage_taken_percent
        } else {
            enemy_damage_taken_percent
        };
        spawn_cfg.size = 100;
        spawn_cfg.buddy_ai = false;
        spawn_cfg.keep_bodies = false;
        spawn_cfg.destroy_removed = true;
        spawn_cfg.hotkeys_on = false;
        let queued_before = arena.queued();
        arena.spawn_from_ini(spawn_cfg, world, &synthetic, seed ^ index as u64);
        if arena.queued() > queued_before {
            queued += 1;
            pending_units.push(PendingUnit {
                npc_id: slot.entry.id,
                weight: slot.role.weight(),
                delay: aggro_delay,
                cameo: slot_cameo.is_some(),
                force_full_hp: slot_cameo.is_some(),
            });
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction queued: npc={} ({}) role={} pos=({:.2},{:.2},{:.2}) source={} spawn_distance={:.1}m aggro_delay={:.1}s enemy_hp={}% runtime_hp_multiplier={}% damage_taken={}% cameo={}{}",
                    slot.entry.id,
                    display_name(&slot.entry),
                    slot.role.label(),
                    point[0],
                    point[1],
                    point[2],
                    placement.source.label(),
                    spawn_distance,
                    aggro_delay.as_secs_f32(),
                    enemy_hp_percent,
                    spawn_cfg.hp_multiplier_percent,
                    spawn_cfg.damage_taken,
                    slot_cameo.is_some(),
                    slot_cameo.map_or_else(String::new, |plan| {
                        format!(
                            " base_level={:.2} cameo_level={:.2} reference_hp={} cameo_native_hp={} expected_target_hp={}",
                            plan.base_level,
                            plan.cameo_level,
                            plan.reference_hp,
                            plan.cameo_native_hp,
                            plan.target_hp
                        )
                    })
                ),
            );
        } else {
            log::line(
                config.log_enabled,
                format_args!(
                    "spirit ash attraction spawn rejected by arena: npc={} ({})",
                    slot.entry.id,
                    display_name(&slot.entry)
                ),
            );
        }
    }
    (queued, pending_units)
}

fn attraction_prompt(config: &AttractionConfig, in_combat: bool, pursuit: bool) -> &str {
    if pursuit && !config.prompt_pursuit.trim().is_empty() {
        &config.prompt_pursuit
    } else if in_combat && !config.prompt_combat.trim().is_empty() {
        &config.prompt_combat
    } else {
        &config.prompt_non_combat
    }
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

fn horizontal_direction(from: [f32; 3], to: [f32; 3]) -> [f32; 2] {
    let dx = to[0] - from[0];
    let dz = to[2] - from[2];
    let length = (dx * dx + dz * dz).sqrt();
    if length > 0.001 {
        [dx / length, dz / length]
    } else {
        [0.0, 1.0]
    }
}

fn distance_3d(left: [f32; 3], right: [f32; 3]) -> f32 {
    let dx = left[0] - right[0];
    let dy = left[1] - right[1];
    let dz = left[2] - right[2];
    (dx * dx + dy * dy + dz * dz).sqrt()
}

fn aggro_delay(distance: f32, config: &AttractionConfig) -> Duration {
    let floor = config.spawn_delay_seconds.clamp(0.0, 15.0);
    let near = config
        .aggro_delay_near_seconds
        .max(config.aggro_delay_far_seconds)
        .max(floor);
    let far = config.aggro_delay_far_seconds.max(floor).min(near);
    let outer = config.spawn_radius.max(1.0);
    let inner = (config.spawn_radius * 0.68).clamp(1.0, outer);
    let proximity = ((outer - distance) / (outer - inner).max(0.1)).clamp(0.0, 1.0);
    Duration::from_secs_f32((far + (near - far) * proximity).clamp(0.0, 15.0))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn region_curve_is_monotonic_and_keeps_early_chance_low() {
        let cfg = AttractionConfig::default();
        let l1 = region_curve(1.0, &cfg);
        let l6 = region_curve(6.0, &cfg);
        let l12 = region_curve(12.0, &cfg);
        let l16 = region_curve(16.0, &cfg);
        assert!(l1 < 0.01);
        assert!(l1 < l6 && l6 < l12 && l12 < l16);
        assert!((l12 - 1.0).abs() < 0.01);
        assert!(l16 < 1.15);
        let early = effective_chance_percent(1, false, 0.0, &cfg);
        let late = effective_chance_percent(12, false, 0.0, &cfg);
        let early_combat = effective_chance_percent(1, true, 0.0, &cfg);
        let late_combat = effective_chance_percent(12, true, 0.0, &cfg);
        assert!((early - 2.0).abs() < 0.1);
        assert!((late - 8.0).abs() < 0.1);
        assert!((early_combat - 6.0).abs() < 0.1);
        assert!((late_combat - 24.0).abs() < 0.1);
        assert!(early_combat <= cfg.max_chance_percent);
        assert!(late_combat <= cfg.max_chance_percent);
    }

    #[test]
    fn enemy_hp_curve_is_bounded_and_weaker_than_boss_full_health() {
        let cfg = AttractionConfig::default();
        assert_eq!(enemy_hp_percent(1.0, &cfg), 80);
        assert_eq!(enemy_hp_percent(12.0, &cfg), 100);
        let mut capped = cfg.clone();
        capped.max_enemy_hp_percent = 100.0;
        assert_eq!(enemy_hp_percent(12.0, &capped), 100);
    }

    #[test]
    fn region_names_map_to_progression_levels() {
        assert_eq!(
            region_level_from_zone("The Lands Between", "Limgrave"),
            Some(1)
        );
        assert_eq!(
            region_level_from_zone("The Lands Between", "Liurnia of the Lakes"),
            Some(2)
        );
        assert_eq!(
            region_level_from_zone("The Lands Between", "Caelid"),
            Some(3)
        );
        assert_eq!(
            region_level_from_zone("The Lands Between", "Altus Plateau"),
            Some(4)
        );
        assert_eq!(
            region_level_from_zone("Legacy dungeons", "Leyndell, Royal Capital"),
            Some(5)
        );
        assert_eq!(
            region_level_from_zone("The Lands Between", "Mountaintops of the Giants"),
            Some(6)
        );
        assert_eq!(
            region_level_from_zone("Legacy dungeons", "Miquella's Haligtree"),
            Some(7)
        );
        assert_eq!(
            region_level_from_zone("Legacy dungeons", "Crumbling Farum Azula"),
            Some(8)
        );
        assert_eq!(
            region_level_from_zone("Realm of Shadow", "Gravesite Plain"),
            Some(9)
        );
        assert_eq!(
            region_level_from_zone("Realm of Shadow", "Scadu Altus"),
            Some(10)
        );
        assert_eq!(
            region_level_from_zone("Realm of Shadow", "Ancient Ruins of Rauh"),
            Some(11)
        );
        assert_eq!(
            region_level_from_zone("Legacy dungeons", "Enir-Ilim"),
            Some(12)
        );
    }

    #[test]
    fn config_parser_clamps_values_and_reads_formula() {
        let cfg = AttractionConfig::parse(
            "Enabled=no\nRollIntervalSeconds=1\nBaseChancePercent=99\n\
             RegionMaxBonusPercent=99\nCurveMidpoint=0.1\nCurveSteepness=99\n\
             CombatChanceMultiplier=99\nMaxChancePercent=99\nRegionLevelOverride=99\n\
             RegionExpectedPlayerLevelBase=999\nRegionExpectedPlayerLevelStep=99\n\
             WeaponUpgradeWeight=99\nAshLevelWeight=99\nSecondaryAdjustmentCap=99\n\
             RegionExpectedWeaponStep=99\nRegionExpectedAshStep=99\n\
             OverlevelBoostStartDelta=99\nOverlevelBoostSaturationDelta=99\n\
             OverlevelBoostMaxPercent=99\nOverlevelBoostCurveMidpoint=0\n\
             OverlevelBoostCurveSteepness=99\nRegionStrengthLeverPercent=999\nPursuitDelta=99\n\
            CameoChancePercent=99\nOpenAreaCameoMultiplier=99\nCameoLevelBonus=99\nCameoHpMultiplierPercent=9999\n\
            CameoCurveBonusPercent=999\nCameoPowerSpreadPercent=999\n\
             CameoDamageTakenPercent=0\nPromptStyle=Modal\n\
             BossFightSuppression=no\nNonCombatSpawnWeight=99\nCombatSpawnWeight=0\n\
             MaxActiveWeight=99\nBaseEnemyHpPercent=1\nRegionEnemyHpBonusPercent=99\n\
             MaxEnemyHpPercent=999\nEnemyDamageTakenPercent=999\nMinEnemyDamageTakenPercent=0\nSpawnRadius=0\n\
             SpawnDelaySeconds=99\nAbandonDespawnDistance=999\nAbandonDespawnSeconds=999\n\
             AvoidedEnemyAssaultBuildUpPercent=99\nAvoidedCameoAssaultBuildUpPercent=99\n\
             AssaultBuildUpCapPercent=99\nKilledEnemyCameoBuildUpPercent=99\n\
             CameoBuildUpCapPercent=99\nCameoBuildUpDeathLossPercent=999\nCameoDefeatRewardEnabled=no\n\
             CameoRewardDurationSeconds=99999\nCameoRewardMessage=测试{blessing}\n\
             CameoIntelRewardEnabled=no\nCameoIntelGoodsId=9999999\n\
             ShowPrompt=no\nLogEnabled=no\n",
        );
        assert!(!cfg.enabled);
        assert_eq!(cfg.roll_interval_seconds, 30);
        assert_eq!(cfg.base_chance_percent, 30.0);
        assert_eq!(cfg.region_max_bonus_percent, 40.0);
        assert_eq!(cfg.curve_midpoint, 0.25);
        assert_eq!(cfg.curve_steepness, 10.0);
        assert_eq!(cfg.combat_chance_multiplier, 5.0);
        assert_eq!(cfg.max_chance_percent, 60.0);
        assert_eq!(cfg.region_level_override, 12);
        assert_eq!(cfg.region_expected_player_level_base, 50.0);
        assert_eq!(cfg.region_expected_player_level_step, 30.0);
        assert_eq!(cfg.weapon_upgrade_weight, 2.0);
        assert_eq!(cfg.ash_level_weight, 3.0);
        assert_eq!(cfg.secondary_adjustment_cap, 20.0);
        assert_eq!(cfg.region_expected_weapon_step, 2.5);
        assert_eq!(cfg.region_expected_ash_step, 1.2);
        assert_eq!(cfg.overlevel_boost_start_delta, 30.0);
        assert_eq!(cfg.overlevel_boost_saturation_delta, 60.0);
        assert_eq!(cfg.overlevel_boost_max_percent, 40.0);
        assert_eq!(cfg.overlevel_boost_curve_midpoint, 0.25);
        assert_eq!(cfg.overlevel_boost_curve_steepness, 10.0);
        assert_eq!(cfg.region_strength_lever_percent, 200.0);
        assert_eq!(cfg.pursuit_delta, 60.0);
        assert_eq!(cfg.cameo_chance_percent, 25.0);
        assert_eq!(cfg.open_area_cameo_multiplier, 3.0);
        assert_eq!(cfg.cameo_level_bonus, 3);
        assert_eq!(cfg.cameo_hp_multiplier_percent, 800);
        assert_eq!(cfg.cameo_curve_bonus_percent, 150.0);
        assert_eq!(cfg.cameo_power_spread_percent, 30.0);
        assert_eq!(cfg.cameo_damage_taken_percent, 50);
        assert_eq!(cfg.prompt_style, "Modal");
        assert!(!cfg.boss_fight_suppression);
        assert_eq!(cfg.non_combat_spawn_weight, 6);
        assert_eq!(cfg.combat_spawn_weight, 1);
        assert_eq!(cfg.max_active_weight, 12);
        assert_eq!(cfg.base_enemy_hp_percent, 40.0);
        assert_eq!(cfg.region_enemy_hp_bonus_percent, 50.0);
        assert_eq!(cfg.max_enemy_hp_percent, 150.0);
        assert_eq!(cfg.enemy_damage_taken_percent, 200);
        assert_eq!(cfg.min_enemy_damage_taken_percent, 50);
        assert_eq!(cfg.spawn_radius, 6.0);
        assert_eq!(cfg.spawn_delay_seconds, 10.0);
        assert_eq!(cfg.abandon_despawn_distance, 150.0);
        assert_eq!(cfg.abandon_despawn_seconds, 120.0);
        assert_eq!(cfg.avoided_enemy_assault_build_up_percent, 10.0);
        assert_eq!(cfg.avoided_cameo_assault_build_up_percent, 25.0);
        assert_eq!(cfg.assault_build_up_cap_percent, 50.0);
        assert_eq!(cfg.killed_enemy_cameo_build_up_percent, 10.0);
        assert_eq!(cfg.cameo_build_up_cap_percent, 50.0);
        assert_eq!(cfg.cameo_build_up_death_loss_percent, 100.0);
        assert!(!cfg.cameo_defeat_reward_enabled);
        assert_eq!(cfg.cameo_reward_duration_seconds, 7_200);
        assert_eq!(cfg.cameo_reward_message, "测试{blessing}");
        assert!(!cfg.cameo_intel_reward_enabled);
        assert_eq!(cfg.cameo_intel_goods_id, 999_999);
        assert!(!cfg.show_prompt);
        assert!(!cfg.log_enabled);
    }

    #[test]
    fn shipped_ini_has_designed_defaults() {
        let cfg =
            AttractionConfig::parse(include_str!("../BetterExperience.SpiritAshAttraction.ini"));
        assert!(cfg.enabled);
        assert_eq!(cfg.roll_interval_seconds, 60);
        assert_eq!(cfg.base_chance_percent, 2.0);
        assert_eq!(cfg.region_max_bonus_percent, 6.0);
        assert_eq!(cfg.combat_chance_multiplier, 3.0);
        assert_eq!(cfg.max_chance_percent, 50.0);
        assert!(cfg.boss_fight_suppression);
        assert_eq!(cfg.non_combat_spawn_weight, 3);
        assert_eq!(cfg.combat_spawn_weight, 6);
        assert_eq!(cfg.region_enemy_hp_bonus_percent, 20.0);
        assert_eq!(cfg.enemy_damage_taken_percent, 115);
        assert_eq!(cfg.min_enemy_damage_taken_percent, 100);
        assert_eq!(cfg.overlevel_boost_max_percent, 20.0);
        assert_eq!(cfg.region_strength_lever_percent, 75.0);
        assert_eq!(cfg.pursuit_delta, 30.0);
        assert_eq!(cfg.cameo_chance_percent, 4.0);
        assert_eq!(cfg.open_area_cameo_multiplier, 1.6);
        assert_eq!(cfg.cameo_level_bonus, 1);
        assert_eq!(cfg.cameo_hp_multiplier_percent, 400);
        assert_eq!(cfg.cameo_curve_bonus_percent, 50.0);
        assert_eq!(cfg.cameo_power_spread_percent, 25.0);
        assert_eq!(cfg.cameo_damage_taken_percent, 100);
        assert_eq!(cfg.abandon_despawn_distance, 60.0);
        assert_eq!(cfg.abandon_despawn_seconds, 20.0);
        assert_eq!(cfg.avoided_enemy_assault_build_up_percent, 1.0);
        assert_eq!(cfg.avoided_cameo_assault_build_up_percent, 8.0);
        assert_eq!(cfg.assault_build_up_cap_percent, 15.0);
        assert_eq!(cfg.killed_enemy_cameo_build_up_percent, 1.0);
        assert_eq!(cfg.cameo_build_up_cap_percent, 15.0);
        assert_eq!(cfg.cameo_build_up_death_loss_percent, 50.0);
        assert!(cfg.cameo_defeat_reward_enabled);
        assert_eq!(cfg.cameo_reward_duration_seconds, 1_800);
        assert!(cfg.cameo_reward_message.contains("{blessing}"));
        assert!(cfg.cameo_reward_message.contains("{effect}"));
        assert!(cfg.cameo_intel_reward_enabled);
        assert_eq!(cfg.cameo_intel_goods_id, 9_448);
        assert_eq!(cfg.prompt_style, "Auto");
        assert_eq!(cfg.spawn_radius, 14.0);
        assert!(
            cfg.cameo_quote_overrides
                .iter()
                .any(|(keyword, quote)| keyword == "malenia" && quote.contains("米凯拉"))
        );
        assert_eq!(cfg.aggro_delay_near_seconds, 5.0);
        assert_eq!(cfg.aggro_delay_far_seconds, 2.0);
        assert!(cfg.prompt_pursuit.contains("仇家"));
    }

    #[test]
    fn active_summon_state_rejects_cleared_and_sentinel_effects() {
        assert!(active_summon_state(403_010, false));
        assert!(!active_summon_state(0, false));
        assert!(!active_summon_state(u32::MAX, false));
        assert!(!active_summon_state(403_010, true));
    }

    #[test]
    fn player_level_dominates_secondary_equipment_and_ash_weights() {
        let cfg = AttractionConfig::default();
        let twinked = assess_threat(1, 10, 25, 10, &cfg);
        let high_level = assess_threat(1, 45, 0, 0, &cfg);
        assert_eq!(twinked.secondary_adjustment, 10.0);
        assert_eq!(twinked.effective_level, 20.0);
        assert_eq!(high_level.secondary_adjustment, 0.0);
        assert_eq!(high_level.effective_level, 45.0);
        assert!(high_level.effective_level > twinked.effective_level);
    }

    #[test]
    fn overlevel_boost_curve_is_capped_and_pursuit_starts_at_thirty() {
        let cfg = AttractionConfig::default();
        let baseline = assess_threat(1, 10, 0, 0, &cfg);
        let inside = assess_threat(1, 18, 0, 0, &cfg);
        let saturated = assess_threat(1, 34, 0, 0, &cfg);
        let pursuit = assess_threat(1, 40, 0, 0, &cfg);
        assert_eq!(baseline.y_boost_percent, 0.0);
        assert_eq!(inside.y_boost_percent, 0.0);
        assert!(saturated.y_boost_percent > 18.0);
        assert!(saturated.y_boost_percent <= cfg.overlevel_boost_max_percent);
        assert!(!saturated.pursuit);
        assert!(pursuit.pursuit);
        assert_eq!(pursuit.target_region_level, 3);
        assert!(pursuit.y_boost_percent <= cfg.overlevel_boost_max_percent);
    }

    #[test]
    fn region_strength_lever_scales_effective_region_without_map_cap() {
        let cfg = AttractionConfig::default();
        let expected = expected_player_level(6, &cfg);
        let weapon = expected_weapon_level(6, &cfg) as u32;
        let ash = expected_ash_level(6, &cfg) as u32;
        let baseline = assess_threat(6, expected as u32, weapon, ash, &cfg);
        let halfway = assess_threat(6, (expected + 16.0) as u32, weapon, ash, &cfg);
        let saturated = assess_threat(6, (expected + 24.0) as u32, weapon, ash, &cfg);
        assert_eq!(baseline.region_strength_lever, 0.0);
        assert_eq!(baseline.effective_region_level, 6.0);
        assert!((halfway.region_strength_lever - 0.75).abs() < 0.01);
        assert!((halfway.effective_region_level - 6.75).abs() < 0.01);
        assert!((saturated.region_strength_lever - 1.125).abs() < 0.01);
        assert!((saturated.effective_region_level - 7.125).abs() < 0.01);

        let mut half_lever = cfg.clone();
        half_lever.region_strength_lever_percent = 50.0;
        let reduced = assess_threat(6, (expected + 16.0) as u32, weapon, ash, &half_lever);
        assert!((reduced.region_strength_lever - 0.5).abs() < 0.01);
        assert!((reduced.effective_region_level - 6.5).abs() < 0.01);

        let mut extended = cfg.clone();
        extended.region_strength_lever_percent = 100.0;
        let uncapped = assess_threat(1, 300, 25, 10, &extended);
        assert!(uncapped.effective_region_level > 12.0);
        assert!(region_curve(uncapped.effective_region_level, &extended) <= 1.5);
    }

    #[test]
    fn cameo_level_bonus_uses_the_same_difficulty_formula_without_map_cap() {
        let cfg = AttractionConfig::default();
        let (level, budget, multiplier, hp) = cameo_target_hp(1_000, 2_000, 6.0, 10.0, 1.0, &cfg);
        assert_eq!(level, 7.0);
        assert!(budget > cfg.cameo_hp_multiplier_percent as f32);
        assert_eq!(hp, scaled_hp(2_000, multiplier));
        assert!(multiplier <= 1_000);

        let mut maxed = cfg.clone();
        maxed.cameo_level_bonus = 3;
        assert_eq!(cameo_level_for(12.0, &maxed), 15.0);
        assert_eq!(cameo_level_for(15.0, &maxed), 18.0);
        let (capped_level, _, capped_multiplier, capped_hp) =
            cameo_target_hp(1_000, 2_000, 11.0, 20.0, 1.0, &maxed);
        assert_eq!(capped_level, 14.0);
        assert_eq!(capped_hp, scaled_hp(2_000, capped_multiplier));

        let (_, regular_budget, _, _) = cameo_target_hp(169, 2_765, 11.0, 0.0, 0.75, &maxed);
        let (_, elite_budget, _, _) = cameo_target_hp(169, 2_765, 11.0, 0.0, 1.0, &maxed);
        let (_, apex_budget, _, _) = cameo_target_hp(169, 2_765, 11.0, 0.0, 1.25, &maxed);
        assert!(regular_budget < elite_budget && elite_budget < apex_budget);
        let expected_budget = maxed.cameo_hp_multiplier_percent as f32
            * (1.0 + maxed.cameo_curve_bonus_percent / 100.0 * region_curve(14.0, &maxed));
        assert!((elite_budget - expected_budget).abs() < 0.1);
        assert!((regular_budget - expected_budget * 0.75).abs() < 0.1);
        assert!((apex_budget - expected_budget * 1.25).abs() < 0.1);
    }

    #[test]
    fn cameo_hp_multiplier_never_leaks_to_sibling_slots() {
        let cameo = CameoPlan {
            slot_index: 1,
            base_level: 12.0,
            cameo_level: 12.0,
            rank: CameoRank::Apex,
            body_size: CameoBodySize::Medium,
            open_area: false,
            cameo_chance_percent: 5.0,
            native_power_score: 0.9,
            native_power_multiplier: 1.12,
            absolute_hp_budget_percent: 690.0,
            reference_hp: 169,
            cameo_native_hp: 2963,
            target_hp: 533,
            hp_multiplier_percent: 18,
            quote: "test".to_string(),
        };
        assert_eq!(event_slot_hp_multiplier(0, Some(&cameo), 100), 100);
        assert_eq!(event_slot_hp_multiplier(1, Some(&cameo), 100), 18);
        assert_eq!(event_slot_hp_multiplier(2, Some(&cameo), 100), 100);
        assert_eq!(event_slot_hp_multiplier(0, None, 80), 80);
    }

    #[test]
    fn open_area_cameo_multiplier_requires_large_clearance() {
        let cfg = AttractionConfig::default();
        assert_eq!(cameo_chance_for(CameoBodySize::Medium, &cfg, 0.0), 4.0);
        assert!((cameo_chance_for(CameoBodySize::Large, &cfg, 0.0) - 6.4).abs() < 0.01);
        assert!((cameo_chance_for(CameoBodySize::Colossal, &cfg, 0.0) - 6.4).abs() < 0.01);
        assert!((cameo_chance_for(CameoBodySize::Medium, &cfg, 2.5) - 6.5).abs() < 0.01);
    }

    #[test]
    fn avoided_units_accumulate_assault_build_up_until_cap() {
        let cfg = AttractionConfig::default();
        let after_enemies = accumulate_assault_build_up(0.0, 3, 0, &cfg);
        assert_eq!(after_enemies, 3.0);
        let after_cameos = accumulate_assault_build_up(after_enemies, 0, 2, &cfg);
        assert!((after_cameos - cfg.assault_build_up_cap_percent).abs() < 0.01);
        assert_eq!(
            accumulate_assault_build_up(after_cameos, 10, 10, &cfg),
            cfg.assault_build_up_cap_percent
        );
    }

    #[test]
    fn kills_accumulate_cameo_build_up_and_death_decays_partial_value() {
        let cfg = AttractionConfig::default();
        let after = accumulate_cameo_build_up(0.0, 3, &cfg);
        assert_eq!(after, 3.0);
        assert_eq!(
            accumulate_cameo_build_up(after, 100, &cfg),
            cfg.cameo_build_up_cap_percent
        );
        assert!((decay_cameo_build_up(10.0, 50.0) - 5.0).abs() < 0.01);
        assert_eq!(decay_cameo_build_up(10.0, 100.0), 0.0);
        assert!(event_fully_annihilated(true, 3, 0, 0));
        assert!(!event_fully_annihilated(true, 3, 1, 0));
        assert!(!event_fully_annihilated(false, 3, 0, 0));
    }

    #[test]
    fn resting_clears_alive_units_into_assault_build_up() {
        let tracked = |id, cameo| TrackedUnit {
            id,
            npc_id: id + 100,
            weight: 1,
            activate_at: None,
            aggro_delay: Duration::ZERO,
            cameo,
            force_full_hp: false,
            abandoned_since: None,
        };
        let pending = |npc_id, cameo| PendingUnit {
            npc_id,
            weight: 1,
            delay: Duration::ZERO,
            cameo,
            force_full_hp: cameo,
        };
        let event = AttractionEvent {
            units: vec![tracked(1, false), tracked(2, true), tracked(3, true)],
            pending: vec![pending(201, false), pending(202, true)],
        };
        let (enemies, cameos) = resting_cleared_counts(&event, |id| matches!(id, 1 | 3));
        assert_eq!((enemies, cameos), (2, 2));

        let cfg = AttractionConfig::default();
        let after = accumulate_assault_build_up(1.0, enemies, cameos, &cfg);
        assert!((after - cfg.assault_build_up_cap_percent).abs() < 0.01);
        let boosted = effective_chance_percent(1, false, cfg.assault_build_up_cap_percent, &cfg);
        assert!((boosted - 17.0).abs() < 0.1);
    }

    #[test]
    fn recent_spawn_history_deduplicates_and_keeps_latest_entries() {
        let mut history = Vec::new();
        remember_spawned_ids(&mut history, &[1, 2, 3]);
        remember_spawned_ids(&mut history, &[2, 4, 5]);
        assert_eq!(&history[..5], &[1, 3, 2, 4, 5]);
        remember_spawned_ids(&mut history, &(100..140).collect::<Vec<_>>());
        assert_eq!(history.len(), RECENT_SPAWN_HISTORY);
        assert_eq!(history.last(), Some(&139));
    }

    #[test]
    fn blessing_pool_is_distinct_and_never_repeats_back_to_back() {
        let mut effect_sets = HashSet::new();
        let mut keys = HashSet::new();
        for blessing in CAMEO_BLESSINGS {
            assert!(keys.insert(blessing.key));
            assert!(!blessing.effects.is_empty());
            assert!(blessing.effects.len() <= 2);
            let mut own_effects = HashSet::new();
            for id in blessing.effects {
                assert!(own_effects.insert(*id), "duplicate SpEffect {id}");
            }
            assert!(
                effect_sets.insert(blessing.effects),
                "duplicate blessing effect set for {}",
                blessing.key
            );
        }
        assert_eq!(CAMEO_BLESSINGS.len(), 4);
        assert_eq!(CAMEO_BLESSINGS[2].effects, &[620, 1861]);
        let mut rng = Lcg(0x1234_5678_9ABC_DEF0);
        let mut previous = 0usize;
        for _ in 0..32 {
            let next = choose_blessing_index(&mut rng, Some(previous));
            assert_ne!(next, previous);
            assert!(next < CAMEO_BLESSINGS.len());
            previous = next;
        }
    }

    #[test]
    fn blessing_effect_maintenance_replaces_anchor_only_checks() {
        assert_eq!(blessing_effect_action(None), BlessingEffectAction::Add);
        assert_eq!(
            blessing_effect_action(Some((-1.0, -1.0))),
            BlessingEffectAction::Keep
        );
        assert_eq!(
            blessing_effect_action(Some((60.0, 20.0))),
            BlessingEffectAction::Keep
        );
        assert_eq!(
            blessing_effect_action(Some((2.5, 1.5))),
            BlessingEffectAction::Refresh
        );
        assert_eq!(
            blessing_effect_action(Some((2.5, 0.2))),
            BlessingEffectAction::Refresh
        );
    }

    #[test]
    fn aggro_delay_is_longer_near_player_and_bounded() {
        let cfg = AttractionConfig::default();
        let near = aggro_delay(4.0, &cfg);
        let middle = aggro_delay(11.5, &cfg);
        let far = aggro_delay(14.0, &cfg);
        assert!(near > middle && middle > far);
        assert_eq!(near, Duration::from_secs_f32(5.0));
        assert_eq!(far, Duration::from_secs_f32(2.0));
        assert!(near <= Duration::from_secs(15));
        assert!(far >= Duration::from_secs_f32(cfg.spawn_delay_seconds));
    }
}
