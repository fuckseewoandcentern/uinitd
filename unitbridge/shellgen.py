"""POSIX shell bodies shared by the inits that start a process from a script."""

from __future__ import annotations

import shlex

from unitbridge import GENERATOR_VERSION
from unitbridge.deps import DepPlan
from unitbridge.model import IDENT, Command, ServiceSpec, one_line, token_safe


def marker(spec: ServiceSpec, target: str, digest: str, comment: str = "#") -> list[str]:
    source = one_line(spec.source, 400)
    description = one_line(spec.description, 200)
    lines = [
        f"{comment} unitbridge: generated",
        f"{comment} unitbridge-source: {source}",
        f"{comment} unitbridge-id: {spec.unit_id}",
        f"{comment} unitbridge-target: {target}",
        f"{comment} unitbridge-name: {spec.service_name}",
        f"{comment} unitbridge-hash: {digest}",
        f"{comment} unitbridge-version: {GENERATOR_VERSION}",
    ]
    if description:
        lines.append(f"{comment} {description}")
    return lines


def sh_quote(value: str) -> str:
    return shlex.quote(value)


def sh_words(argv: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in argv)


def assignment(name: str, value: str) -> str:
    if not IDENT.fullmatch(name):
        raise ValueError(name)
    return f"{name}={shlex.quote(value)}"


def log_path(name: str) -> str:
    return f"/var/log/unitbridge/{name}.log"


def output_paths(spec: ServiceSpec) -> tuple[str | None, str | None, str, str]:
    """Return stdout path, stderr path, stdout mode, stderr mode.

    mode is "trunc", "append", or "null". None path means leave the descriptor
    to the supervisor.
    """

    def interpret(value: str | None) -> tuple[str | None, str]:
        if not value:
            return None, ""
        text = value.strip()
        lowered = text.lower()
        if lowered in {"null"}:
            return "/dev/null", "null"
        if lowered.startswith("file:"):
            return text.split(":", 1)[1], "trunc"
        if lowered.startswith("append:"):
            return text.split(":", 1)[1], "append"
        return None, ""

    out_path, out_mode = interpret(spec.standard_output)
    err_path, err_mode = interpret(spec.standard_error)
    return out_path, err_path, out_mode, err_mode


def needs_user_helper(spec: ServiceSpec) -> bool:
    if not spec.user:
        return False
    commands = spec.pre + spec.commands + spec.post + spec.stop + spec.stop_post + spec.conditions
    return any(not command.privileged for command in commands)


def render_env_loader() -> list[str]:
    return [
        "unitbridge_load_env() {",
        "  _file=$1",
        "  _optional=$2",
        '  if [ ! -f "$_file" ]; then',
        '    if [ "$_optional" = 1 ]; then',
        "      return 0",
        "    fi",
        '    echo "unitbridge: missing environment file $_file" >&2',
        "    return 1",
        "  fi",
        '  while IFS= read -r _line || [ -n "$_line" ]; do',
        """    _trim=$(printf '%s' "$_line" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')""",
        '    case "$_trim" in',
        "      ''|'#'*) continue ;;",
        "    esac",
        "    _key=${_trim%%=*}",
        "    _val=${_trim#*=}",
        '    case "$_key" in',
        "      *[!A-Za-z0-9_]*|'') continue ;;",
        "    esac",
        '    case "$_val" in',
        '      \\"*\\") _val=${_val#\\"}; _val=${_val%\\"} ;;',
        "      \\'*\\') _val=${_val#\\'}; _val=${_val%\\'} ;;",
        "    esac",
        '    export "$_key=$_val"',
        '  done < "$_file"',
        "}",
    ]


def render_user_helper(spec: ServiceSpec) -> list[str]:
    user = sh_quote(spec.user or "")
    group = sh_quote(spec.group or "")
    group_arg = ""
    if spec.group:
        group_arg = f" --regid {group}"
    chpst_user = sh_quote(f"{spec.user}:{spec.group}" if spec.group else spec.user or "")
    lines = [
        "unitbridge_run() {",
        "  _priv=$1",
        "  shift",
        '  if [ "$_priv" = 1 ]; then',
        '    "$@"',
        "    return $?",
        "  fi",
        "  if command -v setpriv >/dev/null 2>&1; then",
        f"    setpriv --reuid {user}{group_arg} --init-groups -- \"$@\"",
        "    return $?",
        "  fi",
        "  if command -v runuser >/dev/null 2>&1; then",
    ]
    if spec.group:
        lines.append(f"    runuser -u {user} -g {group} -- \"$@\"")
    else:
        lines.append(f"    runuser -u {user} -- \"$@\"")
    lines += [
        "    return $?",
        "  fi",
        "  if command -v chpst >/dev/null 2>&1; then",
        f"    chpst -u {chpst_user} -- \"$@\"",
        "    return $?",
        "  fi",
        "  if command -v s6-setuidgid >/dev/null 2>&1; then",
        f"    s6-setuidgid {user} \"$@\"",
        "    return $?",
        "  fi",
        "  _quoted=",
        "  for _arg in \"$@\"; do",
        "    _quoted=\"$_quoted $(printf '%s' \"$_arg\" | sed \"s/'/'\\\\\\\\''/g; s/^/'/; s/$/'/\")\"",
        "  done",
        f"  su -s /bin/sh {user} -c \"exec $_quoted\"",
        "}",
        "unitbridge_exec() {",
        "  _priv=$1",
        "  shift",
        '  if [ "$_priv" = 1 ]; then',
        '    exec "$@"',
        "  fi",
        "  if command -v setpriv >/dev/null 2>&1; then",
        f"    exec setpriv --reuid {user}{group_arg} --init-groups -- \"$@\"",
        "  fi",
        "  if command -v chpst >/dev/null 2>&1; then",
        f"    exec chpst -u {chpst_user} -- \"$@\"",
        "  fi",
        "  if command -v s6-setuidgid >/dev/null 2>&1; then",
        f"    exec s6-setuidgid {user} \"$@\"",
        "  fi",
        "  unitbridge_run 0 \"$@\"",
        "}",
    ]
    return lines


def command_invocation(spec: ServiceSpec, command: Command, *, exec_it: bool) -> str:
    executable = command.executable
    arguments = command.argv[1:] if command.argv and command.argv[0] == executable else command.argv[1:]
    if command.argv and command.argv[0] != executable:
        arguments = command.argv[1:]
        prefix = f"exec -a {sh_quote(command.argv[0])} "
        use_exec_builtin = True
    else:
        arguments = command.argv[1:] if command.argv else []
        prefix = ""
        use_exec_builtin = False
    if spec.nice is not None and not use_exec_builtin:
        arguments = ["-n", str(int(spec.nice)), "--", executable, *arguments]
        executable = "nice"
    argv_line = sh_words([executable, *arguments])
    priv = "1" if command.privileged or not spec.user else "0"
    if needs_user_helper(spec) and not use_exec_builtin:
        helper = "unitbridge_exec" if exec_it else "unitbridge_run"
        line = f"{helper} {priv} {argv_line}"
    elif exec_it:
        line = f"{prefix}exec {argv_line}" if prefix else f"exec {argv_line}"
    else:
        line = f"{prefix}{argv_line}" if prefix else argv_line
    if command.ignore_failure and not exec_it:
        return f"{line} || true"
    return line


def prepare_lines(spec: ServiceSpec) -> list[str]:
    lines: list[str] = []
    if spec.umask and spec.umask.isdigit():
        lines.append(f"umask {spec.umask}")
    if spec.limit_nofile and spec.limit_nofile not in {"infinity", "unlimited"}:
        soft, _, hard = spec.limit_nofile.partition(":")
        if hard:
            lines.append(f"ulimit -H -n {sh_quote(hard)} || true")
            lines.append(f"ulimit -n {sh_quote(soft)} || true")
        else:
            lines.append(f"ulimit -n {sh_quote(soft)} || true")
    if spec.working_directory:
        quoted = sh_quote(spec.working_directory)
        if spec.working_directory_optional:
            lines.append(f'[ -d {quoted} ] && cd {quoted} || true')
        else:
            lines.append(f"cd {quoted} || exit 1")
    for key, value in spec.environment:
        if IDENT.fullmatch(key):
            lines.append(f"export {key}={sh_quote(value)}")
    for path, optional in spec.environment_files:
        lines.append(f"unitbridge_load_env {sh_quote(path)} {1 if optional else 0} || exit 1")
    owner = ""
    if spec.user:
        owner = spec.user + (f":{spec.group}" if spec.group else "")
    for directory in spec.runtime_dirs + spec.state_dirs + spec.cache_dirs + spec.log_dirs:
        lines.append(f"mkdir -p {sh_quote(directory)}")
        if owner:
            lines.append(f"chown {sh_quote(owner)} {sh_quote(directory)} 2>/dev/null || true")
    lines.append(f"mkdir -p {sh_quote('/var/log/unitbridge')}")
    out_path, err_path, out_mode, err_mode = output_paths(spec)
    if out_path:
        if out_mode == "null":
            lines.append("exec >/dev/null")
        else:
            operator = ">" if out_mode == "trunc" else ">>"
            lines.append(f"mkdir -p $(dirname {sh_quote(out_path)})")
            lines.append(f"exec {operator} {sh_quote(out_path)}")
    if err_path:
        if err_path == out_path and out_path:
            lines.append("exec 2>&1")
        elif err_mode == "null":
            lines.append("exec 2>/dev/null")
        else:
            operator = ">" if err_mode == "trunc" else ">>"
            lines.append(f"exec 2{operator} {sh_quote(err_path)}")
    return lines


def render_process_script(
    spec: ServiceSpec,
    *,
    target: str,
    digest: str,
    mode: str,
    plan: DepPlan | None = None,
) -> str:
    """mode is supervise, oneshot, or hold."""

    lines = ["#!/bin/sh", *marker(spec, target, digest), ""]
    if plan and plan.notes:
        for note in plan.notes:
            lines.append(f"# {note}")
        lines.append("")
    for warning in spec.warnings:
        if len(warning) < 180:
            lines.append(f"# unitbridge-warn: {warning}")
    lines.append("set -u")
    if spec.environment_files:
        lines.extend(render_env_loader())
    if needs_user_helper(spec):
        lines.extend(render_user_helper(spec))
    lines.extend(prepare_lines(spec))
    for command in spec.conditions + spec.pre:
        lines.append(command_invocation(spec, command, exec_it=False) + " || exit $?")
    if mode == "oneshot" or mode == "hold":
        for command in spec.commands:
            lines.append(command_invocation(spec, command, exec_it=False) + " || exit $?")
        for command in spec.post:
            lines.append(command_invocation(spec, command, exec_it=False) + " || exit $?")
        if mode == "hold":
            lines.append("# RemainAfterExit=yes：进程已经结束，但服务保持启动。")
            lines.append("while :; do sleep 3600; done")
        lines.append("exit 0")
    else:
        if spec.post:
            lines.append("unitbridge_child=")
            lines.append(
                "trap 'if [ -n \"$unitbridge_child\" ]; then kill -TERM \"$unitbridge_child\" 2>/dev/null || true; wait \"$unitbridge_child\"; fi; exit 143' TERM INT"
            )
            start = spec.commands[-1]
            earlier = spec.commands[:-1]
            for command in earlier:
                lines.append(command_invocation(spec, command, exec_it=False) + " || exit $?")
            launched = command_invocation(spec, start, exec_it=False)
            lines.append(f"{launched} &")
            lines.append("unitbridge_child=$!")
            for command in spec.post:
                lines.append(command_invocation(spec, command, exec_it=False) + " || { kill -TERM \"$unitbridge_child\"; wait \"$unitbridge_child\"; exit 1; }")
            lines.append('wait "$unitbridge_child"')
        else:
            earlier = spec.commands[:-1]
            for command in earlier:
                lines.append(command_invocation(spec, command, exec_it=False) + " || exit $?")
            if spec.commands:
                lines.append(command_invocation(spec, spec.commands[-1], exec_it=True))
            else:
                lines.append("exit 0")
    lines.append("")
    return "\n".join(lines)


def render_finish_script(spec: ServiceSpec, *, target: str, digest: str, down_after: bool) -> str:
    lines = ["#!/bin/sh", *marker(spec, target, digest), "", "set -u"]
    if spec.environment_files:
        lines.extend(render_env_loader())
    if needs_user_helper(spec):
        lines.extend(render_user_helper(spec))
    if spec.working_directory and not spec.working_directory_optional:
        lines.append(f"cd {sh_quote(spec.working_directory)} || true")
    for command in spec.stop + spec.stop_post:
        lines.append(command_invocation(spec, command, exec_it=False) + " || true")
    if down_after:
        lines.append("# Type=oneshot 且没有 RemainAfterExit：跑完就保持停止，避免监督器重启循环。")
        lines.append('if command -v sv >/dev/null 2>&1; then sv down "$PWD" >/dev/null 2>&1 || true; fi')
        lines.append('if command -v s6-svc >/dev/null 2>&1; then s6-svc -d "$PWD" >/dev/null 2>&1 || true; fi')
    lines.append("exit 0")
    lines.append("")
    return "\n".join(lines)


def render_reload_script(spec: ServiceSpec, *, target: str, digest: str) -> str:
    lines = ["#!/bin/sh", *marker(spec, target, digest), "", "set -u"]
    if needs_user_helper(spec):
        lines.extend(render_user_helper(spec))
    for command in spec.reload:
        lines.append(command_invocation(spec, command, exec_it=False) + " || exit $?")
    lines.append("exit 0")
    lines.append("")
    return "\n".join(lines)


def is_sighup_reload(spec: ServiceSpec) -> bool:
    if len(spec.reload) != 1:
        return False
    command = spec.reload[0]
    binary = command.executable.rsplit("/", 1)[-1]
    if binary != "kill":
        return False
    args = [part for part in command.argv[1:] if part not in {"$MAINPID", "$$", "--"}]
    joined = " ".join(args).upper().replace("SIG", "")
    return joined in {"-HUP", "-S HUP", "-s HUP", "-1"}


def args_are_safe(spec: ServiceSpec) -> bool:
    if len(spec.commands) != 1:
        return False
    command = spec.commands[0]
    if command.ignore_failure or command.privileged or (command.argv and command.argv[0] != command.executable):
        return False
    return all(token_safe(part) for part in command.argv)


def scheme_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dinit_quote(token: str) -> str:
    if token_safe(token):
        return token
    escaped = token.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def dinit_command(argv: list[str]) -> str:
    return " ".join(dinit_quote(part) for part in argv)
