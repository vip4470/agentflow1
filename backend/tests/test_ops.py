"""Operations: health, stats, token budget, LLM retries, alerts, migrations, UTC."""
import httpx
from langchain_core.messages import AIMessage
from sqlalchemy import inspect, text

from app import main
from app.agent.runner import set_llm_for_tests
from app.config import Settings, get_settings
from app.database import SessionLocal, engine, init_db
from app.scheduler import Scheduler

TASK = "Find the most critical customer complaints from the last 7 days and prepare a report"


def _run(client, task=TASK):
    rid = client.post("/api/runs", json={"task": task}).json()["id"]
    return client.get(f"/api/runs/{rid}").json()


def test_health_is_503_when_scheduler_stalled_then_recovers(client):
    s = Scheduler(SessionLocal, Settings(scheduler_enabled=True), launcher=lambda fn, rid: fn(rid))
    client.app.state.scheduler = s  # enabled but never ticked = stalled
    r = client.get("/api/health")
    assert r.status_code == 503 and r.json()["status"] == "degraded"
    s.tick()
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["checks"] == {"database": "ok", "scheduler": "ok"}


def test_stats_report_reliability_and_cost(client):
    _run(client)
    st = client.get("/api/stats").json()
    assert st["runs_total"] == 1 and st["success_rate"] == 1.0
    assert st["tokens"]["total"] > 0 and st["tokens"]["input"] > 0


def test_token_budget_stops_a_run(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_tokens_per_run", 50)
    run = _run(client)
    assert run["status"] == "failed" and "token budget" in run["error"].lower()
    assert run["input_tokens"] + run["output_tokens"] >= 50


class FlakyLLM:
    def __init__(self):
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        if self.calls <= 2:
            raise TimeoutError("slow provider")
        return AIMessage(content="Finally answered.")


def test_llm_transient_errors_are_retried(client):
    llm = FlakyLLM()
    set_llm_for_tests(llm)
    run = _run(client, "say something please")
    assert run["status"] == "completed" and run["final_answer"] == "Finally answered."
    assert sum("retry" in e["title"] for e in run["events"]) == 2 and llm.calls == 3


class AuthError(Exception):
    pass


AuthError.__name__ = "AuthenticationError"


class BadKeyLLM:
    calls = 0

    def invoke(self, messages):
        BadKeyLLM.calls += 1
        raise AuthError("invalid api key")


def test_permanent_llm_errors_fail_fast_without_retry(client):
    set_llm_for_tests(BadKeyLLM())
    run = _run(client, "anything goes here")
    assert run["status"] == "failed" and BadKeyLLM.calls == 1


def test_failure_alert_is_stored_and_posted_to_webhook(client, monkeypatch):
    sent = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: sent.append((url, kw["json"])))
    monkeypatch.setattr(get_settings(), "alert_webhook_url", "https://hooks.example.test/x")
    set_llm_for_tests(type("B", (), {"invoke": lambda self, m: (_ for _ in ()).throw(OSError("down"))})())
    _run(client, "this will fail badly")
    alerts = client.get("/api/alerts").json()
    assert alerts and alerts[0]["level"] == "error" and alerts[0]["title"] == "Run failed"
    assert sent and sent[0][0] == "https://hooks.example.test/x" and "Run failed" in sent[0][1]["text"]


def test_webhook_failure_never_breaks_alerting(client, monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("no network")
    monkeypatch.setattr(httpx, "post", boom)
    monkeypatch.setattr(get_settings(), "alert_webhook_url", "https://hooks.example.test/x")
    set_llm_for_tests(type("B", (), {"invoke": lambda self, m: (_ for _ in ()).throw(OSError("down"))})())
    assert _run(client, "this will fail too")["status"] == "failed"
    assert client.get("/api/alerts").json()  # still stored


def test_auto_migration_adds_missing_columns(client):
    with engine.begin() as c:
        c.execute(text("DROP TABLE runs"))
        c.execute(text("CREATE TABLE runs (id VARCHAR(24) PRIMARY KEY, task TEXT, status VARCHAR(24), "
                       "final_answer TEXT, error TEXT, steps INTEGER, messages_json JSON, "
                       "created_at DATETIME, updated_at DATETIME)"))
    init_db()
    cols = {c["name"] for c in inspect(engine).get_columns("runs")}
    assert {"input_tokens", "output_tokens", "schedule_id"} <= cols


def test_timestamps_are_timezone_aware_utc(client):
    run = _run(client)
    assert run["created_at"].endswith("Z") or "+00:00" in run["created_at"]
    row = client.get("/api/complaints?limit=1").json()[0]
    assert row["created_at"].endswith("Z") or "+00:00" in row["created_at"]


def test_secrets_can_be_read_from_files(tmp_path):
    f = tmp_path / "key.txt"
    f.write_text("sk-from-file\n")
    s = Settings(llm_api_key_file=str(f), api_key_file=str(f))
    assert s.llm_api_key == "sk-from-file" and s.api_key == "sk-from-file"
    assert Settings(llm_api_key="explicit", llm_api_key_file=str(f)).llm_api_key == "explicit"
