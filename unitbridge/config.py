"""Runtime configuration. The default never writes into a live systemd host."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json

from unitbridge.detect import Detection, detect
from unitbridge.model import ALL_TARGETS


DEFAULT_DENY = [
    "systemd-*",
    "dbus.service",
    "dbus-*.service",
    "getty*.service",
    "autovt@*.service",
    "serial-getty@*.service",
    "container-getty@*.service",
    "user@*.service",
    "user-*.service",
    "unitbridge.service",
    "*.mount",
    "*.socket",
    "*.target",
    "*.timer",
    "*.path",
    "*.scope",
    "*.slice",
]

SYSTEM_WATCH = [
    "/etc/systemd/system",
    "/run/systemd/system",
    "/usr/lib/systemd/system",
    "/lib/systemd/system",
]


@dataclass
class Config:
    root: Path
    watch: list[Path]
    enable_dirs: list[Path]
    targets: list[str] = field(default_factory=lambda: list(ALL_TARGETS))
    state_path: Path = Path("var/unitbridge/state.json")
    deny: list[str] = field(default_factory=lambda: list(DEFAULT_DENY))
    allow: list[str] = field(default_factory=list)
    poll_seconds: float = 1.0
    manage_live: bool = False
    sandbox_write: bool = False
    native: str | None = None
    seed_examples: bool = False
    install_self_on_start: bool = False

    def layout_native(self) -> str | None:
        if self.native in {"openrc", "sysv"}:
            return self.native
        return None


def sandbox_config(base: Path | None = None) -> Config:
    home = (base or Path.cwd() / "var" / "unitbridge").resolve()
    root = home / "root"
    watch = home / "watch"
    return Config(
        root=root,
        watch=[watch],
        enable_dirs=[watch],
        state_path=home / "state.json",
        sandbox_write=True,
        seed_examples=True,
        install_self_on_start=True,
        native=None,
    )


def system_config(detection: Detection, *, force: bool) -> Config:
    if detection.native is None and not force:
        raise SystemExit(
            "1 号进程不是 OpenRC、runit、s6、dinit、Shepherd、finit 或 SysVinit。"
            "直接写进系统目录会和 systemd 的 SysV 兼容层缠在一起。"
            "先用沙箱看结果，确认后加 --force-live-paths。"
        )
    native = detection.native if detection.native in {"openrc", "sysv"} else None
    watch = [Path(item) for item in SYSTEM_WATCH]
    return Config(
        root=Path("/"),
        watch=watch,
        enable_dirs=watch,
        targets=list(ALL_TARGETS),
        state_path=Path("/var/lib/unitbridge/state.json"),
        manage_live=False,
        sandbox_write=False,
        native=native,
        seed_examples=False,
        install_self_on_start=True,
    )


def load_config(path: Path | None, *, system: bool = False, force: bool = False) -> Config:
    detection = detect()
    if path is None:
        default_file = Path.cwd() / "unitbridge.json"
        if default_file.exists():
            path = default_file
        elif system or force:
            return system_config(detection, force=force or detection.native is not None and system)
        else:
            return sandbox_config()
    data = json.loads(path.read_text(encoding="utf-8"))
    base = path.parent
    root = Path(data.get("root") or "/")
    if not root.is_absolute():
        root = (base / root).resolve()
    watch = [_resolve(item, base) for item in data.get("watch") or []]
    enable = [_resolve(item, base) for item in data.get("enable_dirs") or watch]
    targets = list(data.get("targets") or ALL_TARGETS)
    unknown = [item for item in targets if item not in ALL_TARGETS]
    if unknown:
        raise SystemExit(f"配置里有未知 init：{', '.join(unknown)}")
    state = Path(data.get("state") or "state.json")
    if not state.is_absolute():
        state = (base / state).resolve()
    native = data.get("native")
    if system and detection.native in {"openrc", "sysv"}:
        native = detection.native
    if root.resolve() == Path("/") and detection.native is None and not force and not data.get("force_live_paths"):
        raise SystemExit(
            "配置要把文件写到 /，但这台机器的 1 号进程不是这些 init 之一。"
            "去掉 root，或显式加上 --force-live-paths。"
        )
    return Config(
        root=root,
        watch=watch,
        enable_dirs=enable,
        targets=targets,
        state_path=state,
        deny=list(data.get("deny") or DEFAULT_DENY),
        allow=list(data.get("allow") or []),
        poll_seconds=float(data.get("poll_seconds") or 1),
        manage_live=bool(data.get("manage_live")),
        sandbox_write=bool(data.get("sandbox_write")),
        native=native if native in {"openrc", "sysv", None} else None,
        seed_examples=bool(data.get("seed_examples")),
        install_self_on_start=bool(data.get("install_self_on_start", True)),
    )


def _resolve(value: str, base: Path) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def production_document(native: str | None, targets: list[str]) -> dict:
    """Config installed onto the target machine, not the sandbox process."""

    return {
        "generator": "unitbridge",
        "root": "/",
        "watch": SYSTEM_WATCH,
        "enable_dirs": SYSTEM_WATCH,
        "targets": targets,
        "state": "/var/lib/unitbridge/state.json",
        "native": native,
        "manage_live": False,
        "sandbox_write": False,
        "poll_seconds": 2,
        "deny": DEFAULT_DENY,
    }
