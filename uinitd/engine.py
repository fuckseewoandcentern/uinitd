"""Process-wide sync loop, event log, and sandbox helpers."""

from __future__ import annotations

from collections import deque
from pathlib import Path
import shutil
import threading
import time

from uinitd.config import Config
from uinitd.i18n import join, t
from uinitd.detect import Detection, detect
from uinitd.install import install_self, uninstall_self
from uinitd.reconcile import SyncResult, sync
from uinitd.state import Registry


EXAMPLES = Path(__file__).resolve().parent / "examples"


class Engine:
    def __init__(self, config: Config, detection: Detection | None = None) -> None:
        self.config = config
        self.detection = detection or detect()
        self.registry = Registry(config.state_path)
        self.lock = threading.RLock()
        self.events: deque[dict] = deque(maxlen=400)
        self.result: SyncResult | None = None
        self.generation = 0
        self.watching = False
        self.registry.load()

    def bootstrap(self) -> None:
        with self.lock:
            self.config.root.mkdir(parents=True, exist_ok=True)
            self.config.state_path.parent.mkdir(parents=True, exist_ok=True)
            if self.config.sandbox_write:
                for directory in self.config.watch:
                    directory.mkdir(parents=True, exist_ok=True)
            if self.config.seed_examples:
                seeded = self.restore_examples()
                if seeded:
                    self.note("info", t("seeded", names=join(seeded)))
            if self.config.install_self_on_start:
                summary = install_self(self.config, self.registry)
                if summary["written"]:
                    self.note("info", t("self_files_written", count=len(summary["written"])))
                if summary["conflicts"]:
                    self.note("conflict", t("self_conflicts", paths=join(summary["conflicts"])))
            self._sync(announce=True)

    def sync_once(self) -> SyncResult:
        with self.lock:
            return self._sync(announce=False)

    def restore_examples(self) -> list[str]:
        if not self.config.watch:
            return []
        destination = self.config.watch[0]
        destination.mkdir(parents=True, exist_ok=True)
        restored: list[str] = []
        if not EXAMPLES.is_dir():
            return restored
        for source in sorted(EXAMPLES.glob("*.service")):
            target = destination / source.name
            if target.exists():
                continue
            shutil.copyfile(source, target)
            restored.append(source.name)
        return restored

    def write_unit(self, name: str, content: str) -> None:
        if not self.config.sandbox_write:
            raise PermissionError(t("sandbox_write_only"))
        if not self.config.watch:
            raise PermissionError(t("no_watch_dir"))
        path = self.config.watch[0] / name
        if path.parent.resolve() != self.config.watch[0].resolve():
            raise PermissionError(name)
        existing = list(self.config.watch[0].glob("*.service"))
        if not path.exists() and len(existing) >= 200:
            raise PermissionError(t("too_many_units"))
        path.write_text(content, encoding="utf-8")

    def delete_unit(self, name: str) -> None:
        if not self.config.sandbox_write:
            raise PermissionError(t("sandbox_delete_only"))
        path = self._unit_path(name)
        if path is None:
            raise FileNotFoundError(name)
        path.unlink()
        dropin = path.parent / f"{name}.d"
        if dropin.is_dir():
            shutil.rmtree(dropin)

    def _unit_path(self, name: str) -> Path | None:
        for directory in self.config.watch:
            candidate = directory / name
            try:
                if candidate.is_file() and candidate.resolve().parent == directory.resolve():
                    return candidate
            except OSError:
                continue
        return None

    def install(self) -> dict:
        with self.lock:
            summary = install_self(self.config, self.registry)
            self._sync(announce=False)
            self.note("info", t("self_installed_note"))
            return summary

    def uninstall(self, purge: bool = False) -> dict:
        with self.lock:
            summary = uninstall_self(self.config, self.registry, purge=purge)
            self._sync(announce=False)
            self.note("info", t("self_purged_note") if purge else t("self_removed_note"))
            return summary

    def _sync(self, *, announce: bool) -> SyncResult:
        result = sync(self.config, self.registry)
        self.result = result
        changed = [item for item in result.reports if item.changed] + result.removed
        if changed:
            self.generation += 1
            for item in changed:
                self.note(item.state, f"{item.unit_id}：{item.message}")
        elif announce:
            ready = [item for item in result.reports if item.state in {"synced", "unchanged", "updated"}]
            self.note("info", t("checked_unchanged", count=len(ready)))
        return result

    def note(self, kind: str, message: str) -> None:
        self.events.append(
            {
                "time": time.strftime("%H:%M:%S"),
                "kind": kind,
                "message": message,
            }
        )

    def status(self) -> dict:
        reports = self.result.reports if self.result else []
        removed = self.result.removed if self.result else []
        synced = [item for item in reports if item.state in {"synced", "unchanged", "updated"}]
        return {
            "sandbox": self.config.sandbox_write,
            "mode": "sandbox" if self.config.sandbox_write else "system" if self.config.root.resolve() == Path("/") else "staging",
            "root": str(self.config.root),
            "watch": [str(item) for item in self.config.watch],
            "targets": list(self.config.targets),
            "native": self.config.native,
            "pid1": self.detection.pid1,
            "detected": self.detection.native,
            "detail": self.detection.detail,
            "units": len(reports),
            "synced": len(synced),
            "skipped": sum(1 for item in reports if item.state == "skipped"),
            "conflicts": sum(1 for item in reports if item.state == "conflict"),
            "watching": self.watching,
            "generation": self.generation,
            "selfInstalled": SELF_INSTALLED(self),
            "live": self.config.manage_live,
            "removed": len(removed),
        }


def SELF_INSTALLED(engine: Engine) -> bool:
    return "uinitd.service" in engine.registry.managed


def watch_forever(engine: Engine, stop: threading.Event) -> None:
    engine.watching = True
    try:
        while not stop.is_set():
            try:
                engine.sync_once()
            except Exception as exc:  # keep the loop alive if one pass fails
                engine.note("error", t("sync_interrupted", error=exc))
            stop.wait(engine.config.poll_seconds)
    finally:
        engine.watching = False
