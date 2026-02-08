#!/usr/bin/env python3
"""
aiohttp + evdev uinput server (static HTML)

- HTTP:
    GET /            -> static/index.html
    GET /static/...  -> static assets
- WS:
    GET /ws          -> JSON events → /dev/uinput

Run:
  uv run ws_uinput_server.py
"""

import os
import sys
import json
import stat
from pathlib import Path
from urllib.parse import parse_qs

from aiohttp import web, WSMsgType
from evdev import UInput, ecodes as e


# ---------------- Config ----------------

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8765"))
TOKEN = os.environ.get("TOKEN", "")
REL_CLAMP = 127

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
INDEX_FILE = STATIC_DIR / "index.html"


# ---------------- /dev/uinput checks ----------------

def require_uinput():
    if not os.path.exists("/dev/uinput"):
        raise SystemExit("ERROR: /dev/uinput does not exist. Try: sudo modprobe uinput")
    stinfo = os.stat("/dev/uinput")
    if not stat.S_ISCHR(stinfo.st_mode):
        raise SystemExit("ERROR: /dev/uinput exists but is not a character device.")
    if not os.access("/dev/uinput", os.R_OK | os.W_OK):
        raise SystemExit("ERROR: insufficient permissions for /dev/uinput (run with sudo or fix udev).")


# ---------------- uinput device ----------------

KEY_NAMES = [
    *[f"KEY_{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"],
    "KEY_1","KEY_2","KEY_3","KEY_4","KEY_5","KEY_6","KEY_7","KEY_8","KEY_9","KEY_0",
    "KEY_MINUS","KEY_EQUAL","KEY_LEFTBRACE","KEY_RIGHTBRACE","KEY_BACKSLASH",
    "KEY_SEMICOLON","KEY_APOSTROPHE","KEY_GRAVE","KEY_COMMA","KEY_DOT","KEY_SLASH",
    "KEY_SPACE","KEY_ENTER","KEY_BACKSPACE","KEY_TAB","KEY_ESC",
    "KEY_LEFTSHIFT","KEY_RIGHTSHIFT","KEY_LEFTCTRL","KEY_RIGHTCTRL","KEY_LEFTALT","KEY_RIGHTALT",
    "KEY_CAPSLOCK",
    "KEY_LEFT","KEY_RIGHT","KEY_UP","KEY_DOWN",
    "KEY_HOME","KEY_END","KEY_PAGEUP","KEY_PAGEDOWN","KEY_INSERT","KEY_DELETE",
    "KEY_MUTE","KEY_VOLUMEUP","KEY_VOLUMEDOWN","KEY_ZOOM","KEY_LANGUAGE","KEY_CYCLEWINDOWS",
    "KEY_SUBTITLE","KEY_PLAYPAUSE"
]

def code_from_name(name: str):
    return getattr(e, name, None)

def clamp(n: int, lo: int, hi: int) -> int:
    return lo if n < lo else hi if n > hi else n

def make_uinput():
    key_codes = [c for c in (code_from_name(n) for n in KEY_NAMES) if isinstance(c, int)]
    cap = {
        e.EV_KEY: key_codes + [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE],
        e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL, e.REL_HWHEEL],
    }
    return UInput(cap, name="ws-uinput-bridge", bustype=e.BUS_VIRTUAL)


# ---------------- HTTP handlers ----------------

async def index(request: web.Request):
    if not INDEX_FILE.exists():
        return web.Response(status=500, text="index.html not found")
    return web.FileResponse(INDEX_FILE)


# ---------------- WebSocket handler ----------------

async def ws_endpoint(request: web.Request):
    if TOKEN:
        qs = parse_qs(request.query_string)
        tok = (qs.get("token") or [""])[0]
        if tok != TOKEN:
            return web.Response(status=401, text="bad token")

    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)

    ui: UInput = request.app["uinput"]

    async for msg in ws:
        if msg.type != WSMsgType.TEXT:
            continue

        try:
            obj = json.loads(msg.data)
        except Exception:
            continue

        if not isinstance(obj, dict):
            continue

        t = obj.get("t")

        try:
            if t in ("key", "btn"):
                code = code_from_name(obj.get("code", ""))
                if isinstance(code, int):
                    v = 1 if obj.get("v") else 0
                    ui.write(e.EV_KEY, int(code), v)
                    ui.syn()

            elif t == "rel":
                dx = clamp(int(obj.get("dx", 0)), -REL_CLAMP, REL_CLAMP)
                dy = clamp(int(obj.get("dy", 0)), -REL_CLAMP, REL_CLAMP)
                if dx:
                    ui.write(e.EV_REL, e.REL_X, dx)
                if dy:
                    ui.write(e.EV_REL, e.REL_Y, dy)
                if dx or dy:
                    ui.syn()

            elif t == "wheel":
                v = int(obj.get("v", 0))
                h = int(obj.get("h", 0))
                if v:
                    ui.write(e.EV_REL, e.REL_WHEEL, v)
                if h:
                    ui.write(e.EV_REL, e.REL_HWHEEL, h)
                if v or h:
                    ui.syn()
        except Exception:
            pass

    return ws


# ---------------- Main ----------------

def main():
    require_uinput()
    ui = make_uinput()

    app = web.Application()
    app["uinput"] = ui

    # Routes
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_endpoint)

    # Static files (optional future CSS/JS)
    app.router.add_static("/static/", STATIC_DIR, show_index=False)

    print(f"UI: http://{HOST}:{PORT}/")
    print(f"WS: ws://{HOST}:{PORT}/ws")
    if TOKEN:
        print("TOKEN enabled: add ?token=...")

    try:
        web.run_app(app, host=HOST, port=PORT)
    finally:
        ui.close()


if __name__ == "__main__":
    main()
