import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from unitbridge.config import sandbox_config
from unitbridge.engine import Engine
from unitbridge.server import serve


def start(tmp_path):
    config = sandbox_config(tmp_path / "home")
    engine = Engine(config)
    engine.bootstrap()
    thread = threading.Thread(target=serve, args=(engine, "127.0.0.1", 0), daemon=True)
    # serve() binds inside ThreadingHTTPServer; use a custom port via a small server instead.
    return engine


def call(port, method, path, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    request = Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urlopen(request) as response:
            return response.status, json.loads(response.read().decode())
    except HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


def test_preview_create_and_delete(tmp_path):
    from http.server import ThreadingHTTPServer
    from unitbridge.server import Handler

    config = sandbox_config(tmp_path / "home")
    engine = Engine(config)
    engine.bootstrap()
    server = ThreadingHTTPServer(("127.0.0.1", 0), lambda *args: Handler(engine, *args))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, payload = call(port, "GET", "/api/status")
        assert status == 200
        assert payload["sandbox"] is True
        assert payload["synced"] >= 4

        status, preview = call(
            port,
            "POST",
            "/api/preview",
            {"name": "edge-router.service", "content": "[Service]\nExecStart=/usr/bin/edge --msg \"$(id)\"\n"},
        )
        assert status == 200
        assert preview["state"] == "preview"
        assert not (config.watch[0] / "edge-router.service").exists()
        openrc = next(item["content"] for item in preview["files"] if item["target"] == "openrc" and item["path"].endswith(".run") or (item["target"] == "openrc" and "edge" in item["content"] and "$(id)" in item["content"]))
        assert "$(id)" in openrc

        status, created = call(
            port,
            "POST",
            "/api/units",
            {"name": "edge-router.service", "content": "[Service]\nExecStart=/usr/bin/edge-router\nRestart=always\n[Install]\nWantedBy=multi-user.target\n"},
        )
        assert status == 200
        assert (config.root / "etc/sv/edge-router/run").is_file()

        status, denied = call(port, "DELETE", "/api/units/../cache-warmer.service")
        assert status == 400
        status, denied = call(port, "POST", "/api/units", {"name": "../evil.service", "content": "x"})
        assert status == 400

        status, _gone = call(port, "DELETE", "/api/units/edge-router.service")
        assert status == 200
        assert not (config.watch[0] / "edge-router.service").exists()
        assert not (config.root / "etc/sv/edge-router/run").exists()

        status, blocked = call(
            port,
            "POST",
            "/api/units",
            {"name": "x.service", "content": "nope"},
            headers={"Origin": "https://evil.example", "Host": f"127.0.0.1:{port}"},
        )
        assert blocked["error"]
        assert status == 403
    finally:
        server.shutdown()
