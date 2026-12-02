"""English by default. The Chinese catalog is used when the system locale is Chinese."""

from __future__ import annotations

import contextvars
import os

_request_lang: contextvars.ContextVar[str | None] = contextvars.ContextVar("uinitd_request_lang", default=None)

EN: dict[str, str] = {
    "list_sep": ", ",
    "cli_description": "Sync systemd services into OpenRC, runit, SysVinit, s6, s6-rc, dinit, Shepherd, and finit.",
    "help_system": "Write into this machine's real init directories",
    "help_force": "Allow writes under / even when pid 1 is systemd",
    "help_root": "Root directory for generated files; the layout matches a real system",
    "help_watch": "systemd unit directory to watch; repeat to replace the default list",
    "help_target": "Generate only this init; repeat for more than one",
    "help_live": "After writing files, tell the running init to start or stop the service",
    "help_lang": "Language: en or zh. Default follows the system locale",
    "help_detect": "Show which init is pid 1",
    "help_convert": "Print init scripts for one unit without writing them",
    "help_sync": "Scan once and exit",
    "help_daemon": "Keep watching the systemd unit directories",
    "help_serve": "Sync, and open the local page",
    "help_install": "Install uinitd itself as a service for the selected inits",
    "help_uninstall": "Remove uinitd's own service",
    "help_purge": "Also delete every service this program generated",
    "help_status": "Show the services recorded in the state file",
    "wrote_files": "Wrote {count} files, {conflicts} conflicts",
    "conflict_path": "Conflict {path}",
    "uninstalled": "Removed {removed} own files and {purged} converted files",
    "unknown_command": "Unknown command {command}",
    "refuse_root": "Refusing to write generated files to /. Pid 1 on this machine is not one of the target inits.",
    "no_execstart": "No ExecStart, so no service was generated",
    "warning_prefix": "# warning {warning}",
    "status_root": "Root {root}",
    "status_watch": "Watching {paths}",
    "status_counts": "Synced {synced}, skipped {skipped}, conflicts {conflicts}",
    "not_target_init": "Pid 1 is not OpenRC, runit, s6, dinit, Shepherd, finit, or SysVinit. Writing into the system directories would tangle with systemd's SysV generator. Review the sandbox first, then pass --force-live-paths.",
    "unknown_init_config": "Unknown init in the config: {names}",
    "config_refuses_root": "The config writes to /, but pid 1 is not one of these inits. Remove root, or pass --force-live-paths.",
    "unknown_init": "Unknown init: {names}",
    "dep_not_converted": "{name} is not converted with this unit, so it is not a hard dependency",
    "seeded": "Seeded example units: {names}",
    "self_files_written": "Wrote uinitd's own service to {count} files",
    "self_conflicts": "Could not write some of uinitd's own files: {paths}",
    "sandbox_write_only": "The page can write units only in sandbox mode",
    "no_watch_dir": "No watch directory is configured",
    "too_many_units": "The sandbox already has 200 units",
    "sandbox_delete_only": "The page can delete source units only in sandbox mode",
    "self_installed_note": "Installed uinitd's own service",
    "self_removed_note": "Removed uinitd's own service",
    "self_purged_note": "Removed uinitd's own service and every generated service",
    "checked_unchanged": "Checked {count} services; nothing changed",
    "sync_interrupted": "Sync stopped: {error}",
    "self_description": "Sync systemd services into OpenRC, runit, SysVinit, s6, s6-rc, dinit, Shepherd, and finit",
    "outside_section": "Ignored a line outside any section: {line}",
    "bad_line": "Could not parse this line: {line}",
    "specifier_root": "Specifiers %u, %h, and %g are read as the system manager (root and /root)",
    "specifier_unknown": "Specifier %{code} was left unchanged",
    "empty_command": "Ignored an empty command: {line}",
    "missing_argv0": "@ prefix is missing argv0: {line}",
    "bang_prefix": "The ! and !! command prefixes are approximated: a single ! runs as root",
    "colon_prefix": "The : command prefix has no extra effect",
    "restart_fallback": "Restart={value} is treated as on-failure",
    "type_fallback": "Type={value} is not recognized and is treated as simple",
    "section_ignored": "Section [{name}] is not translated",
    "type_dbus": "Type=dbus is translated as an ordinary process and does not claim the bus name",
    "type_notify": "Only finit speaks sd_notify. Other inits supervise Type=notify as a foreground process",
    "type_idle": "Type=idle is treated as simple",
    "type_forking": "Type=forking is unreliable under runit, s6, and Shepherd. Prefer a foreground mode",
    "dynamic_user": "DynamicUser does not create a temporary account. Only an explicit User= is kept",
    "killmode": "KillMode={value} is not translated",
    "watchdog": "WatchdogSec has no equivalent watchdog and is ignored",
    "nice_bad": "Nice={value} could not be parsed",
    "config_dir": "ConfigurationDirectory is not created automatically",
    "conflicts": "Conflicts= is only mentioned in a comment. Other services are not stopped",
    "exec_condition": "ExecCondition runs before start in the script. A failure skips the start",
    "conditions": "Conditions are not translated, so the service starts unconditionally: {names}",
    "sandbox_keys": "No equivalent for these sandbox and resource settings: {names}",
    "unknown_keys": "These directives are not translated: {names}",
    "no_execstart_warn": "No ExecStart, so no service is generated",
    "template_skip": "Template units are not converted. Convert a concrete instance such as queue-worker@mail.service",
    "removed_old": "{message}. Removed {count} previously generated files",
    "denied_skip": "On the deny list, so systemd's own units are not translated again",
    "render_failed": "Generation failed: {error}",
    "source_gone": "The source unit is gone. Removed {count} generated files",
    "foreign_files": "A file that this program did not generate is already there: {paths}",
    "generated": "Generated {name}",
    "updated": "Updated {name} from the source unit",
    "unchanged": "{name} is unchanged",
    "shepherd_load_comment": "Load this file from the Shepherd configuration. It returns the service list.",
    "s6rc_bundle_comment": "s6-rc ignores names that start with a dot. default/type must contain exactly bundle.",
    "log_dir_comment": "Directory for service standard output.",
    "unknown_target": "Unknown target {target}",
    "reload_is_hup": "ExecReload is SIGHUP. Send SIGHUP to the running process.",
    "dinit_network_comment": "The network dependency is not a depends-on, so a missing service name cannot block this one.",
    "dinit_network_hint": "If your dinit setup has a network service, add depends-on for that name.",
    "dinit_fork_no_pid": "Type=forking has no PIDFile, so dinit cannot supervise the process after it forks.",
    "dinit_group": "dinit run-as uses the user's primary group. Group= cannot be set on its own.",
    "execstop_complex": "ExecStop is too complex to put in dinit's stop-command",
    "finit_disabled": "Not enabled: there is no symlink in /etc/finit.d/enabled.",
    "page_at": "Page http://127.0.0.1:{port}",
    "bad_unit_name": "Unit name is not valid",
    "unit_missing": "No such unit",
    "page_missing": "No such page",
    "cross_site": "Cross-site request refused",
    "unit_name_shape": "A unit name looks like cache-warmer.service",
    "empty_unit": "The unit content is empty",
    "no_such_api": "No such API",
    "self_blurb": "Watch systemd unit directories, and create or delete the matching init services",
    "need_json": "Content-Type must be application/json",
    "too_large": "Content is larger than 256KB",
    "need_object": "A JSON object is required",
    "system_page_readonly": "In system mode the page can only view units",
    "preview_only": "Preview only; nothing was written",
    "remain_hold": "RemainAfterExit=yes: the process has exited, but the service stays up.",
    "oneshot_down": "Type=oneshot without RemainAfterExit: stay stopped after the job so the supervisor does not restart it.",
    "pid1_systemd": "pid 1 is systemd, so converted files stay in the sandbox",
    "pid1_is": "pid 1 is {name}",
    "detected_openrc": "OpenRC detected",
    "detected_dinit": "dinit detected",
    "pid1_sysv": "pid 1 is traditional init",
    "pid1_unknown": "The running init was not recognized",
}

ZH: dict[str, str] = {
    "list_sep": "、",
    "cli_description": "把 systemd 服务同步成 OpenRC、runit、SysVinit、s6、s6-rc、dinit、Shepherd 和 finit。",
    "help_system": "写到这台机器的真实 init 目录",
    "help_force": "即使 pid 1 是 systemd 也允许写到 /",
    "help_root": "生成文件的根目录，结构与真实系统相同",
    "help_watch": "额外或替换的 systemd 单元目录，可重复",
    "help_target": "只生成这些 init，可重复",
    "help_live": "文件写完后调用对应 init 的启动命令",
    "help_lang": "语言：en 或 zh。默认跟随系统语言",
    "help_detect": "看 pid 1 是哪种 init",
    "help_convert": "把一个单元打印成 init 脚本，不写盘",
    "help_sync": "扫描一次并退出",
    "help_daemon": "一直盯着 systemd 单元目录",
    "help_serve": "同步，并打开本地页面",
    "help_install": "把 uinitd 自己装成上述 init 的服务",
    "help_uninstall": "卸下 uinitd 自己的服务",
    "help_purge": "连同它生成的其他服务一起删掉",
    "help_status": "看最近一次登记的结果",
    "wrote_files": "写入 {count} 个文件，冲突 {conflicts} 个",
    "conflict_path": "冲突 {path}",
    "uninstalled": "卸下 {removed} 个自身文件，清掉 {purged} 个转换文件",
    "unknown_command": "未知命令 {command}",
    "refuse_root": "拒绝把生成文件写到 /。这台机器的 pid 1 不是目标 init。",
    "no_execstart": "没有 ExecStart，不能生成服务",
    "warning_prefix": "# 警告 {warning}",
    "status_root": "根目录 {root}",
    "status_watch": "监听 {paths}",
    "status_counts": "已同步 {synced}，跳过 {skipped}，冲突 {conflicts}",
    "not_target_init": "1 号进程不是 OpenRC、runit、s6、dinit、Shepherd、finit 或 SysVinit。直接写进系统目录会和 systemd 的 SysV 兼容层缠在一起。先用沙箱看结果，确认后加 --force-live-paths。",
    "unknown_init_config": "配置里有未知 init：{names}",
    "config_refuses_root": "配置要把文件写到 /，但这台机器的 1 号进程不是这些 init 之一。去掉 root，或显式加上 --force-live-paths。",
    "unknown_init": "未知 init：{names}",
    "dep_not_converted": "{name} 没有一起转换，不写成硬依赖",
    "seeded": "放入示例单元：{names}",
    "self_files_written": "已把 uinitd 自身的服务写进 {count} 个文件",
    "self_conflicts": "自身服务有文件写不进去：{paths}",
    "sandbox_write_only": "只有沙箱模式可以从页面写入单元",
    "no_watch_dir": "没有监听目录",
    "too_many_units": "沙箱里的单元已经有 200 个",
    "sandbox_delete_only": "只有沙箱模式可以删除源单元",
    "self_installed_note": "已安装 uinitd 自身的服务",
    "self_removed_note": "已卸下 uinitd 自身的服务",
    "self_purged_note": "已卸下 uinitd 自身的服务，并清掉全部生成结果",
    "checked_unchanged": "已核对 {count} 个服务，没有新的变化",
    "sync_interrupted": "同步中断：{error}",
    "self_description": "把 systemd 服务同步成 OpenRC、runit、SysVinit、s6、s6-rc、dinit、Shepherd 和 finit",
    "outside_section": "节外的行被忽略：{line}",
    "bad_line": "无法解析的行：{line}",
    "specifier_root": "说明符 %u、%h、%g 按系统实例解释（root / /root）",
    "specifier_unknown": "说明符 %{code} 没有展开",
    "empty_command": "空的命令被忽略：{line}",
    "missing_argv0": "@ 前缀缺少 argv0：{line}",
    "bang_prefix": "命令前缀 ! / !! 只做了近似：单个 ! 按 root 执行",
    "colon_prefix": "命令前缀 : 没有额外效果",
    "restart_fallback": "Restart={value} 按 on-failure 处理",
    "type_fallback": "Type={value} 不认识，按 simple 处理",
    "section_ignored": "节 [{name}] 不会翻译",
    "type_dbus": "Type=dbus 只按普通进程翻译，不会接管总线名",
    "type_notify": "Type=notify 只有 finit 能接 sd_notify，其余 init 按前台进程监督",
    "type_idle": "Type=idle 按 simple 处理",
    "type_forking": "Type=forking 在 runit、s6、Shepherd 下不可靠，优先改成前台运行",
    "dynamic_user": "DynamicUser 不会创建临时账号，User= 以外的动态用户被忽略",
    "killmode": "KillMode={value} 不会翻译",
    "watchdog": "WatchdogSec 没有对应的看门狗，已忽略",
    "nice_bad": "Nice={value} 无法解析",
    "config_dir": "ConfigurationDirectory 不会自动创建",
    "conflicts": "Conflicts= 只写进注释，不会去停别的服务",
    "exec_condition": "ExecCondition 会在启动脚本里先跑，失败则放弃启动",
    "conditions": "条件 {names} 不会翻译，服务会无条件启动",
    "sandbox_keys": "沙箱与资源限制没有对应项：{names}",
    "unknown_keys": "还有这些指令没有翻译：{names}",
    "no_execstart_warn": "没有 ExecStart，不会生成服务",
    "template_skip": "模板单元不会转换，只转换带实例名的单元，例如 queue-worker@mail.service",
    "removed_old": "{message}，已删除 {count} 个旧文件",
    "denied_skip": "在拒绝名单里，避免把 systemd 自己的单元再翻译一遍",
    "render_failed": "生成失败：{error}",
    "source_gone": "源单元已经不在了，删掉 {count} 个生成文件",
    "foreign_files": "目标位置已有不是本程序生成的文件：{paths}",
    "generated": "已生成 {name}",
    "updated": "已按源文件更新 {name}",
    "unchanged": "{name} 没有变化",
    "shepherd_load_comment": "在 Shepherd 配置里加载这一份，它会返回服务列表。",
    "s6rc_bundle_comment": "s6-rc 忽略点开头的文件。default/type 必须恰好是 bundle。",
    "log_dir_comment": "目录留给各服务的标准输出。",
    "unknown_target": "未知目标 {target}",
    "reload_is_hup": "ExecReload 是 SIGHUP。对正在运行的进程发 SIGHUP 即可。",
    "dinit_network_comment": "网络依赖没有写成 depends-on，避免引用一台机器上不存在的服务名。",
    "dinit_network_hint": "如果你的 dinit 有网络服务，加上 depends-on: 那个名字。",
    "dinit_fork_no_pid": "Type=forking 但没有 PIDFile，dinit 无法监督 fork 之后的进程。",
    "dinit_group": "dinit 的 run-as 使用该用户的主组，Group= 不能单独指定。",
    "execstop_complex": "ExecStop 太复杂，没有写入 dinit 的 stop-command",
    "finit_disabled": "未启用：没有放进 /etc/finit.d/enabled。",
    "page_at": "页面 http://127.0.0.1:{port}",
    "bad_unit_name": "单元名不合法",
    "unit_missing": "没有这个单元",
    "page_missing": "没有这个页面",
    "cross_site": "跨站请求被拒绝",
    "unit_name_shape": "单元名需要像 cache-warmer.service 这样",
    "empty_unit": "单元内容是空的",
    "no_such_api": "没有这个接口",
    "self_blurb": "盯着 systemd 单元目录，生成并删除对应的 init 服务",
    "need_json": "需要 application/json",
    "too_large": "内容超过 256KB",
    "need_object": "需要一个 JSON 对象",
    "system_page_readonly": "系统模式下页面不能改单元，只能查看",
    "preview_only": "只是预览，没有写入",
    "remain_hold": "RemainAfterExit=yes：进程已经结束，但服务保持启动。",
    "oneshot_down": "Type=oneshot 且没有 RemainAfterExit：跑完就保持停止，避免监督器重启循环。",
    "pid1_systemd": "pid 1 是 systemd，转换结果默认写到沙箱",
    "pid1_is": "pid 1 是 {name}",
    "detected_openrc": "检测到 OpenRC",
    "detected_dinit": "检测到 dinit",
    "pid1_sysv": "pid 1 是传统 init",
    "pid1_unknown": "没有认出正在运行的目标 init",
}

CATALOGS = {"en": EN, "zh": ZH}


def normalize_lang(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip().lower().replace("_", "-")
    if text.startswith("zh"):
        return "zh"
    if text.startswith("en"):
        return "en"
    return None


def detect_os_lang() -> str:
    for key in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        found = normalize_lang(os.environ.get(key, "").split(":")[0])
        if found:
            return found
    return "en"


def resolve_lang(accept_language: str | None = None) -> str:
    forced = normalize_lang(os.environ.get("UINITD_LANG"))
    if forced:
        return forced
    if accept_language:
        ranked: list[tuple[float, str, str]] = []
        for index, part in enumerate(accept_language.split(",")):
            bits = [item.strip() for item in part.split(";")]
            tag = normalize_lang(bits[0])
            if not tag:
                continue
            quality = 1.0
            for bit in bits[1:]:
                if bit.startswith("q="):
                    try:
                        quality = float(bit[2:])
                    except ValueError:
                        quality = 0
            ranked.append((quality, f"{index:04d}", tag))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        if ranked:
            return ranked[0][2]
    return detect_os_lang()


def bind_request_lang(accept_language: str | None):
    return _request_lang.set(resolve_lang(accept_language))


def unbind_request_lang(token) -> None:
    _request_lang.reset(token)


def current_lang() -> str:
    bound = _request_lang.get()
    if bound:
        return bound
    return resolve_lang(None)


def t(key: str, **kwargs: object) -> str:
    lang = current_lang()
    catalog = CATALOGS.get(lang, EN)
    text = catalog.get(key) or EN.get(key) or key
    if kwargs:
        return text.format(**kwargs)
    return text


def join(items: list[str]) -> str:
    return t("list_sep").join(items)
