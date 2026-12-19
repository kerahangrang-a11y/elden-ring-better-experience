# Better Experience for ELDEN RING / Convergence

[English README](README.en.md)

“更好的体验 / Better Experience”是一组面向《艾尔登法环》**Convergence（法魂）** 整合包的体验扩展。当前测试基线为 **ELDEN RING 1.17.2（2.7.2.0）+ Convergence 3.x + me3 0.13.0**。部分功能面向 **Seamless Co-op 2.0.3** 的本地/朋友联机环境。

本仓库只包含自研源码、构建脚本、配置模板、文档和可选的历史发布资产；**不发布管理器，不包含游戏本体、原版游戏数据、存档、日志或第三方未授权代码**。用户只需要正版游戏、自己的 Convergence/me3 环境和标准 me3 安装方式。

## AI 开发声明

本系列由用户提出需求、约束、测试与验收；代码、配置、构建脚本、文本和文档由 AI 编程助手 **Codex**（使用用户当时配置的模型/服务商）大量协助生成、修改和排错。AI 输出可能存在错误或遗漏；使用前请备份存档，并在离线环境自行验证。完整说明见 [AI_DISCLOSURE.md](AI_DISCLOSURE.md)。

## 支持环境与使用边界

- 面向 **ELDEN RING 1.17.2 / 2.7.2.0、Convergence 3.x、me3 0.13.0**；其他版本未验证。
- **仅限离线环境**（关闭 Easy Anti-Cheat）或本地/朋友间的 Seamless Co-op；不适用于官方联机、EAC 保护模式或公平竞技在线服务。
- 安装前请完整备份存档；不要覆盖根目录 `Game/regulation.bin`；本系列不保证与所有整合包、DLL、地图或画质模组兼容。
- 本项目与 FromSoftware、Bandai Namco、Convergence、me3、Seamless Co-op 或其维护者无隶属关系。

## 当前组件

| 组件 | 当前版本 | 公开内容 |
|---|---:|---|
| [Spirit Ash Contract](components/spirit-ash-contract/README.md) | 1.0.9 | 原生 DLL/INI + 源码；基于 ArialSenki/Multiple Spirit Ashes（MIT/Apache） |
| [Boss Reinforcements](components/boss-reinforcements/README.md) | 1.2.13 | 原生 DLL/INI + 源码；基于 ArialSenki/NpcSpawner（MIT/Apache） |
| Boss Priority Plans | 1.0.0 | Boss Reinforcements 的可选配置 `BetterExperience.BossReinforcements.Plans.ini` |
| Spirit Ash Attraction | 1.0.12 | Boss Reinforcements 的可选配置 `BetterExperience.SpiritAshAttraction.ini` |
| [Enemy Health Balance](components/enemy-health-balance/README.md) | 1.1.0 | 原生 DLL/INI + 源码；思路参考 ArialSenki/NativeTweaks（MIT） |
| [Death Runes](components/death-runes/README.md) | 1.0.0 | HKS 模块与 hook 源码；不发布修改后的 Convergence 基础脚本 |
| [Great Rune Lantern](components/greatrune-lantern/README.md) | 1.0.0 | 已停用的 legacy HKS 源码；不发布基础脚本 |
| [Keep Statuses](components/keep-statuses/README.md) | 1.0.0 | 已停用的 legacy HKS 源码；不发布基础脚本 |
| [Bolus Status Rework](components/bolus-status-rework/README.md) | 1.0.0 | HKS 模块与 hook 源码；不发布修改后的 game/Convergence 数据 |

### 暂未公开的组件

为避免明确的风险，以下组件不在本次公开仓库或历史 Release 中分发：

- `better-exp-persistent-buffs`（1.35.6-be.2）与 `better-exp-infinite-weapon-buffs`（1.0.2）：源自 `imCioco/EldenRing-Modding`，该上游仓库当前没有提供 LICENSE；在取得明确授权或独立重写前不公开源码、DLL 和历史包。
- `better-exp-cameo-intel`（1.0.2）：当前工具与数据补丁仍依赖未清理的本地代码和修改后的 `regulation.bin`/文本包，待独立、无游戏数据的公开工具方案完成后再发布。
- `Bolus Status Rework`、`Death Runes`、`Great Rune Lantern`、`Keep Statuses` 的历史二进制包包含修改后的 Convergence/game 文件，因此只发布原创模块、hook 和说明，不发布旧安装包。
- `expanded-talisman-slots` 不属于“更好的体验”系列，未包含在本仓库。

详见 [docs/not-published.md](docs/not-published.md)。

## 安装：标准 me3，无需管理器

当前 `v0.98.0` 发布包是标准 me3 文件夹 + 通用启动脚本，不依赖任何自建模组管理器。

1. 下载 `BetterExperience-Bundle-v0.98.0.zip`，解压到 `Game\BetterExperience`（建议目录名）。
2. 保持自己的 Convergence / Convergence + Seamless 基础 profile 不变。
3. 双击 `start-better-experience.cmd`，脚本会用现有基础 profile 叠加加载 `natives\` 中的 Better Experience DLL。
4. 如果你的 `me3.exe` 或基础 profile 不在默认位置，可传入参数：

```cmd
start-better-experience.cmd "<base-profile.me3>" "<path-to-me3.exe>" [savefile]
```

也可以直接用 me3 CLI（`--profile`、`--package`、`--native` 均可按需重复）：

```cmd
me3.exe launch --profile "<base-profile.me3>" ^
  --native "<BetterExperience>\natives\BetterExperience.SpiritAshes.dll" ^
  --native "<BetterExperience>\natives\BetterExperience.BossReinforcements.dll" ^
  --native "<BetterExperience>\natives\BetterExperience.EnemyHealthBalance.dll"
```

需要持久 profile 时，参考 [profile-snippet.me3](profile-snippet.me3) 和 [docs/installation-me3.md](docs/installation-me3.md)。`.me3` 中的相对路径以 `.me3` 文件所在目录为基准。

## 历史版本

`v0.98.0-history` Release 保留可安全公开的 milestones：Spirit Ash Contract、Boss Reinforcements、Spirit Ash Attraction、Boss Priority Plans、Enemy Health Balance 的历史 DLL/INI 快照。历史包是二进制快照，不代表完整源码历史；请优先使用当前版本。详见 [docs/historical-releases.md](docs/historical-releases.md)。

## 上游来源、许可与第三方声明

- **Spirit Ash Contract**：基于 [ArialSenki/Multiple Spirit Ashes](https://github.com/ArialSenki/MultipleSpiritAshes)（MIT OR Apache-2.0；上游项目 1.0.7，本地基于上游提交 `2b76cc3fe18025a957e3c1fce9349b517549d0d0` 的源码继续扩展）。许可证和 third-party notices 保留在 [components/spirit-ash-contract](components/spirit-ash-contract/)。
- **Boss Reinforcements / Spirit Ash Attraction / Boss Priority Plans**：角色生成、目录和 Boss 处理基于 [ArialSenki/NpcSpawner](https://github.com/ArialSenki/NpcSpawner) 1.2.2-beta（提交 `3fef5f8dc1753a86a67008e7a797d0ec6b08782d`，MIT OR Apache-2.0）；同时保留 Smithbox NpcParam 名称/区域数据与 `fromsoftware-rs`（MIT OR Apache-2.0）声明。详见 [components/boss-reinforcements/THIRD-PARTY-NOTICES.txt](components/boss-reinforcements/THIRD-PARTY-NOTICES.txt)。
- **Enemy Health Balance**：Boss 判定和内存 `NpcParam.hp` 缩放思路参考 [ArialSenki/NativeTweaks](https://github.com/ArialSenki/NativeTweaks) r165（提交 `3b1adc9a10dd63a86f71b19426dd6b13e9aff1cb`，MIT）；保留 `fromsoftware-rs`（MIT OR Apache-2.0）声明。详见 [components/enemy-health-balance/THIRD-PARTY-NOTICES.txt](components/enemy-health-balance/THIRD-PARTY-NOTICES.txt)。
- **Dominant withheld upstream**：`imCioco/EldenRing-Modding` 的 `PersistentBuffs`/`InfiniteWeaponBuffs` 未包含在本仓库；上游目前无 LICENSE，见 [docs/not-published.md](docs/not-published.md)。
- **me3** 与 **Seamless Co-op** 是用户自行安装的运行时依赖，本仓库不再分发它们的二进制。

## 许可证

本仓库中未被上游许可证覆盖的自研代码采用 MIT License，见 [LICENSE](LICENSE)。上游组件和第三方依赖继续遵循各自许可证；详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与各组件目录中的 `LICENSE*`、`LICENSES/`、`THIRD-PARTY-NOTICES.txt`。

## 文档

- [me3 通用安装与卸载](docs/installation-me3.md)
- [兼容性与离线边界](docs/compatibility.md)
- [历史版本说明](docs/historical-releases.md)
- [暂未公开组件及原因](docs/not-published.md)
- [AI 开发声明](AI_DISCLOSURE.md)
- [第三方声明](THIRD_PARTY_NOTICES.md)
