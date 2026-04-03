from __future__ import annotations

import time
import threading
from dataclasses import dataclass
from datetime import datetime

from ..collectors.active_window_win import get_active_window
from ..logging import log_jsonl
from ..storage.blocks import Block, insert_block


@dataclass
class MonitorState:
    last_app: str = ""
    last_title: str = ""
    last_start_ts: str = ""  # ISO timestamp when current block started


class MonitorService:
    def __init__(
        self,
        conn,
        poll_interval_sec: int,
        min_block_sec: int = 10,
        audit_log_path: str = "logs/audit.jsonl",
    ):
        self.conn = conn
        self.poll = poll_interval_sec
        self.min_block_sec = min_block_sec
        self.audit_log_path = audit_log_path

        self.state = MonitorState()
        self.running = False

        self._pause_event = threading.Event()  # set => paused
        self._stop_event = threading.Event()   # set => stop requested

    def run_forever(self) -> None:
        self.running = True
        self._stop_event.clear()
        log_jsonl(self.audit_log_path, {"type": "monitor.start"})

        while self.running and not self._stop_event.is_set():
            if self._pause_event.is_set():
                time.sleep(0.2)
                continue

            # Capture current foreground state
            app, title = get_active_window()
            now = datetime.now()

            # First observation starts a block
            if not self.state.last_start_ts:
                self.state.last_app = app
                self.state.last_title = title
                self.state.last_start_ts = now.isoformat(timespec="seconds")
                time.sleep(self.poll)
                continue

            changed = (app != self.state.last_app) or (title != self.state.last_title)

            if changed:
                # Close previous block
                start_dt = datetime.fromisoformat(self.state.last_start_ts)
                end_dt = now
                duration = int((end_dt - start_dt).total_seconds())

                if duration >= self.min_block_sec:
                    insert_block(
                        self.conn,
                        Block(
                            start_ts=self.state.last_start_ts,
                            end_ts=end_dt.isoformat(timespec="seconds"),
                            app=self.state.last_app,
                            window_title=self.state.last_title,
                            duration_sec=duration,
                        ),
                    )
                    log_jsonl(
                        self.audit_log_path,
                        {
                            "type": "monitor.block",
                            "app": self.state.last_app,
                            "window_title": self.state.last_title,
                            "duration_sec": duration,
                        },
                    )

                # Start new block
                self.state.last_app = app
                self.state.last_title = title
                self.state.last_start_ts = now.isoformat(timespec="seconds")

            time.sleep(self.poll)

        # On stop: close current open block
        self._flush_open_block()
        log_jsonl(self.audit_log_path, {"type": "monitor.stop"})

    def _flush_open_block(self) -> None:
        try:
            if not self.state.last_start_ts:
                return
            end_dt = datetime.now()
            start_dt = datetime.fromisoformat(self.state.last_start_ts)
            duration = int((end_dt - start_dt).total_seconds())

            if duration >= self.min_block_sec:
                insert_block(
                    self.conn,
                    Block(
                        start_ts=self.state.last_start_ts,
                        end_ts=end_dt.isoformat(timespec="seconds"),
                        app=self.state.last_app,
                        window_title=self.state.last_title,
                        duration_sec=duration,
                    ),
                )
                log_jsonl(
                    self.audit_log_path,
                    {
                        "type": "monitor.block",
                        "app": self.state.last_app,
                        "window_title": self.state.last_title,
                        "duration_sec": duration,
                    },
                )
        except Exception as e:
            log_jsonl(self.audit_log_path, {"type": "monitor.stop_error", "error": str(e)})

    def pause(self) -> None:
        self._pause_event.set()
        log_jsonl(self.audit_log_path, {"type": "monitor.pause"})

    def resume(self) -> None:
        self._pause_event.clear()
        log_jsonl(self.audit_log_path, {"type": "monitor.resume"})

    def stop(self) -> None:
        self._stop_event.set()
        self.running = False
