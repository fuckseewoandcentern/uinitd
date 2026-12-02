"""Render a parsed systemd service into init-specific files."""

from __future__ import annotations

from unitbridge.deps import DepPlan, finit_condition, openrc_after, openrc_need, plan_dependencies, sysv_facilities
from unitbridge.layout import Layout
from unitbridge.model import Artifact, ServiceSpec, one_line, token_safe
from unitbridge.shellgen import (
    args_are_safe,
    assignment,
    dinit_command,
    dinit_quote,
    is_sighup_reload,
    log_path,
    marker,
    render_finish_script,
    render_process_script,
    render_reload_script,
    scheme_string,
    sh_quote,
    sh_words,
)


def render_unit(
    spec: ServiceSpec,
    *,
    layout: Layout,
    names: dict[str, str],
    digest: str,
) -> tuple[list[Artifact], list[str]]:
    plan = plan_dependencies(spec, names)
    artifacts: list[Artifact] = []
    warnings = list(dict.fromkeys([*spec.warnings, *plan.notes]))
    for target in layout.targets:
        rendered, extra = _render_target(spec, target, layout, plan, digest)
        artifacts.extend(rendered)
        warnings.extend(extra)
    return artifacts, list(dict.fromkeys(warnings))


def _render_target(
    spec: ServiceSpec,
    target: str,
    layout: Layout,
    plan: DepPlan,
    digest: str,
) -> tuple[list[Artifact], list[str]]:
    if target == "openrc":
        return _openrc(spec, layout, plan, digest), []
    if target == "sysv":
        return _sysv(spec, layout, plan, digest), []
    if target == "runit":
        return _runit(spec, layout, plan, digest), []
    if target == "s6":
        return _s6(spec, layout, plan, digest), []
    if target == "s6-rc":
        return _s6rc(spec, layout, plan, digest), []
    if target == "dinit":
        return _dinit(spec, layout, plan, digest), []
    if target == "shepherd":
        return _shepherd(spec, layout, plan, digest), []
    if target == "finit":
        return _finit(spec, layout, plan, digest), []
    return [], [f"未知目标 {target}"]


def _art(target: str, path: str, content: str, *, executable: bool = False, markerless: bool = False) -> Artifact:
    return Artifact(path=path, content=content if content.endswith("\n") else content + "\n", executable=executable, target=target, markerless=markerless)


def _link(target: str, path: str, dest: str) -> Artifact:
    return Artifact(path=path, link_target=dest, target=target)


def _supervise_mode(spec: ServiceSpec) -> str:
    if not spec.oneshot:
        return "supervise"
    if spec.remain_after_exit:
        return "hold"
    return "oneshot"


def _openrc(spec: ServiceSpec, layout: Layout, plan: DepPlan, digest: str) -> list[Artifact]:
    name = spec.service_name
    lines = ["#!/sbin/openrc-run", *marker(spec, "openrc", digest), ""]
    lines.append(assignment("name", name))
    lines.append(assignment("description", spec.description or name))
    native = _openrc_native(spec)
    if native and spec.commands:
        command = spec.commands[0]
        lines.append(assignment("command", command.executable))
        if len(command.argv) > 1:
            lines.append(assignment("command_args", " ".join(command.argv[1:])))
        if spec.user:
            user = spec.user if not spec.group else f"{spec.user}:{spec.group}"
            lines.append(assignment("command_user", user))
        if spec.working_directory:
            lines.append(assignment("directory", spec.working_directory))
        if spec.service_type == "forking":
            if spec.pid_file:
                lines.append(assignment("pidfile", spec.pid_file))
            lines.append("command_background=false")
        elif spec.restart == "no":
            lines.append("command_background=true")
            lines.append(assignment("pidfile", f"/run/unitbridge/{name}.pid"))
        else:
            lines.append("supervisor=supervise-daemon")
            lines.append(assignment("pidfile", f"/run/unitbridge/{name}.pid"))
            if spec.restart_sec is not None:
                lines.append(f"respawn_delay={_seconds(spec.restart_sec)}")
            lines.append("respawn_max=0" if spec.restart == "always" else "respawn_max=10")
            lines.append(assignment("output_log", log_path(name)))
            lines.append(assignment("error_log", log_path(name)))
    lines.append(_openrc_depend(spec, plan))
    artifacts: list[Artifact] = []
    if native:
        if spec.umask and spec.umask.isdigit():
            lines += ["", f"umask {spec.umask}"]
        for key, value in spec.environment:
            lines.append(f"export {key}={sh_quote(value)}")
        if spec.runtime_dirs or spec.state_dirs or spec.cache_dirs or spec.log_dirs:
            lines += ["", "start_pre() {"]
            lines.extend(_openrc_prepare(spec))
            lines += ["}"]
    else:
        run_rel = layout.openrc_script(name) + ".run"
        run = render_process_script(
            spec,
            target="openrc",
            digest=digest,
            mode="oneshot" if spec.oneshot else "supervise",
            plan=plan,
        )
        artifacts.append(_art("openrc", run_rel, run, executable=True))
        run_path = sh_quote("/" + run_rel)
        if spec.oneshot:
            lines += ["", "start() {", '    ebegin "$description"', f"    /bin/sh {run_path}", "    eend $?", "}"]
            if spec.stop or spec.stop_post:
                stop_rel = layout.openrc_script(name) + ".stop"
                stop = render_finish_script(spec, target="openrc", digest=digest, down_after=False)
                artifacts.append(_art("openrc", stop_rel, stop, executable=True))
                lines += ["", "stop() {", '    ebegin "Stopping $name"', f"    /bin/sh {sh_quote('/' + stop_rel)}", "    eend $?", "}"]
        else:
            pid = f"/run/unitbridge/{name}.pid"
            lines.append(assignment("pidfile", pid))
            stop_line = "    true"
            if spec.stop or spec.stop_post:
                stop_rel = layout.openrc_script(name) + ".stop"
                stop = render_finish_script(spec, target="openrc", digest=digest, down_after=False)
                artifacts.append(_art("openrc", stop_rel, stop, executable=True))
                stop_line = f"    /bin/sh {sh_quote('/' + stop_rel)} || true"
            lines += [
                "",
                "start() {",
                '    ebegin "$description"',
                "    if command -v supervise-daemon >/dev/null 2>&1; then",
                f"        supervise-daemon \"$name\" --start /bin/sh -- {run_path}",
                "    else",
                "        start-stop-daemon --start --background --make-pidfile --pidfile \"$pidfile\" --exec /bin/sh -- "
                + run_path,
                "    fi",
                "    eend $?",
                "}",
                "",
                "stop() {",
                '    ebegin "Stopping $name"',
                stop_line,
                "    if command -v supervise-daemon >/dev/null 2>&1; then",
                "        supervise-daemon \"$name\" --stop /bin/sh",
                "    else",
                "        start-stop-daemon --stop --oknodo --pidfile \"$pidfile\" --retry TERM/10/KILL/5",
                "    fi",
                "    eend $?",
                "}",
            ]
    if spec.reload and not is_sighup_reload(spec):
        reload_rel = layout.openrc_script(name) + ".reload"
        artifacts.append(
            _art("openrc", reload_rel, render_reload_script(spec, target="openrc", digest=digest), executable=True)
        )
        lines += [
            "",
            'extra_commands="reload"',
            "",
            "reload() {",
            f"    /bin/sh {sh_quote('/' + reload_rel)}",
            "}",
        ]
    elif is_sighup_reload(spec):
        lines += ["", "# ExecReload 是 SIGHUP。对正在运行的进程发 SIGHUP 即可。"]
    text = "\n".join(lines) + "\n"
    artifacts.insert(0, _art("openrc", layout.openrc_script(name), text, executable=True))
    if spec.enabled:
        link, dest = layout.openrc_enable(name)
        artifacts.append(_link("openrc", link, dest))
    return artifacts


def _openrc_native(spec: ServiceSpec) -> bool:
    if spec.oneshot or spec.pre or spec.post or spec.stop or spec.stop_post or spec.conditions:
        return False
    if spec.nice is not None or spec.umask:
        return False
    if spec.reload and not is_sighup_reload(spec):
        return False
    if not args_are_safe(spec):
        return False
    if spec.environment_files:
        return False
    return True


def _openrc_depend(spec: ServiceSpec, plan: DepPlan) -> str:
    lines = ["", "depend() {"]
    for item in openrc_need(plan):
        lines.append(f"    need {item}")
    for item in openrc_after(plan):
        lines.append(f"    after {item}")
    if "logger" in plan.facilities:
        lines.append("    use logger")
    for item in plan.before:
        lines.append(f"    before {item}")
    for note in plan.notes:
        lines.append(f"    # {note}")
    if len(lines) == 1:
        lines.append("    after localmount")
    lines.append("}")
    return "\n".join(lines)


def _openrc_prepare(spec: ServiceSpec) -> list[str]:
    lines: list[str] = []
    for directory in spec.runtime_dirs + spec.state_dirs + spec.cache_dirs + spec.log_dirs:
        owner = ""
        if spec.user:
            owner = f" -o {sh_quote(spec.user + (':' + spec.group if spec.group else ''))}"
        lines.append(f"    checkpath -d -m 0755{owner} {sh_quote(directory)} 2>/dev/null || mkdir -p {sh_quote(directory)}")
    lines.append("    checkpath -d -m 0755 /run/unitbridge 2>/dev/null || mkdir -p /run/unitbridge")
    lines.append("    checkpath -d -m 0755 /var/log/unitbridge 2>/dev/null || mkdir -p /var/log/unitbridge")
    for path, optional in spec.environment_files:
        flag = "1" if optional else "0"
        lines.append(f"    unitbridge_load_env {sh_quote(path)} {flag} || return 1")
    if not lines:
        lines.append("    :")
    return lines


def _sysv_levels(spec: ServiceSpec) -> tuple[int, ...]:
    if not spec.enabled:
        return ()
    wanted = set(spec.wanted_by)
    levels: set[int] = set()
    if not wanted or wanted & {"multi-user.target", "graphical.target", "default.target"}:
        levels.update({2, 3, 4, 5})
    if "rescue.target" in wanted:
        levels.add(1)
    return tuple(sorted(levels))


def _sysv(spec: ServiceSpec, layout: Layout, plan: DepPlan, digest: str) -> list[Artifact]:
    name = spec.service_name
    facilities = " ".join(sysv_facilities(plan) + plan.hard)
    levels = _sysv_levels(spec)
    level_text = " ".join(str(level) for level in levels) or "2 3 4 5"
    description = one_line(spec.description or name, 70)
    lines = [
        "#!/bin/sh",
        "### BEGIN INIT INFO",
        f"# Provides:          {name}",
        f"# Required-Start:    {facilities}",
        f"# Required-Stop:     {facilities}",
        f"# Default-Start:     {level_text if spec.enabled else ''}",
        "# Default-Stop:      0 1 6",
        f"# Short-Description: {description}",
        f"# Description:       {description}",
        "### END INIT INFO",
        *marker(spec, "sysv", digest),
        "",
        "set -u",
    ]
    if spec.environment_files:
        from unitbridge.shellgen import render_env_loader

        lines.extend(render_env_loader())
    lines += [
        f"NAME={sh_quote(name)}",
        f"PIDFILE={sh_quote(spec.pid_file or f'/run/unitbridge/{name}.pid')}",
        f"LOG={sh_quote(log_path(name))}",
    ]
    if spec.user:
        lines.append(f"RUN_USER={sh_quote(spec.user)}")
    else:
        lines.append('RUN_USER=""')
    if spec.group:
        lines.append(f"RUN_GROUP={sh_quote(spec.group)}")
    lines += [
        "",
        "do_start() {",
        "    mkdir -p /run/unitbridge /var/log/unitbridge",
    ]
    for directory in spec.runtime_dirs + spec.state_dirs + spec.cache_dirs + spec.log_dirs:
        lines.append(f"    mkdir -p {sh_quote(directory)}")
    if spec.umask and spec.umask.isdigit():
        lines.append(f"    umask {spec.umask}")
    if spec.limit_nofile and spec.limit_nofile not in {"infinity", "unlimited"}:
        soft, _, hard = spec.limit_nofile.partition(":")
        if hard:
            lines.append(f"    ulimit -H -n {sh_quote(hard)} || true")
        lines.append(f"    ulimit -n {sh_quote(soft)} || true")
    for key, value in spec.environment:
        lines.append(f"    export {key}={sh_quote(value)}")
    for path, optional in spec.environment_files:
        flag = "1" if optional else "0"
        lines.append(f"    unitbridge_load_env {sh_quote(path)} {flag} || return 1")
    if spec.working_directory and not spec.working_directory_optional:
        lines.append(f"    cd {sh_quote(spec.working_directory)} || return 1")
    if spec.oneshot:
        for command in spec.conditions + spec.pre + spec.commands + spec.post:
            lines.append(f"    {_sysv_run(spec, command)} || return $?")
        if spec.remain_after_exit:
            lines.append(f"    mkdir -p /run/unitbridge && touch {sh_quote('/run/unitbridge/' + name + '.stamp')}")
        lines.append("    return 0")
    else:
        for command in spec.conditions + spec.pre:
            lines.append(f"    {_sysv_run(spec, command)} || return $?")
        lines.extend(_sysv_daemon_start(spec))
        for command in spec.post:
            lines.append(f"    {_sysv_run(spec, command)} || return $?")
    lines += ["    return 0", "}", "", "do_stop() {"]
    for command in spec.stop:
        lines.append(f"    {_sysv_run(spec, command)} || true")
    if spec.oneshot:
        lines.append(f"    rm -f {sh_quote('/run/unitbridge/' + name + '.stamp')}")
    else:
        lines.append('    if command -v start-stop-daemon >/dev/null 2>&1; then')
        lines.append('        start-stop-daemon --stop --oknodo --pidfile "$PIDFILE" --retry TERM/10/KILL/5')
        lines.append("    elif [ -f \"$PIDFILE\" ]; then")
        lines.append('        kill "$(cat "$PIDFILE")" 2>/dev/null || true')
        lines.append("    fi")
        lines.append('    rm -f "$PIDFILE"')
    for command in spec.stop_post:
        lines.append(f"    {_sysv_run(spec, command)} || true")
    lines += [
        "    return 0",
        "}",
        "",
        "do_status() {",
    ]
    if spec.oneshot and spec.remain_after_exit:
        lines.append(f"    [ -f {sh_quote('/run/unitbridge/' + name + '.stamp')} ]")
    else:
        lines += [
            '    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then',
            '        echo "$NAME is running"',
            "        return 0",
            "    fi",
            '    echo "$NAME is stopped"',
            "    return 3",
        ]
    lines += [
        "}",
        "",
        'case "${1:-}" in',
        "    start) do_start ;;",
        "    stop) do_stop ;;",
        "    restart|force-reload) do_stop; do_start ;;",
        "    status) do_status ;;",
        "    reload)",
    ]
    if is_sighup_reload(spec) or not spec.reload:
        lines.append('        [ -f "$PIDFILE" ] && kill -HUP "$(cat "$PIDFILE")" 2>/dev/null || exit 1')
    else:
        for command in spec.reload:
            lines.append(f"        {_sysv_run(spec, command)} || exit $?")
    lines += [
        "        ;;",
        '    *) echo "Usage: $0 {start|stop|status|restart|reload}" >&2; exit 1 ;;',
        "esac",
        "",
    ]
    artifacts = [_art("sysv", layout.sysv_script(name), "\n".join(lines), executable=True)]
    if spec.enabled:
        for path, dest in layout.sysv_enables(name, levels):
            artifacts.append(_link("sysv", path, dest))
    return artifacts


def _sysv_run(spec: ServiceSpec, command) -> str:
    words = sh_words([command.executable, *command.argv[1:]] if command.argv and command.argv[0] == command.executable else command.argv)
    if spec.user and not command.privileged:
        line = f"su -s /bin/sh {sh_quote(spec.user)} -c {sh_quote(words)}"
    else:
        line = words
    if command.ignore_failure:
        return f"{line} || true"
    return line


def _sysv_daemon_start(spec: ServiceSpec) -> list[str]:
    if not spec.commands:
        return ["    return 0"]
    command = spec.commands[-1]
    args = " ".join(sh_quote(part) for part in command.argv[1:])
    user_flag = ""
    if spec.user and not command.privileged:
        user_flag = f" --chuid {sh_quote(spec.user if not spec.group else spec.user + ':' + spec.group)}"
    background = "" if spec.service_type == "forking" else " --background --make-pidfile"
    nice_flag = f" --nicelevel {int(spec.nice)}" if spec.nice is not None else ""
    launch = sh_words(command.argv if command.argv else [command.executable])
    if spec.nice is not None:
        launch = f"nice -n {int(spec.nice)} -- {launch}"
    if spec.user and not command.privileged:
        launch = f"su -s /bin/sh {sh_quote(spec.user)} -c {sh_quote(launch)}"
    lines = [
        "    if command -v start-stop-daemon >/dev/null 2>&1; then",
        f"        start-stop-daemon --start --oknodo{background}{nice_flag} --pidfile \"$PIDFILE\"{user_flag} --exec {sh_quote(command.executable)} -- {args} || return $?",
        "    else",
        f"        {launch} >>\"$LOG\" 2>&1 &",
        '        echo $! > "$PIDFILE"',
        "    fi",
    ]
    return lines


def _runit(spec: ServiceSpec, layout: Layout, plan: DepPlan, digest: str) -> list[Artifact]:
    name = spec.service_name
    mode = _supervise_mode(spec)
    run = render_process_script(spec, target="runit", digest=digest, mode=mode, plan=plan)
    artifacts = [_art("runit", f"{layout.runit_dir(name)}/run", run, executable=True)]
    if spec.stop or spec.stop_post or (spec.oneshot and not spec.remain_after_exit):
        finish = render_finish_script(
            spec,
            target="runit",
            digest=digest,
            down_after=spec.oneshot and not spec.remain_after_exit,
        )
        artifacts.append(_art("runit", f"{layout.runit_dir(name)}/finish", finish, executable=True))
    if spec.reload and not is_sighup_reload(spec):
        artifacts.append(
            _art("runit", f"{layout.runit_dir(name)}/reload", render_reload_script(spec, target="runit", digest=digest), executable=True)
        )
    if spec.enabled:
        link, dest = layout.runit_enable(name)
        artifacts.append(_link("runit", link, dest))
    else:
        down = "\n".join([*marker(spec, "runit", digest), ""])
        artifacts.append(_art("runit", f"{layout.runit_dir(name)}/down", down))
    return artifacts


def _s6(spec: ServiceSpec, layout: Layout, plan: DepPlan, digest: str) -> list[Artifact]:
    name = spec.service_name
    mode = _supervise_mode(spec)
    run = render_process_script(spec, target="s6", digest=digest, mode=mode, plan=plan)
    artifacts = [_art("s6", f"{layout.s6_dir(name)}/run", run, executable=True)]
    if spec.stop or spec.stop_post or (spec.oneshot and not spec.remain_after_exit):
        finish = render_finish_script(
            spec,
            target="s6",
            digest=digest,
            down_after=spec.oneshot and not spec.remain_after_exit,
        )
        artifacts.append(_art("s6", f"{layout.s6_dir(name)}/finish", finish, executable=True))
    if not spec.enabled:
        artifacts.append(_art("s6", f"{layout.s6_dir(name)}/down", "\n".join([*marker(spec, "s6", digest), ""])))
    if spec.enabled:
        link, dest = layout.s6_enable(name)
        artifacts.append(_link("s6", link, dest))
    return artifacts


def _s6rc(spec: ServiceSpec, layout: Layout, plan: DepPlan, digest: str) -> list[Artifact]:
    name = spec.service_name
    base = layout.s6rc_dir(name)
    artifacts: list[Artifact] = []
    if spec.oneshot:
        artifacts.append(_art("s6-rc", f"{base}/type", "oneshot\n", markerless=True))
        script = render_process_script(spec, target="s6-rc", digest=digest, mode="oneshot", plan=plan)
        artifacts.append(_art("s6-rc", f"{base}/up-script", script, executable=True))
        artifacts.append(_art("s6-rc", f"{base}/up", f"/bin/sh /{base}/up-script\n", markerless=True))
        if spec.stop or spec.stop_post:
            down_script = render_finish_script(spec, target="s6-rc", digest=digest, down_after=False)
            artifacts.append(_art("s6-rc", f"{base}/down-script", down_script, executable=True))
            artifacts.append(_art("s6-rc", f"{base}/down", f"/bin/sh /{base}/down-script\n", markerless=True))
    else:
        artifacts.append(_art("s6-rc", f"{base}/type", "longrun\n", markerless=True))
        run = render_process_script(spec, target="s6-rc", digest=digest, mode="supervise", plan=plan)
        artifacts.append(_art("s6-rc", f"{base}/run", run, executable=True))
        if spec.stop or spec.stop_post:
            finish = render_finish_script(spec, target="s6-rc", digest=digest, down_after=False)
            artifacts.append(_art("s6-rc", f"{base}/finish", finish, executable=True))
    for dependency in plan.hard + plan.soft:
        body = "\n".join([*marker(spec, "s6-rc", digest), f"# dependency {dependency}", ""])
        artifacts.append(_art("s6-rc", f"{base}/dependencies.d/{dependency}", body))
    if spec.timeout_start is not None:
        millis = str(int(spec.timeout_start * 1000))
        artifacts.append(_art("s6-rc", f"{base}/timeout-up", millis + "\n", markerless=True))
    if spec.timeout_stop is not None:
        millis = str(int(spec.timeout_stop * 1000))
        artifacts.append(_art("s6-rc", f"{base}/timeout-down", millis + "\n", markerless=True))
    if spec.enabled:
        entry = "\n".join([*marker(spec, "s6-rc", digest), ""])
        artifacts.append(_art("s6-rc", layout.s6rc_bundle_entry(name), entry))
    return artifacts


def _dinit(spec: ServiceSpec, layout: Layout, plan: DepPlan, digest: str) -> list[Artifact]:
    name = spec.service_name
    warnings: list[str] = []
    use_wrapper = _dinit_needs_wrapper(spec)
    lines = marker(spec, "dinit", digest)
    for note in plan.notes:
        lines.append(f"# {note}")
    if "net" in plan.facilities or "net-online" in plan.facilities:
        lines.append("# 网络依赖没有写成 depends-on，避免引用一台机器上不存在的服务名。")
        lines.append("# 如果你的 dinit 有网络服务，加上 depends-on: 那个名字。")
    if spec.oneshot:
        lines.append("type = scripted")
        lines.append("restart = false")
    elif spec.service_type == "forking":
        lines.append("type = bgprocess")
        if spec.pid_file:
            lines.append(f"pid-file = {dinit_quote(spec.pid_file)}")
        else:
            lines.append("# Type=forking 但没有 PIDFile，dinit 无法监督 fork 之后的进程。")
    else:
        lines.append("type = process")
    if use_wrapper:
        script = render_process_script(
            spec,
            target="dinit",
            digest=digest,
            mode="oneshot" if spec.oneshot else "supervise",
            plan=plan,
        )
        wrapper = f"etc/dinit.d/{name}.run"
        command = f"/bin/sh /{wrapper}"
        lines.append(f"command = {command}")
    elif spec.commands:
        lines.append(f"command = {dinit_command(spec.commands[0].argv)}")
    if spec.working_directory and not use_wrapper:
        lines.append(f"working-dir = {dinit_quote(spec.working_directory)}")
    if spec.user and not use_wrapper:
        lines.append(f"run-as = {dinit_quote(spec.user)}")
        if spec.group:
            lines.append("# dinit 的 run-as 使用该用户的主组，Group= 不能单独指定。")
    if spec.environment and not use_wrapper:
        env_lines = [*marker(spec, "dinit", digest)]
        for key, value in spec.environment:
            env_lines.append(f"{key}={dinit_quote(value)}")
        lines.append(f"env-file = /etc/dinit.d/{name}.env")
    if not spec.oneshot:
        if spec.restart == "no":
            lines.append("restart = false")
            lines.append("smooth-recovery = false")
        elif spec.restart == "on-failure":
            lines.append("restart = on-failure")
            lines.append("failure-conditions = process-fails")
            lines.append("smooth-recovery = true")
        else:
            lines.append("restart = true")
            lines.append("smooth-recovery = true")
        if spec.restart_sec is not None:
            lines.append(f"restart-delay = {_seconds(spec.restart_sec)}")
    if spec.timeout_start is not None:
        lines.append(f"start-timeout = {_seconds(spec.timeout_start)}")
    if spec.timeout_stop is not None:
        lines.append(f"stop-timeout = {_seconds(spec.timeout_stop)}")
    if spec.kill_signal and spec.kill_signal != "TERM":
        lines.append(f"term-signal = {spec.kill_signal}")
    if spec.nice is not None and not use_wrapper:
        lines.append(f"nice = {int(spec.nice)}")
    if spec.limit_nofile and not use_wrapper and spec.limit_nofile not in {"infinity", "unlimited"}:
        lines.append(f"rlimit-nofile = {spec.limit_nofile}")
    if spec.oom_score_adjust is not None and not use_wrapper:
        lines.append(f"oom-score-adj = {int(spec.oom_score_adjust)}")
    if not spec.oneshot and not use_wrapper:
        lines.append(f"logfile = {log_path(name)}")
    if spec.stop and not use_wrapper and len(spec.stop) == 1 and token_safe(spec.stop[0].executable):
        lines.append(f"stop-command = {dinit_command(spec.stop[0].argv)}")
    elif spec.stop and not use_wrapper:
        warnings.append("ExecStop 太复杂，没有写入 dinit 的 stop-command")
    for dependency in plan.hard:
        lines.append(f"depends-on: {dependency}")
    for dependency in plan.soft:
        lines.append(f"after: {dependency}")
    for dependency in plan.before:
        lines.append(f"before: {dependency}")
    for warning in warnings:
        lines.append(f"# unitbridge-warn: {warning}")
    content = "\n".join(lines) + "\n"
    artifacts = [_art("dinit", layout.dinit_service(name), content)]
    if use_wrapper:
        artifacts.append(_art("dinit", f"etc/dinit.d/{name}.run", script, executable=True))
    elif spec.environment:
        artifacts.append(_art("dinit", f"etc/dinit.d/{name}.env", "\n".join(env_lines) + "\n"))
    if spec.enabled:
        link, dest = layout.dinit_enable(name)
        artifacts.append(_link("dinit", link, dest))
    return artifacts


def _dinit_needs_wrapper(spec: ServiceSpec) -> bool:
    if spec.pre or spec.post or spec.conditions or spec.environment_files:
        return True
    if spec.runtime_dirs or spec.state_dirs or spec.cache_dirs or spec.log_dirs or spec.umask:
        return True
    if len(spec.commands) != 1:
        return True
    command = spec.commands[0]
    if command.ignore_failure or command.privileged or (command.argv and command.argv[0] != command.executable):
        return True
    if spec.oneshot and (spec.environment or spec.user):
        return True
    return False


def _seconds(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _shepherd(spec: ServiceSpec, layout: Layout, plan: DepPlan, digest: str) -> list[Artifact]:
    name = spec.service_name
    requirement = " ".join(plan.hard)
    header = marker(spec, "shepherd", digest, comment=";;")
    lines = [
        *header,
        "",
        "(use-modules (shepherd service))",
        "",
        "(service",
        f"  '({name})",
        f"  #:documentation {scheme_string(spec.description or name)}",
        f"  #:requirement '({requirement})",
    ]
    artifacts: list[Artifact] = []
    if spec.oneshot:
        lines.append("  #:one-shot? #t")
        script = render_process_script(spec, target="shepherd", digest=digest, mode="oneshot", plan=plan)
        script_path = f"etc/shepherd.d/{name}.up"
        artifacts.append(_art("shepherd", script_path, script, executable=True))
        lines += [
            "  #:start (lambda ()",
            "            (let ((status (system* \"/bin/sh\" " + scheme_string("/" + script_path) + ")))",
            "              (eqv? 0 (status:exit-val status))))",
        ]
        if spec.stop or spec.stop_post:
            down = render_finish_script(spec, target="shepherd", digest=digest, down_after=False)
            down_path = f"etc/shepherd.d/{name}.down"
            artifacts.append(_art("shepherd", down_path, down, executable=True))
            lines += [
                "  #:stop (lambda (running)",
                "           (let ((status (system* \"/bin/sh\" " + scheme_string("/" + down_path) + ")))",
                "             (eqv? 0 (status:exit-val status)))))",
            ]
        else:
            lines.append("  #:stop (const #t)")
    else:
        respawn = "#t" if spec.restart in {"always", "on-failure"} else "#f"
        lines.append(f"  #:respawn? {respawn}")
        if spec.restart_sec is not None and spec.restart != "no":
            lines.append(f"  #:respawn-delay {_seconds(spec.restart_sec)}")
        if _shepherd_native(spec):
            command = spec.commands[0]
            argv = " ".join(scheme_string(part) for part in command.argv)
            lines.append(f"  #:start (make-forkexec-constructor (list {argv})")
            if spec.user:
                lines.append(f"           #:user {scheme_string(spec.user)}")
            if spec.group:
                lines.append(f"           #:group {scheme_string(spec.group)}")
            if spec.working_directory:
                lines.append(f"           #:directory {scheme_string(spec.working_directory)}")
            if spec.pid_file or spec.service_type == "forking":
                pid = spec.pid_file or f"/run/{name}.pid"
                lines.append(f"           #:pid-file {scheme_string(pid)}")
            if spec.umask and spec.umask.isdigit():
                lines.append(f"           #:file-creation-mask #o{spec.umask.lstrip('0') or '0'}")
            if spec.environment:
                pairs = " ".join(scheme_string(f"{key}={value}") for key, value in spec.environment)
                lines.append(f"           #:environment-variables (append (list {pairs}) (environ))")
            lines.append(f"           #:log-file {scheme_string(log_path(name))})")
        else:
            script = render_process_script(spec, target="shepherd", digest=digest, mode="supervise", plan=plan)
            script_path = f"etc/shepherd.d/{name}.run"
            artifacts.append(_art("shepherd", script_path, script, executable=True))
            lines.append(
                "  #:start (make-forkexec-constructor (list \"/bin/sh\" "
                + scheme_string("/" + script_path)
                + "))"
            )
        signal = spec.kill_signal if spec.kill_signal in {"TERM", "HUP", "INT", "QUIT", "KILL", "USR1", "USR2"} else "TERM"
        lines.append(f"  #:stop (make-kill-destructor #:signal SIG{signal})")
        if spec.reload and not is_sighup_reload(spec):
            calls = " ".join(
                "(zero? (status:exit-val (system* "
                + " ".join(scheme_string(part) for part in command.argv)
                + ")))"
                for command in spec.reload
            )
            lines += [
                "  #:actions (actions",
                "             (reload \"Reload.\"",
                "              (lambda (running)",
                f"                {calls})))",
            ]
        elif is_sighup_reload(spec):
            lines += [
                "  #:actions (actions",
                "             (reload \"Reload.\"",
                "              (lambda (running)",
                "                (kill (- running) SIGHUP)",
                "                #t)))",
            ]
    if plan.notes:
        for note in plan.notes:
            lines.append(f"  ;; {note}")
    lines += [")", ""]
    artifacts.insert(0, _art("shepherd", layout.shepherd_file(name), "\n".join(lines)))
    return artifacts


def _shepherd_native(spec: ServiceSpec) -> bool:
    if spec.pre or spec.post or spec.conditions or spec.environment_files:
        return False
    if spec.runtime_dirs or spec.state_dirs or spec.cache_dirs or spec.log_dirs:
        return False
    if spec.nice is not None or (spec.limit_nofile and spec.limit_nofile not in {"infinity", "unlimited"}):
        return False
    if len(spec.commands) != 1:
        return False
    command = spec.commands[0]
    if command.ignore_failure or command.privileged or (command.argv and command.argv[0] != command.executable):
        return False
    return True


def _finit_levels(spec: ServiceSpec) -> str:
    if not spec.enabled:
        return "2345"
    wanted = set(spec.wanted_by)
    levels = []
    if "rescue.target" in wanted:
        levels.append("1")
    if not wanted or wanted & {"multi-user.target", "graphical.target", "default.target"}:
        levels.extend(list("2345"))
    return "".join(dict.fromkeys(levels)) or "2345"


def _finit(spec: ServiceSpec, layout: Layout, plan: DepPlan, digest: str) -> list[Artifact]:
    name = spec.service_name
    levels = _finit_levels(spec)
    description = one_line(spec.description or name, 80).replace("#", "")
    wrapper = False
    command_text = ""
    artifacts: list[Artifact] = []
    if _finit_needs_wrapper(spec):
        wrapper = True
        script = render_process_script(
            spec,
            target="finit",
            digest=digest,
            mode="oneshot" if spec.oneshot else "supervise",
            plan=plan,
        )
        path = f"etc/finit.d/available/{name}.run"
        artifacts.append(_art("finit", path, script, executable=True))
        command_text = f"/{path}"
    elif spec.commands:
        command_text = " ".join(spec.commands[0].argv)
    kind = "task" if spec.oneshot else "service"
    modifiers = [f"name:{name}"]
    condition = finit_condition(plan)
    if spec.service_type == "forking" and spec.pid_file:
        modifiers.append(f"pid:!{spec.pid_file}")
        modifiers.append("type:forking")
    elif spec.service_type == "notify":
        modifiers.append("notify:systemd")
    if spec.user and not wrapper:
        modifiers.append("@" + spec.user + (f":{spec.group}" if spec.group else ""))
    if not spec.oneshot:
        modifiers.append(f"log:{log_path(name)}")
        if spec.restart == "no":
            modifiers.append("norestart")
        elif spec.restart == "always":
            modifiers.append("respawn")
        else:
            modifiers.append("restart:10")
        if spec.restart_sec is not None and spec.restart != "no":
            modifiers.append(f"restart_sec:{_seconds(spec.restart_sec)}")
        if spec.kill_signal and spec.kill_signal != "TERM":
            modifiers.append(f"halt:SIG{spec.kill_signal}")
    condition_text = f" {condition}" if condition else ""
    modifier_text = " ".join(modifiers)
    stanza = (
        f"{kind} [{levels}]{condition_text} {modifier_text} {command_text} -- {description}"
    )
    header = marker(spec, "finit", digest)
    for note in plan.notes:
        header.append(f"# {note}")
    if spec.enabled is False:
        header.append("# 未启用：没有放进 /etc/finit.d/enabled。")
    content = "\n".join(header) + "\n" + stanza + "\n"
    artifacts.insert(0, _art("finit", layout.finit_available(name), content))
    if spec.enabled:
        link, dest = layout.finit_enable(name)
        artifacts.append(_link("finit", link, dest))
    return artifacts


def _finit_needs_wrapper(spec: ServiceSpec) -> bool:
    if spec.pre or spec.post or spec.conditions or spec.environment or spec.environment_files:
        return True
    if spec.runtime_dirs or spec.state_dirs or spec.umask or spec.working_directory:
        return True
    if len(spec.commands) != 1:
        return True
    command = spec.commands[0]
    if command.ignore_failure or (command.argv and command.argv[0] != command.executable):
        return True
    if not all(token_safe(part) for part in command.argv):
        return True
    if any(part == "--" for part in command.argv):
        return True
    return False
