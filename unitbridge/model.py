"""Shared types for a parsed systemd service."""

from __future__ import annotations

from dataclasses import dataclass, field
import re


ALL_TARGETS = (
    "openrc",
    "runit",
    "sysv",
    "s6",
    "s6-rc",
    "dinit",
    "shepherd",
    "finit",
)

TARGET_LABELS = {
    "openrc": "OpenRC",
    "runit": "runit",
    "sysv": "SysVinit",
    "s6": "s6",
    "s6-rc": "s6-rc",
    "dinit": "dinit",
    "shepherd": "GNU Shepherd",
    "finit": "finit",
}

SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_./:=,+@-]+$")
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DURATION = re.compile(
    r"^\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>us|usec|ms|msec|s|sec|m|min|h|hr|d|day|w|week)?s?\s*$",
    re.IGNORECASE,
)
_UNIT_SECONDS = {
    None: 1.0,
    "": 1.0,
    "s": 1.0,
    "sec": 1.0,
    "ms": 0.001,
    "msec": 0.001,
    "us": 0.000001,
    "usec": 0.000001,
    "m": 60.0,
    "min": 60.0,
    "h": 3600.0,
    "hr": 3600.0,
    "d": 86400.0,
    "day": 86400.0,
    "w": 604800.0,
    "week": 604800.0,
}


@dataclass
class Command:
    """One Exec* line after quoting and prefix parsing."""

    executable: str
    argv: list[str]
    ignore_failure: bool = False
    privileged: bool = False
    raw: str = ""

    @property
    def display(self) -> str:
        return " ".join(self.argv) if self.argv else self.executable


@dataclass
class ServiceSpec:
    unit_id: str
    source: str
    description: str = ""
    documentation: list[str] = field(default_factory=list)
    after: list[str] = field(default_factory=list)
    before: list[str] = field(default_factory=list)
    requires: list[str] = field(default_factory=list)
    wants: list[str] = field(default_factory=list)
    requisite: list[str] = field(default_factory=list)
    binds_to: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    service_type: str = "simple"
    commands: list[Command] = field(default_factory=list)
    pre: list[Command] = field(default_factory=list)
    post: list[Command] = field(default_factory=list)
    stop: list[Command] = field(default_factory=list)
    stop_post: list[Command] = field(default_factory=list)
    reload: list[Command] = field(default_factory=list)
    conditions: list[Command] = field(default_factory=list)
    restart: str = "no"
    restart_sec: float | None = None
    pid_file: str | None = None
    user: str | None = None
    group: str | None = None
    dynamic_user: bool = False
    working_directory: str | None = None
    working_directory_optional: bool = False
    environment: list[tuple[str, str]] = field(default_factory=list)
    environment_files: list[tuple[str, bool]] = field(default_factory=list)
    remain_after_exit: bool = False
    timeout_start: float | None = None
    timeout_stop: float | None = None
    nice: int | None = None
    limit_nofile: str | None = None
    oom_score_adjust: int | None = None
    kill_signal: str = "TERM"
    umask: str | None = None
    syslog_identifier: str | None = None
    standard_output: str | None = None
    standard_error: str | None = None
    runtime_dirs: list[str] = field(default_factory=list)
    state_dirs: list[str] = field(default_factory=list)
    cache_dirs: list[str] = field(default_factory=list)
    log_dirs: list[str] = field(default_factory=list)
    wanted_by: list[str] = field(default_factory=list)
    required_by: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    service_name: str = ""
    enabled: bool = False

    @property
    def oneshot(self) -> bool:
        return self.service_type == "oneshot"


@dataclass(frozen=True)
class Artifact:
    """One file written under the staging root. Paths are relative, POSIX."""

    path: str
    content: str | None = None
    executable: bool = False
    link_target: str | None = None
    markerless: bool = False
    target: str = ""

    @property
    def is_link(self) -> bool:
        return self.link_target is not None


def parse_duration(value: str | None) -> float | None:
    """Return seconds. None means unlimited or unset."""

    if value is None:
        return None
    text = value.strip().lower()
    if text == "" or text in {"infinity", "none", "unset"}:
        return None
    match = _DURATION.match(text)
    if not match:
        return None
    number = float(match.group("num"))
    unit = (match.group("unit") or "").lower()
    return number * _UNIT_SECONDS.get(unit, 1.0)


def parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "yes", "true", "on"}


def signal_name(value: str | None, default: str = "TERM") -> str:
    if not value:
        return default
    text = value.strip().upper()
    if text.startswith("SIG"):
        text = text[3:]
    aliases = {"15": "TERM", "9": "KILL", "1": "HUP", "2": "INT", "3": "QUIT"}
    return aliases.get(text, text or default)


def service_name_of(unit_id: str) -> str:
    base = unit_id[: -len(".service")] if unit_id.endswith(".service") else unit_id
    cleaned = []
    for char in base:
        if char.isascii() and (char.isalnum() or char in "-_"):
            cleaned.append(char)
        else:
            cleaned.append("-")
    name = re.sub(r"-{2,}", "-", "".join(cleaned)).strip("-_")
    if not name:
        name = "service"
    if name[0].isdigit():
        name = f"svc-{name}"
    return name[:80]


def allocate_names(unit_ids: list[str], reserved: set[str] | None = None) -> dict[str, str]:
    """Stable, unique init service names. Hyphens stay; @ and other punctuation fold."""

    import hashlib

    taken: dict[str, str] = {}
    reserved = set(reserved or ())
    assigned: dict[str, str] = {}
    for unit_id in sorted(unit_ids):
        base = service_name_of(unit_id)
        name = base
        if name in reserved or (name in taken and taken[name] != unit_id):
            digest = hashlib.sha256(unit_id.encode()).hexdigest()[:6]
            name = f"{base}-{digest}"
        taken[name] = unit_id
        assigned[unit_id] = name
    return assigned


def token_safe(value: str) -> bool:
    return bool(value) and bool(SAFE_TOKEN.fullmatch(value))


def one_line(value: str, limit: int = 240) -> str:
    text = " ".join(value.replace("\r", " ").replace("\n", " ").split())
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text
