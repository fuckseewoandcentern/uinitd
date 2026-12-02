"""Install and remove unitbridge's own service definitions."""

from __future__ import annotations

from pathlib import Path
import hashlib
import json
import os
import sys

from unitbridge import GENERATOR_VERSION
from unitbridge.config import Config, production_document
from unitbridge.fsio import remove_path, write_artifact
from unitbridge.layout import SELF_CONFIG, SELF_WRAPPER, Layout
from unitbridge.model import Artifact, Command, ServiceSpec
from unitbridge.reconcile import delete_record, rebuild_aggregates
from unitbridge.render import render_unit
from unitbridge.state import Registry


SELF_ID = "unitbridge.service"


def self_spec() -> ServiceSpec:
    return ServiceSpec(
        unit_id=SELF_ID,
        source="unitbridge:self",
        description="把 systemd 服务同步成 OpenRC、runit、SysVinit、s6、s6-rc、dinit、Shepherd 和 finit",
        after=["local-fs.target", "network.target"],
        service_type="simple",
        commands=[Command(executable="/usr/lib/unitbridge/run-daemon", argv=["/usr/lib/unitbridge/run-daemon"])],
        restart="always",
        restart_sec=2,
        wanted_by=["multi-user.target"],
        service_name="unitbridge",
        enabled=True,
    )


def install_self(config: Config, registry: Registry) -> dict:
    spec = self_spec()
    digest = hashlib.sha256(f"self:{GENERATOR_VERSION}:{sys.executable}".encode()).hexdigest()
    layout = Layout(tuple(config.targets), native=config.layout_native())
    artifacts, warnings = render_unit(spec, layout=layout, names={SELF_ID: "unitbridge"}, digest=digest)
    artifacts.append(_wrapper_artifact(digest))
    artifacts.append(_config_artifact(config))
    written: list[str] = []
    conflicts: list[str] = []
    for artifact in artifacts:
        if artifact.path == SELF_CONFIG:
            outcome = _write_config(config.root, artifact.content or "")
        else:
            outcome = write_artifact(config.root, artifact, SELF_ID)
        if outcome == "conflict":
            conflicts.append(artifact.path)
        elif outcome == "wrote":
            written.append(artifact.path)
    previous = list((registry.managed.get(SELF_ID) or {}).get("files") or [])
    new_records = [
        {
            "path": artifact.path,
            "symlink": artifact.is_link,
            "link": artifact.link_target,
            "markerless": artifact.markerless,
            "target": artifact.target,
        }
        for artifact in artifacts
        if artifact.path not in conflicts
    ]
    new_paths = {item["path"] for item in new_records}
    removed: list[str] = []
    for old in previous:
        if old.get("path") in new_paths:
            continue
        outcome = remove_path(
            config.root,
            old["path"],
            unit_id=SELF_ID,
            symlink=bool(old.get("symlink")),
            markerless=bool(old.get("markerless")),
            link_target=old.get("link"),
        )
        if outcome == "removed":
            removed.append(old["path"])
    registry.managed[SELF_ID] = {
        "unit_id": SELF_ID,
        "source": "unitbridge:self",
        "digest": digest,
        "enabled": True,
        "service_name": "unitbridge",
        "files": new_records,
    }
    rebuild_aggregates(config.root, registry)
    registry.save()
    return {"written": written, "removed": removed, "conflicts": conflicts, "warnings": warnings}


def uninstall_self(config: Config, registry: Registry, *, purge: bool = False) -> dict:
    removed: list[str] = []
    record = registry.managed.pop(SELF_ID, None)
    if record:
        files = [item for item in record.get("files") or [] if item.get("path") != SELF_CONFIG]
        record = dict(record)
        record["files"] = files
        removed.extend(delete_record(config.root, SELF_ID, record))
        if _remove_config(config.root):
            removed.append(SELF_CONFIG)
    purged: list[str] = []
    if purge:
        for unit_id in list(registry.units):
            unit = registry.units.pop(unit_id)
            purged.extend(delete_record(config.root, unit_id, unit))
    rebuild_aggregates(config.root, registry)
    registry.save()
    return {"removed": removed, "purged": purged}


def _wrapper_artifact(digest: str) -> Artifact:
    root = Path(__file__).resolve().parent.parent
    python = sys.executable
    body = "\n".join(
        [
            "#!/bin/sh",
            "# unitbridge: generated",
            "# unitbridge-id: unitbridge.service",
            "# unitbridge-target: self",
            "# unitbridge-name: unitbridge",
            f"# unitbridge-hash: {digest}",
            f"# unitbridge-version: {GENERATOR_VERSION}",
            "set -u",
            "if command -v unitbridge >/dev/null 2>&1; then",
            "  exec unitbridge daemon --config /etc/unitbridge/config.json",
            "fi",
            f"export PYTHONPATH={_shell(str(root))}${{PYTHONPATH:+:$PYTHONPATH}}",
            f"exec {_shell(python)} -m unitbridge daemon --config /etc/unitbridge/config.json",
            "",
        ]
    )
    return Artifact(path=SELF_WRAPPER, content=body, executable=True, target="self")


def _config_artifact(config: Config) -> Artifact:
    document = production_document(config.layout_native(), list(config.targets))
    return Artifact(path=SELF_CONFIG, content=json.dumps(document, indent=2, ensure_ascii=False) + "\n", target="self")


def _write_config(root: Path, content: str) -> str:
    from unitbridge.fsio import safe_path

    path = safe_path(root, SELF_CONFIG)
    if path.exists():
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return "conflict"
        if current.get("generator") != "unitbridge":
            return "conflict"
        if path.read_text(encoding="utf-8") == content:
            return "unchanged"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(content, encoding="utf-8")
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)
    return "wrote"


def _remove_config(root: Path) -> bool:
    from unitbridge.fsio import safe_path

    path = safe_path(root, SELF_CONFIG)
    if not path.is_file():
        return False
    try:
        current = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if current.get("generator") != "unitbridge":
        return False
    path.unlink()
    return True


def _shell(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"
