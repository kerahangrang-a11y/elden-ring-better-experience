# ER Mod Manager

这是基于 `me3` 的《艾尔登法环》离线模组管理器工程底座，面向希望逐步扩展功能、而不是一次写完整个程序的开发方式。

当前包含：

- 稳定的工程目录和 Python 3.12 环境配置。
- 基础管理器协议与协议 v2 插件清单、配置 schema、激活快照 JSON Schema。
- 可直接套用的 TOML/JSON 示例。
- 协议校验命令 `validate`。
- 只读环境体检命令 `doctor`。
- 只读 me3 profile 扫描命令 `profiles`。
- PySide6 桌面界面 `gui`，可查看环境、Profile、启动入口和加载项；主界面按“插件 / 停用插件 / 备份与归档”分离管理启用项、停用项和恢复材料。
- 可预览、可备份、可回滚的增量包安装命令 `install-pack`。
- 插件状态命令 `packs` / `set-pack`，以及离线启动命令 `launch`。
- 插件文件管理：在主界面选中插件后可查看其全部文件，安全编辑文本配置并还原原始版本。
- 启动入口识别：独立“启动入口”页自动扫描工作区根目录 `.cmd` 与 `.bat`，识别不到时标记为“未识别”并支持人工选择或拖入接入。
- 安全删除：启用中的插件不提供删除入口；停用插件页可逐项永久删除，点击垃圾桶后会要求二次确认。
- 备份与归档管理：独立页面统一列出 `输入归档Incomed`、同名解压目录、`install-backups`、插件文件编辑原件/备份与 `Archives备份`；被当前账本引用的项目标记为“使用中”且禁止清理，可清理项目经二次确认后单独删除。

存档恢复流程尚未启用。`install-pack` 写入所选增量包并更新管理器专用 `.me3` profile；
停用插件时会安全移出文件，替换型插件会恢复安装前原始备份。
永久删除停用插件时，会以事务方式清理停用区插件文件和安装账本记录，并重建 Profile 与激活快照；
`输入归档Incomed/` 中的归档与解压目录、`install-backups` 原始备份、插件文件编辑备份、
`Archives备份` 以及两份归档清单都会保留，不参与删除。
插件删除后，这些恢复材料会在“备份与归档”页转为“可清理”，由用户按项目确认删除；
清理输入归档或解压目录时，两份归档路径清单只移除对应记录并更新日期，删除前会先暂存并可回滚。
任一步失败会恢复已暂存的文件、Profile 与账本，运行中的游戏、`me3`、启用项和锁定项都会拒绝删除。
在界面中编辑插件文件时，管理器会拒绝覆盖运行中的游戏或 `me3` 文件，先保存编辑前备份，
再以原子写入更新文件与账本哈希；首次修改前的内容保存在
`ModManagerData/runtime/pack-file-originals/`，每次保存前的版本保存在
`ModManagerData/runtime/pack-file-backups/`。二进制文件只显示只读状态，不参与文本编辑。
对 INI/CFG/TOML/TXT 等 `key=value` 配置，编辑器会同时提供“可视化配置”和“原始文本”
两个页签：复选框、下拉框、滑块/数值框和文本框会与原始文本双向同步；协议 v2 包通过
随包 schema 提供完整范围、默认值与难度说明，其他模组会自动读取注释并按值类型生成兜底控件。
插件启停会同步重建托管 profile 与绑定哈希的激活快照；文件哈希采用持久化指纹缓存，避免每次
刷新都重复读取大型 DLL。

## 快速开始

在仓库的 `manager/` 目录执行：

```powershell
uv sync --extra dev --extra gui
uv run er-mod-manager doctor
uv run er-mod-manager profiles
uv run er-mod-manager packs
uv run er-mod-manager gui
uv run er-mod-manager rebuild-profile
uv run er-mod-manager launch --dry-run
uv run er-mod-manager install-pack "<增量包.zip>" --id example-pack --name "示例包" --version 1.0.0
uv run er-mod-manager install-pack "<增量包-v2.zip>" --id example-pack --name "示例包" --version 1.0.1 --replace
uv run er-mod-manager release-verify "<release.zip>"
uv run er-mod-manager prepare-workspace --source-config "<source manager.toml>" --target-root "<target root>" --apply
uv run er-mod-manager release-install "<release.zip>" --config "<target root>/ModManager/config/manager.toml" --apply
uv run er-mod-manager migrate-experience --package-index "<package-index.json>"
uv run er-mod-manager migrate-experience --package-index "<package-index.json>" --apply
uv run er-mod-manager set-pack example-pack --disable
uv run er-mod-manager set-pack example-pack --enable
uv run er-mod-manager validate examples/mod.toml examples/profile.toml examples/profile-lock.json examples/save-snapshot.json config/manager.example.toml
uv run er-mod-manager --help
```

增量包默认只允许写入 `mod/`，可用 `--allow-root SeamlessCoop` 或
`--allow-root EldenRingDLSS`、`--allow-root bolus_patch` 扩展受控根目录；
`--package ID=PATH` 会为该插件在生成的 profile 中追加独立 package，
例如 `--package bolus-status-rework=bolus_patch`；`--load-early` 会为本包激活的
native 写入 `load_early = true`；`--initializer-function <name>` 会写入函数初始化器；
`--map-root SOURCE=TARGET` 可将包内目录映射到受控目标，例如
`natives=mod/dll` 或 `scripts=mod/dll`。
`--replace` 用于原地升级已存在的同名 pack ID：保留覆盖前备份、替换账本记录、
保留原启停与锁定状态，清理新版本已移除的旧文件并恢复对应原始备份，再重新生成 profile；
任一步失败都会回滚已写入和已清理的文件；不存在的 pack ID 会被拒绝。升级停用中的插件时，
新版本继续留在停用区，只有再次启用后才会写回游戏目录。

也可以直接双击 `启动管理器.cmd` 打开桌面管理界面。工作区根目录下的
`start-managed.cmd` 会先等待 Steam 登录，再调用 `er-mod-manager launch`
重建相对路径的 managed profile 并启动法魂。`restart-steam-and-launch.cmd`
用于在 Steam 残留“游戏运行中”状态时重启 Steam 后启动。
“启动入口”页会递归追踪 `.cmd/.bat` 引用的本地 `.ps1/.cmd/.bat` 脚本，自动接入命中
`er-mod-manager launch/rebuild-profile`、`me3` 或游戏主程序启动链的入口；
其他 `.cmd/.bat` 暂归“未识别”，可通过“选择入口文件”或把文件拖入启动入口表人工接入。
人工登记写入 `ModManagerData/runtime/launch-entries.json`，运行入口时通过
`ER_MOD_MANAGER_LAUNCH_ENTRY` 把来源路径写入 `cmd-entry-launch.log` 与
`me3-launch.log`，形成端到端审计链。
桌面界面的导航和操作图标使用随 GUI 依赖离线加载的 Lucide 图标库；阻塞读写会切换到
后台任务，界面只更新模型状态和操作反馈。

`config/manager.toml` 是本机配置，已被 `.gitignore` 排除。`config/manager.example.toml` 是可以提交的占位示例。

只安装命令行与测试依赖时执行：

```powershell
uv sync --extra dev
```

## 目录结构

```text
ModManager/
  config/                 本机配置示例；真实配置不提交
  docs/                   架构和数据协议说明
  examples/               基础协议的可运行示例
  schemas/                JSON Schema，机器校验的权威定义
  src/er_mod_manager/
    adapters/             me3、Git、文件系统适配层
    protocols/            协议读取、识别和校验
    services/             安装、插件注册表、schema、激活快照、缓存等共用业务逻辑
    ui/                   PySide6 主界面、表格模型与插件配置窗口
  tests/                  自动化测试
```

## 安全边界

- 只通过 `me3` 进行离线启动，不调用 `start_protected_game.exe`。
- 不修改游戏目录中的原始二进制和配置。
- 管理器自己的库、缓存、生成 profile、日志与存档备份放在游戏目录之外。
- 存档恢复前必须先备份当前状态，并且只在游戏和 me3 都退出后执行。
- 管理器不得自动提交 Git，不得把存档、游戏文件或大型 mod 二进制放进仓库。

数据字段、所有权和示例见 [数据协议](docs/data-protocols.md)，模块边界见 [架构底座](docs/architecture.md)。
