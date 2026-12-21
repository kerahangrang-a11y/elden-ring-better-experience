from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from er_mod_manager import __version__
from er_mod_manager.adapters.me3 import (
    EntryState,
    Me3Profile,
    profile_to_dict,
    scan_profile_dirs,
)
from er_mod_manager.paths import APP_NAME, DEFAULT_CONFIG_PATH, SCHEMAS_DIR
from er_mod_manager.protocols import ProtocolError, ProtocolKind, validate_file
from er_mod_manager.services.environment import (
    EnvironmentSnapshot,
    SettingsError,
    load_environment,
)
from er_mod_manager.services.installer import (
    InstallPlan,
    PackInstallError,
    build_install_plan,
    install_pack,
    is_game_process_running,
    load_pack_ledger,
    rebuild_managed_profile,
    running_game_processes,
    set_pack_enabled,
)
from er_mod_manager.services.management_audit import (
    ManagementAuditError,
    run_management_audit,
    write_audit_report,
)
from er_mod_manager.services.profile_builder import ProfileBuildError

STATE_LABELS = {
    EntryState.OK: "正常",
    EntryState.MISSING_REQUIRED: "缺失(必需)",
    EntryState.MISSING_OPTIONAL: "缺失(可选)",
    EntryState.DISABLED: "已禁用",
}


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="er-mod-manager",
        description="Elden Ring me3 frontend manager foundation tools.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser("doctor", help="只读检查配置、游戏路径和 me3 路径")
    doctor.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"机器配置文件路径（默认：{DEFAULT_CONFIG_PATH}）",
    )
    doctor.set_defaults(func=cmd_doctor)

    validate = subparsers.add_parser("validate", help="校验 TOML/JSON 协议文件")
    validate.add_argument("files", nargs="+", type=Path, help="要校验的协议文件")
    validate.add_argument(
        "--kind",
        choices=[kind.value for kind in ProtocolKind],
        help="不指定时按文件内容自动识别",
    )
    validate.set_defaults(func=cmd_validate)

    profiles = subparsers.add_parser("profiles", help="只读扫描 me3 profile 和引用文件")
    profiles.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"机器配置文件路径（默认：{DEFAULT_CONFIG_PATH}）",
    )
    profiles.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")
    profiles.set_defaults(func=cmd_profiles)

    gui = subparsers.add_parser("gui", help="打开只读桌面管理器")
    gui.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"机器配置文件路径（默认：{DEFAULT_CONFIG_PATH}）",
    )
    gui.set_defaults(func=cmd_gui)

    install = subparsers.add_parser("install-pack", help="预览或安装增量包")
    install.add_argument("source", type=Path, help="增量包 zip 路径")
    install.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"机器配置文件路径（默认：{DEFAULT_CONFIG_PATH}）",
    )
    install.add_argument("--id", dest="pack_id", required=True, help="稳定的小写 pack id")
    install.add_argument("--name", required=True, help="显示名称")
    install.add_argument("--version", required=True, help="语义化版本，例如 1.2.5")
    install.add_argument(
        "--native",
        dest="natives",
        action="append",
        default=[],
        help="要在生成 profile 中激活的 DLL，路径相对于 Game，可重复",
    )
    install.add_argument(
        "--native-required",
        dest="native_optional",
        action="store_false",
        default=True,
        help="将本包激活的 native 写为 optional = false（默认 optional = true）",
    )
    install.add_argument("--delay-ms", type=int, help="为本包激活的 DLL 设置延迟毫秒数")
    install.add_argument(
        "--load-early",
        action="store_true",
        help="为本包激活的 native 设置 me3 load_early = true",
    )
    install.add_argument(
        "--initializer-function",
        help="为本包激活的 native 设置函数初始化器，例如 unlock_the_fps_init",
    )
    install.add_argument(
        "--base-profile", default="convergence.me3", help="基础 me3 profile 文件名"
    )
    install.add_argument(
        "--allow-root",
        dest="extra_roots",
        action="append",
        default=[],
        help="允许安装的额外根目录；目前支持 SeamlessCoop、EldenRingDLSS、bolus_patch",
    )
    install.add_argument(
        "--map-root",
        dest="root_mappings",
        action="append",
        default=[],
        metavar="SOURCE=TARGET",
        help="将包内 SOURCE 目录映射到 Game 下 TARGET，例如 natives=mod/dll",
    )
    install.add_argument(
        "--package",
        dest="packages",
        action="append",
        default=[],
        metavar="ID=PATH",
        help="在生成 profile 中加入资源包，例如 bolus-status-rework=bolus_patch",
    )
    install.add_argument(
        "--switch-base-profile",
        action="store_true",
        help="允许把已安装账本的 base profile 切换到 --base-profile 指定的文件",
    )
    install.add_argument(
        "--replace",
        action="store_true",
        help="原地升级已存在的同名 pack ID，保留备份并重新生成 profile",
    )
    install.add_argument("--apply", action="store_true", help="真正写入；不加时只预览")
    install.set_defaults(func=cmd_install_pack)

    packs = subparsers.add_parser("packs", help="列出已安装插件及其启用状态")
    packs.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"机器配置文件路径（默认：{DEFAULT_CONFIG_PATH}）",
    )
    packs.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")
    packs.set_defaults(func=cmd_packs)

    set_pack = subparsers.add_parser("set-pack", help="启用或停用已安装插件")
    set_pack.add_argument("pack_id", help="安装账本中的插件 id")
    set_pack.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"机器配置文件路径（默认：{DEFAULT_CONFIG_PATH}）",
    )
    state_group = set_pack.add_mutually_exclusive_group(required=True)
    state_group.add_argument("--enable", dest="enabled", action="store_true")
    state_group.add_argument("--disable", dest="enabled", action="store_false")
    set_pack.set_defaults(func=cmd_set_pack)

    rebuild = subparsers.add_parser("rebuild-profile", help="按安装账本重建 managed profile")
    rebuild.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"机器配置文件路径（默认：{DEFAULT_CONFIG_PATH}）",
    )
    rebuild.set_defaults(func=cmd_rebuild_profile)

    launch = subparsers.add_parser("launch", help="重建 profile 并通过 me3 启动法魂")
    launch.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"机器配置文件路径（默认：{DEFAULT_CONFIG_PATH}）",
    )
    launch.add_argument("--dry-run", action="store_true", help="只重建并显示启动命令")
    launch.add_argument(
        "--wait-seconds",
        type=int,
        default=60,
        help="等待 eldenring.exe 出现的秒数（默认 60）",
    )
    launch.set_defaults(func=cmd_launch)

    audit = subparsers.add_parser(
        "audit-packs",
        help="编排基线、账本、Profile、激活快照和启动入口的管理覆盖审计",
    )
    audit.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"机器配置文件路径（默认：{DEFAULT_CONFIG_PATH}）",
    )
    audit.add_argument(
        "--baseline-archive",
        dest="baseline_archives",
        action="append",
        default=[],
        type=Path,
        help="声明法魂本体或汉化基线来源 zip；可重复，后者覆盖前者的同路径文件",
    )
    audit.add_argument(
        "--refresh-baseline",
        action="store_true",
        help="按声明的基线归档重新生成 state/baseline-files.json",
    )
    audit.add_argument(
        "--output-dir",
        type=Path,
        help="报告输出目录（默认：<runtime>/audits）",
    )
    audit.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")
    audit.set_defaults(func=cmd_audit_packs)
    return parser


def cmd_validate(args: argparse.Namespace) -> int:
    kind = ProtocolKind(args.kind) if args.kind else None
    all_ok = True

    for file_path in args.files:
        try:
            result = validate_file(file_path, kind)
        except ProtocolError as exc:
            all_ok = False
            print(f"[FAIL] {file_path}: {exc}")
            continue

        if result.ok:
            print(f"[OK] {file_path} ({result.kind.value})")
            continue

        all_ok = False
        print(f"[FAIL] {file_path} ({result.kind.value})")
        for error in result.errors:
            print(f"  - {error}")

    return 0 if all_ok else 1


def _load_environment_or_print(config_path: Path) -> EnvironmentSnapshot | None:
    try:
        return load_environment(config_path)
    except ProtocolError as exc:
        print(f"[FAIL] {exc}")
        print("提示：可复制 config/manager.example.toml 为 config/manager.toml 后填写本机路径。")
    except SettingsError as exc:
        print("[FAIL] 配置文件不符合协议：")
        for error in exc.errors:
            print(f"  - {error}")
    return None


def cmd_doctor(args: argparse.Namespace) -> int:
    config_path = Path(args.config).resolve()
    print(f"{APP_NAME} {__version__}")
    print(f"协议目录：{SCHEMAS_DIR}")
    print(f"配置文件：{config_path}")

    environment = _load_environment_or_print(config_path)
    if environment is None:
        return 1

    failed = False
    for status in environment.path_statuses:
        if status.required:
            if status.exists:
                print(f"[OK] {status.label}：{status.path}")
            else:
                failed = True
                print(f"[MISSING] {status.label}：{status.path}")
        else:
            label = "OK" if status.exists else "待创建"
            print(f"[{label}] {status.label}：{status.path}")

    if environment.status("me3_profiles_dir").exists:
        print(f"现有 me3 profile 数量：{environment.profile_count}")

    if environment.status("save_source_dir").exists:
        print(f"当前存档目录顶层文件数：{environment.save_file_count}")

    print("本次 doctor 只读检查，不启动游戏、不修改 profile、不触碰存档。")
    return 1 if failed else 0


def _profile_prefix(profile: Me3Profile) -> str:
    if profile.parse_error or profile.missing_required:
        return "FAIL"
    if profile.missing_optional or profile.warnings:
        return "WARN"
    return "OK"


def cmd_profiles(args: argparse.Namespace) -> int:
    config_path = Path(args.config).resolve()
    environment = _load_environment_or_print(config_path)
    if environment is None:
        return 1

    profiles_dirs = (
        environment.path("me3_profiles_dir"),
        environment.path("generated_profiles_dir"),
    )
    profiles = scan_profile_dirs(profiles_dirs)
    if args.as_json:
        payload = {
            "config": str(config_path),
            "profiles_dirs": [str(path) for path in profiles_dirs],
            "profiles": [profile_to_dict(profile) for profile in profiles],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if profiles else 1

    if not profiles:
        print("未在 me3 配置目录或生成目录找到 .me3 profile")
        return 1

    for profile in profiles:
        print(f"[{_profile_prefix(profile)}] {profile.path.name}")
        print(f"  path: {profile.path}")
        print(f"  profileVersion: {profile.profile_version}")
        if profile.save_file:
            print(f"  savefile: {profile.save_file}")
        if profile.supported_games:
            print(f"  supports: {', '.join(profile.supported_games)}")
        if profile.parse_error:
            print(f"  {profile.parse_error}")
            continue

        for entry in profile.entries:
            flags: list[str] = []
            if not entry.enabled:
                flags.append("disabled")
            if entry.optional:
                flags.append("optional")
            if entry.load_early:
                flags.append("load_early")
            flag_text = f" [{', '.join(flags)}]" if flags else ""
            print(
                f"  - {entry.kind.value} {entry.identifier}: "
                f"{STATE_LABELS[entry.state]}{flag_text} -> {entry.resolved_path}"
            )

        for warning in profile.warnings:
            print(f"  警告：{warning}")

    return 0


def cmd_gui(args: argparse.Namespace) -> int:
    try:
        from er_mod_manager.ui.app import run
    except ImportError as exc:
        print(f"[FAIL] 未安装 PySide6：{exc}")
        print("请执行：uv sync --extra dev --extra gui")
        return 1

    return run(Path(args.config))


def _print_install_plan(plan: InstallPlan, applied: bool) -> None:
    mode = "APPLY" if applied else "DRY-RUN"
    print(f"[{mode}] {plan.pack_id} | {plan.name} | {plan.version}")
    print(f"  source: {plan.source}")
    print(f"  sha256: {plan.source_sha256}")
    print(f"  ledger: {plan.ledger_path}")
    print(f"  profile: {plan.generated_profile_path}")
    for item in plan.files:
        print(f"  {item.action.upper():7} {item.relative_path} ({item.size} bytes)")
    if plan.natives:
        for native in plan.natives:
            extra = f", delay={native.delay_ms}ms" if native.delay_ms is not None else ""
            print(f"  NATIVE  {native.path} (optional={str(native.optional).lower()}{extra})")
    else:
        print("  NATIVE  (无)")
    for package in plan.packages:
        print(f"  PACKAGE {package.id} -> {package.path}")


def cmd_install_pack(args: argparse.Namespace) -> int:
    config_path = Path(args.config).resolve()
    environment = _load_environment_or_print(config_path)
    if environment is None:
        return 1

    try:
        if args.apply:
            result = install_pack(
                environment,
                args.source,
                pack_id=args.pack_id,
                name=args.name,
                version=args.version,
                native_paths=args.natives,
                native_optional=args.native_optional,
                delay_ms=args.delay_ms,
                load_early=args.load_early,
                initializer_function=args.initializer_function,
                base_profile=args.base_profile,
                extra_roots=args.extra_roots,
                root_mappings=args.root_mappings,
                package_specs=args.packages,
                switch_base_profile=args.switch_base_profile,
                replace=args.replace,
            )
            plan = result.plan
        else:
            result = None
            plan = build_install_plan(
                environment,
                args.source,
                pack_id=args.pack_id,
                name=args.name,
                version=args.version,
                native_paths=args.natives,
                native_optional=args.native_optional,
                delay_ms=args.delay_ms,
                load_early=args.load_early,
                initializer_function=args.initializer_function,
                base_profile=args.base_profile,
                extra_roots=args.extra_roots,
                root_mappings=args.root_mappings,
                package_specs=args.packages,
                switch_base_profile=args.switch_base_profile,
                replace=args.replace,
            )
    except PackInstallError as exc:
        print(f"[FAIL] {exc}")
        return 1

    _print_install_plan(plan, applied=args.apply)
    if result is None:
        print("预览完成，未写入文件。添加 --apply 执行安装。")
        return 0

    if result.backup_run_dir is not None:
        print(f"  backups: {result.backup_run_dir}")
    print(f"安装完成，生成 profile SHA-256：{result.generated_profile_sha256}")
    return 0


def cmd_packs(args: argparse.Namespace) -> int:
    config_path = Path(args.config).resolve()
    environment = _load_environment_or_print(config_path)
    if environment is None:
        return 1
    ledger = load_pack_ledger(environment)
    if ledger is None:
        print("[FAIL] 安装账本不存在。")
        return 1

    rows = [
        {
            "id": pack["id"],
            "name": pack["name"],
            "version": pack["version"],
            "enabled": pack.get("enabled", True) is not False,
            "locked": pack.get("locked", pack["id"] in {"eldenring-dlss"}) is True,
            "files": len(pack["files"]),
            "natives": len(pack["natives"]),
        }
        for pack in ledger["packs"]
    ]
    if args.as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    for row in rows:
        state = "固定启用" if row["locked"] else ("已启用" if row["enabled"] else "已停用")
        print(
            f"{row['id']} | {row['name']} {row['version']} | {state} | "
            f"{row['files']} 文件 / {row['natives']} DLL"
        )
    return 0


def cmd_set_pack(args: argparse.Namespace) -> int:
    config_path = Path(args.config).resolve()
    environment = _load_environment_or_print(config_path)
    if environment is None:
        return 1
    try:
        _ledger, profile_path, profile_sha256 = set_pack_enabled(
            environment,
            args.pack_id,
            bool(args.enabled),
            process_checker=running_game_processes,
        )
    except (PackInstallError, ProfileBuildError) as exc:
        print(f"[FAIL] {exc}")
        return 1

    state = "已启用" if args.enabled else "已停用"
    print(f"[OK] {args.pack_id}：{state}")
    print(f"  profile: {profile_path}")
    print(f"  SHA-256: {profile_sha256}")
    return 0


def cmd_rebuild_profile(args: argparse.Namespace) -> int:
    config_path = Path(args.config).resolve()
    environment = _load_environment_or_print(config_path)
    if environment is None:
        return 1

    try:
        profile_path, profile_sha256 = rebuild_managed_profile(environment)
    except (PackInstallError, ProfileBuildError) as exc:
        print(f"[FAIL] {exc}")
        return 1

    print(f"[OK] {profile_path}")
    print(f"  SHA-256: {profile_sha256}")
    return 0


def _launch_command(environment: EnvironmentSnapshot, profile_path: Path) -> list[str]:
    return [
        str(environment.path("me3_exe")),
        "launch",
        "-e",
        str(environment.path("game_exe")),
        "-p",
        str(profile_path),
    ]


def cmd_launch(args: argparse.Namespace) -> int:
    config_path = Path(args.config).resolve()
    environment = _load_environment_or_print(config_path)
    if environment is None:
        return 1
    launch_entry = (
        os.environ.get("ER_MOD_MANAGER_LAUNCH_ENTRY", "")
        .strip()
        .replace("\r", " ")
        .replace("\n", " ")
    )
    if not environment.ready:
        missing = "、".join(status.label for status in environment.required_missing)
        print(f"[FAIL] 运行环境不完整，缺少：{missing}")
        return 1

    blocking = running_game_processes()
    if blocking:
        print(f"[FAIL] 检测到运行中的进程：{', '.join(blocking)}")
        return 1

    try:
        profile_path, profile_sha256 = rebuild_managed_profile(environment)
    except (PackInstallError, ProfileBuildError) as exc:
        print(f"[FAIL] {exc}")
        return 1

    command = _launch_command(environment, profile_path)
    print(f"profile: {profile_path}")
    print(f"sha256: {profile_sha256}")
    print(f"launch_entry: {launch_entry or 'direct'}")
    print("command: " + subprocess.list2cmdline(command))
    if args.dry_run:
        print("预览完成，未启动游戏。")
        return 0
    logs_dir = environment.path("logs_dir")
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "me3-launch.log"
    child_env = os.environ.copy()
    child_env["ME3_CONSOLE_LOG_LEVEL"] = "error"
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )

    with log_path.open("ab") as log_stream:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        header = (
            f"\n=== {stamp} launch ===\n"
            f"launch_entry: {launch_entry or 'direct'}\n"
        )
        log_stream.write(header.encode("utf-8"))
        process = subprocess.Popen(
            command,
            cwd=environment.path("game_dir"),
            env=child_env,
            stdout=log_stream,
            stderr=subprocess.STDOUT,
            creationflags=creation_flags,
        )

    deadline = time.monotonic() + max(1, args.wait_seconds)
    while time.monotonic() < deadline:
        if is_game_process_running():
            print("[OK] eldenring.exe 已启动。")
            return 0
        exit_code = process.poll()
        if exit_code is not None and exit_code != 0:
            print(f"[FAIL] me3 退出码 {exit_code}，日志：{log_path}")
            return 1
        time.sleep(1)

    print(f"[FAIL] 等待 {args.wait_seconds} 秒仍未检测到 eldenring.exe，日志：{log_path}")
    return 1


def cmd_audit_packs(args: argparse.Namespace) -> int:
    config_path = Path(args.config).resolve()
    environment = _load_environment_or_print(config_path)
    if environment is None:
        return 1

    try:
        report = run_management_audit(
            environment,
            baseline_archives=tuple(Path(path) for path in args.baseline_archives),
            refresh_baseline=bool(args.refresh_baseline),
        )
    except ManagementAuditError as exc:
        print(f"[BLOCKED] {exc}")
        return 1

    output_dir = args.output_dir or environment.path("runtime_dir") / "audits"
    json_path, markdown_path = write_audit_report(report, output_dir)
    if args.as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        summary = report.to_dict()["summary"]
        print(f"[{report.conclusion}] 管理覆盖审计完成")
        print(
            f"  插件：{summary['pack_count']} 个；"
            f"PASS {summary['pass_count']} / WARN {summary['warn_count']} / "
            f"BLOCKED {summary['blocked_count']}"
        )
        print(
            f"  受管文件：{report.inventory.managed_hash_match_count}/"
            f"{report.inventory.managed_file_count} 个哈希匹配"
        )
        print(
            f"  未受管文件：{report.inventory.unmanaged_count}；"
            f"基线偏离：{report.inventory.baseline_diverged_count}；"
            f"停用区残留：{report.inventory.stale_disabled_count}"
        )
        print(f"  Profile：{'一致' if report.profile_ok else '不一致'}")
        print(f"  激活快照：{'一致' if report.activation_ok else '不一致'}")
        print(f"  JSON：{json_path}")
        print(f"  Markdown：{markdown_path}")
    return 1 if report.conclusion == "BLOCKED" else 0


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
