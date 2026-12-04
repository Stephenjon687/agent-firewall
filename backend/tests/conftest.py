import pytest
from fastapi.testclient import TestClient

from app import store


@pytest.fixture()
def clock(monkeypatch):
    """A fake clock tests can move forward: clock.advance(seconds)."""
    class Clock:
        t = 1_800_000_000.0

        def advance(self, seconds: float) -> None:
            self.t += seconds

    c = Clock()
    monkeypatch.setattr(store, "now", lambda: c.t)
    return c


@pytest.fixture()
def db(tmp_path, monkeypatch, clock):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "test.db")
    store.reset_demo()
    return store


@pytest.fixture()
def client(db):
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def sponsor_approval(db):
    return next(a for a in db.list_approvals() if a["status"] == "pending")
