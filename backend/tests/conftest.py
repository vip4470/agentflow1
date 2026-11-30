import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["AGENTFLOW_DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["AGENTFLOW_LLM_PROVIDER"] = "mock"
os.environ["AGENTFLOW_API_KEY"] = ""
os.environ["AGENTFLOW_SCHEDULER_ENABLED"] = "false"  # tests drive Scheduler.tick() by hand
os.environ["AGENTFLOW_LLM_RETRY_BACKOFF_SECONDS"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.agent.runner import set_llm_for_tests  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_default_schedule, seed_if_empty  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    seed_if_empty(SessionLocal)
    seed_default_schedule(SessionLocal)
    set_llm_for_tests(None)
    with TestClient(app) as c:
        yield c
    set_llm_for_tests(None)
