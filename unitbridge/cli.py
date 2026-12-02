"""Command line for one-shot conversion, the daemon, and the local console."""

from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path

from unitbridge import __version__
from unitbridge.config import load_config
from unitbridge.detect import detect
from unitbridge.engine import Engine, watch_forever
from unitbridge.install import install_self, uninstall_self
from unitbridge.layout import Layout
from unitbridge.model import ALL_TARGETS, TARGET_LABELS, service_name_of
from unitbridge.parser import parse_unit, read_unit
from unitbridge.render import render_unit
from unitbridge.state import Registry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="unitbridge",
        description="把 systemd 服务同步成 OpenRC、runit、SysVinit、s6、s6-rc、dinit、Shepherd 和 finit。",
    )
    parser.add_argument("--version", action="version", version=f"unitbridge {__version__}")
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--config", type=Path)
    shared.add_argument("--system", action="store_true", help="写到这台机器的真实 init 目录")
    shared.add_argument("--force-live-paths", action="store_true", help="即使 pid 1 是 systemd 也允许写到 /")
    shared.add_argument("--root", type=Path, help="生成文件的根目录，结构与真实系统相同")
    shared.add_argument("--watch", action="append", type=Path, help="额外或替换的 systemd 单元目录，可重复")
    shared.add_argument("--target", action="append", choices=ALL_TARGETS, help="只生成这些 init，可重复")
    shared.add_argument("--live", action="store_true", help="文件写完后调用对应 init 的启动命令")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("detect", help="看 pid 1 是哪种 init")

    convert = sub.add_parser("convert", help="把一个单元打印成 init 脚本，不写盘")
    convert.add_argument("unit", type=Path)
    convert.add_argument("--target", action="append", choices=ALL_TARGETS)
    convert.add_argument("--json", action="store_true")
    convert.add_argument("--native", choices=["openrc", "sysv"])

    sub.add_parser("sync", parents=[shared], help="扫描一次并退出")
    sub.add_parser("daemon", parents=[shared], help="一直盯着 systemd 单元目录")
    serve = sub.add_parser("serve", parents=[shared], help="同步，并打开本地页面")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8742)

    sub.add_parser("install", parents=[shared], help="把 unitbridge 自己装成上述 init 的服务")
    uninstall = sub.add_parser("uninstall", parents=[shared], help="卸下 unitbridge 自己的服务")
    uninstall.add_argument("--purge", action="store_true", help="连同它生成的其他服务一起删掉")
    sub.add_parser("status", parents=[shared], help="看最近一次登记的结果")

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
        print(f"写入 {len(summary['written'])} 个文件，冲突 {len(summary['conflicts'])} 个")
        for item in summary["conflicts"]:
            print(f"冲突 {item}", file=sys.stderr)
        return 1 if summary["conflicts"] else 0
    if args.command == "uninstall":
        engine.registry.load()
        summary = uninstall_self(config, engine.registry, purge=args.purge)
        print(f"卸下 {len(summary['removed'])} 个自身文件，清掉 {len(summary['purged'])} 个转换文件")
        return 0
    if args.command == "daemon":
        engine.bootstrap()
        _print_result(engine)
        watch_forever(engine, threading.Event())
        return 0
    if args.command == "serve":
        from unitbridge.server import serve as serve_app

        engine.bootstrap()
        _print_result(engine)
        stop = threading.Event()
        thread = threading.Thread(target=watch_forever, args=(engine, stop), name="unitbridge-watch", daemon=True)
        thread.start()
        try:
            serve_app(engine, args.host, args.port)
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
        return 0
    parser.error(f"未知命令 {args.command}")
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
        raise SystemExit("拒绝把生成文件写到 /。这台机器的 pid 1 不是目标 init。")
    if args.system and config.root.resolve() != Path("/") and not args.root:
        pass
    return config


def _convert(args: argparse.Namespace) -> int:
    text = read_unit(args.unit) if args.unit != Path("-") else sys.stdin.read()
    unit_id = "stdin.service" if args.unit == Path("-") else args.unit.name
    spec = parse_unit(text, unit_id, str(args.unit))
    if not spec.commands:
        print("没有 ExecStart，不能生成服务", file=sys.stderr)
        for warning in spec.warnings:
            print(f"警告 {warning}", file=sys.stderr)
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
        print(f"# 警告 {warning}", file=sys.stderr)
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
    print(f"根目录 {status['root']}")
    print(f"监听 {', '.join(status['watch']) or '-'}")
    print(status["detail"])
    print(f"已同步 {status['synced']}，跳过 {status['skipped']}，冲突 {status['conflicts']}")


def _status_blob(engine: Engine) -> dict:
    engine.registry.load()
    return {
        "root": str(engine.config.root),
        "units": sorted(engine.registry.units),
        "managed": sorted(engine.registry.managed),
    }
