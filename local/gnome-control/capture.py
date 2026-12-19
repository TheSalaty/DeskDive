"""Read-only DeskDive MCP capture. No RemoteDesktop grant is shared."""

import base64
import json
import os
import subprocess as sp
import threading
from pathlib import Path

HOME = Path.home()
CFG = HOME / ".config/deskdive/observe.toml"
DESK = [
    str(HOME / ".local/bin/deskdive"),
    "mcp",
    "--session",
    "wayland",
    "--config",
    str(CFG),
]


def image_type(data):
    raw = base64.b64decode(data, validate=True)
    if raw.startswith(b"\xff\xd8\xff") and raw.endswith(b"\xff\xd9"):
        return "image/jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    raise ValueError("Unbekanntes Bildschirmformat.")


def capture():
    env = os.environ.copy()
    env["DESKDIVE_WAYLAND_RESTORE"] = "1"
    for k in ("DESKDIVE_WAYLAND_INPUT", "DESKDIVE_WAYLAND_MONITOR"):
        env.pop(k, None)
    with sp.Popen(
        DESK, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL, env=env, text=True
    ) as p:
        timer = threading.Timer(110, p.kill)
        timer.start()
        try:

            def call(i, method, params):
                print(
                    json.dumps(dict(jsonrpc="2.0", id=i, method=method, params=params)),
                    file=p.stdin,
                    flush=True,
                )
                line = p.stdout.readline()
                if not line:
                    raise RuntimeError(
                        "DeskDive hat keine Verbindung zum Bildschirm. Bitte Freigabe prüfen."
                    )
                obj = json.loads(line)
                if "error" in obj:
                    raise RuntimeError(obj["error"]["message"])
                return obj["result"]

            call(1, "initialize", {})
            result = call(
                2,
                "tools/call",
                dict(name="desktop_observe", arguments={"max_size": [1568, 882]}),
            )
            item = next((x for x in result["content"] if x["type"] == "image"), None)
            if not item:
                raise RuntimeError("Kein Bild erhalten. Bitte einen Monitor freigeben.")
            if image_type(item["data"]) != item.get("mimeType"):
                raise ValueError(
                    "Das Bildformat stimmt nicht mit der Aufnahme überein."
                )
            return item["data"]
        finally:
            timer.cancel()
            p.stdin.close()
            try:
                p.wait(2)
            except sp.TimeoutExpired:
                p.kill()
