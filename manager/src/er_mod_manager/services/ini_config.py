from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class IniEntry:
    line_index: int
    section: str
    key: str
    value: str
    comments: str


@dataclass(frozen=True)
class FieldSpec:
    kind: str
    label: str
    help_text: str
    minimum: float | None = None
    maximum: float | None = None
    step: float = 1.0
    decimals: int = 1
    choices: tuple[tuple[str, str], ...] = ()
    use_slider: bool = False
    group_id: str = ""
    group_label: str = ""
    group_order: int = 0
    advanced: bool = False
    effective: str = "live"
    unit: str = ""
    difficulty: str = ""
    default: object | None = None


_COMMENT_PREFIXES = (";", "#")
_TRUE_VALUES = frozenset({"true", "1", "yes", "on"})
_FALSE_VALUES = frozenset({"false", "0", "no", "off"})

_BOSS_FIELDS: dict[str, FieldSpec] = {
    "enabled": FieldSpec(
        "bool",
        "启用 Boss 增援",
        "关闭后清理当前增援，且不再触发新的 Boss 增援。",
    ),
    "mode": FieldSpec(
        "choice",
        "增援模式",
        "自适应会按区域与场上兵种轮换；也可固定为小兵队、精英或小 Boss。",
        choices=(
            ("Adaptive", "自适应"),
            ("Squad", "小兵队 A"),
            ("Elites", "精英 B"),
            ("MiniBoss", "小 Boss C"),
        ),
    ),
    "squadcount": FieldSpec(
        "int",
        "小兵队目标数量",
        "范围 1-10；实际生成数还受场上权重上限 G 约束。",
        minimum=1,
        maximum=10,
        step=1,
    ),
    "elitecount": FieldSpec(
        "int",
        "精英目标数量",
        "范围 1-6；每名精英权重为 B=2。",
        minimum=1,
        maximum=6,
        step=1,
    ),
    "minibosscount": FieldSpec(
        "int",
        "小 Boss 目标数量",
        "范围 1-3；每名小 Boss 权重为 C=4。",
        minimum=1,
        maximum=3,
        step=1,
    ),
    "maxfieldunits": FieldSpec(
        "int",
        "场上单位权重上限 G",
        "A 小兵=1、B 精英=2、C 小 Boss=4；仅当当前权重+新权重≤G 时生成。\n"
        "难度对应：1-3 极低；4-5 低；6 标准；7-9 偏高；10-15 高；16-30 极限。",
        minimum=1,
        maximum=30,
        step=1,
        use_slider=True,
    ),
    "priorityplansenabled": FieldSpec(
        "bool",
        "启用重点 Boss 顺序方案",
        "为女武神与碎星启用 ABC 三套脚本，每场随机选一套并在复活时轮换。",
    ),
    "minibosscameochancepercent": FieldSpec(
        "int",
        "普通小 Boss 余威残影概率",
        "范围 0-50%，默认 4%。Boss 战已有主 Boss 与动态增援，因此保持低概率；"
        "仅从人形、动作可复用、非巨型/场地脚本型高人气 Boss 抽取；"
        "弱小 Boss 不会进入彩蛋池。",
        minimum=0,
        maximum=50,
        step=1,
        use_slider=True,
    ),
    "prioritycameochancepercent": FieldSpec(
        "int",
        "重点方案余威残影概率",
        "范围 0-60%，默认 12%。高于普通池，但仍遵守对应军团主题。",
        minimum=0,
        maximum=60,
        step=1,
        use_slider=True,
    ),
    "cameoscalepercent": FieldSpec(
        "int",
        "余威残影体型",
        "范围 65-90%，默认 78%。下限较高以免看起来像幼体化 Boss 或产生比例违和。",
        minimum=65,
        maximum=90,
        step=1,
        use_slider=True,
    ),
    "cameohppercent": FieldSpec(
        "int",
        "余威残影最大生命",
        "范围 20-100%，默认 35%；按原始 NpcParam 最大生命缩放，后续再乘残影曲线。"
        "Boss 战中残影是额外援军，不应再接近第二个完整 Boss。"
        "实际通过运行时生命倍率应用，兼容无缝联机、NG+ 与 NPC 血量模组。",
        minimum=20,
        maximum=100,
        step=1,
        use_slider=True,
    ),
    "cameodamagetakenpercent": FieldSpec(
        "int",
        "余威残影承伤",
        "范围 100-300%，默认 150%；数值越高越脆。",
        minimum=100,
        maximum=300,
        step=1,
        use_slider=True,
    ),
    "corruptsizepercent": FieldSpec(
        "int",
        "腐败感染者体型",
        "范围 100-160%，默认 115%；腐败单位会以 Team 29 无差别敌对。",
        minimum=100,
        maximum=160,
        step=1,
        use_slider=True,
    ),
    "corrupthppercent": FieldSpec(
        "int",
        "腐败感染者最大生命",
        "范围 100-200%，默认 135%。",
        minimum=100,
        maximum=200,
        step=1,
        use_slider=True,
    ),
    "corruptdamagetakenpercent": FieldSpec(
        "int",
        "腐败感染者承伤",
        "范围 30-100%，默认 75%；数值越低越硬。",
        minimum=30,
        maximum=100,
        step=1,
        use_slider=True,
    ),
    "squadrevivesperminute": FieldSpec(
        "int",
        "小兵每分钟复活次数",
        "范围 1-60；默认 3，即约每 20 秒补 1 名小兵。",
        minimum=1,
        maximum=60,
        step=1,
        use_slider=True,
    ),
    "eliterevivesperminute": FieldSpec(
        "int",
        "精英每分钟复活次数",
        "范围 1-30；默认 1，即每 60 秒补 1 名精英。",
        minimum=1,
        maximum=30,
        step=1,
        use_slider=True,
    ),
    "minibossreviveseconds": FieldSpec(
        "int",
        "小 Boss 复活间隔",
        "范围 10-600 秒；默认 120 秒。",
        minimum=10,
        maximum=600,
        step=10,
        use_slider=True,
    ),
    "rotateonrevive": FieldSpec(
        "bool",
        "复活时轮换兵种",
        "开启后重新抽取本地兵种/阵型；重点 Boss 在 ABC 三套方案之间轮换。",
    ),
    "bosssearchradius": FieldSpec(
        "float",
        "Boss 检索半径",
        "范围 20-200 米；在玩家周围寻找活跃 Boss 的距离。",
        minimum=20.0,
        maximum=200.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "fallbackbossminhp": FieldSpec(
        "int",
        "自定义 Boss 兜底血量阈值",
        "原版 Boss 标志未置位时，玩家锁定的敌人最大生命不低于此值才按 Boss 战处理。"
        "范围 500-20000，默认 3000；只影响识别，不改 Boss 数值。",
        minimum=500,
        maximum=20000,
        step=100,
        use_slider=True,
    ),
    "spawnradius": FieldSpec(
        "float",
        "开阔地生成半径",
        "范围 2.8-8 米；用于 Boss 附近和玩家附近的射线开阔点探测。",
        minimum=2.8,
        maximum=8.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "bossspawndelayseconds": FieldSpec(
        "float",
        "Boss 附近行动延迟",
        "范围 0-10 秒，默认 1.0 秒；在 Boss 附近实际生成后才开始计时。",
        minimum=0.0,
        maximum=10.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "playernearspawndelayseconds": FieldSpec(
        "float",
        "玩家附近行动延迟",
        "范围 0-10 秒，默认 2.0 秒；找不到 Boss 或其附近无开阔点时使用。",
        minimum=0.0,
        maximum=10.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "playerexactspawndelayseconds": FieldSpec(
        "float",
        "玩家身上行动延迟",
        "范围 0-10 秒，默认 3.0 秒；仅当前两种地点都无合适落点时使用。",
        minimum=0.0,
        maximum=10.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "logenabled": FieldSpec(
        "bool",
        "写入调试日志",
        "记录权重、生成来源、行动延迟、重点方案、腐败与余威残影播报结果。",
    ),
    "cameoquote": FieldSpec(
        "text",
        "通用余威残影台词",
        "支持 {name} 占位符，多个候选用 | 分隔；留空时使用每个 Boss 的 3 句内置专属台词。",
    ),
    "promptstyle": FieldSpec(
        "choice",
        "提示样式",
        "Auto 在 Boss 战中用不打断操作的提示；也可强制 Notification 或 Modal 原生确认黑框。",
        choices=(
            ("Auto", "自动（推荐）"),
            ("Notification", "顶部提示"),
            ("Modal", "原生确认黑框"),
        ),
    ),
    "fallbackmodaltextid": FieldSpec(
        "int",
        "确认黑框替补文本 ID",
        "自定义文本钩子不可用时使用 EventTextForTalk ID；默认 22230009“我听到了声音”。",
        minimum=0,
        maximum=2_000_000_000,
        step=1,
    ),
    "fallbacknotificationtextid": FieldSpec(
        "int",
        "顶部提示替补文本 ID",
        "自定义文本钩子不可用时使用 EventTextForMap ID；默认 20600“野兽眼眸正在颤动。”。",
        minimum=0,
        maximum=2_000_000_000,
        step=1,
    ),
}

_ATTRACTION_FIELDS: dict[str, FieldSpec] = {
    "Enabled".casefold(): FieldSpec(
        "bool",
        "启用骨灰随行风险平衡",
        "仅在骨灰存活随行时计时；关闭后清理本补丁吸引的敌人。本策略不影响 Boss 战增援。",
    ),
    "RollIntervalSeconds".casefold(): FieldSpec(
        "int",
        "概率检定周期",
        "范围 30-600 秒，默认 60 秒；缩短周期用于覆盖更短的战斗窗口，"
        "默认单次概率同步减半以维持近似的每小时期望。",
        minimum=30,
        maximum=600,
        step=1,
        use_slider=True,
    ),
    "BaseChancePercent".casefold(): FieldSpec(
        "float",
        "基础概率 X",
        "范围 0-30%，默认 2.0%；对应区域等级 1、每 60 秒的非战斗检定。",
        minimum=0.0,
        maximum=30.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "RegionMaxBonusPercent".casefold(): FieldSpec(
        "float",
        "区域曲线最大加值",
        "范围 0-40%，默认 6.0%；默认非战斗概率为区域 1 的 2% 到区域 12 的 8%，"
        "平滑 Logistic 曲线使前期克制、后期封顶。",
        minimum=0.0,
        maximum=40.0,
        step=0.5,
        decimals=1,
        use_slider=True,
    ),
    "CurveMidpoint".casefold(): FieldSpec(
        "float",
        "区域曲线中点",
        "范围 0.25-0.80，默认 0.55；越小则中期越早完成成长过渡。",
        minimum=0.25,
        maximum=0.80,
        step=0.01,
        decimals=2,
        use_slider=True,
    ),
    "CurveSteepness".casefold(): FieldSpec(
        "float",
        "区域曲线陡峭度",
        "范围 1.0-10.0，默认 4.0；越大则过渡越集中、两端越平缓。",
        minimum=1.0,
        maximum=10.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "CombatChanceMultiplier".casefold(): FieldSpec(
        "float",
        "战斗概率倍率",
        "范围 1.0-5.0，默认 3.0；普通战斗锁定时每 60 秒概率约为区域 1 的 6% 到区域 12 的 24%。Boss 战仍默认抑制。",
        minimum=1.0,
        maximum=5.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "MaxChancePercent".casefold(): FieldSpec(
        "float",
        "单次概率硬上限",
        "范围 0-60%，默认 50%；防止变量组合导致失控。",
        minimum=0.0,
        maximum=60.0,
        step=0.5,
        decimals=1,
        use_slider=True,
    ),
    "RegionLevelOverride".casefold(): FieldSpec(
        "int",
        "区域等级覆盖",
        "0=自动，1-12=强制等级；仅建议测试或特殊整合包使用。",
        minimum=0,
        maximum=12,
        step=1,
        use_slider=True,
    ),
    "RegionExpectedPlayerLevelBase".casefold(): FieldSpec(
        "float",
        "区域 1 期望玩家等级",
        "范围 1-50，默认 10；期望等级 = Base + (区域等级-1) * Step。",
        minimum=1.0,
        maximum=50.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "RegionExpectedPlayerLevelStep".casefold(): FieldSpec(
        "float",
        "每区期望等级增量",
        "范围 5-30，默认 16；默认区域 12 对应约 186 级。",
        minimum=5.0,
        maximum=30.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "WeaponUpgradeWeight".casefold(): FieldSpec(
        "float",
        "武器强化折算权重",
        "范围 0-2.0，默认 0.75；每高出区域期望 +1 折算成玩家等级加值。玩家等级仍是主轴。",
        minimum=0.0,
        maximum=2.0,
        step=0.05,
        decimals=2,
        use_slider=True,
    ),
    "AshLevelWeight".casefold(): FieldSpec(
        "float",
        "骨灰等级折算权重",
        "范围 0-3.0，默认 1.0；每高出区域期望 +1 折算成玩家等级加值。",
        minimum=0.0,
        maximum=3.0,
        step=0.05,
        decimals=2,
        use_slider=True,
    ),
    "SecondaryAdjustmentCap".casefold(): FieldSpec(
        "float",
        "次要变量修正上限",
        "范围 0-20 级，默认 ±10 级；防止装备与骨灰等级压过玩家等级。",
        minimum=0.0,
        maximum=20.0,
        step=0.5,
        decimals=1,
        use_slider=True,
    ),
    "RegionExpectedWeaponStep".casefold(): FieldSpec(
        "float",
        "每区期望武器强化",
        "范围 0-2.5，默认 1.35；用于估计当前区域合理装备强化。",
        minimum=0.0,
        maximum=2.5,
        step=0.05,
        decimals=2,
        use_slider=True,
    ),
    "RegionExpectedAshStep".casefold(): FieldSpec(
        "float",
        "每区期望骨灰等级",
        "范围 0-1.2，默认 0.9；用于估计当前区域合理骨灰强化。",
        minimum=0.0,
        maximum=1.2,
        step=0.05,
        decimals=2,
        use_slider=True,
    ),
    "OverlevelBoostStartDelta".casefold(): FieldSpec(
        "float",
        "Y 强化起始超区差值",
        "有效等级超过当前区域期望多少级后开始强化，范围 0-30，默认 8。",
        minimum=0.0,
        maximum=30.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "OverlevelBoostSaturationDelta".casefold(): FieldSpec(
        "float",
        "Y 强化接近饱和差值",
        "范围 10-60，默认 24；到达附近时曲线平滑接近 Y 上限。",
        minimum=10.0,
        maximum=60.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "OverlevelBoostMaxPercent".casefold(): FieldSpec(
        "float",
        "Y 最大强化百分比",
        "仅用于骨灰吸引敌人，不影响 Boss 增援。范围 0-40%，默认 20%；"
        "玩家等级超区后按曲线启用，最终血量仍受 MaxEnemyHpPercent 硬上限约束。",
        minimum=0.0,
        maximum=40.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "OverlevelBoostCurveMidpoint".casefold(): FieldSpec(
        "float",
        "Y 曲线中点",
        "范围 0.25-0.75，默认 0.5；控制超区强化何时进入加速段。",
        minimum=0.25,
        maximum=0.75,
        step=0.01,
        decimals=2,
        use_slider=True,
    ),
    "OverlevelBoostCurveSteepness".casefold(): FieldSpec(
        "float",
        "Y 曲线陡峭度",
        "范围 1.0-10.0，默认 4.0。",
        minimum=1.0,
        maximum=10.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "RegionStrengthLeverPercent".casefold(): FieldSpec(
        "float",
        "玩家强度区域杠杆",
        "范围 0-200%，默认 75%；按有效玩家等级的连续区域档位抬高当前区域的有效难度。"
        "默认 75% 保留当前区域 25% 权重，同时让玩家超区强度贡献 75%；计算结果不受地图 12 区封顶。"
        "普通吸引怪血量曲线仍以 12 区封顶，Boss 战增援中的稀有残影也读取本值。"
        "难度参考：0 关闭，25-50 轻度，75 标准，100-125 偏高，150-200 高压。",
        minimum=0.0,
        maximum=200.0,
        step=5.0,
        decimals=1,
        use_slider=True,
    ),
    "PursuitDelta".casefold(): FieldSpec(
        "float",
        "高阶仇家追杀阈值",
        "范围 15-60 级，默认 30；超过后从与有效等级匹配的高阶区域池抽取敌人。",
        minimum=15.0,
        maximum=60.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "CameoChancePercent".casefold(): FieldSpec(
        "float",
        "余威残影概率",
        "范围 0-25%，默认 4.0%；每次成功生成吸引事件后判定一次，只替换既有槽位，不增加权重预算。",
        minimum=0.0,
        maximum=25.0,
        step=0.5,
        decimals=1,
        use_slider=True,
    ),
    "OpenAreaCameoMultiplier".casefold(): FieldSpec(
        "float",
        "开阔地残影概率倍率",
        "范围 1.0-3.0，默认 1.6；当附近可容纳大型或巨型残影（至少约 4 米净空）时，"
        "把 CameoChancePercent 乘以本值，默认由 4% 提升到 6.4%。"
        "狭窄地形仍使用基础概率并只从适应空间的中型池抽取。",
        minimum=1.0,
        maximum=3.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "CameoLevelBonus".casefold(): FieldSpec(
        "int",
        "余威残影等级加值",
        "范围 0-3，默认 +1；残影难度等级 = 有效区域等级 + 本值，不按地图等级封顶，"
        "高阶处由 Logistic 曲线自然趋缓；血量与承伤严格套用该等级公式。",
        minimum=0,
        maximum=3,
        step=1,
    ),
    "CameoHpMultiplierPercent".casefold(): FieldSpec(
        "int",
        "余威残影绝对血量预算基数",
        "以事件参考敌人血量为锚点、但不读取 Boss 原生血量或原版难度的绝对预算基数；"
        "范围 150-800%，默认 400%。再乘主难度曲线与彩蛋档位后写入运行时最大生命。",
        minimum=150,
        maximum=800,
        step=10,
        use_slider=True,
    ),
    "CameoCurveBonusPercent".casefold(): FieldSpec(
        "float",
        "残影主曲线增幅",
        "范围 0-150%，默认 50%；绝对血量预算随现有主难度 Logistic 曲线从区域 1 到区域 12 最高增加这一比例。",
        minimum=0.0,
        maximum=150.0,
        step=5.0,
        decimals=1,
        use_slider=True,
    ),
    "CameoPowerSpreadPercent".casefold(): FieldSpec(
        "float",
        "残影档位强度差",
        "范围 0-30%，默认 25%；按 Boss 原生血量 70%、卢恩 20%、威胁等级 10% 归一化评分，"
        "在预算的 -差值到 +差值之间连续调整；默认范围为 0.75x 到 1.25x，"
        "比旧版 15% 更明显地保留原生 Boss 强弱差异。",
        minimum=0.0,
        maximum=30.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "CameoDamageTakenPercent".casefold(): FieldSpec(
        "int",
        "余威残影承伤",
        "范围 50-300%，默认 100%；数值越低越硬。",
        minimum=50,
        maximum=300,
        step=5,
        use_slider=True,
    ),
    "BossFightSuppression".casefold(): FieldSpec(
        "bool",
        "Boss 战暂停检定",
        "Boss 已有独立增援且应保持里程碑强度；默认开启，避免双系统叠加。",
    ),
    "NonCombatSpawnWeight".casefold(): FieldSpec(
        "int",
        "非战斗生成权重",
        "范围 1-6，默认 3；A=1、B=2、C=4，本补丁不生成 C 级小 Boss。",
        minimum=1,
        maximum=6,
        step=1,
    ),
    "CombatSpawnWeight".casefold(): FieldSpec(
        "int",
        "战斗生成权重",
        "范围 1-6，默认 6；默认约 4 名小兵 + 1 名精英，不含小 Boss。",
        minimum=1,
        maximum=6,
        step=1,
    ),
    "MaxActiveWeight".casefold(): FieldSpec(
        "int",
        "同时存在权重上限",
        "范围 1-12，默认 10；超过时跳过新事件，避免滚雪球。",
        minimum=1,
        maximum=12,
        step=1,
    ),
    "BaseEnemyHpPercent".casefold(): FieldSpec(
        "float",
        "区域 1 基础血量",
        "范围 40-120%，默认 80%；战力弱于 Boss 战增援。",
        minimum=40.0,
        maximum=120.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "RegionEnemyHpBonusPercent".casefold(): FieldSpec(
        "float",
        "区域血量曲线加值",
        "范围 0-50%，默认 20%；与区域曲线 S(R) 相乘。",
        minimum=0.0,
        maximum=50.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "MaxEnemyHpPercent".casefold(): FieldSpec(
        "float",
        "敌人血量硬上限",
        "范围 50-150%，默认 110%；同时限制区域曲线与 Y 强化后的最终血量。",
        minimum=50.0,
        maximum=150.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "EnemyDamageTakenPercent".casefold(): FieldSpec(
        "int",
        "敌人基础承伤",
        "范围 100-200%，默认 115%；数值越高越脆。",
        minimum=100,
        maximum=200,
        step=1,
        use_slider=True,
    ),
    "MinEnemyDamageTakenPercent".casefold(): FieldSpec(
        "int",
        "Y 强化后最低承伤",
        "范围 50-200%，默认 100%；Y 强化降低承伤时不会低于此值。",
        minimum=50,
        maximum=200,
        step=1,
        use_slider=True,
    ),
    "SpawnRadius".casefold(): FieldSpec(
        "float",
        "开阔地生成半径",
        "骨灰吸引敌人专用：范围 6.0-18.0 米，默认 14.0 米；沿用 Boss 增援的射线开阔地规则，"
        "但离玩家更远，无合适点时才回退到玩家身上。",
        minimum=6.0,
        maximum=18.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "SpawnDelaySeconds".casefold(): FieldSpec(
        "float",
        "生成后行动延迟",
        "生成后的最短安全延迟下限，范围 0-10 秒，默认 1.5 秒。",
        minimum=0.0,
        maximum=10.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "AggroDelayNearSeconds".casefold(): FieldSpec(
        "float",
        "近距生成仇恨延迟",
        "生成点越靠近玩家内圈，等待越久；范围 0-15 秒，默认 5.0 秒。",
        minimum=0.0,
        maximum=15.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "AggroDelayFarSeconds".casefold(): FieldSpec(
        "float",
        "远距生成仇恨延迟",
        "生成点在外圈时的较短等待；范围 0-15 秒，默认 2.0 秒。",
        minimum=0.0,
        maximum=15.0,
        step=0.1,
        decimals=1,
        use_slider=True,
    ),
    "AbandonDespawnDistance".casefold(): FieldSpec(
        "float",
        "脱索敌清理距离",
        "范围 30-150 米，默认 60 米；单位已开始行动、玩家锁定目标不在其附近，"
        "且距离持续达到本值后才进入清理计时。",
        minimum=30.0,
        maximum=150.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "AbandonDespawnSeconds".casefold(): FieldSpec(
        "float",
        "脱索敌清理等待",
        "范围 5-120 秒，默认 20 秒；满足脱索敌与远距条件持续这么久后单位消失。"
        "正常击杀不计入残影概率累积；坐火时被刷掉的存活单位会按普通敌人与残影分别计入。",
        minimum=5.0,
        maximum=120.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "AvoidedEnemyAssaultBuildUpPercent".casefold(): FieldSpec(
        "float",
        "避战普通袭击累积",
        "范围 0-10%，默认 1.0%；每有一名被放走或坐火刷掉的普通敌人，"
        "下一次及后续普通袭击的触发概率增加这一数值；玩家全歼当前事件后清零。",
        minimum=0.0,
        maximum=10.0,
        step=0.5,
        decimals=1,
        use_slider=True,
    ),
    "AvoidedCameoAssaultBuildUpPercent".casefold(): FieldSpec(
        "float",
        "避战残影袭击累积",
        "范围 0-25%，默认 8.0%；每有一名被放走或坐火刷掉的残影，"
        "普通袭击触发概率增加这一数值；玩家全歼当前事件后清零。",
        minimum=0.0,
        maximum=25.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "AssaultBuildUpCapPercent".casefold(): FieldSpec(
        "float",
        "普通袭击累积上限",
        "范围 0-50%，默认 15%；限制避战累积给普通袭击触发率带来的额外百分点。",
        minimum=0.0,
        maximum=50.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "KilledEnemyCameoBuildUpPercent".casefold(): FieldSpec(
        "float",
        "击杀残影累积",
        "范围 0-10%，默认 1.0%；每击杀一名本模组生成的敌人，"
        "下一次强敌残影的判定概率增加这一数值；玩家死亡会扣除部分累积，残影现形时全部清零。",
        minimum=0.0,
        maximum=10.0,
        step=0.5,
        decimals=1,
        use_slider=True,
    ),
    "CameoBuildUpCapPercent".casefold(): FieldSpec(
        "float",
        "残影累积上限",
        "范围 0-50%，默认 15%；限制击杀血气与玩家杀气对后续残影概率的额外加成。",
        minimum=0.0,
        maximum=50.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "CameoBuildUpDeathLossPercent".casefold(): FieldSpec(
        "float",
        "死亡削减残影累积",
        "范围 0-100%，默认 50%；玩家每次死亡时扣除当前残影累积的这一比例；"
        "另一次真正生成残影时仍会全部清零。",
        minimum=0.0,
        maximum=100.0,
        step=5.0,
        decimals=1,
        use_slider=True,
    ),
    "CameoDefeatRewardEnabled".casefold(): FieldSpec(
        "bool",
        "启用残影击败赐福",
        "开启后，击败余威残影会随机给存活骨灰附加战王/坚壁/黄金/迅影赐福之一；"
        "再次击败残影会替换赐福并重置时间，不叠加。",
    ),
    "CameoRewardDurationSeconds".casefold(): FieldSpec(
        "int",
        "残影赐福持续时间",
        "范围 60-7200 秒，默认 1800 秒（现实 30 分钟）；玩家死亡或坐火不会清除，"
        "期间重新召唤的骨灰也会获得当前剩余时长的赐福。",
        minimum=60,
        maximum=7200,
        step=60,
        use_slider=True,
    ),
    "CameoRewardMessage".casefold(): FieldSpec(
        "text",
        "残影赐福提示",
        "获得赐福时的顶部提示。支持 {blessing} 替换为赐福名，{effect} 替换为效果说明。",
    ),
    "CameoIntelRewardEnabled".casefold(): FieldSpec(
        "bool",
        "首次击杀发放《残影与袭击》",
        "开启后，第一次击败任意本模组生成的敌人会尝试把《残影与袭击》情报物品加入行囊一次；"
        "该物品由独立的光荣商人情报补丁提供，补丁未安装时自动跳过。",
    ),
    "CameoIntelGoodsId".casefold(): FieldSpec(
        "int",
        "《残影与袭击》物品 ID",
        "光荣商人情报补丁使用的 EquipParamGoods 行 ID，范围 1-999999，默认 9448。"
        "修改后必须与情报补丁中的物品行一致，否则不会发放非法物品。",
        minimum=1,
        maximum=999_999,
        step=1,
    ),
    "SupportNonCombatDistance".casefold(): FieldSpec(
        "float",
        "非战斗骨灰牵引距离",
        "骨灰契约模组：玩家未处于战斗时的传送距离，范围 8-120 米，默认 52 米；"
        "战斗仍使用较严格的 SupportDistance（默认 38 米）。",
        minimum=8.0,
        maximum=120.0,
        step=1.0,
        decimals=1,
        use_slider=True,
    ),
    "AutoReviveCooldownSeconds".casefold(): FieldSpec(
        "int",
        "骨灰自动复活冷却",
        "骨灰契约模组：真实死亡后等待多少秒再自动重新召唤，范围 1-120 秒，默认 20 秒；"
        "冷却结束前手动使用骨灰道具也会被拒绝，无法借此绕过冷却。",
        minimum=1,
        maximum=120,
        step=1,
        use_slider=True,
    ),
    "RepeatSameAsh".casefold(): FieldSpec(
        "choice",
        "同一骨灰再次使用",
        "false（推荐）：再次使用已召唤骨灰的道具时，收回该骨灰；"
        "true：再召唤一份同款骨灰；game：交给游戏或其他模组处理。",
        choices=(
            ("false", "收回已召唤的该骨灰（推荐）"),
            ("true", "再召唤一份同款骨灰"),
            ("game", "交给游戏/其他模组处理"),
        ),
    ),
    "SuppressPrompts".casefold(): FieldSpec(
        "bool",
        "跳过召唤/遣返确认框",
        "false（默认）保留原版遣返骨灰确认弹窗；true 隐藏确认框，适合追求连续操作。",
    ),
    "PromptNonCombat".casefold(): FieldSpec(
        "text",
        "非战斗提示语",
        "骨灰随行吸引敌人时的法魂风格提示，可自由改写。",
    ),
    "PromptCombat".casefold(): FieldSpec(
        "text",
        "战斗提示语",
        "玩家处于战斗状态并触发事件时的提示，可自由改写。",
    ),
    "PromptPursuit".casefold(): FieldSpec(
        "text",
        "高阶仇家提示语",
        "超区过多、高等级区域仇家追来时的提示，可自由改写。",
    ),
    "PromptStyle".casefold(): FieldSpec(
        "choice",
        "提示样式",
        "Auto 脱战优先原生确认黑框、战斗中回退顶部提示；也可强制 Notification 或 Modal。",
        choices=(
            ("Auto", "自动（推荐）"),
            ("Notification", "顶部提示"),
            ("Modal", "原生确认黑框"),
        ),
    ),
    "FallbackModalTextId".casefold(): FieldSpec(
        "int",
        "确认黑框替补文本 ID",
        "自定义文本钩子不可用时使用 EventTextForTalk ID；默认 22230009“我听到了声音”。",
        minimum=0,
        maximum=2_000_000_000,
        step=1,
    ),
    "FallbackNotificationTextId".casefold(): FieldSpec(
        "int",
        "顶部提示替补文本 ID",
        "自定义文本钩子不可用时使用 EventTextForMap ID；默认 20600“野兽眼眸正在颤动。”。",
        minimum=0,
        maximum=2_000_000_000,
        step=1,
    ),
    "ShowPrompt".casefold(): FieldSpec(
        "bool",
        "显示进场提示",
        "关闭后只写日志，不在游戏内显示提示。",
    ),
    "LogEnabled".casefold(): FieldSpec(
        "bool",
        "写入调试日志",
        "记录概率、区域曲线、玩家进度修正、Y、追杀区域、生成点与清理。",
    ),
}


def parse_ini_entries(text: str) -> tuple[IniEntry, ...]:
    entries: list[IniEntry] = []
    section = ""
    pending_comments: list[str] = []
    for line_index, raw_line in enumerate(text.split("\n")):
        stripped = raw_line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip()
            pending_comments.clear()
            continue
        if stripped.startswith(_COMMENT_PREFIXES):
            comment = stripped.lstrip(";#").strip()
            if comment and not _is_decoration_comment(comment):
                pending_comments.append(comment)
            continue
        if not stripped:
            pending_comments.clear()
            continue
        if "=" not in raw_line:
            pending_comments.clear()
            continue
        raw_key, raw_value = raw_line.split("=", 1)
        key = raw_key.strip()
        if not key or any(char.isspace() for char in key):
            pending_comments.clear()
            continue
        value = _strip_inline_comment(raw_value).strip()
        entries.append(
            IniEntry(
                line_index=line_index,
                section=section,
                key=key,
                value=value,
                comments=" ".join(pending_comments)[:700],
            )
        )
        pending_comments.clear()
    return tuple(entries)


def field_spec_for(entry: IniEntry) -> FieldSpec:
    boss_spec = _BOSS_FIELDS.get(entry.key.casefold())
    if boss_spec is not None and _looks_like_boss_reinforcements(entry):
        return boss_spec
    attraction_spec = _ATTRACTION_FIELDS.get(entry.key.casefold())
    if attraction_spec is not None and _looks_like_spirit_attraction(entry):
        return attraction_spec
    if _looks_like_spirit_attraction(entry):
        key = entry.key.casefold()
        if key.startswith("cameoquote."):
            keyword = key.removeprefix("cameoquote.")
            return FieldSpec(
                "text",
                f"残影专属台词 · {keyword}",
                "按 Boss 名称关键词匹配，支持 {name} 占位符；用 | 分隔 2-3 句候选台词，每次随机选择。",
            )
    priority_spec = _priority_field_spec(entry)
    if priority_spec is not None:
        return priority_spec
    return _infer_generic_spec(entry)


def replace_ini_value(text: str, line_index: int, new_value: str) -> str:
    lines = text.split("\n")
    if not (0 <= line_index < len(lines)) or "=" not in lines[line_index]:
        return text
    line = lines[line_index]
    equals_index = line.index("=")
    prefix = line[: equals_index + 1]
    remainder = line[equals_index + 1 :]
    comment_index = _inline_comment_index(remainder)
    if comment_index >= 0:
        value_part = remainder[:comment_index]
        comment_part = remainder[comment_index:]
    else:
        value_part = remainder
        comment_part = ""
    leading = value_part[: len(value_part) - len(value_part.lstrip(" \t"))]
    old_value = value_part.strip()
    trailing = value_part[len(value_part.rstrip(" \t")) :] if old_value else ""
    lines[line_index] = f"{prefix}{leading}{new_value}{trailing}{comment_part}"
    return "\n".join(lines)


def format_field_value(spec: FieldSpec, value: object) -> str:
    if spec.kind == "bool":
        return "true" if bool(value) else "false"
    if spec.kind == "int":
        return str(int(value))
    if spec.kind == "float":
        return f"{float(value):.{max(spec.decimals, 0)}f}"
    return str(value)


def _is_decoration_comment(comment: str) -> bool:
    return bool(comment) and all(char in "=-_*#; " for char in comment)


def _strip_inline_comment(raw_value: str) -> str:
    comment_index = _inline_comment_index(raw_value)
    if comment_index < 0:
        return raw_value
    return raw_value[:comment_index]


def _inline_comment_index(value: str) -> int:
    quote: str | None = None
    for index, char in enumerate(value):
        if char in {"'", '"'}:
            if quote == char:
                quote = None
            elif quote is None:
                quote = char
            continue
        if quote is None and char in _COMMENT_PREFIXES:
            return index
    return -1


def _looks_like_boss_reinforcements(entry: IniEntry) -> bool:
    return "bossreinforcements" in entry.section.casefold()


def _looks_like_spirit_attraction(entry: IniEntry) -> bool:
    section = entry.section.casefold()
    return "spiritash" in section or "spiritashattraction" in section


def _priority_field_spec(entry: IniEntry) -> FieldSpec | None:
    if not entry.section.casefold().startswith("priorityplan."):
        return None
    key = entry.key.casefold()
    if key in {"bossname", "bossnames"}:
        return FieldSpec(
            "text",
            "Boss 匹配名",
            "匹配 NpcName 或 Smithbox 英文名；多个关键词用逗号分隔。",
        )
    if key == "cameoid":
        return FieldSpec(
            "int",
            "彩蛋 NpcParam ID",
            "填对应军团主题的强敌/强小 Boss 的 NpcParam ID；0 表示禁用替换。",
            minimum=0,
            maximum=99_999_999,
            step=1,
        )
    if key == "cameoquote":
        return FieldSpec(
            "text",
            "重点方案余威台词",
            "支持 {name} 占位符，可用 | 分隔多句；留空则回退到主配置或该 Boss 的 3 句内置台词。",
        )
    if key in {"schemea", "schemeb", "schemec"}:
        return FieldSpec(
            "text",
            f"{entry.key[-1].upper()} 顺序方案",
            "槽位格式：权重:NpcParamID[:cameo][:corrupt]，多格用逗号分隔；A=1、B=2、C=4。",
        )
    return None


def _infer_generic_spec(entry: IniEntry) -> FieldSpec:
    value = entry.value.strip()
    label = _humanize(entry.key)
    fallback_help = entry.comments or "可直接修改此项；保存时仅替换当前行的值并保留注释。"
    lowered = value.casefold()
    if lowered in _TRUE_VALUES | _FALSE_VALUES:
        return FieldSpec("bool", label, fallback_help)
    if re.fullmatch(r"[+-]?\d+", value):
        return FieldSpec("int", label, fallback_help, step=1)
    if re.fullmatch(r"[+-]?(?:\d+\.\d*|\d*\.\d+)", value):
        return FieldSpec("float", label, fallback_help, step=0.1, decimals=1)
    return FieldSpec("text", label, fallback_help)


def _humanize(key: str) -> str:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key)
    spaced = spaced.replace("_", " ").replace("-", " ").strip()
    return spaced or key
