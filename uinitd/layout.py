"""Relative paths for every init, under a staging root."""

from __future__ import annotations

from dataclasses import dataclass

from uinitd.i18n import t
from uinitd.model import ALL_TARGETS


@dataclass(frozen=True)
class TargetLayout:
    target: str

    def files_are_isolated(self) -> bool:
        return False


@dataclass(frozen=True)
class Layout:
    """Where each init's files go. OpenRC and SysVinit share /etc/init.d, so
    they are separated whenever both are generated together.
    """

    targets: tuple[str, ...]
    native: str | None = None

    def __post_init__(self) -> None:
        unknown = [item for item in self.targets if item not in ALL_TARGETS]
        if unknown:
            raise ValueError(t("unknown_init", names=", ".join(unknown)))

    @property
    def both_sysv_family(self) -> bool:
        return "openrc" in self.targets and "sysv" in self.targets

    def openrc_base(self) -> str:
        if self.native == "openrc":
            return "etc"
        if self.both_sysv_family or self.native == "sysv":
            return "etc/openrc"
        return "etc"

    def sysv_base(self) -> str:
        if self.native == "sysv":
            return "etc"
        if self.both_sysv_family or self.native == "openrc":
            return "etc/sysv"
        return "etc"

    def openrc_script(self, name: str) -> str:
        return f"{self.openrc_base()}/init.d/{name}"

    def openrc_enable(self, name: str) -> tuple[str, str]:
        return (f"{self.openrc_base()}/runlevels/default/{name}", f"../../init.d/{name}")

    def sysv_script(self, name: str) -> str:
        return f"{self.sysv_base()}/init.d/{name}"

    def sysv_enables(self, name: str, start_levels: tuple[int, ...]) -> list[tuple[str, str]]:
        links = [(f"{self.sysv_base()}/rc{level}.d/S20{name}", f"../init.d/{name}") for level in start_levels]
        for level in (0, 1, 6):
            if level not in start_levels:
                links.append((f"{self.sysv_base()}/rc{level}.d/K20{name}", f"../init.d/{name}"))
        return links

    def runit_dir(self, name: str) -> str:
        return f"etc/sv/{name}"

    def runit_enable(self, name: str) -> tuple[str, str]:
        return (f"var/service/{name}", f"../../etc/sv/{name}")

    def s6_dir(self, name: str) -> str:
        return f"etc/s6/sv/{name}"

    def s6_enable(self, name: str) -> tuple[str, str]:
        return (f"service/{name}", f"../etc/s6/sv/{name}")

    def s6rc_dir(self, name: str) -> str:
        return f"etc/s6-rc/source/{name}"

    def s6rc_bundle_entry(self, name: str) -> str:
        return f"etc/s6-rc/source/default/contents.d/{name}"

    def dinit_service(self, name: str) -> str:
        return f"etc/dinit.d/{name}"

    def dinit_enable(self, name: str) -> tuple[str, str]:
        return (f"etc/dinit.d/boot.d/{name}", f"../{name}")

    def shepherd_file(self, name: str) -> str:
        return f"etc/shepherd.d/{name}.scm"

    def finit_available(self, name: str) -> str:
        return f"etc/finit.d/available/{name}.conf"

    def finit_enable(self, name: str) -> tuple[str, str]:
        return (f"etc/finit.d/enabled/{name}.conf", f"../available/{name}.conf")


LOG_DIR = "var/log/uinitd"
SHEPHERD_LOADER = "etc/shepherd.d/uinitd-load.scm"
S6RC_BUNDLE_TYPE = "etc/s6-rc/source/default/type"
S6RC_BUNDLE_MARK = "etc/s6-rc/source/default/.uinitd"
SELF_WRAPPER = "usr/lib/uinitd/run-daemon"
SELF_CONFIG = "etc/uinitd/config.json"
BUNDLE_ID = "s6-rc-bundle"
LOADER_ID = "uinitd-load"
