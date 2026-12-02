"""Parse the subset of systemd unit files Unitbridge can translate."""

from __future__ import annotations

from pathlib import Path
import re
import socket

from unitbridge.model import (
    IDENT,
    Command,
    ServiceSpec,
    parse_bool,
    parse_duration,
    signal_name,
)


SANDBOX_KEYS = {
    "ProtectSystem",
    "ProtectHome",
    "ProtectHostname",
    "ProtectClock",
    "ProtectKernelTunables",
    "ProtectKernelModules",
    "ProtectKernelLogs",
    "ProtectControlGroups",
    "ProtectProc",
    "PrivateTmp",
    "PrivateDevices",
    "PrivateNetwork",
    "PrivateUsers",
    "PrivateIPC",
    "PrivateMounts",
    "NoNewPrivileges",
    "CapabilityBoundingSet",
    "AmbientCapabilities",
    "SecureBits",
    "SystemCallFilter",
    "SystemCallArchitectures",
    "SystemCallErrorNumber",
    "RestrictNamespaces",
    "RestrictAddressFamilies",
    "RestrictRealtime",
    "RestrictSUIDSGID",
    "LockPersonality",
    "MemoryDenyWriteExecute",
    "ProcSubset",
    "IPAddressAllow",
    "IPAddressDeny",
    "ReadWritePaths",
    "ReadOnlyPaths",
    "InaccessiblePaths",
    "BindPaths",
    "BindReadOnlyPaths",
    "TemporaryFileSystem",
    "MountFlags",
    "DeviceAllow",
    "DevicePolicy",
    "RemoveIPC",
    "RootDirectory",
    "RootImage",
    "RootHash",
    "RootVerity",
    "MountAPIVFS",
    "MemoryMax",
    "MemoryHigh",
    "MemoryLow",
    "CPUQuota",
    "CPUQuotaPeriodSec",
    "CPUWeight",
    "IOWeight",
    "IOSchedulingClass",
    "TasksMax",
    "Delegate",
    "Slice",
    "CoredumpFilter",
    "SupplementaryGroups",
}

QUIET_KEYS = {
    "Documentation",
    "DefaultDependencies",
    "IgnoreSIGPIPE",
    "SendSIGKILL",
    "GuessMainPID",
    "NotifyAccess",
    "SuccessExitStatus",
    "RestartPreventExitStatus",
    "TimeoutAbortSec",
    "FinalKillSignal",
    "WatchdogSignal",
    "SyslogLevel",
    "SyslogLevelPrefix",
    "LogLevelMax",
    "LogRateLimitIntervalSec",
    "LogRateLimitBurst",
    "StartLimitBurst",
    "StartLimitIntervalSec",
    "StartLimitAction",
    "FailureAction",
    "SuccessAction",
    "RebootArgument",
    "SourcePath",
    "JobTimeoutSec",
    "JobRunningTimeoutSec",
    "CollectMode",
    "RefuseManualStart",
    "RefuseManualStop",
    "AllowIsolate",
    "IgnoreOnIsolate",
    "OnFailureJobMode",
    "SELinuxContext",
    "SmackProcessLabel",
    "AppArmorProfile",
    "LimitCPU",
    "LimitFSIZE",
    "LimitDATA",
    "LimitSTACK",
    "LimitCORE",
    "LimitRSS",
    "LimitAS",
    "LimitNPROC",
    "LimitMEMLOCK",
    "LimitLOCKS",
    "LimitSIGPENDING",
    "LimitMSGQUEUE",
    "LimitNICE",
    "LimitRTPRIO",
    "LimitRTTIME",
}

HANDLED_KEYS = {
    "Description",
    "Documentation",
    "After",
    "Before",
    "Requires",
    "Wants",
    "Requisite",
    "BindsTo",
    "Conflicts",
    "OnFailure",
    "PartOf",
    "WantedBy",
    "RequiredBy",
    "Alias",
    "Also",
    "Type",
    "ExecStart",
    "ExecStartPre",
    "ExecStartPost",
    "ExecStop",
    "ExecStopPost",
    "ExecReload",
    "ExecCondition",
    "Restart",
    "RestartSec",
    "PIDFile",
    "User",
    "Group",
    "DynamicUser",
    "WorkingDirectory",
    "Environment",
    "EnvironmentFile",
    "RemainAfterExit",
    "TimeoutStartSec",
    "TimeoutStopSec",
    "Nice",
    "LimitNOFILE",
    "OOMScoreAdjust",
    "KillSignal",
    "KillMode",
    "UMask",
    "SyslogIdentifier",
    "StandardOutput",
    "StandardError",
    "RuntimeDirectory",
    "StateDirectory",
    "CacheDirectory",
    "LogsDirectory",
    "ConfigurationDirectory",
    "BusName",
    "WatchdogSec",
    "PIDFile",
}

LIST_SPLIT = {
    "After",
    "Before",
    "Requires",
    "Wants",
    "Requisite",
    "BindsTo",
    "Conflicts",
    "OnFailure",
    "PartOf",
    "WantedBy",
    "RequiredBy",
    "Alias",
    "Also",
    "Documentation",
    "RuntimeDirectory",
    "StateDirectory",
    "CacheDirectory",
    "LogsDirectory",
    "ConfigurationDirectory",
}

RAW_LIST = {
    "Environment",
    "EnvironmentFile",
    "ExecStart",
    "ExecStartPre",
    "ExecStartPost",
    "ExecStop",
    "ExecStopPost",
    "ExecReload",
    "ExecCondition",
}

_SPECIFIER = re.compile(r"%([%a-zA-Z])")
_PREFIXES = set("-@+!:")


def read_unit(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8", "replace")


def join_continuations(text: str) -> list[str]:
    logical: list[str] = []
    pending: list[str] = []
    for line in text.splitlines():
        backslashes = 0
        probe = line
        while probe.endswith("\\"):
            backslashes += 1
            probe = probe[:-1]
        if backslashes % 2 == 1:
            pending.append(line[:-1])
            continue
        pending.append(line)
        logical.append("".join(pending))
        pending = []
    if pending:
        logical.append("".join(pending))
    return logical


def parse_sections(text: str) -> tuple[dict[str, list[tuple[str, str]]], list[str]]:
    sections: dict[str, list[tuple[str, str]]] = {}
    warnings: list[str] = []
    current: str | None = None
    for line in join_continuations(text):
        stripped = line.strip()
        if not stripped or stripped[0] in "#;":
            continue
        header = re.match(r"^\[([^\[\]]+)\]\s*(?:[#;].*)?$", stripped)
        if header:
            current = header.group(1).strip()
            sections.setdefault(current, [])
            continue
        if current is None:
            warnings.append(f"节外的行被忽略：{stripped[:80]}")
            continue
        if "=" not in stripped:
            warnings.append(f"无法解析的行：{stripped[:80]}")
            continue
        key, value = stripped.split("=", 1)
        sections[current].append((key.strip(), value.strip()))
    return sections, warnings


def values_of(items: list[tuple[str, str]], key: str, mode: str) -> list[str]:
    found: list[str] = []
    for item_key, value in items:
        if item_key != key:
            continue
        if value == "":
            found = []
            continue
        if mode == "split":
            found.extend(value.split())
        elif mode == "raw":
            found.append(value)
        else:
            found = [value]
    return found


def last_of(items: list[tuple[str, str]], key: str) -> str | None:
    found = values_of(items, key, "scalar")
    return found[-1] if found else None


class SpecContext:
    def __init__(self, unit_id: str, warnings: list[str]) -> None:
        name = unit_id[: -len(".service")] if unit_id.endswith(".service") else unit_id
        self.unit_id = unit_id
        self.warnings = warnings
        self._warned: set[str] = set()
        if "@" in name:
            self.prefix, self.instance = name.split("@", 1)
        else:
            self.prefix, self.instance = name, ""
        self.hostname = socket.gethostname() or "localhost"
        self.machine_id = _read_small("/etc/machine-id")
        self.boot_id = _read_small("/proc/sys/kernel/random/boot_id")

    def apply(self, text: str) -> str:
        def repl(match: re.Match[str]) -> str:
            return self._one(match.group(1))

        return _SPECIFIER.sub(repl, text)

    def _one(self, code: str) -> str:
        instance = self.instance
        unescaped = unescape_instance(instance) if instance else ""
        prefix_unescaped = unescape_instance(self.prefix)
        table = {
            "%": "%",
            "i": instance,
            "I": unescaped,
            "p": self.prefix,
            "P": prefix_unescaped,
            "n": self.unit_id,
            "N": unescape_instance(self.unit_id[: -len(".service")])
            if self.unit_id.endswith(".service")
            else unescape_instance(self.unit_id),
            "f": ("/" + unescaped.lstrip("/")) if unescaped else "",
            "H": self.hostname,
            "h": "/root",
            "u": "root",
            "g": "root",
            "t": "/run",
            "S": "/var/lib",
            "C": "/var/cache",
            "L": "/var/log",
            "E": "/etc",
            "s": "/bin/sh",
            "m": self.machine_id,
            "b": self.boot_id,
        }
        if code in {"u", "h", "g"} and code not in self._warned:
            self._warned.add(code)
            self.warnings.append("说明符 %u、%h、%g 按系统实例解释（root / /root）")
        if code in table:
            return table[code]
        if code not in self._warned:
            self._warned.add(code)
            self.warnings.append(f"说明符 %{code} 没有展开")
        return "%" + code


def unescape_instance(value: str) -> str:
    output: list[str] = []
    index = 0
    while index < len(value):
        if value.startswith("\\x", index) and index + 3 < len(value):
            try:
                output.append(chr(int(value[index + 2 : index + 4], 16)))
                index += 4
                continue
            except ValueError:
                pass
        if value[index] == "-":
            output.append("/")
        else:
            output.append(value[index])
        index += 1
    return "".join(output)


def _read_small(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def tokenize(value: str) -> list[str]:
    words: list[str] = []
    index = 0
    length = len(value)
    while index < length:
        while index < length and value[index].isspace():
            index += 1
        if index >= length:
            break
        buffer: list[str] = []
        while index < length and not value[index].isspace():
            char = value[index]
            if char == "\\" and index + 1 < length:
                buffer.append(value[index + 1])
                index += 2
                continue
            if char in "\"'":
                quote = char
                index += 1
                while index < length and value[index] != quote:
                    if value[index] == "\\" and quote == '"' and index + 1 < length:
                        buffer.append(value[index + 1])
                        index += 2
                        continue
                    buffer.append(value[index])
                    index += 1
                if index < length and value[index] == quote:
                    index += 1
                continue
            buffer.append(char)
            index += 1
        words.append("".join(buffer))
    return words


def parse_command(value: str, warnings: list[str]) -> Command | None:
    words = tokenize(value)
    if not words:
        return None
    flags, executable = _peel_prefixes(words[0])
    if not executable:
        warnings.append(f"空的命令被忽略：{value[:80]}")
        return None
    rest = words[1:]
    if flags["argv0"]:
        if not rest:
            warnings.append(f"@ 前缀缺少 argv0：{value[:80]}")
            argv = [executable]
        else:
            argv = rest
    else:
        argv = [executable, *rest]
    privileged = flags["privileged"] or flags["bang"] == 1
    if flags["bang"]:
        warnings.append("命令前缀 ! / !! 只做了近似：单个 ! 按 root 执行")
    if flags["colon"]:
        warnings.append("命令前缀 : 没有额外效果")
    return Command(
        executable=executable,
        argv=argv,
        ignore_failure=flags["ignore"],
        privileged=privileged,
        raw=value,
    )


def _peel_prefixes(token: str) -> tuple[dict[str, int | bool], str]:
    flags: dict[str, int | bool] = {
        "ignore": False,
        "privileged": False,
        "argv0": False,
        "bang": 0,
        "colon": False,
    }
    index = 0
    while index < len(token) and token[index] in _PREFIXES:
        char = token[index]
        if char == "-":
            flags["ignore"] = True
        elif char == "+":
            flags["privileged"] = True
        elif char == "@":
            flags["argv0"] = True
        elif char == "!":
            flags["bang"] = int(flags["bang"]) + 1
        elif char == ":":
            flags["colon"] = True
        index += 1
    return flags, token[index:]


def parse_environment(lines: list[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for line in lines:
        for word in tokenize(line):
            if "=" not in word:
                continue
            key, value = word.split("=", 1)
            if IDENT.fullmatch(key):
                pairs.append((key, value))
    return pairs


def parse_environment_files(lines: list[str]) -> list[tuple[str, bool]]:
    files: list[tuple[str, bool]] = []
    for line in lines:
        for word in line.split():
            optional = word.startswith("-")
            path = word[1:] if optional else word
            if path:
                files.append((path, optional))
    return files


def _dirs(entries: list[str], root: str) -> list[str]:
    paths: list[str] = []
    for entry in entries:
        if entry.startswith("/"):
            paths.append(entry)
        else:
            paths.append(f"{root.rstrip('/')}/{entry}")
    return paths


def normalize_restart(value: str | None, warnings: list[str]) -> str:
    if value is None or value.strip() == "":
        return "no"
    text = value.strip().lower()
    if text in {"no", "false", "0", "off"}:
        return "no"
    if text in {"always", "yes", "true", "on"}:
        return "always"
    if text in {"on-failure", "on-abnormal", "on-watchdog", "on-abort"}:
        return "on-failure"
    warnings.append(f"Restart={value} 按 on-failure 处理")
    return "on-failure"


def normalize_type(value: str | None, has_bus: bool, warnings: list[str]) -> str:
    if value is None or value.strip() == "":
        return "dbus" if has_bus else "simple"
    text = value.strip().lower()
    if text in {"simple", "exec", "forking", "oneshot", "notify", "dbus", "idle"}:
        return text
    warnings.append(f"Type={value} 不认识，按 simple 处理")
    return "simple"


def parse_unit(text: str, unit_id: str, source: str) -> ServiceSpec:
    sections, warnings = parse_sections(text)
    for name in sections:
        if name not in {"Unit", "Service", "Install"}:
            warnings.append(f"节 [{name}] 不会翻译")
    context = SpecContext(unit_id, warnings)
    unit = sections.get("Unit", [])
    service = sections.get("Service", [])
    install = sections.get("Install", [])

    def expand_list(items: list[tuple[str, str]], key: str) -> list[str]:
        return [context.apply(item) for item in values_of(items, key, "split")]

    def expand_optional_path(raw: str | None) -> tuple[str | None, bool]:
        if raw is None or raw == "":
            return None, False
        optional = raw.startswith("-")
        path = context.apply(raw[1:] if optional else raw)
        return path, optional

    description = context.apply(last_of(unit, "Description") or "")
    bus_name = last_of(service, "BusName")
    service_type = normalize_type(last_of(service, "Type"), bool(bus_name), warnings)
    if service_type == "dbus":
        warnings.append("Type=dbus 只按普通进程翻译，不会接管总线名")
    if service_type == "notify":
        warnings.append("Type=notify 只有 finit 能接 sd_notify，其余 init 按前台进程监督")
    if service_type == "idle":
        warnings.append("Type=idle 按 simple 处理")
    if service_type == "forking":
        warnings.append("Type=forking 在 runit、s6、Shepherd 下不可靠，优先改成前台运行")

    def commands(key: str) -> list[Command]:
        parsed: list[Command] = []
        for raw in values_of(service, key, "raw"):
            command = parse_command(context.apply(raw), warnings)
            if command:
                parsed.append(command)
        return parsed

    working, working_optional = expand_optional_path(last_of(service, "WorkingDirectory"))
    user = last_of(service, "User")
    group = last_of(service, "Group")
    dynamic_user = parse_bool(last_of(service, "DynamicUser"))
    if dynamic_user:
        warnings.append("DynamicUser 不会创建临时账号，User= 以外的动态用户被忽略")
        if not user:
            user = None
    if user:
        user = context.apply(user)
    if group:
        group = context.apply(group)

    environment = [
        (key, context.apply(value))
        for key, value in parse_environment(values_of(service, "Environment", "raw"))
    ]
    environment_files = [
        (context.apply(path), optional)
        for path, optional in parse_environment_files(values_of(service, "EnvironmentFile", "raw"))
    ]

    kill_mode = last_of(service, "KillMode")
    if kill_mode and kill_mode.strip().lower() not in {"control-group", "mixed", "process"}:
        warnings.append(f"KillMode={kill_mode} 不会翻译")

    if last_of(service, "WatchdogSec"):
        warnings.append("WatchdogSec 没有对应的看门狗，已忽略")

    nice_raw = last_of(service, "Nice")
    nice = int(nice_raw) if nice_raw and nice_raw.lstrip("-").isdigit() else None
    if nice_raw and nice is None:
        warnings.append(f"Nice={nice_raw} 无法解析")

    oom_raw = last_of(service, "OOMScoreAdjust")
    oom = int(oom_raw) if oom_raw and oom_raw.lstrip("-").isdigit() else None

    spec = ServiceSpec(
        unit_id=unit_id,
        source=source,
        description=description,
        documentation=expand_list(unit, "Documentation"),
        after=expand_list(unit, "After"),
        before=expand_list(unit, "Before"),
        requires=expand_list(unit, "Requires"),
        wants=expand_list(unit, "Wants"),
        requisite=expand_list(unit, "Requisite"),
        binds_to=expand_list(unit, "BindsTo"),
        conflicts=expand_list(unit, "Conflicts"),
        service_type=service_type,
        commands=commands("ExecStart"),
        pre=commands("ExecStartPre"),
        post=commands("ExecStartPost"),
        stop=commands("ExecStop"),
        stop_post=commands("ExecStopPost"),
        reload=commands("ExecReload"),
        conditions=commands("ExecCondition"),
        restart=normalize_restart(last_of(service, "Restart"), warnings),
        restart_sec=parse_duration(last_of(service, "RestartSec")),
        pid_file=expand_optional_path(last_of(service, "PIDFile"))[0],
        user=user,
        group=group,
        dynamic_user=dynamic_user,
        working_directory=working,
        working_directory_optional=working_optional,
        environment=environment,
        environment_files=environment_files,
        remain_after_exit=parse_bool(last_of(service, "RemainAfterExit")),
        timeout_start=parse_duration(last_of(service, "TimeoutStartSec")),
        timeout_stop=parse_duration(last_of(service, "TimeoutStopSec")),
        nice=nice,
        limit_nofile=last_of(service, "LimitNOFILE"),
        oom_score_adjust=oom,
        kill_signal=signal_name(last_of(service, "KillSignal")),
        umask=last_of(service, "UMask"),
        syslog_identifier=last_of(service, "SyslogIdentifier"),
        standard_output=last_of(service, "StandardOutput"),
        standard_error=last_of(service, "StandardError"),
        runtime_dirs=_dirs(expand_list(service, "RuntimeDirectory"), "/run"),
        state_dirs=_dirs(expand_list(service, "StateDirectory"), "/var/lib"),
        cache_dirs=_dirs(expand_list(service, "CacheDirectory"), "/var/cache"),
        log_dirs=_dirs(expand_list(service, "LogsDirectory"), "/var/log"),
        wanted_by=expand_list(install, "WantedBy"),
        required_by=expand_list(install, "RequiredBy"),
        warnings=warnings,
    )
    if values_of(service, "ConfigurationDirectory", "split"):
        warnings.append("ConfigurationDirectory 不会自动创建")
    if spec.conflicts:
        warnings.append("Conflicts= 只写进注释，不会去停别的服务")
    if spec.conditions:
        warnings.append("ExecCondition 会在启动脚本里先跑，失败则放弃启动")

    seen: set[str] = set()
    condition_keys: list[str] = []
    sandbox_hits: list[str] = []
    unknown: list[str] = []
    for section in (unit, service, install):
        for key, _value in section:
            if key in seen:
                continue
            seen.add(key)
            if key in HANDLED_KEYS or key in QUIET_KEYS:
                continue
            if key.startswith("Condition") or key.startswith("Assert"):
                condition_keys.append(key)
                continue
            if key in SANDBOX_KEYS or key.startswith("Protect") or key.startswith("Restrict") or key.startswith("Private"):
                sandbox_hits.append(key)
                continue
            if key.startswith("X-"):
                continue
            unknown.append(key)
    if condition_keys:
        warnings.append("条件 " + "、".join(condition_keys) + " 不会翻译，服务会无条件启动")
    if sandbox_hits:
        warnings.append("沙箱与资源限制没有对应项：" + "、".join(sandbox_hits))
    if unknown:
        warnings.append("还有这些指令没有翻译：" + "、".join(unknown))
    if not spec.commands and not spec.pre:
        warnings.append("没有 ExecStart，不会生成服务")
    return spec


def is_template(unit_id: str) -> bool:
    return bool(re.search(r"@\.service$", unit_id))
