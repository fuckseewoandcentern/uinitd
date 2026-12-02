"""Command line for one-shot conversion, the daemon, and the local console."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from pathlib import Path

from uinitd import __version__
from uinitd.i18n import t
from uinitd.config import load_config
from uinitd.detect import detect
from uinitd.engine import Engine, watch_forever
from uinitd.install import install_self, uninstall_self
from uinitd.layout import Layout
from uinitd.model import ALL_TARGETS, TARGET_LABELS, service_name_of
from uinitd.parser import parse_unit, read_unit
from uinitd.render import render_unit
from uinitd.state import Registry


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--lang" in raw:
        index = raw.index("--lang")
        if index + 1 < len(raw):
            os.environ["UINITD_LANG"] = raw[index + 1]
    parser = argparse.ArgumentParser(
        prog="uinitd",
        description=t("cli_description"),
    )
    parser.add_argument("--version", action="version", version=f"uinitd {__version__}")
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--config", type=Path)
    shared.add_argument("--system", action="store_true", help=t("help_system"))
    shared.add_argument("--force-live-paths", action="store_true", help=t("help_force"))
    shared.add_argument("--root", type=Path, help=t("help_root"))
    shared.add_argument("--watch", action="append", type=Path, help=t("help_watch"))
    shared.add_argument("--target", action="append", choices=ALL_TARGETS, help=t("help_target"))
    shared.add_argument("--live", action="store_true", help=t("help_live"))
    shared.add_argument("--lang", choices=["en", "zh"], help=t("help_lang"))
    sub = parser.add_subparsers(dest="command", required=True)

    detect_cmd = sub.add_parser("detect", help=t("help_detect"))
    detect_cmd.add_argument("--lang", choices=["en", "zh"], help=t("help_lang"))

    convert = sub.add_parser("convert", help=t("help_convert"))
    convert.add_argument("--lang", choices=["en", "zh"], help=t("help_lang"))
    convert.add_argument("unit", type=Path)
    convert.add_argument("--target", action="append", choices=ALL_TARGETS)
    convert.add_argument("--json", action="store_true")
    convert.add_argument("--native", choices=["openrc", "sysv"])

    sub.add_parser("sync", parents=[shared], help=t("help_sync"))
    sub.add_parser("daemon", parents=[shared], help=t("help_daemon"))
    serve = sub.add_parser("serve", parents=[shared], help=t("help_serve"))
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8742)

    sub.add_parser("install", parents=[shared], help=t("help_install"))
    uninstall = sub.add_parser("uninstall", parents=[shared], help=t("help_uninstall"))
    uninstall.add_argument("--purge", action="store_true", help=t("help_purge"))
    sub.add_parser("status", parents=[shared], help=t("help_status"))

    args = parser.parse_args(argv)
    if args.command == "detect":
        found = detect()
        print(f"pid1={found.pid1}")
        print(f"native={found.native or '-'}")
        print(found.detail)
        return 0
    if args.command == "convert":
        return _convert(args)
    config = _config_from(args)
    engine = Engine(config)
    if args.command == "sync":
        engine.bootstrap()
        _print_result(engine)
        return 0
    if args.command == "status":
        engine.registry.load()
        print(json.dumps(_status_blob(engine), ensure_ascii=False, indent=2))
        return 0
    if args.command == "install":
        engine.bootstrap()
        summary = install_self(config, engine.registry)
        print(t("wrote_files", count=len(summary["written"]), conflicts=len(summary["conflicts"])))
        for item in summary["conflicts"]:
            print(t("conflict_path", path=item), file=sys.stderr)
        return 1 if summary["conflicts"] else 0
    if args.command == "uninstall":
        engine.registry.load()
        summary = uninstall_self(config, engine.registry, purge=args.purge)
        print(t("uninstalled", removed=len(summary["removed"]), purged=len(summary["purged"])))
        return 0
    if args.command == "daemon":
        engine.bootstrap()
        _print_result(engine)
        watch_forever(engine, threading.Event())
        return 0
    if args.command == "serve":
        from uinitd.server import serve as serve_app

        engine.bootstrap()
        _print_result(engine)
        stop = threading.Event()
        thread = threading.Thread(target=watch_forever, args=(engine, stop), name="uinitd-watch", daemon=True)
        thread.start()
        try:
            serve_app(engine, args.host, args.port)
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
        return 0
    parser.error(t("unknown_command", command=args.command))
    return 2


def _config_from(args: argparse.Namespace):
    config = load_config(args.config, system=args.system, force=args.force_live_paths)
    if args.root:
        config.root = args.root.resolve()
        config.sandbox_write = config.root != Path("/")
        config.seed_examples = config.sandbox_write
        config.install_self_on_start = True
    if args.watch:
        config.watch = [item.resolve() for item in args.watch]
        config.enable_dirs = list(config.watch)
    if args.target:
        config.targets = list(args.target)
    if args.live:
        config.manage_live = True
    if config.root.resolve() == Path("/") and detect().native is None and not args.force_live_paths and not args.system:
        raise SystemExit(t("refuse_root"))
    if args.system and config.root.resolve() != Path("/") and not args.root:
        pass
    return config


def _convert(args: argparse.Namespace) -> int:
    text = read_unit(args.unit) if args.unit != Path("-") else sys.stdin.read()
    unit_id = "stdin.service" if args.unit == Path("-") else args.unit.name
    spec = parse_unit(text, unit_id, str(args.unit))
    if not spec.commands:
        print(t("no_execstart"), file=sys.stderr)
        for warning in spec.warnings:
            print(t("warning_prefix", warning=warning), file=sys.stderr)
        return 1
    spec.service_name = service_name_of(unit_id)
    spec.enabled = bool(spec.wanted_by or spec.required_by)
    targets = tuple(args.target or ALL_TARGETS)
    artifacts, warnings = render_unit(
        spec,
        layout=Layout(targets, native=args.native),
        names={unit_id: spec.service_name},
        digest="convert",
    )
    if args.json:
        print(
            json.dumps(
                {
                    "warnings": warnings,
                    "files": [
                        {
                            "target": item.target,
                            "path": item.path,
                            "executable": item.executable,
                            "symlink": item.is_link,
                            "link": item.link_target,
                            "content": item.content,
                        }
                        for item in artifacts
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    for warning in warnings:
        print(t("warning_prefix", warning=warning), file=sys.stderr)
    for item in artifacts:
        label = TARGET_LABELS.get(item.target, item.target)
        print(f"===== {label} {item.path} =====")
        if item.is_link:
            print(f"link -> {item.link_target}")
        else:
            print(item.content or "", end="" if (item.content or "").endswith("\n") else "\n")
    return 0


def _print_result(engine: Engine) -> None:
    status = engine.status()
    print(t("status_root", root=status["root"]))
    print(t("status_watch", paths=", ".join(status["watch"]) or "-"))
    print(status["detail"])
    print(t("status_counts", synced=status["synced"], skipped=status["skipped"], conflicts=status["conflicts"]))


def _status_blob(engine: Engine) -> dict:
    engine.registry.load()
    return {
        "root": str(engine.config.root),
        "units": sorted(engine.registry.units),
        "managed": sorted(engine.registry.managed),
    }
