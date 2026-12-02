from pathlib import Path

from unitbridge.config import Config
from unitbridge.install import install_self, uninstall_self
from unitbridge.reconcile import sync
from unitbridge.state import Registry


def config_for(tmp_path: Path) -> Config:
    watch = tmp_path / "watch"
    root = tmp_path / "root"
    watch.mkdir()
    root.mkdir()
    return Config(
        root=root,
        watch=[watch],
        enable_dirs=[watch],
        state_path=tmp_path / "state.json",
        sandbox_write=True,
    )


def write_unit(config: Config, name: str, body: str) -> None:
    (config.watch[0] / name).write_text(body, encoding="utf-8")


SIMPLE = """
[Unit]
Description=Cache
After=network-online.target
[Service]
ExecStart=/usr/bin/cache-warmer --interval 30
Restart=always
[Install]
WantedBy=multi-user.target
"""


def test_create_update_and_delete_generated_files(tmp_path):
    config = config_for(tmp_path)
    registry = Registry(config.state_path)
    write_unit(config, "cache-warmer.service", SIMPLE)
    first = sync(config, registry)
    report = next(item for item in first.reports if item.unit_id == "cache-warmer.service")
    assert report.state == "synced"
    script = config.root / "etc/openrc/init.d/cache-warmer"
    link = config.root / "etc/openrc/runlevels/default/cache-warmer"
    assert "unitbridge: generated" in script.read_text(encoding="utf-8")
    assert link.is_symlink()
    second = sync(config, registry)
    again = next(item for item in second.reports if item.unit_id == "cache-warmer.service")
    assert again.state == "unchanged"
    stamp = script.stat().st_mtime_ns

    write_unit(config, "cache-warmer.service", SIMPLE.replace("--interval 30", "--interval 5"))
    third = sync(config, registry)
    updated = next(item for item in third.reports if item.unit_id == "cache-warmer.service")
    assert updated.state == "updated"
    assert "--interval 5" in script.read_text(encoding="utf-8")
    assert script.stat().st_mtime_ns != stamp

    (config.watch[0] / "cache-warmer.service").unlink()
    fourth = sync(config, registry)
    assert fourth.removed[0].unit_id == "cache-warmer.service"
    assert not script.exists()
    assert not link.exists()
    assert "cache-warmer.service" not in registry.units


def test_foreign_file_is_not_overwritten_or_deleted(tmp_path):
    config = config_for(tmp_path)
    registry = Registry(config.state_path)
    foreign = config.root / "etc/openrc/init.d/cache-warmer"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
    write_unit(config, "cache-warmer.service", SIMPLE)
    result = sync(config, registry)
    report = next(item for item in result.reports if item.unit_id == "cache-warmer.service")
    assert report.state == "conflict"
    assert "echo mine" in foreign.read_text(encoding="utf-8")
    (config.watch[0] / "cache-warmer.service").unlink()
    sync(config, registry)
    assert foreign.exists()
    assert "echo mine" in foreign.read_text(encoding="utf-8")


def test_disable_removes_link_but_keeps_script(tmp_path):
    config = config_for(tmp_path)
    registry = Registry(config.state_path)
    write_unit(config, "cache-warmer.service", SIMPLE)
    sync(config, registry)
    write_unit(config, "cache-warmer.service", "[Service]\nExecStart=/usr/bin/cache-warmer\nRestart=no\n")
    sync(config, registry)
    script = config.root / "etc/openrc/init.d/cache-warmer"
    link = config.root / "etc/openrc/runlevels/default/cache-warmer"
    assert script.exists()
    assert not link.exists()
    assert (config.root / "etc/sv/cache-warmer/down").exists()


def test_template_and_deny_are_skipped(tmp_path):
    config = config_for(tmp_path)
    registry = Registry(config.state_path)
    write_unit(config, "queue-worker@.service", "[Service]\nExecStart=/usr/bin/queue-worker --name %i\n")
    write_unit(config, "systemd-journald.service", "[Service]\nExecStart=/usr/lib/systemd/systemd-journald\n")
    result = sync(config, registry)
    states = {item.unit_id: item.state for item in result.reports}
    assert states["queue-worker@.service"] == "skipped"
    assert states["systemd-journald.service"] == "skipped"
    assert not list(config.root.rglob("*")) or all(path.is_dir() or "unitbridge" in path.name for path in config.root.rglob("*") if path.is_file())
    assert registry.units == {}


def test_dropin_changes_command(tmp_path):
    config = config_for(tmp_path)
    registry = Registry(config.state_path)
    write_unit(config, "cache-warmer.service", "[Service]\nExecStart=/usr/bin/old\n")
    dropin = config.watch[0] / "cache-warmer.service.d"
    dropin.mkdir()
    (dropin / "override.conf").write_text("[Service]\nExecStart=\nExecStart=/usr/bin/fresh --now\n", encoding="utf-8")
    sync(config, registry)
    script = (config.root / "etc/sv/cache-warmer/run").read_text(encoding="utf-8")
    assert "/usr/bin/fresh" in script
    assert "/usr/bin/old" not in script


def test_self_install_survives_sync_and_uninstalls(tmp_path):
    config = config_for(tmp_path)
    registry = Registry(config.state_path)
    summary = install_self(config, registry)
    assert summary["written"]
    assert (config.root / "usr/lib/unitbridge/run-daemon").is_file()
    assert (config.root / "etc/dinit.d/unitbridge").is_file()
    assert (config.root / "etc/shepherd.d/unitbridge.scm").is_file()
    assert (config.root / "etc/finit.d/available/unitbridge.conf").is_file()
    write_unit(config, "cache-warmer.service", SIMPLE)
    sync(config, registry)
    assert (config.root / "etc/dinit.d/unitbridge").is_file()
    removed = uninstall_self(config, registry)
    assert removed["removed"]
    assert not (config.root / "usr/lib/unitbridge/run-daemon").exists()
    assert not (config.root / "etc/dinit.d/unitbridge").exists()
    assert (config.root / "etc/openrc/init.d/cache-warmer").is_file()
    purge = uninstall_self(config, registry, purge=True)
    assert "etc/openrc/init.d/cache-warmer" in purge["purged"] or not (config.root / "etc/openrc/init.d/cache-warmer").exists()
