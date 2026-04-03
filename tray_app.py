# =========================
# tray_app.py
# =========================
from __future__ import annotations

import os
import webbrowser

import requests
import pystray
from pystray import MenuItem as item
from PIL import Image, ImageDraw

API = "http://127.0.0.1:8787"


def _icon():
    img = Image.new("RGB", (64, 64), (35, 35, 35))
    d = ImageDraw.Draw(img)
    d.ellipse((16, 16, 48, 48), fill=(220, 220, 220))
    return img


def api_get(path: str):
    try:
        r = requests.get(API + path, timeout=2)
        return r.json()
    except Exception:
        return None


def api_post(path: str, payload: dict | None = None):
    try:
        r = requests.post(API + path, json=(payload or {}), timeout=5)
        # Some endpoints might return plain text later; guard lightly
        try:
            return r.json()
        except Exception:
            return {"ok": r.ok, "text": r.text}
    except Exception as e:
        return {"ok": False, "message": f"Core not reachable ({e}). Is `spark serve` running?"}


# NOTE: pystray will call this with the menu item as an argument
def status_label(_item):
    s = api_get("/status")
    if not s:
        return "Status: Core OFF"
    if s.get("monitoring") and s.get("paused"):
        return "Status: Paused"
    if s.get("monitoring"):
        return "Status: Monitoring"
    return "Status: Stopped"


def start(_icon, _item):
    api_post("/monitor/start")


def pause(_icon, _item):
    api_post("/monitor/pause")


def resume(_icon, _item):
    api_post("/monitor/resume")


def panic(_icon, _item):
    api_post("/panic")


def open_logs(_icon, _item):
    path = os.path.abspath("logs")
    os.makedirs(path, exist_ok=True)
    os.startfile(path)


def assist_now(_icon, _item):
    res = api_post("/assist")
    text = res.get("text") or res.get("message") or ""
    if not text:
        text = str(res)
    webbrowser.open("data:text/plain," + text)


def open_ui(_icon, _item):
    webbrowser.open(API + "/ui")


def exit_tray(icon, _item):
    # A-mode: tray exits only, core keeps running
    icon.stop()


menu = pystray.Menu(
    item(status_label, None, enabled=False),
    item("Open Prompt UI", open_ui),
    item("Start monitoring", start),
    item("Pause monitoring", pause),
    item("Resume monitoring", resume),
    item("Assist now", assist_now),
    item("Open logs", open_logs),
    item("Panic (hard stop monitor)", panic),
    item("Exit tray (core stays on)", exit_tray),
)

icon = pystray.Icon("Spark", _icon(), "Spark", menu)
icon.run()
