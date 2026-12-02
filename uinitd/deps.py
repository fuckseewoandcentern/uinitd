"""Map systemd ordering onto facilities that actually exist on each init."""

from __future__ import annotations

from dataclasses import dataclass, field

from uinitd.i18n import t
from uinitd.model import ServiceSpec


NET_HARD = {"network-online.target", "systemd-networkd-wait-online.service"}
NET_SOFT = {"network.target", "NetworkManager.service", "systemd-networkd.service", "network.service"}
LOCAL_FS = {"local-fs.target", "local-fs-pre.target"}
REMOTE_FS = {"remote-fs.target", "remote-fs-pre.target", "nfs-client.target"}
LOGGER = {"syslog.target", "systemd-journald.service", "rsyslog.service", "syslog.socket", "syslog.service"}
IGNORED = {
    "sysinit.target",
    "basic.target",
    "multi-user.target",
    "graphical.target",
    "default.target",
    "sockets.target",
    "timers.target",
    "paths.target",
    "slices.target",
    "swap.target",
    "getty.target",
    "nss-lookup.target",
    "time-sync.target",
    "time-set.target",
    "shutdown.target",
    "umount.target",
    "bluetooth.target",
    "sound.target",
    "printer.target",
    "remote-cryptsetup.target",
    "cryptsetup.target",
    "systemd-tmpfiles-setup.service",
    "systemd-journald.socket",
}


@dataclass
class DepPlan:
    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)
    before: list[str] = field(default_factory=list)
    facilities: set[str] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)


def _unit_key(name: str) -> str:
    if name.endswith((".target", ".socket", ".mount", ".timer", ".path", ".slice", ".scope")):
        return name
    if not name.endswith(".service"):
        return name + ".service"
    return name


def plan_dependencies(spec: ServiceSpec, names: dict[str, str]) -> DepPlan:
    plan = DepPlan()
    seen_hard: set[str] = set()
    seen_soft: set[str] = set()

    def facility(raw: str) -> str | None:
        if raw in NET_HARD:
            return "net-online"
        if raw in NET_SOFT:
            return "net"
        if raw in LOCAL_FS:
            return "local-fs"
        if raw in REMOTE_FS:
            return "remote-fs"
        if raw in LOGGER:
            return "logger"
        if raw in IGNORED:
            return "ignore"
        return None

    def consider(raw_names: list[str], kind: str) -> None:
        for raw in raw_names:
            if raw == spec.unit_id:
                continue
            fac = facility(raw)
            if fac == "ignore":
                continue
            if fac:
                plan.facilities.add(fac)
                continue
            key = _unit_key(raw)
            service = names.get(key)
            if not service or service == spec.service_name:
                plan.notes.append(t("dep_not_converted", name=raw))
                continue
            if kind == "hard":
                if service not in seen_hard:
                    seen_hard.add(service)
                    plan.hard.append(service)
            elif kind == "before":
                if service not in plan.before:
                    plan.before.append(service)
            else:
                if service not in seen_soft and service not in seen_hard:
                    seen_soft.add(service)
                    plan.soft.append(service)

    consider(spec.requires + spec.requisite + spec.binds_to, "hard")
    consider(spec.wants + spec.after, "soft")
    consider(spec.before, "before")
    return plan


def sysv_facilities(plan: DepPlan) -> list[str]:
    items: list[str] = []
    if "local-fs" in plan.facilities:
        items.append("$local_fs")
    if "remote-fs" in plan.facilities:
        items.append("$remote_fs")
    if "net" in plan.facilities or "net-online" in plan.facilities:
        items.append("$network")
    if "logger" in plan.facilities:
        items.append("$syslog")
    if not items:
        items.append("$remote_fs")
    return items


def openrc_need(plan: DepPlan) -> list[str]:
    needs: list[str] = []
    if "local-fs" in plan.facilities:
        needs.append("localmount")
    if "remote-fs" in plan.facilities:
        needs.append("netmount")
    if "net-online" in plan.facilities or "net" in plan.facilities:
        needs.append("net")
    needs.extend(plan.hard)
    return _unique(needs)


def openrc_after(plan: DepPlan) -> list[str]:
    items: list[str] = []
    if "logger" in plan.facilities:
        items.append("logger")
    items.extend(plan.soft)
    return [item for item in _unique(items) if item not in set(openrc_need(plan))]


def finit_condition(plan: DepPlan) -> str | None:
    if "net-online" in plan.facilities or "net" in plan.facilities:
        return "<net/route/default>"
    if plan.hard:
        return f"<service/{plan.hard[0]}/ready>"
    return None


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            output.append(item)
    return output
