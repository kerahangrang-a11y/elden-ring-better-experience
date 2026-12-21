from __future__ import annotations

from er_mod_manager.services.ini_config import (
    field_spec_for,
    parse_ini_entries,
    replace_ini_value,
)


def test_parse_and_replace_ini_preserves_comments_and_layout() -> None:
    text = "[Sample]\n; 说明：范围与难度\nEnabled=true\nMaxFieldUnits=6 ; 标准难度\nMode=Adaptive\n"
    entries = parse_ini_entries(text)
    assert [entry.key for entry in entries] == ["Enabled", "MaxFieldUnits", "Mode"]
    assert entries[0].comments == "说明：范围与难度"
    assert entries[1].value == "6"
    updated = replace_ini_value(text, entries[1].line_index, "8")
    assert "MaxFieldUnits=8 ; 标准难度\n" in updated
    assert "Enabled=true\n" in updated


def test_boss_reinforcement_fields_have_ranges_and_difficulty_help() -> None:
    entries = parse_ini_entries(
        "[BetterExperience.BossReinforcements]\n"
        "MaxFieldUnits=6\n"
        "BossSpawnDelaySeconds=1.0\n"
        "Mode=Adaptive\n"
        "MiniBossCameoChancePercent=4\n"
        "PriorityCameoChancePercent=12\n"
        "CameoHpPercent=35\n"
    )
    specs = {entry.key: field_spec_for(entry) for entry in entries}
    cap = specs["MaxFieldUnits"]
    assert cap.kind == "int"
    assert (cap.minimum, cap.maximum) == (1, 30)
    assert cap.use_slider is True
    assert "1-3 极低" in cap.help_text and "6 标准" in cap.help_text

    delay = specs["BossSpawnDelaySeconds"]
    assert delay.kind == "float"
    assert (delay.minimum, delay.maximum, delay.step) == (0.0, 10.0, 0.1)
    assert specs["Mode"].choices[0] == ("Adaptive", "自适应")
    assert specs["MiniBossCameoChancePercent"].maximum == 50
    assert "默认 4%" in specs["MiniBossCameoChancePercent"].help_text
    assert "默认 12%" in specs["PriorityCameoChancePercent"].help_text
    assert "默认 35%" in specs["CameoHpPercent"].help_text
    assert "无缝联机" in specs["CameoHpPercent"].help_text


def test_generic_config_uses_comments_as_help_and_infers_types() -> None:
    entries = parse_ini_entries(
        "[General]\n"
        "; 是否启用该功能\n"
        "EnableFeature=yes\n"
        "; 数值范围由模组自身定义\n"
        "Scale=1.25\n"
        "; 自由文本\n"
        "Label=Convergence\n"
    )
    assert field_spec_for(entries[0]).kind == "bool"
    assert field_spec_for(entries[0]).help_text == "是否启用该功能"
    assert field_spec_for(entries[1]).kind == "float"
    assert field_spec_for(entries[2]).kind == "text"


def test_spirit_attraction_fields_expose_progress_formula_and_cameo_controls() -> None:
    entries = parse_ini_entries(
        "[BetterExperience.SpiritAshAttraction]\n"
        "RollIntervalSeconds=120\n"
        "BaseChancePercent=4.0\n"
        "OverlevelBoostMaxPercent=20.0\n"
        "RegionStrengthLeverPercent=75.0\n"
        "PursuitDelta=30.0\n"
        "CameoChancePercent=5.0\n"
        "OpenAreaCameoMultiplier=1.6\n"
        "CameoLevelBonus=1\n"
        "CameoPowerSpreadPercent=25.0\n"
        "AbandonDespawnDistance=60.0\n"
        "AbandonDespawnSeconds=20.0\n"
        "AvoidedEnemyAssaultBuildUpPercent=1.0\n"
        "AvoidedCameoAssaultBuildUpPercent=8.0\n"
        "AssaultBuildUpCapPercent=15.0\n"
        "KilledEnemyCameoBuildUpPercent=1.0\n"
        "CameoBuildUpCapPercent=15.0\n"
        "CameoBuildUpDeathLossPercent=50.0\n"
        "CameoDefeatRewardEnabled=true\n"
        "CameoRewardDurationSeconds=1800\n"
        "CameoRewardMessage=余威散去——骨灰获得了「{blessing}」：{effect}。\n"
        "CameoIntelRewardEnabled=true\n"
        "CameoIntelGoodsId=9448\n"
        "CameoQuote.Malenia=我乃米凯拉的锋刃。\n"
        "PromptStyle=Auto\n"
        "FallbackNotificationTextId=20600\n"
        "FallbackModalTextId=22230009\n"
    )
    specs = {entry.key: field_spec_for(entry) for entry in entries}
    assert specs["RollIntervalSeconds"].minimum == 30
    assert specs["RollIntervalSeconds"].maximum == 600
    assert "默认 60 秒" in specs["RollIntervalSeconds"].help_text
    assert specs["BaseChancePercent"].kind == "float"
    assert "默认 2.0%" in specs["BaseChancePercent"].help_text
    assert "玩家等级" in specs["OverlevelBoostMaxPercent"].help_text
    lever = specs["RegionStrengthLeverPercent"]
    assert lever.kind == "float"
    assert (lever.minimum, lever.maximum, lever.step) == (0.0, 200.0, 5.0)
    assert "不受地图 12 区封顶" in lever.help_text
    assert "100-125" in lever.help_text
    assert specs["PursuitDelta"].minimum == 15
    assert specs["CameoChancePercent"].maximum == 25
    assert "默认 4.0%" in specs["CameoChancePercent"].help_text
    open_area = specs["OpenAreaCameoMultiplier"]
    assert (open_area.minimum, open_area.maximum, open_area.step) == (1.0, 3.0, 0.1)
    assert "默认 1.6" in open_area.help_text
    assert specs["CameoLevelBonus"].maximum == 3
    assert "0.75x" in specs["CameoPowerSpreadPercent"].help_text
    assert "1.25x" in specs["CameoPowerSpreadPercent"].help_text
    despawn_distance = specs["AbandonDespawnDistance"]
    assert (despawn_distance.minimum, despawn_distance.maximum) == (30.0, 150.0)
    assert "默认 60 米" in despawn_distance.help_text
    despawn_seconds = specs["AbandonDespawnSeconds"]
    assert (despawn_seconds.minimum, despawn_seconds.maximum) == (5.0, 120.0)
    assert "默认 20 秒" in despawn_seconds.help_text
    assert "坐火时被刷掉" in despawn_seconds.help_text
    assault = specs["AvoidedEnemyAssaultBuildUpPercent"]
    assert "坐火刷掉" in assault.help_text
    assert "全歼当前事件后清零" in assault.help_text
    assert "默认 8.0%" in specs["AvoidedCameoAssaultBuildUpPercent"].help_text
    assert specs["AssaultBuildUpCapPercent"].maximum == 50.0
    killed = specs["KilledEnemyCameoBuildUpPercent"]
    assert "死亡会扣除部分累积" in killed.help_text
    assert "残影现形时全部清零" in killed.help_text
    assert specs["CameoBuildUpCapPercent"].maximum == 50.0
    death_loss = specs["CameoBuildUpDeathLossPercent"]
    assert (death_loss.minimum, death_loss.maximum) == (0.0, 100.0)
    assert "默认 50%" in death_loss.help_text
    reward = specs["CameoDefeatRewardEnabled"]
    assert reward.kind == "bool"
    duration = specs["CameoRewardDurationSeconds"]
    assert (duration.minimum, duration.maximum, duration.step) == (60, 7200, 60)
    assert "1800" in duration.help_text
    message = specs["CameoRewardMessage"]
    assert message.kind == "text"
    assert "{blessing}" in message.help_text and "{effect}" in message.help_text
    intel = specs["CameoIntelRewardEnabled"]
    assert intel.kind == "bool"
    assert "光荣商人情报补丁" in intel.help_text
    intel_id = specs["CameoIntelGoodsId"]
    assert (intel_id.minimum, intel_id.maximum) == (1, 999_999)
    assert "9448" in intel_id.help_text
    assert specs["CameoQuote.Malenia"].label.endswith("malenia")
    assert "{name}" in specs["CameoQuote.Malenia"].help_text
    assert specs["PromptStyle"].choices[0] == ("Auto", "自动（推荐）")
    assert specs["FallbackNotificationTextId"].maximum == 2_000_000_000
    assert specs["FallbackModalTextId"].kind == "int"


def test_boss_cameo_quote_and_prompt_style_are_visual_fields() -> None:
    entries = parse_ini_entries(
        "[BetterExperience.BossReinforcements]\n"
        "CameoQuote={name}的余威显现。\n"
        "PromptStyle=Modal\n"
        "FallbackBossMinHp=3000\n"
    )
    quote = field_spec_for(entries[0])
    style = field_spec_for(entries[1])
    threshold = field_spec_for(entries[2])
    assert quote.kind == "text"
    assert "{name}" in quote.help_text
    assert style.kind == "choice"
    assert ("Modal", "原生确认黑框") in style.choices
    assert (threshold.minimum, threshold.maximum) == (500, 20000)


def test_spirit_ash_contract_v106_fields_are_visualized() -> None:
    entries = parse_ini_entries(
        "[MultipleSpiritAshes]\nSupportNonCombatDistance=52\nAutoReviveCooldownSeconds=15\n"
    )
    noncombat = field_spec_for(entries[0])
    cooldown = field_spec_for(entries[1])
    assert noncombat.kind == "float"
    assert (noncombat.minimum, noncombat.maximum) == (8.0, 120.0)
    assert cooldown.kind == "int"
    assert (cooldown.minimum, cooldown.maximum) == (1, 120)
    assert "手动使用骨灰道具也会被拒绝" in cooldown.help_text
