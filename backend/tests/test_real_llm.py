"""Exercises the REAL LLM code path (LangChain ChatOpenAI + native tool calling)
against a tiny fake OpenAI-compatible server, so no API key or internet is needed."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.agent.llm import RealLLM
from app.agent.runner import set_llm_for_tests
from app.config import Settings

SEEN = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        has_tool_result = any(m["role"] == "tool" for m in body["messages"])
        if not has_tool_result:
            msg = {"role": "assistant", "content": None, "tool_calls": [{
                "id": "call_1", "type": "function",
                "function": {"name": "calculator", "arguments": json.dumps({"expression": "6*7"})}}]}
            finish = "tool_calls"
        else:
            msg, finish = {"role": "assistant", "content": "The answer is 42."}, "stop"
        out = {"id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
               "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
               "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def fake_server():
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    SEEN.clear()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def test_real_llm_tool_calling_roundtrip(client, fake_server):
    set_llm_for_tests(RealLLM(Settings(llm_provider="openai", llm_base_url=fake_server, llm_model="test-model")))
    r = client.post("/api/runs", json={"task": "What is six times seven?"})
    run = client.get(f"/api/runs/{r.json()['id']}").json()
    assert run["status"] == "completed", run
    assert run["final_answer"] == "The answer is 42."
    # the model was told about our tools (names + schemas) via native tool calling
    names = {t["function"]["name"] for t in SEEN[0]["tools"]}
    assert {"fetch_complaints", "send_email", "calculator"} <= names
    # and the app (not the model) executed the call
    audit = client.get("/api/audit", params={"run_id": run["id"]}).json()
    assert audit[0]["tool_name"] == "calculator" and audit[0]["outcome"] == "executed"
