"""Central configuration. All settings can be overridden with environment
variables or a .env file (see .env.example).

WHY: one typed Settings object means no os.environ lookups scattered around
the code, and secrets (API keys) never get hardcoded.

Secrets can also come from FILES (Docker/Kubernetes secrets):
  AGENTFLOW_LLM_API_KEY_FILE=/run/secrets/llm_api_key
so the key never appears in `docker inspect`, compose files, or images.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="AGENTFLOW_", extra="ignore")

    database_url: str = "sqlite:///./agentflow.db"

    # ---- LLM: "mock" works offline with no key. "openai" works with ANY
    # OpenAI-compatible endpoint (OpenAI, Groq, Together, Ollama, LM Studio...).
    llm_provider: str = "mock"
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str = ""
    llm_api_key_file: str = ""
    llm_base_url: str = ""
    llm_max_retries: int = 2  # extra attempts per LLM call on transient errors
    llm_retry_backoff_seconds: float = 0.5

    # ---- Execution limits (reliability + cost control)
    max_steps: int = 8  # max LLM calls per run
    max_tokens_per_run: int = 20000  # hard token budget per run
    tool_timeout_seconds: float = 10.0
    tool_max_retries: int = 2
    run_timeout_seconds: int = 300  # watchdog: runs "running" longer than this are killed

    # ---- Unattended operation
    scheduler_enabled: bool = True
    scheduler_tick_seconds: float = 15.0
    approval_ttl_hours: float = 24.0  # un-answered approvals auto-deny after this
    schedule_max_failures: int = 5  # circuit breaker: auto-disable after N failures in a row
    alert_webhook_url: str = ""  # Slack/Discord/Teams-compatible incoming webhook

    # ---- Security / privacy
    api_key: str = ""
    api_key_file: str = ""
    redact_pii: bool = True  # redact tool output BEFORE it reaches the LLM
    pii_salt: str = "agentflow"  # salt for stable customer pseudonyms

    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    seed_demo_data: bool = True

    @model_validator(mode="after")
    def _load_secret_files(self):
        for secret, path in (("llm_api_key", self.llm_api_key_file), ("api_key", self.api_key_file)):
            if path and not getattr(self, secret):
                setattr(self, secret, Path(path).read_text().strip())
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
