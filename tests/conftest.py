import os

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

PASSWORD = "Test-password-123"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    for name in ("ZENDESK_SUBDOMAIN", "SERVICENOW_INSTANCE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def database_url(tmp_path):
    """TEST_DATABASE_URL (Postgres in CI) if set, otherwise a fresh SQLite file per test."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        return f"sqlite:///{tmp_path / 'test.sqlite'}"
    from app.db import Base
    engine = create_engine(url)
    Base.metadata.drop_all(engine)
    engine.dispose()
    return url


@pytest.fixture
def redis():
    return fakeredis.FakeRedis()


@pytest.fixture
def app_client(monkeypatch, database_url, redis):
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    from app.api import app
    from app.seed import seed
    app.state.redis_override = redis
    with TestClient(app) as client:
        with app.state.sessionmaker() as session:
            seed(session, PASSWORD)
        yield client
    app.state.redis_override = None


def login(client, tenant="acme", role="agent") -> dict:
    response = client.post("/auth/login", json={"tenant": tenant, "email": f"{role}@{tenant}.test", "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def run_worker(app_client, redis):
    """Runs queued jobs synchronously, the way the worker process would."""
    from app.api import app
    from app.jobs import process_one

    def run():
        while process_one(redis, app.state.sessionmaker, 100.0, timeout=1):
            pass
    return run
