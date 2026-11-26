import pytest
from starlette.testclient import TestClient

from openpoker import table as table_module
from openpoker.server import create_app


@pytest.fixture
def fast(monkeypatch):
    """Remove the pacing delays so that hands play out instantly."""
    monkeypatch.setattr(table_module, "DELAYS", {k: 0 for k in table_module.DELAYS})
    monkeypatch.setattr(table_module, "RUNOUT_STREET_DELAY", 0)
    monkeypatch.setattr(table_module, "PAUSE_AFTER_SHOWDOWN", 0.02)
    monkeypatch.setattr(table_module, "PAUSE_AFTER_FOLD", 0.02)
    monkeypatch.setattr(table_module, "BOT_THINK", (0, 0.001))
    monkeypatch.setattr(table_module, "START_DELAY", 0.01)


@pytest.fixture
def app(tmp_path, fast):
    return create_app(db_path=tmp_path / "test.db", library_dir=tmp_path / "library")


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


class User:
    """A logged-in user driving the shared test client (one event loop for everybody)."""

    def __init__(self, client, name, password="secret1"):
        r = client.post("/api/register", json={"username": name, "password": password})
        assert r.status_code == 200, r.text
        self.client = client
        self.headers = {"cookie": f"op_session={r.cookies['op_session']}"}
        client.cookies.clear()

    def get(self, url):
        return self.client.get(url, headers=self.headers)

    def post(self, url, json=None):
        return self.client.post(url, json=json, headers=self.headers)

    def delete(self, url):
        return self.client.delete(url, headers=self.headers)

    def websocket_connect(self, url):
        return self.client.websocket_connect(url, headers=self.headers)
