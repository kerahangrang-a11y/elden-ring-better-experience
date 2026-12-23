# Better Experience for ELDEN RING / Convergence

[English README](README.en.md)

“更好的体验 / Better Experience”及其中偏挑战向的“更坏的体验 / Worse Experience”是一组面向《艾尔登法环》**Convergence（法魂）** 整合包的体验扩展。当前测试基线为 **ELDEN RING 1.17.2（2.7.2.0）+ Convergence 3.x + me3 0.13.0**。部分功能面向 **Seamless Co-op 2.0.3** 的本地/朋友联机环境。

本仓库包含自研源码、构建脚本、配置模板、协议 v2 发布元数据、文档、管理器源码和可审计的历史发布资产；**不包含游戏本体、原版游戏数据、存档、运行日志、机器配置或第三方未授权代码**。管理器是可选工具，原生 DLL 仍可由标准 me3 profile 加载。**模组管理器依赖用户自行安装的 me3 0.13.0 及其 profile，不内置 `me3.exe`；管理器仅发布源码，需要 Windows x64、Python 3.12+ 与 `uv`。**

## AI 开发声明

本系列由用户提出需求、约束、测试与验收；代码、配置、构建脚本、文本和文档由 AI 编程助手 **Codex**（使用用户当时配置的模型/服务商）大量协助生成、修改和排错。AI 输出可能存在错误或遗漏；使用前请备份存档，并在离线环境自行验证。完整说明见 [AI_DISCLOSURE.md](AI_DISCLOSURE.md)。

## 支持环境与使用边界

- 面向 **ELDEN RING 1.17.2 / 2.7.2.0、Convergence 3.x、me3 0.13.0**；其他版本未验证。
- **仅限离线环境**（关闭 Easy Anti-Cheat）或本地/朋友间的 Seamless Co-op；不适用于官方联机、EAC 保护模式或公平竞技在线服务。
- 安装前请完整备份存档；不要覆盖根目录 `Game/regulation.bin`；本系列不保证与所有整合包、DLL、地图或画质模组兼容。
- 本项目与 FromSoftware、Bandai Namco、Convergence、me3、Seamless Co-op 或其维护者无隶属关系。

## v1.04.0 当前组件

| 组件 | 当前版本 | 公开内容 |
|---|---:|---|
| Experience Core | 1.1.0 | 体验系列共享运行时；ABI 1、会话/概率/状态/生成/通知五项 v1 服务 |
| [Enemy Health Balance](components/enemy-health-balance/README.md) | 1.3.0 | 公开原生包；普通敌人生命增强 |
| [Spirit Ash Contract](components/spirit-ash-contract/README.md) | 1.1.1 | 公开原生包；骨灰永续与契约 |
| [更坏的体验：首领动态增援](components/boss-reinforcements/README.md) | 2.1.0 | 公开原生包；Boss 动态增援、余威残影与主机权威 fail-closed 边界 |
| 更坏的体验：重点首领顺序刷怪方案 | 1.2.0 | 公开原生包；独立 A/B/C 顺序方案 |
| 更坏的体验：骨灰遭遇 | 1.1.0 | 公开原生包；非 Boss 区域由骨灰触发的独立遭遇 |
| [ER Mod Manager](manager/README.md) | 0.1.0 | 可选的离线 me3 管理器源码；协议 v2、独立启停、schema 配置、启动入口和备份归档管理 |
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

## 当前安装：v1.04.0 发布包（管理器可选）

`v1.04.0` 发布公开六组件完整包 `BetterExperience-Public-Bundle-v1.04.0.zip`，以及从正式 `v1.03.0` 基线升级的 `BetterExperience-Public-Update-v1.04.0-from-v1.03.0.zip`。1.04 是单机正式基线并加入主机权威与安全降级基础设施；真实双端/三端共享生成、ERSC 六轴和跨端性能仍属于 1.05。

**验证边界：** 用户已明确把固定旧档单机 L2 与 5 分钟 + 5+3 分钟单机性能样本延期为人工后续验证；本版本不宣称这些项目已通过，也不据此宣称完整 Seamless Co-op 已可用。

验证与事务安装命令与下述流程一致，只需把 `<zip>` 替换为 1.04 公开完整包或相邻升级包。管理器会核对 v1.03 公开基线、创建回滚快照、迁移并保留用户配置、重建 managed profile 与激活快照，失败时回滚；重复更新为幂等无操作。

## 上一版本安装：v1.03.0 发布包（管理器可选）

`v1.03.0` 发布公开六组件完整包 `BetterExperience-Public-Bundle-v1.03.0.zip`，以及从正式 `v1.02.0` 基线升级的 `BetterExperience-Public-Update-v1.03.0-from-v1.02.0.zip`。公开包不包含 `PersistentBuffs`、`InfiniteWeaponBuffs` 或游戏派生 Cameo Intel 数据。

使用可选管理器验证并事务安装：

```powershell
cd manager
uv sync --extra gui
uv run er-mod-manager release-verify "<zip>" --json
uv run er-mod-manager release-install "<zip>" --config "<manager.toml>" --apply --json
```

不带 `--apply` 时只预览、不写目标根；正式升级会校验基线、创建回滚快照、保留用户 INI 值、重建 managed profile 与激活快照，失败时回滚，重复执行同一升级为幂等无操作。纯 me3 用户应参考 [profile-snippet.me3](profile-snippet.me3)，保持 `BetterExperience.Core.dll` 最先加载且 `load_early = true`；旧 `SpiritAshAttraction` 包由 `AshEncounters` 取代。

## 历史安装：v1.02.0 协议 v2 包（管理器可选）

当前 `v1.02.0` Release 提供 Boss 增援核心、重点方案、骨灰随行吸引三个协议 v2 管理器包，以及补齐到 `1.0.10` 的 Spirit Ash Contract。管理器不是运行依赖：需要独立启停、schema 可视化配置和激活状态校验时使用 `manager/`；不使用管理器时仍可通过标准 me3 profile 加载原生 DLL。

### 使用可选管理器

1. 下载 `v1.02.0` Release 中的三个协议 v2 包、Spirit Ash Contract `1.0.10`、`package-index.json` 和 `SHA256SUMS.txt`。
2. 在本仓库的 `manager/` 目录启动 `启动管理器.cmd`，按 `manager/README.md` 设置本机路径和管理器管理的 profile。
3. 通过“插件”页安装增量包，再使用 schema 配置页调整参数、独立启停或查看激活状态。

### 直接使用 me3

1. 将所需包的 `mod/dll` 文件解压到自己的 Better Experience 目录，并保持 `BetterExperience.BossReinforcements.dll`、主 INI 与可选的 Plans/Attraction INI 在同一目录。
2. 保持自己的 Convergence / Convergence + Seamless 基础 profile 不变，用 `me3 --native` 叠加所需的 Better Experience DLL；没有管理器生成的 `activation.json` 时，运行时保持 legacy 兼容行为。
3. `start-better-experience.cmd` 仍可用于标准 me3 目录布局；如果你的 `me3.exe` 或基础 profile 不在默认位置，可传入参数：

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

`v1.04.0` 是最新公开版本，`v1.03.0`、`v1.02.0`、`v0.98.0` 和 `v0.98.0-history` 继续保留为历史发布；这些历史包不代表完整源码历史。详见 [docs/historical-releases.md](docs/historical-releases.md)。

## 上游来源、许可与第三方声明

- **Spirit Ash Contract**：基于 [ArialSenki/Multiple Spirit Ashes](https://github.com/ArialSenki/MultipleSpiritAshes)（MIT OR Apache-2.0；上游项目 1.0.7，本地基于上游提交 `2b76cc3fe18025a957e3c1fce9349b517549d0d0` 的源码继续扩展）。许可证和 third-party notices 保留在 [components/spirit-ash-contract](components/spirit-ash-contract/)。
- **更坏的体验：首领动态增援 / 重点首领顺序刷怪方案 / 骨灰随行吸引敌人平衡补丁**：角色生成、目录和 Boss 处理基于 [ArialSenki/NpcSpawner](https://github.com/ArialSenki/NpcSpawner) 1.2.2-beta（提交 `3fef5f8dc1753a86a67008e7a797d0ec6b08782d`，MIT OR Apache-2.0）；同时保留 Smithbox NpcParam 名称/区域数据与 `fromsoftware-rs`（MIT OR Apache-2.0）声明。详见 [components/boss-reinforcements/THIRD-PARTY-NOTICES.txt](components/boss-reinforcements/THIRD-PARTY-NOTICES.txt)。
- **Enemy Health Balance**：Boss 判定和内存 `NpcParam.hp` 缩放思路参考 [ArialSenki/NativeTweaks](https://github.com/ArialSenki/NativeTweaks) r165（提交 `3b1adc9a10dd63a86f71b19426dd6b13e9aff1cb`，MIT）；保留 `fromsoftware-rs`（MIT OR Apache-2.0）声明。详见 [components/enemy-health-balance/THIRD-PARTY-NOTICES.txt](components/enemy-health-balance/THIRD-PARTY-NOTICES.txt)。
- **Dominant withheld upstream**：`imCioco/EldenRing-Modding` 的 `PersistentBuffs`/`InfiniteWeaponBuffs` 未包含在本仓库；上游目前无 LICENSE，见 [docs/not-published.md](docs/not-published.md)。
- **me3** 与 **Seamless Co-op** 是用户自行安装的运行时依赖，本仓库不再分发它们的二进制。

## 许可证

本仓库中未被上游许可证覆盖的自研代码采用 MIT License，见 [LICENSE](LICENSE)。上游组件和第三方依赖继续遵循各自许可证；详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与各组件目录中的 `LICENSE*`、`LICENSES/`、`THIRD-PARTY-NOTICES.txt`。

## 文档

- [me3 通用安装与卸载](docs/installation-me3.md)
- [兼容性与离线边界](docs/compatibility.md)
- [历史版本说明](docs/historical-releases.md)
- [管理器说明](manager/README.md)
- [1.02 发布清单](manifest/bundle-v1.02.0.json)
- [1.03 发布清单](manifest/bundle-v1.03.0.json)
- [v1.03.0 发布说明](docs/releases/v1.03.0.md)
- [1.04 发布清单](manifest/bundle-v1.04.0.json)
- [v1.04.0 发布说明](docs/releases/v1.04.0.md)
- [暂未公开组件及原因](docs/not-published.md)
- [AI 开发声明](AI_DISCLOSURE.md)
- [第三方声明](THIRD_PARTY_NOTICES.md)
