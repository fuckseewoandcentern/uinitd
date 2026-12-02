"""JSON registry of files this program created."""

from __future__ import annotations

from pathlib import Path
import json
import os
import tempfile
from typing import Any


class Registry:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.units: dict[str, dict[str, Any]] = {}
        self.managed: dict[str, dict[str, Any]] = {}
        self.extras: dict[str, Any] = {}

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            broken = self.path.with_suffix(".broken")
            try:
                self.path.replace(broken)
            except OSError:
                pass
            return
        self.units = dict(data.get("units") or {})
        self.managed = dict(data.get("managed") or {})
        self.extras = dict(data.get("extras") or {})
        legacy = self.managed.pop("unitbridge.service", None)
        if legacy and "uinitd.service" not in self.managed:
            legacy["unit_id"] = "uinitd.service"
            legacy["service_name"] = "uinitd"
            self.managed["uinitd.service"] = legacy

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "units": self.units,
            "managed": self.managed,
            "extras": self.extras,
        }
        encoded = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        descriptor, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".state.", suffix=".tmp")
        try:
            os.write(descriptor, encoded)
            os.close(descriptor)
            descriptor = -1
            os.replace(temporary, self.path)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if os.path.exists(temporary):
                os.unlink(temporary)
