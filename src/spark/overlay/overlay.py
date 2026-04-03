from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
import urllib.parse
import tkinter as tk



def _load_dotenv_if_available() -> None:
    if os.getenv("NO_DOTENV", "0") == "1":
        return
    try:
        from dotenv import load_dotenv, find_dotenv

        load_dotenv(find_dotenv(usecwd=True))
    except Exception:
        pass


def _admin_token() -> str:
    return (os.getenv("SPARK_ADMIN_TOKEN", "") or "").strip()


def _poll_url() -> str:
    base = (os.getenv("SPARK_API_BASE", "http://127.0.0.1:8787") or "http://127.0.0.1:8787").rstrip("/")
    return base + "/observer/suggestions?unseen_only=1&limit=1"


def _ack_url() -> str:
    base = (os.getenv("SPARK_API_BASE", "http://127.0.0.1:8787") or "http://127.0.0.1:8787").rstrip("/")
    return base + "/observer/suggestions/ack"


def _chat_url() -> str:
    base = (os.getenv("SPARK_API_BASE", "http://127.0.0.1:8787") or "http://127.0.0.1:8787").rstrip("/")
    return base + "/observer/chat"


def _http_get_json(url: str) -> dict:
    req = urllib.request.Request(url, method="GET")
    tok = _admin_token()
    if tok:
        req.add_header("X-Admin-Token", tok)
    timeout_s = float(os.getenv("OVERLAY_HTTP_TIMEOUT_SEC", "15") or 15)
    timeout_s = max(2.0, min(timeout_s, 120.0))
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        raw = resp.read().decode("utf-8", errors="ignore")
    try:
        return json.loads(raw)
    except Exception:
        return {"raw": raw}


def _http_post_json(url: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    tok = _admin_token()
    if tok:
        req.add_header("X-Admin-Token", tok)
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=5) as resp:
        raw = resp.read().decode("utf-8", errors="ignore")
    try:
        return json.loads(raw)
    except Exception:
        return {"raw": raw}


class OverlayApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        # Slight transparency; may be ignored on some setups.
        try:
            self.root.attributes("-alpha", 0.92)
        except Exception:
            pass

        self.root.configure(bg="#111827")

        header = tk.Frame(self.root, bg="#111827")
        header.pack(fill="x")

        self._drag_start = None
        self._user_moved = False

        def _on_drag_start(e):
            try:
                self._mark_interaction()
            except Exception:
                pass
            self._drag_start = (e.x_root, e.y_root)

        def _on_drag_move(e):
            if not self._drag_start:
                return
            try:
                dx = int(e.x_root - self._drag_start[0])
                dy = int(e.y_root - self._drag_start[1])
                x = int(self.root.winfo_x()) + dx
                y = int(self.root.winfo_y()) + dy
                self.root.geometry(f"+{x}+{y}")
                self._drag_start = (e.x_root, e.y_root)
                self._user_moved = True
            except Exception:
                pass

        def _on_drag_end(_e):
            self._drag_start = None

        header.bind("<ButtonPress-1>", _on_drag_start)
        header.bind("<B1-Motion>", _on_drag_move)
        header.bind("<ButtonRelease-1>", _on_drag_end)

        title = tk.Label(
            header,
            text="Spark",
            bg="#111827",
            fg="#9CA3AF",
            padx=12,
            pady=6,
            font=("Segoe UI", 9),
            anchor="w",
        )
        title.pack(side="left", fill="x", expand=True)

        title.bind("<ButtonPress-1>", _on_drag_start)
        title.bind("<B1-Motion>", _on_drag_move)
        title.bind("<ButtonRelease-1>", _on_drag_end)

        close_btn = tk.Button(
            header,
            text="✕",
            command=lambda: (self._mark_interaction(), self.hide()),
            bg="#111827",
            fg="#F9FAFB",
            activebackground="#111827",
            activeforeground="#F9FAFB",
            bd=0,
            highlightthickness=0,
            padx=10,
            pady=4,
            font=("Segoe UI", 10, "bold"),
        )
        close_btn.pack(side="right")

        # Suggestions feed (nudges)
        self.suggestions = tk.Text(
            self.root,
            height=6,
            width=60,
            bg="#111827",
            fg="#E5E7EB",
            padx=12,
            pady=10,
            font=("Segoe UI", 10),
            wrap="word",
            bd=0,
            highlightthickness=0,
        )
        self.suggestions.pack(fill="both", expand=False)
        self.suggestions.config(state="disabled")

        sep = tk.Frame(self.root, height=1, bg="#374151")
        sep.pack(fill="x", padx=12, pady=(0, 0))

        # Chat transcript
        self.chat = tk.Text(
            self.root,
            height=10,
            width=60,
            bg="#0b1220",
            fg="#F9FAFB",
            padx=12,
            pady=10,
            font=("Segoe UI", 10),
            wrap="word",
            bd=0,
            highlightthickness=0,
        )
        self.chat.pack(fill="both", expand=True)
        self.chat.config(state="disabled")

        bottom = tk.Frame(self.root, bg="#111827")
        bottom.pack(fill="x")

        self.entry = tk.Entry(
            bottom,
            bg="#0b1220",
            fg="#F9FAFB",
            insertbackground="#F9FAFB",
            relief="flat",
            font=("Segoe UI", 10),
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=(12, 6), pady=(0, 10))

        self.send_btn = tk.Button(
            bottom,
            text="Send",
            command=self._on_send,
            bg="#2563EB",
            fg="#F9FAFB",
            relief="flat",
            font=("Segoe UI", 10),
            padx=10,
            pady=4,
        )
        self.send_btn.pack(side="right", padx=(6, 12), pady=(0, 10))

        self.click_to_dismiss = (os.getenv("OVERLAY_CLICK_TO_DISMISS", "0") or "0").strip() in {"1", "true", "yes", "on"}
        self.esc_to_dismiss = (os.getenv("OVERLAY_ESC_TO_DISMISS", "1") or "1").strip() in {"1", "true", "yes", "on"}
        self.autohide = (os.getenv("OVERLAY_AUTOHIDE", "1") or "1").strip() in {"1", "true", "yes", "on"}
        self.hide_on_idle = (os.getenv("OVERLAY_HIDE_ON_IDLE", "0") or "0").strip().lower() in {"1", "true", "yes", "on"}

        if self.esc_to_dismiss:
            self.root.bind("<Escape>", lambda e: self.hide())
        if self.click_to_dismiss:
            self.root.bind("<Button-1>", lambda e: self.hide())

        self.entry.bind("<Return>", lambda e: self._on_send())

        self.hide()

        self.show_on_start = (os.getenv("OVERLAY_SHOW_ON_START", "1") or "1").strip().lower() in {"1", "true", "yes", "on"}
        if self.show_on_start:
            # Show a minimal prompt so the chat UI is discoverable.
            self.root.after(50, lambda: self._append_chat("assistant", "Ready. Type a message and press Enter."))

        # Load chat history from server (best-effort)
        self.history_limit = int(os.getenv("OVERLAY_CHAT_HISTORY_LIMIT", "50") or 50)
        self.history_limit = max(0, min(self.history_limit, 500))
        if self.history_limit > 0:
            self.root.after(100, self._load_history)

        self.display_sec = int(os.getenv("OVERLAY_DISPLAY_SEC", "15") or 15)
        self.display_sec = max(3, min(self.display_sec, 120))

        self.interaction_idle_sec = int(os.getenv("OVERLAY_INTERACTION_IDLE_SEC", "10") or 10)
        self.interaction_idle_sec = max(1, min(self.interaction_idle_sec, 600))
        self._last_interaction_ts = time.time()
        self._hide_after_id = None

        self._stop = False
        self._current_id = None

        t = threading.Thread(target=self._poll_loop, daemon=True)
        t.start()

        # Any interaction should keep the overlay visible.
        for ev in ("<Key>", "<Button>", "<Motion>", "<FocusIn>"):
            try:
                self.root.bind(ev, lambda e: self._mark_interaction())
            except Exception:
                pass

    def _mark_interaction(self):
        self._last_interaction_ts = time.time()

    def _maybe_hide(self):
        if (not self.autohide) and (not self.hide_on_idle):
            return
        age = time.time() - float(self._last_interaction_ts or 0)
        if age < float(self.interaction_idle_sec):
            # user is active; re-check soon
            try:
                self._hide_after_id = self.root.after(500, self._maybe_hide)
            except Exception:
                pass
            return
        self.hide()

    def _append_chat(self, role: str, text: str):
        t = (text or "").strip()
        if not t:
            return
        prefix = "You" if role == "user" else "Spark"
        line = f"{prefix}: {t}\n"
        try:
            self.chat.config(state="normal")
            self.chat.insert("end", line)
            self.chat.see("end")
            self.chat.config(state="disabled")
        except Exception:
            pass

    def _append_suggestion(self, text: str):
        t = (text or "").strip()
        if not t:
            return
        line = f"NUDGE: {t}\n\n"
        try:
            self.suggestions.config(state="normal")
            self.suggestions.insert("end", line)
            self.suggestions.see("end")
            self.suggestions.config(state="disabled")
        except Exception:
            pass

    def _history_url(self) -> str:
        base = (os.getenv("SPARK_API_BASE", "http://127.0.0.1:8787") or "http://127.0.0.1:8787").rstrip("/")
        q = urllib.parse.urlencode({"limit": str(int(self.history_limit))})
        return base + "/observer/chat/history?" + q

    def _load_history(self):
        try:
            data = _http_get_json(self._history_url())
            items = data.get("items") or []
            # server returns newest-first; render oldest-first
            for it in reversed(items):
                role = str(it.get("role") or "")
                text = str(it.get("text") or "")
                if role in {"user", "assistant"}:
                    self._append_chat(role, text)
        except Exception:
            pass

    def show(self, text: str):
        if not text:
            return
        try:
            self._append_suggestion(text)
        except Exception:
            pass

        self._mark_interaction()

        # position: top-right with margin (unless user dragged it)
        if not getattr(self, "_user_moved", False):
            self.root.update_idletasks()
            w = self.root.winfo_reqwidth()
            h = self.root.winfo_reqheight()
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            x = max(0, sw - w - 20)
            y = 20
            self.root.geometry(f"{w}x{h}+{x}+{y}")

        try:
            self.root.deiconify()
        except Exception:
            pass

        # auto-hide / hide-on-idle
        if self.autohide or self.hide_on_idle:
            try:
                if self._hide_after_id is not None:
                    self.root.after_cancel(self._hide_after_id)
            except Exception:
                pass
            self._hide_after_id = self.root.after(self.display_sec * 1000, self._maybe_hide)

    def _on_send(self):
        msg = (self.entry.get() or "").strip()
        if not msg:
            return
        self.entry.delete(0, "end")
        self._mark_interaction()
        self._append_chat("user", msg)
        self.root.deiconify()

        def _bg():
            try:
                include_ctx = int(os.getenv("OVERLAY_CHAT_INCLUDE_CONTEXT", "1") or 1)
                resp = _http_post_json(_chat_url(), {"message": msg, "include_context": include_ctx})
                reply = (resp.get("reply") or "").strip() or "(no reply)"
            except Exception as e:
                reply = f"chat_error: {e}"
            self.root.after(0, lambda r=reply: self._append_chat("assistant", r))

        threading.Thread(target=_bg, daemon=True).start()

    def hide(self):
        try:
            self.root.withdraw()
        except Exception:
            pass

    def _poll_loop(self):
        while not self._stop:
            try:
                data = _http_get_json(_poll_url())
                items = data.get("items") or []
                if items:
                    item = items[0]
                    sid = item.get("id")
                    text = (item.get("text") or "").strip()
                    if sid and sid != self._current_id and text:
                        self._current_id = sid
                        # mark seen immediately so it doesn't repeat
                        try:
                            _http_post_json(_ack_url(), {"ids": [int(sid)]})
                        except Exception:
                            pass
                        self.root.after(0, lambda t=text: self.show(t))
            except Exception:
                pass
            time.sleep(1.0)

    def run(self):
        self.root.mainloop()


def main() -> int:
    _load_dotenv_if_available()
    app = OverlayApp()
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
