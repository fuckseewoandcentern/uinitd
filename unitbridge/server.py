"""Local console. It never executes a unit, and it only writes inside the sandbox."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse
import json
import os
import re

from unitbridge.engine import EXAMPLES, Engine
from unitbridge.fsio import safe_path
from unitbridge.layout import Layout
from unitbridge.model import TARGET_LABELS, service_name_of
from unitbridge.parser import parse_unit
from unitbridge.render import render_unit


ASSET = Path(__file__).resolve().parent / "assets" / "index.html"
UNIT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@+-]{0,180}\.service$")
MAX_BODY = 256_000


def serve(engine: Engine, host: str, port: int) -> None:
    handler = lambda *args, **kwargs: Handler(engine, *args, **kwargs)  # noqa: E731
    server = ThreadingHTTPServer((host, port), handler)
    server.engine = engine  # type: ignore[attr-defined]
    print(f"页面 http://127.0.0.1:{port}")
    server.serve_forever()


class Handler(BaseHTTPRequestHandler):
    server_version = "unitbridge"

    def __init__(self, engine: Engine, *args, **kwargs) -> None:
        self.engine = engine
        super().__init__(*args, **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/":
            self._html()
            return
        if path == "/api/status":
            self._json(self.engine.status())
            return
        if path == "/api/units":
            self._json({"units": [summary(item) for item in self._reports()]})
            return
        if path == "/api/events":
            self._json({"events": list(self.engine.events)})
            return
        if path == "/api/self":
            self._json(self._self_payload())
            return
        if path.startswith("/api/units/"):
            unit_id = unquote(path[len("/api/units/") :])
            if not UNIT_NAME.fullmatch(unit_id):
                self._error(400, "单元名不合法")
                return
            report = self._find(unit_id)
            if report is None:
                self._error(404, "没有这个单元")
                return
            self._json(detail(self.engine, report))
            return
        self._error(404, "没有这个页面")

    def do_POST(self) -> None:  # noqa: N802
        if not self._same_origin():
            self._error(403, "跨站请求被拒绝")
            return
        path = urlparse(self.path).path
        try:
            if path == "/api/sync":
                self.engine.sync_once()
                self._json(self.engine.status())
                return
            if path == "/api/examples/restore":
                self._require_sandbox()
                names = self.engine.restore_examples()
                self.engine.sync_once()
                self._json({"restored": names})
                return
            if path == "/api/self/install":
                self._require_sandbox()
                self._json(self.engine.install())
                return
            if path == "/api/self/uninstall":
                self._require_sandbox()
                body = self._read_json(allow_empty=True)
                self._json(self.engine.uninstall(purge=bool(body.get("purge"))))
                return
            body = self._read_json()
            if path == "/api/preview":
                self._json(preview(self.engine, str(body.get("name") or "preview.service"), str(body.get("content") or "")))
                return
            if path == "/api/units":
                self._require_sandbox()
                name = str(body.get("name") or "")
                content = str(body.get("content") or "")
                if not UNIT_NAME.fullmatch(name):
                    self._error(400, "单元名需要像 cache-warmer.service 这样")
                    return
                if not content.strip():
                    self._error(400, "单元内容是空的")
                    return
                self.engine.write_unit(name, content)
                self.engine.sync_once()
                self._json({"id": name, "status": self.engine.status()})
                return
        except PermissionError as exc:
            self._error(403, str(exc))
            return
        except FileNotFoundError as exc:
            self._error(404, str(exc))
            return
        except ValueError as exc:
            self._error(400, str(exc))
            return
        self._error(404, "没有这个接口")

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._same_origin():
            self._error(403, "跨站请求被拒绝")
            return
        path = urlparse(self.path).path
        if not path.startswith("/api/units/"):
            self._error(404, "没有这个接口")
            return
        unit_id = unquote(path[len("/api/units/") :])
        if not UNIT_NAME.fullmatch(unit_id):
            self._error(400, "单元名不合法")
            return
        try:
            self._require_sandbox()
            self.engine.delete_unit(unit_id)
            self.engine.sync_once()
        except PermissionError as exc:
            self._error(403, str(exc))
            return
        except FileNotFoundError as exc:
            self._error(404, str(exc))
            return
        self._json(self.engine.status())

    def _reports(self):
        if self.engine.result is None:
            return []
        return self.engine.result.reports

    def _find(self, unit_id: str):
        for report in self._reports():
            if report.unit_id == unit_id:
                return report
        return None

    def _self_payload(self) -> dict:
        record = self.engine.registry.managed.get("unitbridge.service") or {}
        files = []
        for item in record.get("files") or []:
            files.append(
                {
                    "target": item.get("target") or "",
                    "path": item.get("path"),
                    "symlink": bool(item.get("symlink")),
                    "content": read_generated(self.engine.config.root, item),
                }
            )
        return {
            "installed": bool(record),
            "serviceName": "unitbridge",
            "description": "盯着 systemd 单元目录，生成并删除对应的 init 服务",
            "files": files,
            "exampleDir": str(EXAMPLES),
        }

    def _html(self) -> None:
        data = ASSET.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, message: str) -> None:
        data = json.dumps({"error": message}, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self, allow_empty: bool = False) -> dict:
        if self.headers.get("Content-Type", "").split(";")[0].strip() not in {"application/json", ""}:
            if not allow_empty:
                raise ValueError("需要 application/json")
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("内容超过 256KB")
        raw = self.rfile.read(length) if length else b""
        if len(raw) > MAX_BODY:
            raise ValueError("内容超过 256KB")
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("需要一个 JSON 对象")
        return data

    def _same_origin(self) -> bool:
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            return False
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return urlparse(origin).netloc == (self.headers.get("Host") or "")

    def _require_sandbox(self) -> None:
        if not self.engine.config.sandbox_write:
            raise PermissionError("系统模式下页面不能改单元，只能查看")


def summary(report) -> dict:
    return {
        "id": report.unit_id,
        "serviceName": report.service_name,
        "description": report.description,
        "type": report.service_type,
        "restart": report.restart,
        "enabled": report.enabled,
        "user": report.user,
        "state": report.state,
        "message": report.message,
        "warningCount": len(report.warnings),
        "source": report.source,
    }


def detail(engine: Engine, report) -> dict:
    files = []
    for item in report.files:
        files.append(
            {
                "target": item.get("target") or "",
                "label": TARGET_LABELS.get(item.get("target") or "", item.get("target") or ""),
                "path": item.get("path"),
                "symlink": bool(item.get("symlink")),
                "executable": False,
                "content": read_generated(engine.config.root, item),
            }
        )
    return {
        "id": report.unit_id,
        "state": report.state,
        "message": report.message,
        "enabled": report.enabled,
        "warnings": report.warnings,
        "source": report.source,
        "sourceText": report.source_text,
        "summary": {
            "description": report.description,
            "type": report.service_type,
            "restart": report.restart,
            "user": report.user,
            "serviceName": report.service_name,
        },
        "files": files,
    }


def preview(engine: Engine, name: str, content: str) -> dict:
    if not UNIT_NAME.fullmatch(name):
        raise ValueError("单元名需要像 cache-warmer.service 这样")
    if len(content.encode("utf-8")) > MAX_BODY:
        raise ValueError("内容超过 256KB")
    spec = parse_unit(content, name, f"preview:{name}")
    spec.service_name = service_name_of(name)
    spec.enabled = bool(spec.wanted_by or spec.required_by)
    layout = Layout(tuple(engine.config.targets), native=engine.config.layout_native())
    artifacts, warnings = render_unit(spec, layout=layout, names={name: spec.service_name}, digest="preview")
    return {
        "id": name,
        "state": "preview",
        "message": "只是预览，没有写入",
        "enabled": spec.enabled,
        "warnings": warnings,
        "source": "preview",
        "sourceText": content,
        "summary": {
            "description": spec.description,
            "type": spec.service_type,
            "restart": spec.restart,
            "user": spec.user,
            "serviceName": spec.service_name,
        },
        "files": [
            {
                "target": item.target,
                "label": TARGET_LABELS.get(item.target, item.target),
                "path": item.path,
                "symlink": item.is_link,
                "content": item.content if not item.is_link else f"-> {item.link_target}",
            }
            for item in artifacts
        ],
    }


def read_generated(root: Path, record: dict) -> str:
    try:
        path = safe_path(root, str(record.get("path") or ""))
    except ValueError:
        return ""
    if record.get("symlink"):
        if path.is_symlink():
            return "-> " + os.readlink(path)
        return ""
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")[:200_000]
