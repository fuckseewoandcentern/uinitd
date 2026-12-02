"""Safe writes under a staging root.

Generated files carry a marker. Deletion refuses anything that is not one of
ours, even if the state file names it.
"""

from __future__ import annotations

from pathlib import Path
import os
import tempfile

from uinitd.model import Artifact


MARKER = "uinitd: generated"
LEGACY_MARKER = "unitbridge: generated"


class StorageError(ValueError):
    pass


def safe_path(root: Path, relative: str) -> Path:
    if not relative or relative.startswith(("/", "\\")) or "\\" in relative:
        raise StorageError(relative)
    parts = Path(relative).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise StorageError(relative)
    root_real = root.resolve()
    current = root_real
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink():
            resolved = current.resolve()
            if resolved != root_real and root_real not in resolved.parents:
                raise StorageError(relative)
        elif current.exists() and not current.is_dir():
            raise StorageError(relative)
    return root_real.joinpath(*parts)


def marker_info(path: Path) -> dict[str, str]:
    try:
        with path.open("rb") as handle:
            blob = handle.read(4096)
    except OSError:
        return {}
    return parse_marker(blob.decode("utf-8", "replace"))


def parse_marker(text: str) -> dict[str, str]:
    head = text[:4000]
    if MARKER not in head and LEGACY_MARKER not in head:
        return {}
    info = {"generated": "1"}
    for line in text.splitlines()[:40]:
        index = line.find("uinitd-")
        legacy = line.find("unitbridge-")
        if index < 0 or (legacy >= 0 and (index < 0 or legacy < index)):
            index = legacy
        if index < 0:
            continue
        token = line[index:].strip()
        if ":" not in token:
            continue
        key, value = token.split(":", 1)
        key = key.removeprefix("uinitd-").removeprefix("unitbridge-").strip()
        info[key] = value.strip()
    return info


def directory_has_owner(directory: Path, unit_id: str) -> bool:
    if not directory.is_dir():
        return False
    try:
        children = list(directory.iterdir())
    except OSError:
        return False
    for child in children:
        if not child.is_file() or child.is_symlink():
            continue
        info = marker_info(child)
        if info.get("generated") and info.get("id") == unit_id:
            return True
    return False


def can_write(path: Path, artifact: Artifact, unit_id: str) -> bool:
    exists = path.exists() or path.is_symlink()
    if not exists:
        return True
    if artifact.is_link:
        if not path.is_symlink():
            return False
        current = os.readlink(path)
        return current == artifact.link_target or _link_names_us(path, current, unit_id)
    if path.is_symlink():
        return False
    info = marker_info(path)
    if info.get("generated") and info.get("id") == unit_id:
        return True
    if artifact.markerless and directory_has_owner(path.parent, unit_id):
        return True
    return False


def _link_names_us(path: Path, target: str, unit_id: str) -> bool:
    service = unit_id[: -len(".service")] if unit_id.endswith(".service") else unit_id
    folded = service.replace("@", "-")
    haystack = f"{path.name} {Path(target).name}"
    return service in haystack or folded in haystack


def write_artifact(root: Path, artifact: Artifact, unit_id: str) -> str:
    path = safe_path(root, artifact.path)
    if not can_write(path, artifact, unit_id):
        return "conflict"
    path.parent.mkdir(parents=True, exist_ok=True)
    if artifact.is_link:
        if path.is_symlink() and os.readlink(path) == artifact.link_target:
            return "unchanged"
        if path.is_symlink() or path.exists():
            path.unlink()
        path.symlink_to(artifact.link_target or "")
        return "wrote"
    data = artifact.content or ""
    encoded = data.encode("utf-8")
    mode = 0o755 if artifact.executable else 0o644
    if path.is_file() and not path.is_symlink():
        try:
            current = path.read_bytes()
        except OSError:
            current = b""
        if current == encoded and (path.stat().st_mode & 0o777) == mode:
            return "unchanged"
    _atomic_write(path, encoded, mode)
    return "wrote"


def _atomic_write(path: Path, encoded: bytes, mode: int) -> None:
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        os.write(descriptor, encoded)
        os.fchmod(descriptor, mode)
        os.close(descriptor)
        descriptor = -1
        os.replace(temporary, path)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        if os.path.exists(temporary):
            os.unlink(temporary)


def can_remove(path: Path, *, unit_id: str, symlink: bool, markerless: bool, link_target: str | None) -> bool:
    if symlink:
        if not path.is_symlink():
            return False
        current = os.readlink(path)
        if link_target and current == link_target:
            return True
        return _link_names_us(path, current, unit_id)
    if not path.exists() or path.is_symlink():
        return False
    info = marker_info(path)
    if info.get("generated") and info.get("id") == unit_id:
        return True
    if markerless and directory_has_owner(path.parent, unit_id):
        return True
    return False


def remove_path(root: Path, relative: str, *, unit_id: str, symlink: bool, markerless: bool, link_target: str | None) -> str:
    path = safe_path(root, relative)
    if not path.exists() and not path.is_symlink():
        return "missing"
    if not can_remove(path, unit_id=unit_id, symlink=symlink, markerless=markerless, link_target=link_target):
        return "kept"
    path.unlink()
    _prune_empty(path.parent, root.resolve(), unit_id)
    return "removed"


def _prune_empty(directory: Path, root: Path, unit_id: str) -> None:
    service = unit_id[: -len(".service")] if unit_id.endswith(".service") else unit_id
    folded = service.replace("@", "-")
    current = directory
    while current != root and root in current.parents:
        if folded not in current.parts and service not in current.parts and current.name not in {"dependencies.d", "env", "contents.d"}:
            break
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent
