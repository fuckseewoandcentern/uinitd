from pathlib import Path

from unitbridge.parser import is_template, parse_unit


def test_quotes_prefixes_and_specifiers():
    text = """
    [Service]
    ExecStart=-/usr/bin/tool --msg "hello $(rm -rf /)"
    ExecStart=@/usr/bin/true realname extra
    Environment="WARM_PATH=/var/cache/docs" PLAIN=1
    """
    spec = parse_unit(text, "demo.service", "demo.service")
    assert spec.commands[0].ignore_failure is True
    assert spec.commands[0].argv == ["/usr/bin/tool", "--msg", "hello $(rm -rf /)"]
    assert spec.commands[1].executable == "/usr/bin/true"
    assert spec.commands[1].argv == ["realname", "extra"]
    assert ("WARM_PATH", "/var/cache/docs") in spec.environment
    assert ("PLAIN", "1") in spec.environment


def test_continuation_and_instance():
    text = """
    [Service]
    ExecStart=/usr/bin/queue-worker \\
        --name %i \\
        --queue /var/spool/%I
    """
    spec = parse_unit(text, "queue-worker@var-spool.service", "queue.service")
    assert spec.commands[0].argv == [
        "/usr/bin/queue-worker",
        "--name",
        "var-spool",
        "--queue",
        "/var/spool/var/spool",
    ]


def test_dropin_resets_execstart():
    base = "[Service]\nExecStart=/usr/bin/old --a\n"
    dropin = "[Service]\nExecStart=\nExecStart=/usr/bin/new --fresh\n"
    spec = parse_unit(base + dropin, "demo.service", "demo.service")
    assert [command.executable for command in spec.commands] == ["/usr/bin/new"]
    assert spec.commands[0].argv[-1] == "--fresh"


def test_template_name_and_warnings():
    assert is_template("queue-worker@.service")
    assert not is_template("queue-worker@mail.service")
    spec = parse_unit(
        "[Service]\nType=notify\nProtectSystem=strict\nExecStart=/usr/bin/gw\nWatchdogSec=30\n",
        "gw.service",
        "gw.service",
    )
    blob = "\n".join(spec.warnings)
    assert "ProtectSystem" in blob
    assert "WatchdogSec" in blob
    assert "notify" in blob


def test_examples_parse():
    root = Path(__file__).resolve().parents[1] / "unitbridge" / "examples"
    for path in root.glob("*.service"):
        parse_unit(path.read_text(encoding="utf-8"), path.name, str(path))
