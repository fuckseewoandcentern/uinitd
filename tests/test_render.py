import shutil
import subprocess

from unitbridge.layout import Layout
from unitbridge.model import service_name_of
from unitbridge.parser import parse_unit
from unitbridge.render import render_unit


def render(text, unit_id, enabled=True):
    spec = parse_unit(text, unit_id, unit_id)
    spec.service_name = service_name_of(unit_id)
    spec.enabled = enabled
    artifacts, warnings = render_unit(
        spec,
        layout=Layout(("openrc", "runit", "sysv", "s6", "s6-rc", "dinit", "shepherd", "finit")),
        names={unit_id: spec.service_name, "cache-warmer.service": "cache-warmer"},
        digest="abc",
    )
    return spec, artifacts, warnings


def by_target(artifacts, target):
    return [item for item in artifacts if item.target == target]


def test_shell_scripts_are_valid_and_quote_substitutions():
    text = """
    [Unit]
    Description=Quoted
    After=network-online.target
    [Service]
    Type=simple
    User=cache
    ExecStart=/usr/bin/tool --msg "hello $(rm -rf /) `id`"
    Restart=always
    [Install]
    WantedBy=multi-user.target
    """
    spec, artifacts, _warnings = render(text, "quoted.service")
    shells = [item for item in artifacts if item.content and item.content.startswith("#!")]
    assert shells
    sh = shutil.which("sh")
    assert sh
    for item in shells:
        result = subprocess.run([sh, "-n"], input=item.content, text=True, capture_output=True)
        assert result.returncode == 0, item.path + "\n" + result.stderr
        if "/usr/bin/tool" in item.content:
            assert "'hello $(rm -rf /) `id`'" in item.content
    openrc = by_target(artifacts, "openrc")
    script = next(item.content for item in openrc if item.path.endswith("/quoted"))
    assert "need net" in script
    assert "unitbridge: generated" in script
    assert "unitbridge-id: quoted.service" in script


def test_oneshot_forking_notify_and_dependencies():
    text = """
    [Unit]
    Description=Nightly
    Requires=cache-warmer.service
    After=missing.service
    [Service]
    Type=oneshot
    RemainAfterExit=yes
    ExecStart=/usr/bin/backup-nightly --run
    [Install]
    WantedBy=multi-user.target
    """
    _spec, artifacts, warnings = render(text, "backup-nightly.service")
    s6rc = {item.path: item for item in by_target(artifacts, "s6-rc")}
    assert s6rc["etc/s6-rc/source/backup-nightly/type"].content == "oneshot\n"
    assert "etc/s6-rc/source/backup-nightly/dependencies.d/cache-warmer" in s6rc
    assert not any("missing" in path for path in s6rc)
    assert any("missing.service" in note for note in warnings)
    dinit = next(item.content for item in by_target(artifacts, "dinit") if item.path.endswith("/backup-nightly"))
    assert "depends-on: cache-warmer" in dinit
    assert "depends-on: net" not in dinit
    shepherd = next(item.content for item in by_target(artifacts, "shepherd") if item.path.endswith(".scm"))
    assert "#:one-shot? #t" in shepherd
    assert "cache-warmer" in shepherd
    runit_down = [item for item in by_target(artifacts, "runit") if item.path.endswith("/down")]
    assert runit_down == []
    link = next(item for item in by_target(artifacts, "runit") if item.is_link)
    assert link.link_target.endswith("/etc/sv/backup-nightly")


def test_disabled_unit_has_down_file_and_no_enable_link():
    text = "[Service]\nType=simple\nExecStart=/usr/bin/cache-warmer\nRestart=no\n"
    _spec, artifacts, _warnings = render(text, "cache-warmer.service", enabled=False)
    assert any(item.path.endswith("/down") for item in by_target(artifacts, "runit"))
    assert not any(item.is_link for item in by_target(artifacts, "openrc"))
    assert not any(item.is_link for item in by_target(artifacts, "finit"))


def test_notify_finit_and_forking_pid():
    notify = "[Service]\nType=notify\nExecStart=/usr/bin/notify-gateway --serve\n"
    _spec, artifacts, _warnings = render(notify, "notify-gateway.service")
    conf = next(item.content for item in by_target(artifacts, "finit") if item.path.endswith(".conf"))
    assert "notify:systemd" in conf
    forking = "[Service]\nType=forking\nPIDFile=/run/metrics-agent.pid\nExecStart=/usr/bin/metrics-agent --daemon\n"
    _spec, artifacts, _warnings = render(forking, "metrics-agent.service")
    conf = next(item.content for item in by_target(artifacts, "finit") if item.path.endswith(".conf"))
    assert "pid:!/run/metrics-agent.pid" in conf
    dinit = next(item.content for item in by_target(artifacts, "dinit") if not item.path.endswith(".run"))
    assert "type = bgprocess" in dinit
    assert "pid-file = /run/metrics-agent.pid" in dinit


def test_service_name_folds_instance():
    assert service_name_of("queue-worker@mail.service") == "queue-worker-mail"
