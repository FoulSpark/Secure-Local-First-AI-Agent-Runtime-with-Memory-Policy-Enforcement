from __future__ import annotations

import argparse
from datetime import date, datetime
import subprocess
import sys

from .config import load_settings
from .storage.db import connect
from .storage.blocks import fetch_last_blocks, fetch_blocks_for_day
from .storage.events import upsert_daily_summary
from .services.monitor import MonitorService
from .services.summarizer_gemini import GeminiSummarizer
from .logging import log_jsonl


def cli():
    parser = argparse.ArgumentParser(prog="spark")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("run", help="Start the always-on monitor loop (Phase 1/1.5).")
    sub.add_parser("assist", help="Summarize what you're doing right now (Gemini).")
    sub.add_parser("daily", help="Generate today's summary from blocks (Gemini).")
    sub.add_parser("panic", help="Write a PANIC event to audit logs.")
    sub.add_parser("serve", help="Run Spark Core API (for tray/UI clients).")

    args = parser.parse_args()

    # 'serve' runs the API server; keep it independent of other CLI setup
    if args.cmd == "serve":
        # Run FastAPI via uvicorn
        subprocess.run(
            [sys.executable, "-m", "uvicorn", "spark.api_server:app", "--host", "127.0.0.1", "--port", "8787"],
            check=False,
        )
        return

    # For other commands we load settings + DB + AI
    s = load_settings()
    conn = connect(s.db_path)
    ai = GeminiSummarizer(api_key=s.gemini_api_key, model=s.gemini_model)

    if args.cmd == "run":
        print("Spark v2 monitor started. Ctrl+C to stop.")
        mon = MonitorService(conn, s.poll_interval_sec, min_block_sec=s.min_block_sec)
        try:
            mon.run_forever()
        except KeyboardInterrupt:
            mon.stop()
            print("\nStopped.")

    elif args.cmd == "assist":
        blocks = fetch_last_blocks(conn, limit=15)
        print(ai.assist_now(blocks))

    elif args.cmd == "daily":
        today = date.today()
        blocks = fetch_blocks_for_day(conn, today)
        summary = ai.daily_summary(blocks)
        upsert_daily_summary(conn, today, datetime.now(), summary)
        print(summary)

    elif args.cmd == "panic":
        log_jsonl("logs/audit.jsonl", {"type": "panic", "message": "User triggered panic via CLI"})
        print("Panic recorded to logs/audit.jsonl")


if __name__ == "__main__":
    cli()
