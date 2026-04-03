# WARNING / USER CONSENT (Single-user)

This software is intended for a single user (you) and runs locally.

## Phase 1 Data Collection
- Collects the active application process name and foreground window title.
- Stores records locally in SQLite (`DB_PATH`, default `spark.db`).
- Does NOT capture screenshots by default in Phase 1.
- Does NOT read clipboard by default in Phase 1.

## Risk Profiles
The system supports profiles:
- safe (default): minimal permissions
- power: more permissions (later phases)
- danger: highest permissions, time-limited (later phases)

Even in higher-risk profiles, the system should NEVER touch Windows system folders.

## You can stop it anytime
- Close the terminal running `spark run` or press Ctrl+C.

## Your responsibility
This is prototype software. Use at your own risk.
