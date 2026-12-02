"""Make generated init services match the systemd units currently on disk."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import fnmatch
import hashlib

from unitbridge import GENERATOR_VERSION
from unitbridge.config import Config
from unitbridge.fsio import (
    directory_has_owner,
    marker_info,
    remove_path,
    safe_path,
    write_artifact,
)
from unitbridge.layout import (
    BUNDLE_ID,
    LOADER_ID,
    LOG_DIR,
    S6RC_BUNDLE_MARK,
    S6RC_BUNDLE_TYPE,
    SHEPHERD_LOADER,
    Layout,
)
from unitbridge.model import Artifact, allocate_names
from unitbridge.parser import is_template, parse_unit, read_unit
from unitbridge.render import render_unit
from unitbridge.shellgen import marker
from unitbridge.state import Registry


@dataclass
class UnitSource:
    path: Path
    dropins: list[Path]


@dataclass
class UnitReport:
    unit_id: str
    state: str
    message: str
    warnings: list[str] = field(default_factory=list)
    enabled: bool = False
    service_name: str = ""
    source: str = ""
    source_text: str = ""
    description: str = ""
    service_type: str = ""
    restart: str = ""
    user: str | None = None
    files: list[dict] = field(default_factory=list)
    changed: bool = False


@dataclass
class SyncResult:
    reports: list[UnitReport]
    removed: list[UnitReport] = field(default_factory=list)


def sync(config: Config, registry: Registry) -> SyncResult:
    found = scan_units(config.watch)
    reports: list[UnitReport] = []
    convertible: dict[str, tuple[UnitSource, str, object]] = {}

    for unit_id, source in found.items():
        if is_template(unit_id):
            removed_count = _forget(config, registry, unit_id)
            message = "模板单元不会转换，只转换带实例名的单元，例如 queue-worker@mail.service"
            if removed_count:
                message += f"，已删除 {removed_count} 个旧文件"
            reports.append(
                UnitReport(
                    unit_id=unit_id,
                    state="skipped",
                    message=message,
                    source=str(source.path),
                    source_text=_read_limited(source.path),
                    service_type="template",
                    changed=bool(removed_count),
                )
            )
            continue
        if _denied(unit_id, config):
            removed_count = _forget(config, registry, unit_id)
            message = "在拒绝名单里，避免把 systemd 自己的单元再翻译一遍"
            if removed_count:
                message += f"，已删除 {removed_count} 个旧文件"
            reports.append(
                UnitReport(
                    unit_id=unit_id,
                    state="skipped",
                    message=message,
                    source=str(source.path),
                    source_text=_read_limited(source.path),
                    changed=bool(removed_count),
                )
            )
            continue
        try:
            text, digest = _load_source(source)
            spec = parse_unit(text, unit_id, str(source.path))
        except OSError as exc:
            reports.append(UnitReport(unit_id=unit_id, state="error", message=str(exc), source=str(source.path)))
            continue
        if not spec.commands:
            removed_count = _forget(config, registry, unit_id)
            message = "没有 ExecStart，不生成服务"
            if removed_count:
                message += f"，已删除 {removed_count} 个旧文件"
            reports.append(
                UnitReport(
                    unit_id=unit_id,
                    state="skipped",
                    message=message,
                    warnings=spec.warnings,
                    source=str(source.path),
                    source_text=text,
                    description=spec.description,
                    service_type=spec.service_type,
                    changed=bool(removed_count),
                )
            )
            continue
        convertible[unit_id] = (source, digest, spec)

    names = allocate_names(list(convertible), reserved={"unitbridge"})
    layout = Layout(tuple(config.targets), native=config.layout_native())
    seen: set[str] = set()

    for unit_id, (source, digest, spec) in convertible.items():
        seen.add(unit_id)
        spec.service_name = names[unit_id]
        spec.enabled = unit_enabled(unit_id, spec, config.enable_dirs)
        try:
            artifacts, warnings = render_unit(spec, layout=layout, names=names, digest=digest)
        except Exception as exc:  # one bad unit should not stop the rest
            reports.append(
                UnitReport(
                    unit_id=unit_id,
                    state="error",
                    message=f"生成失败：{exc}",
                    source=str(source.path),
                    source_text=_read_limited(source.path),
                )
            )
            continue
        report = _apply_unit(config, registry, spec, digest, artifacts, warnings, _read_limited(source.path))
        reports.append(report)

    removed: list[UnitReport] = []
    for unit_id in list(registry.units):
        if unit_id in seen or unit_id in found:
            continue
        record = registry.units.pop(unit_id)
        record["unit_id"] = unit_id
        deleted = _delete_record(config.root, record)
        removed.append(
            UnitReport(
                unit_id=unit_id,
                state="deleted",
                message=f"源单元已经不在了，删掉 {len(deleted)} 个生成文件",
                service_name=record.get("service_name") or "",
                changed=True,
                files=[{"path": item} for item in deleted],
            )
        )
    rebuild_aggregates(config.root, registry)
    registry.save()
    reports.sort(key=lambda item: item.unit_id)
    return SyncResult(reports=reports, removed=removed)


def scan_units(watch: list[Path]) -> dict[str, UnitSource]:
    found: dict[str, UnitSource] = {}
    for directory in watch:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.service")):
            if path.name in found or not path.is_file():
                continue
            extra = path.parent / f"{path.name}.d"
            dropins = sorted(item for item in extra.glob("*.conf") if item.is_file()) if extra.is_dir() else []
            found[path.name] = UnitSource(path, dropins)
    return found


def unit_enabled(unit_id: str, spec, enable_dirs: list[Path]) -> bool:
    saw_wants = False
    for directory in enable_dirs:
        if not directory.is_dir():
            continue
        for kind in ("*.wants", "*.requires"):
            for folder in directory.glob(kind):
                if not folder.is_dir():
                    continue
                saw_wants = True
                candidate = folder / unit_id
                if candidate.is_symlink() or candidate.exists():
                    return True
    if not saw_wants and (spec.wanted_by or spec.required_by):
        return True
    return False


def _denied(unit_id: str, config: Config) -> bool:
    if config.allow and not any(fnmatch.fnmatchcase(unit_id, pattern) for pattern in config.allow):
        return True
    return any(fnmatch.fnmatchcase(unit_id, pattern) for pattern in config.deny)


def _load_source(source: UnitSource) -> tuple[str, str]:
    chunks = [source.path.read_bytes()]
    for dropin in source.dropins:
        chunks.append(dropin.read_bytes())
    text = "\n".join(chunk.decode("utf-8", "replace") for chunk in chunks)
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(chunk)
        digest.update(b"\0")
    digest.update(GENERATOR_VERSION.encode())
    return text, digest.hexdigest()


def _read_limited(path: Path, limit: int = 256_000) -> str:
    try:
        data = path.read_bytes()[:limit]
    except OSError:
        return ""
    return data.decode("utf-8", "replace")


def _apply_unit(config, registry, spec, digest, artifacts, warnings, source_text: str) -> UnitReport:
    previous = registry.units.get(spec.unit_id, {})
    blocked: list[str] = []
    for artifact in artifacts:
        try:
            path = safe_path(config.root, artifact.path)
        except ValueError:
            blocked.append(artifact.path)
            continue
        if not _writable(path, artifact, spec.unit_id):
            blocked.append(artifact.path)
    if blocked:
        return UnitReport(
            unit_id=spec.unit_id,
            state="conflict",
            message="目标位置已有不是本程序生成的文件：" + "、".join(blocked),
            warnings=warnings,
            enabled=spec.enabled,
            service_name=spec.service_name,
            source=spec.source,
            source_text=source_text,
            description=spec.description,
            service_type=spec.service_type,
            restart=spec.restart,
            user=spec.user,
            files=list(previous.get("files") or []),
        )
    wrote = False
    # Marker files first so markerless siblings can prove ownership on retry.
    ordered = [item for item in artifacts if not item.markerless] + [item for item in artifacts if item.markerless]
    for artifact in ordered:
        result = write_artifact(config.root, artifact, spec.unit_id)
        wrote = wrote or result == "wrote"
    new_records = [_record(artifact) for artifact in artifacts]
    new_paths = {item["path"] for item in new_records}
    removed: list[str] = []
    for old in previous.get("files") or []:
        if old.get("path") in new_paths:
            continue
        outcome = remove_path(
            config.root,
            old["path"],
            unit_id=spec.unit_id,
            symlink=bool(old.get("symlink")),
            markerless=bool(old.get("markerless")),
            link_target=old.get("link"),
        )
        if outcome == "removed":
            removed.append(old["path"])
    changed = wrote or bool(removed) or previous.get("digest") != digest
    registry.units[spec.unit_id] = {
        "unit_id": spec.unit_id,
        "source": spec.source,
        "digest": digest,
        "enabled": spec.enabled,
        "service_name": spec.service_name,
        "files": new_records,
    }
    state = "updated" if previous and changed else "synced" if changed or not previous else "unchanged"
    if previous and changed:
        state = "updated"
    elif not previous:
        state = "synced"
    elif changed:
        state = "updated"
    else:
        state = "unchanged"
    message = {
        "synced": f"已生成 {spec.service_name}",
        "updated": f"已按源文件更新 {spec.service_name}",
        "unchanged": f"{spec.service_name} 没有变化",
    }[state]
    return UnitReport(
        unit_id=spec.unit_id,
        state=state,
        message=message,
        warnings=warnings,
        enabled=spec.enabled,
        service_name=spec.service_name,
        source=spec.source,
        source_text=source_text,
        description=spec.description,
        service_type=spec.service_type,
        restart=spec.restart,
        user=spec.user,
        files=new_records,
        changed=state != "unchanged",
    )


def _writable(path: Path, artifact: Artifact, unit_id: str) -> bool:
    from unitbridge.fsio import can_write

    return can_write(path, artifact, unit_id)


def _record(artifact: Artifact) -> dict:
    return {
        "path": artifact.path,
        "symlink": artifact.is_link,
        "link": artifact.link_target,
        "markerless": artifact.markerless,
        "target": artifact.target,
    }


def _forget(config: Config, registry: Registry, unit_id: str) -> int:
    record = registry.units.pop(unit_id, None)
    if not record:
        return 0
    record["unit_id"] = unit_id
    return len(_delete_record(config.root, record))


def _delete_record(root: Path, record: dict) -> list[str]:
    files = list(record.get("files") or [])
    markerless = [item for item in files if item.get("markerless")]
    rest = [item for item in files if not item.get("markerless")]
    deleted: list[str] = []
    for item in markerless + rest:
        outcome = remove_path(
            root,
            item["path"],
            unit_id=record.get("unit_id") or _unit_id_from_record(record),
            symlink=bool(item.get("symlink")),
            markerless=bool(item.get("markerless")),
            link_target=item.get("link"),
        )
        if outcome == "removed":
            deleted.append(item["path"])
    return deleted


def _unit_id_from_record(record: dict) -> str:
    source = str(record.get("source") or "")
    name = Path(source).name
    if name.endswith(".service"):
        return name
    return record.get("service_name") or ""


def delete_record(root: Path, unit_id: str, record: dict) -> list[str]:
    record = dict(record)
    record["unit_id"] = unit_id
    return _delete_record(root, record)


def rebuild_aggregates(root: Path, registry: Registry) -> None:
    _rebuild_shepherd(root, registry)
    _rebuild_s6_bundle(root, registry)
    _rebuild_log_dir(root, registry)


def _rebuild_shepherd(root: Path, registry: Registry) -> None:
    directory = safe_path(root, "etc/shepherd.d")
    services: list[tuple[str, str]] = []
    if directory.is_dir():
        for path in sorted(directory.glob("*.scm")):
            if path.name in {"unitbridge-load.scm", "unitbridge-boot.scm"}:
                continue
            info = marker_info(path)
            if info.get("generated") and info.get("name"):
                services.append((info["name"], path.name))
    enabled = []
    for bucket in (registry.units, registry.managed):
        for record in bucket.values():
            if record.get("enabled") and record.get("service_name"):
                enabled.append(record["service_name"])
    start = [name for name in enabled if any(service == name for service, _file in services)]
    if not services:
        for relative, unit in (
            (SHEPHERD_LOADER, LOADER_ID),
            ("etc/shepherd.d/unitbridge-boot.scm", "unitbridge-boot"),
        ):
            remove_path(root, relative, unit_id=unit, symlink=False, markerless=False, link_target=None)
        return
    paths = " ".join(f'"/etc/shepherd.d/{filename}"' for _name, filename in services)
    names = " ".join(start)
    loader = "\n".join(
        [
            ";; unitbridge: generated",
            ";; unitbridge-id: unitbridge-load",
            ";; unitbridge-target: shepherd",
            ";; unitbridge-name: unitbridge-load",
            ";; unitbridge-hash: aggregate",
            f";; unitbridge-version: {GENERATOR_VERSION}",
            ";; 在 Shepherd 配置里加载这一份，它会返回服务列表。",
            f"(map primitive-load '({paths}))",
            "",
        ]
    )
    boot = "\n".join(
        [
            ";; unitbridge: generated",
            ";; unitbridge-id: unitbridge-boot",
            ";; unitbridge-target: shepherd",
            ";; unitbridge-name: unitbridge-boot",
            ";; unitbridge-hash: aggregate",
            f";; unitbridge-version: {GENERATOR_VERSION}",
            "(use-modules (shepherd service))",
            '(register-services (primitive-load "/etc/shepherd.d/unitbridge-load.scm"))',
            f"(start-in-the-background '({names}))",
            "",
        ]
    )
    write_artifact(root, Artifact(path=SHEPHERD_LOADER, content=loader, target="shepherd"), LOADER_ID)
    write_artifact(
        root,
        Artifact(path="etc/shepherd.d/unitbridge-boot.scm", content=boot, target="shepherd"),
        "unitbridge-boot",
    )


def _rebuild_s6_bundle(root: Path, registry: Registry) -> None:
    has_service = False
    for bucket in (registry.units, registry.managed):
        for record in bucket.values():
            for item in record.get("files") or []:
                path = str(item.get("path") or "")
                if path.startswith("etc/s6-rc/source/") and "/default/" not in path:
                    has_service = True
    mark = safe_path(root, S6RC_BUNDLE_MARK)
    type_path = safe_path(root, S6RC_BUNDLE_TYPE)
    if not has_service:
        if directory_has_owner(type_path.parent, BUNDLE_ID):
            remove_path(root, S6RC_BUNDLE_TYPE, unit_id=BUNDLE_ID, symlink=False, markerless=True, link_target=None)
            remove_path(root, S6RC_BUNDLE_MARK, unit_id=BUNDLE_ID, symlink=False, markerless=False, link_target=None)
        return
    if type_path.exists() and not directory_has_owner(type_path.parent, BUNDLE_ID) and not mark.exists():
        return
    note = "\n".join(
        [
            "# unitbridge: generated",
            "# unitbridge-id: s6-rc-bundle",
            "# unitbridge-target: s6-rc",
            "# unitbridge-name: default",
            "# unitbridge-hash: aggregate",
            f"# unitbridge-version: {GENERATOR_VERSION}",
            "# s6-rc 忽略点开头的文件。default/type 必须恰好是 bundle。",
            "",
        ]
    )
    write_artifact(root, Artifact(path=S6RC_BUNDLE_MARK, content=note, target="s6-rc"), BUNDLE_ID)
    write_artifact(root, Artifact(path=S6RC_BUNDLE_TYPE, content="bundle\n", markerless=True, target="s6-rc"), BUNDLE_ID)


def _rebuild_log_dir(root: Path, registry: Registry) -> None:
    relative = f"{LOG_DIR}/.keep"
    if not registry.units and not registry.managed:
        remove_path(root, relative, unit_id="unitbridge-log", symlink=False, markerless=False, link_target=None)
        return
    dummy_source = "unitbridge:log"
    content = "\n".join(
        [
            "# unitbridge: generated",
            "# unitbridge-id: unitbridge-log",
            "# unitbridge-target: log",
            "# unitbridge-name: unitbridge-log",
            "# unitbridge-hash: aggregate",
            f"# unitbridge-version: {GENERATOR_VERSION}",
            "目录留给各服务的标准输出。",
            "",
        ]
    )
    write_artifact(root, Artifact(path=relative, content=content, target="log"), "unitbridge-log")
    del dummy_source


def owned_shell_marker(spec_name: str, unit_id: str, target: str, digest: str) -> str:
    """Helper for tests and install. Not used by the sync loop."""

    from unitbridge.model import ServiceSpec

    spec = ServiceSpec(unit_id=unit_id, source=spec_name, service_name=spec_name)
    return "\n".join(marker(spec, target, digest))
