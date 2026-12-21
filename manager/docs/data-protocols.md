# 数据协议

基础管理器协议使用 `schema_version = 1`；包内插件清单、配置 schema 与激活快照使用 `schema_version = 2`。版本变化时必须显式迁移，不能悄悄接受不认识的字段。

## 文件与协议

| 文件 | 格式 | 谁来写 | 是否进 Git |
|---|---|---|---|
| `mod.toml` | TOML | mod 作者或导入器 | 进入对应 mod 仓库 |
| `profiles/<id>.toml` | TOML | 用户或管理器界面 | 进入管理器配置仓库 |
| `profile.lock.json` | JSON | 管理器生成 | 可进入发布/回滚仓库 |
| `snapshot.json` | JSON | 存档服务生成 | 不进入公开 Git |
| `manager.toml` | TOML | 当前电脑的本机配置 | 不进入 Git |
| `state/installed-packs.json` | JSON | 安装器生成 | 进入环境状态 Git |
| `mod/plugins/<id>/plugin.json` | JSON | 协议 v2 包作者 | 进入对应 mod 仓库 |
| `<schema_path>` | JSON | 协议 v2 包作者 | 进入对应 mod 仓库 |
| `activation.json` | JSON | 安装器与 profile 构建流程 | 可重建，不手工编辑 |

## 1. mod 清单 `mod.toml`

一个 mod 对应一个目录和一份清单。清单只写相对该 mod 根目录的路径，不能写盘符、反斜杠或 `..`。

```toml
schema_version = 1

[mod]
id = "example-logger"
name = "示例日志插件"
version = "0.1.0"
game_versions = ["*"]

[[packages]]
id = "example-payload"
path = "payload"
optional = false

[[natives]]
id = "example-logger-dll"
path = "dll/example_logger.dll"
load_early = false
optional = false
```

关键规则：

- `id` 使用小写字母、数字、点、下划线和连字符，长度 3 到 64。
- `version` 使用 `主版本.次版本.修订号` 形式，例如 `0.1.0`。
- `packages` 和 `natives` 至少有一个条目。
- 同一个 mod 内的 package 和 native 的 `id` 不能重复，也不能依赖或冲突自己。
- `optional = true` 表示条目缺失时允许继续，但管理器必须记录警告。
- `load_early = true` 只用于必须更早加载的原生 DLL，普通插件保持 `false`。

## 2. 用户配置 `profiles/<profile_id>.toml`

这份文件描述“我想要什么”，只存储 mod ID、是否启用和顺序，不存储电脑路径。

```toml
schema_version = 1
profile_id = "convergence-main"
display_name = "法魂主配置"
save_profile_id = "convergence"
game_id = "eldenring"

[[mods]]
id = "example-logger"
enabled = true
order = 10
```

关键规则：

- `order` 越小越先处理，同一配置中不能重复。
- `save_profile_id` 把配置和一组存档分开标记，避免原版、Convergence、Seamless 存档混用。
- 这里的 `mods` 可以为空，表示纯净基线配置。

## 3. 解析锁 `profile.lock.json`

锁文件是管理器已经解析完成的快照，记录：

- 输入配置的 SHA-256。
- 游戏 exe 和 `me3.exe` 的 SHA-256 与版本标识。
- 实际启用的 mod、版本、清单哈希、顺序、package 和 native 列表。
- 生成的 `.me3` 文件名和哈希。
- 无法阻止但需要用户了解的警告。

锁文件不记录本机绝对路径。它是“当时为什么启动成这个样子”的证据，也是崩溃排查和回滚的依据。

## 4. 存档快照 `snapshot.json`

每个快照目录保存完整存档副本，并在旁边保存一份 `snapshot.json`：

- `snapshot_id` 由 UTC 时间加原因组成。
- `reason` 只能是 `manual`、`pre-launch`、`post-exit`、`pre-restore`、`pre-mod-change` 或 `crash-preserved`。
- `files` 列出快照内每个文件的相对路径、字节数和 SHA-256。
- `total_bytes` 必须等于所有文件大小之和。
- 只有完整复制并校验通过后才写 `complete = true`。
- `profile_id`、`save_profile_id` 和 `lock_sha256` 用来判断这份存档当时属于哪套 mod 组合。

当前机器的存档目录同时包含 `.fate`、`.sl2`、`.co2` 等文件，因此协议按“完整目录快照”设计，不能只备份单个文件。

## 5. 本机配置 `manager.toml`

本机配置保存路径和安全开关：

- 游戏目录、`eldenring.exe`、`me3.exe` 和现有 profile 目录。
- 管理器自己的 mod 库、运行缓存、生成 profile、日志和存档备份目录。
- `offline_only = true`，协议禁止改为 `false`。
- `snapshot_before_launch = true` 与 `snapshot_after_clean_exit = true`。
- 自动快照保留数量和手动快照保留数量；手动数量为 `0` 表示全部保留。
- `never_delete_crash_preserved = true`，崩溃现场不参与自动清理。
- `manual_commit_only = true`，管理器不能自动提交 Git。

额外安全限制：

- 所有路径必须是带盘符的 Windows 绝对路径。
- `game_exe` 文件名必须是 `eldenring.exe`，`me3_exe` 必须是 `me3.exe`。
- 管理器库、缓存、生成 profile、日志和存档备份都不能放在 `game_dir` 内。
- 存档源目录和存档备份目录不能互相包含。

## 6. 安装账本 `installed-packs.json`

安装账本位于工作区的 `state/` 目录，用来记录每一次经管理器安装的增量包：

- `base_profile`：生成 profile 时使用的基础 `.me3` 文件名。
- `generated_profile`：管理器专用 profile 的文件名和 SHA-256。
- `packs`：按安装顺序保存包的 `id`、名称、版本、安装时间、来源 zip 文件名与 SHA-256。
- `files`：每个写入 `Game` 的相对路径、大小、SHA-256、`created/replaced` 结果和覆盖前备份位置；允许根目录为 `mod`、`SeamlessCoop` 和受控的 `EldenRingDLSS`。
- 经管理器编辑的文件可在 `files` 条目中额外保存 `original_size`、`original_sha256` 和 `modified_at`。原始内容快照位于 `runtime/pack-file-originals/<pack_id>/`，每次保存前的备份位于 `runtime/pack-file-backups/`；还原原始版本后清除这三个编辑标记，但保留备份。
- 可视化配置面板不引入新的账本字段：控件修改只替换原始文本对应行的值，保留注释和排版，再沿用同一保存、备份与哈希链路。已登记配置由服务端字段说明提供范围/难度解释，未登记 INI 则按布尔、整数、浮点数与文本自动推断，并优先显示键上方注释。
- `natives`：需要加入生成 profile 的 native 路径、是否可选、延迟毫秒数及可选的 `load_early`；目前允许 `mod/dll/` 下的 DLL、`SeamlessCoop/ersc.dll` 和 `EldenRingDLSS/ReShade64.asi`。

账本只引用名称和哈希，不保存大体积游戏或 mod 二进制；它适合单独作为环境状态仓库进行 Git 版本控制。

## 7. 插件清单 `plugin.json`（协议 v2）

协议 v2 包在自身的 `mod/plugins/<plugin_id>/plugin.json` 声明运行时元数据。清单只使用包内相对路径：

- `id` 与 `version` 标识插件；`name` 和 `description` 供管理器显示。
- `activation.kind` 只能是 `core` 或 `module`；`module` 可通过 `activation.requires_core` 指向所属核心。
- `runtime` 声明需要加入 profile 的 DLL、是否可选、是否提前加载及可选初始化函数。
- `config_files` 声明配置文件名称、包内路径、格式和随包 schema 路径。
- `dependencies` 与 `capabilities` 保存兼容依赖和已知能力的声明信息；当前核心与模块的启停联动由
  `activation.requires_core` 决定，缺少核心是“未生效”状态，不伪造文件损坏。

注册表同时扫描已启用包和停用区中的包，因此插件停用后仍可显示版本、配置和依赖状态。旧格式包没有 `plugin.json` 时按传统包展示并保持兼容。

## 8. 配置 schema（协议 v2）

配置 schema 是包自有的 `plugin-config-schema` JSON，`plugin_id` 必须与清单一致，`format` 当前为 `ini-key-value`。它包含：

- `groups`：静态分组，以及每个字段的 section、key、类型、标签、帮助、默认值、范围和可选控件设置。
- `dynamic_rules`：按 section 前缀或精确名称匹配的规则，用于重点方案等数量不固定的配置；可从 section 关键词生成标签与帮助。
- 每个字段可选声明 `unit`、`effective`、`difficulty`、`advanced` 与滑块设置。管理器据此在 UI 中生成可视化控件，并保留未登记键的自动识别兜底。

schema 只描述“如何显示与校验”，不保存用户当前值；当前值始终位于原始 INI 文件和安装账本哈希中。

## 9. 激活快照 `activation.json`（协议 v2）

每次安装、升级、启停或重建 profile 后，管理器生成同一份 `plugin-activation-snapshot`：

- 运行时路径是 `Game/mod/plugins/activation.json`；管理器审计副本位于 `runtime/activation/<profile_stem>.activation.json`，两者字节一致。
- `base_profile`、`profile_file` 和 `profile_sha256` 把快照绑定到具体 profile，文件变化后旧快照不能继续冒充有效。
- `summary` 记录总包数、插件数、传统包数、插件错误数、有效插件数和停用模块数。
- `activation_modules` 记录每个模块的 `requested`、`active`、激活类型、核心依赖和原因。
- `plugins` 记录每个包的启停请求、有效状态、运行时、配置文件和诊断；包内运行时只能把 `active` 且 `effective_enabled` 的自身模块视为已启用。

核心被正常停用时，依赖模块的 `active` 为 `false`，但诊断级别保持警告而不是清单错误。

## 10. 文件指纹缓存

`runtime/cache/file-fingerprints.json` 是管理器内部性能缓存，不是需要跨机器共享的公开协议。每项保存文件大小、`mtime_ns`、`ctime_ns` 和 SHA-256；三个文件系统指纹均未变化时复用哈希，否则流式重算。缓存变更后在加载/保存路径上显式失效，最多保留 4096 项并原子替换。

## 哈希与时间

- 哈希统一使用小写 64 位十六进制 SHA-256。
- 对外记录的时间统一使用带 `Z` 的 UTC ISO 8601，例如 `2026-12-16T13:30:00Z`。
- 路径协议统一使用 `/`，避免 TOML 字符串里的反斜杠转义问题。

## 校验方式

```powershell
uv run er-mod-manager validate examples/mod.toml
uv run er-mod-manager validate examples/profile.toml
uv run er-mod-manager validate examples/profile-lock.json
uv run er-mod-manager validate examples/save-snapshot.json
uv run er-mod-manager validate config/manager.example.toml
```

`schemas/` 负责字段和类型，Python 校验器额外检查相对路径、重复 ID、重复顺序、哈希、总字节数和安全目录边界。
