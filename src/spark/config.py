from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    poll_interval_sec: int
    db_path: str
    gemini_api_key: str
    gemini_model: str
    risk_profile: str
    danger_ttl_minutes: int
    workspace_dir: str
    min_block_sec: int

    # Admin token for admin-gated endpoints (agent/attempt, etc.)
    spark_admin_token: str  # read from SPARK_ADMIN_TOKEN (may be "" if ALLOW_MISSING_ADMIN_TOKEN=1)

    # ---- Memory backend ----
    mem_backend: str  # "in_memory" | "mem0"
    mem0_api_key: str
    mem0_base_url: str
    mem_project: str
    auto_learn: bool
    auto_learn_min_score: int
    auto_learn_max_text_chars: int

    # ---- Operator/admin token for manual memory injection ----
    memory_admin_token: str  # read from MEMORY_ADMIN_TOKEN


def load_settings() -> Settings:
    # Load .env if present (optional). Make it reliable on Windows.
    # Set NO_DOTENV=1 to disable dotenv loading (useful in tests).
    if os.getenv("NO_DOTENV", "0") != "1":
        try:
            from dotenv import load_dotenv, find_dotenv
            load_dotenv(find_dotenv(usecwd=True))
        except Exception:
            pass

    poll = int(os.getenv("POLL_INTERVAL_SEC", "5"))
    db_path = os.getenv("DB_PATH", "spark.db")
    key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

    risk_profile = os.getenv("RISK_PROFILE", "safe").strip().lower()
    danger_ttl = int(os.getenv("DANGER_TTL_MINUTES", "10"))
    workspace_dir = os.getenv("WORKSPACE_DIR", "workspace").strip()
    min_block_sec = int(os.getenv("MIN_BLOCK_SEC", "10"))

    # ---- Memory config ----
    mem_backend = os.getenv("MEM_BACKEND", "in_memory").strip().lower()
    mem0_api_key = os.getenv("MEM0_API_KEY", "").strip()
    mem0_base_url = os.getenv("MEM0_BASE_URL", "").strip()
    mem_project = os.getenv("MEM_PROJECT", "spark").strip()

    auto_learn = os.getenv("AUTO_LEARN", "1") == "1"
    auto_learn_min_score = int(os.getenv("AUTO_LEARN_MIN_SCORE", "800"))
    auto_learn_max_text_chars = int(os.getenv("AUTO_LEARN_MAX_TEXT_CHARS", "800"))



    testing = os.getenv("TESTING", "0") == "1"
    allow_missing_admin = os.getenv("ALLOW_MISSING_ADMIN_TOKEN", "0") == "1"

    # ---- Operator/admin tokens ----
    spark_admin_token = os.getenv("SPARK_ADMIN_TOKEN", "").strip()
    if not spark_admin_token and (testing or allow_missing_admin):
        spark_admin_token = ""
    elif not spark_admin_token and not allow_missing_admin:
        raise RuntimeError("SPARK_ADMIN_TOKEN is missing. Put it in .env or env vars (or set ALLOW_MISSING_ADMIN_TOKEN=1).")

    memory_admin_token = os.getenv("MEMORY_ADMIN_TOKEN", "").strip()
    if testing and not memory_admin_token:
        # tests expect this token
        memory_admin_token = "change-me-super-secret"

    if risk_profile not in {"safe", "power", "danger"}:
        raise RuntimeError("RISK_PROFILE must be one of: safe | power | danger")

    if mem_backend not in {"in_memory", "mem0"}:
        raise RuntimeError("MEM_BACKEND must be one of: in_memory | mem0")

    if mem_backend == "mem0" and not mem0_api_key:
        raise RuntimeError("MEM0_API_KEY is missing but MEM_BACKEND=mem0 is set.")

    # Keep production strict, but allow tests to run without Gemini key if TESTING=1
    if not key and not testing:
        raise RuntimeError("GEMINI_API_KEY is missing. Put it in .env or environment variables.")
    if not key:
        key = "DUMMY_TEST_KEY"

    return Settings(
        poll_interval_sec=poll,
        db_path=db_path,
        gemini_api_key=key,
        gemini_model=model,
        risk_profile=risk_profile,
        danger_ttl_minutes=danger_ttl,
        workspace_dir=workspace_dir,
        min_block_sec=min_block_sec,
        spark_admin_token=spark_admin_token,
        mem_backend=mem_backend,
        mem0_api_key=mem0_api_key,
        mem0_base_url=mem0_base_url,
        mem_project=mem_project,
        memory_admin_token=memory_admin_token,
        auto_learn=auto_learn,
        auto_learn_min_score=auto_learn_min_score,
        auto_learn_max_text_chars=auto_learn_max_text_chars,

    
    )
