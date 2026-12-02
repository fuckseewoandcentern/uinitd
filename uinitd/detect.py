"""Identify which init is actually running as pid 1."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from uinitd.i18n import t


NATIVE = {
    "openrc-init": "openrc",
    "openrc": "openrc",
    "runit": "runit",
    "runsvdir": "runit",
    "s6-svscan": "s6",
    "s6-linux-init": "s6",
    "dinit": "dinit",
    "shepherd": "shepherd",
    "finit": "finit",
    "init": None,
}


@dataclass(frozen=True)
class Detection:
    pid1: str
    native: str | None
    detail: str


def detect(comm: str | None = None, cmdline: str | None = None) -> Detection:
    if comm is None:
        comm = _read("/proc/1/comm") or "unknown"
    if cmdline is None:
        cmdline = _read("/proc/1/cmdline").replace("\x00", " ")
    name = comm.strip() or "unknown"
    lowered = f"{name} {cmdline}".lower()
    if "systemd" in lowered:
        return Detection(name if name != "unknown" else "systemd", None, t("pid1_systemd"))
    if name in NATIVE and NATIVE[name]:
        native = NATIVE[name]
        if native == "s6" and Path("/run/s6-rc").exists():
            native = "s6-rc"
        return Detection(name, native, t("pid1_is", name=name))
    if Path("/run/openrc").is_dir() or Path("/sbin/openrc-run").exists() and "openrc" in lowered:
        return Detection(name, "openrc", t("detected_openrc"))
    if Path("/run/dinit.sock").exists() or Path("/run/dinit/control").exists():
        return Detection(name, "dinit", t("detected_dinit"))
    if Path("/etc/inittab").exists() and name == "init" and "systemd" not in lowered:
        return Detection("sysvinit", "sysv", t("pid1_sysv"))
    return Detection(name, None, t("pid1_unknown"))


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
