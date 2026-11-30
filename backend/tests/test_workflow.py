"""End-to-end tests of the agent through the real HTTP API (mock LLM, real DB, real graph)."""
from langchain_core.messages import AIMessage

from app.agent.runner import set_llm_for_tests

TASK = "Find the most critical customer complaints from the last 7 days and prepare a report"


def _run(client, task):
    r = client.post("/api/runs", json={"task": task})
    assert r.status_code == 202
    return client.get(f"/api/runs/{r.json()['id']}").json()  # BackgroundTasks already finished


def test_report_workflow_completes_without_approval(client):
    run = _run(client, TASK)
    assert run["status"] == "completed", run
    assert len(run["reports"]) == 1
    assert "Total complaints" in run["reports"][0]["body_markdown"]
    kinds = [e["kind"] for e in run["events"]]
    assert kinds.count("tool_result") == 3  # fetch, stats, create_report
    assert run["emails"] == []


def test_email_requires_approval_then_executes(client):
    run = _run(client, TASK + ", then email it to boss@example.com")
    assert run["status"] == "awaiting_approval"
    assert run["emails"] == []  # nothing sent yet
    appr = run["approvals"][0]
    assert appr["tool_name"] == "send_email" and appr["status"] == "pending"

    d = client.post(f"/api/approvals/{appr['id']}/decision", json={"approve": True, "note": "ok"})
    assert d.status_code == 200
    run = client.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "completed"
    assert len(run["emails"]) == 1 and run["emails"][0]["to"] == "boss@example.com"
    # cannot decide twice
    assert client.post(f"/api/approvals/{appr['id']}/decision", json={"approve": False}).status_code == 409


def test_denied_email_is_never_sent(client):
    run = _run(client, TASK + " and email it to boss@example.com")
    appr = run["approvals"][0]
    client.post(f"/api/approvals/{appr['id']}/decision", json={"approve": False, "note": "not now"})
    run = client.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "completed"
    assert run["emails"] == []
    assert "not sent" in run["final_answer"]
    audit = client.get("/api/audit", params={"run_id": run["id"]}).json()
    assert any(a["tool_name"] == "send_email" and a["outcome"] == "rejected" for a in audit)


def test_calculator_task(client):
    run = _run(client, "calculate (12+8)*3")
    assert run["status"] == "completed" and "60" in run["final_answer"]


class LoopingLLM:
    def invoke(self, messages):
        return AIMessage(content="", tool_calls=[{"name": "current_time", "args": {}, "id": f"c{len(messages)}"}])


def test_infinite_loop_is_stopped_by_step_limit(client):
    set_llm_for_tests(LoopingLLM())
    run = _run(client, "keep asking for the time forever")
    assert run["status"] == "failed"
    assert "maximum" in run["error"]
    assert run["steps"] <= 8


class BrokenLLM:
    def invoke(self, messages):
        raise ConnectionError("provider is down")


def test_llm_outage_fails_cleanly(client):
    set_llm_for_tests(BrokenLLM())
    run = _run(client, "anything at all")
    assert run["status"] == "failed" and "LLM call failed" in run["error"]


class BadArgsLLM:
    """First asks for an unknown tool, then a tool with bad args, then finishes."""
    def __init__(self):
        self.n = 0

    def invoke(self, messages):
        self.n += 1
        if self.n == 1:
            return AIMessage(content="", tool_calls=[{"name": "drop_database", "args": {}, "id": "a"}])
        if self.n == 2:
            return AIMessage(content="", tool_calls=[{"name": "fetch_complaints", "args": {"days": 9999}, "id": "b"}])
        return AIMessage(content="Recovered after two rejected calls.")


def test_agent_sees_errors_for_unknown_tool_and_bad_args(client):
    set_llm_for_tests(BadArgsLLM())
    run = _run(client, "try something unsafe")
    assert run["status"] == "completed"
    errs = [e for e in run["events"] if e["kind"] == "tool_error"]
    assert len(errs) == 2
    audit = client.get("/api/audit", params={"run_id": run["id"]}).json()
    assert sorted(a["outcome"] for a in audit) == ["rejected", "rejected"]


def test_api_key_protection(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main.settings, "api_key", "secret")
    assert client.get("/api/runs").status_code == 401
    assert client.get("/api/runs", headers={"X-API-Key": "secret"}).status_code == 200
    assert client.get("/api/health").status_code == 200  # health stays public


def test_tools_endpoint_lists_risk_levels(client):
    tools = {t["name"]: t for t in client.get("/api/tools").json()}
    assert tools["send_email"]["requires_approval"] is True
    assert tools["fetch_complaints"]["risk"] == "read"
