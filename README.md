# Spark v2 (Phase 1)

Local-first, always-on activity timeline + "assist now" + daily summary.

## What Phase 1 does
- Polls active foreground window (process name + window title) on Windows.
- Stores changes into a local SQLite database (WAL mode).
- Provides:
  - `spark run`   : start the monitor loop
  - `spark assist`: summarize what you're doing right now (Gemini)
  - `spark daily` : summarize today's activity timeline (Gemini)

## What Phase 1 does NOT do
- No screenshots by default
- No clipboard capture
- No agent execution / automation (Phase 2+)

## Quick start (Windows)
1) Create a virtualenv and install:
   - `pip install -e .`
2) Copy `.env.example` → `.env` and set `GEMINI_API_KEY`.
3) Run:
   - `spark run`
   - In a separate terminal: `spark assist`

## Mem0 parity tests (optional)

Normal local/CI runs do **not** execute Mem0 parity tests.

To run them manually:

- Set:
  - `MEM0_PARITY=1`
  - `MEM0_API_KEY=...`
- Then run:
  - `pytest tests/test_mem0_parity.py -q`

## Memory backend env behavior

Runtime:

- `MEM_BACKEND=in_memory` (default in tests) uses local in-memory backend.
- `MEM_BACKEND=mem0` enables Mem0 backend.
  - Requires `MEM0_API_KEY=...`
  - Optional: `MEM_ALLOW_FALLBACK=1` to fall back to in-memory if Mem0 init fails

Tests:

- `TESTING=1` forces in-memory backend unless Mem0 parity is explicitly enabled.
- Enable Mem0 in tests only with:
  - `MEM0_PARITY=1` (or `ALLOW_MEM0_IN_TESTS=1` alias)

## Notes
- DB file defaults to `spark.db` in the current working directory.
- Workspace folder defaults to `workspace/` (used later for Phase 2).
