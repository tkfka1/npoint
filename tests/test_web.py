import hashlib

import pytest
from fastapi.testclient import TestClient

TOKEN = "test-token"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NPOINT_WEB_TOKEN", TOKEN)
    monkeypatch.setenv("NPOINT_DATA_DIR", str(tmp_path))
    from npoint.web import create_app
    # No context manager: startup (scheduler thread) is not run.
    return TestClient(create_app())


def test_requires_token(monkeypatch, tmp_path):
    monkeypatch.delenv("NPOINT_WEB_TOKEN", raising=False)
    monkeypatch.setenv("NPOINT_DATA_DIR", str(tmp_path))
    from npoint.web import create_app
    with pytest.raises(SystemExit):
        create_app()


def test_auth_flow(client):
    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/api/status").status_code == 401
    assert client.get("/", follow_redirects=False).status_code in (302, 307)
    assert client.post("/api/auth", json={"token": "wrong"}).status_code == 401
    assert client.post("/api/auth", content=b"not json").status_code == 401
    r = client.post("/api/auth", json={"token": TOKEN})
    assert r.status_code == 200
    s = client.get("/api/status").json()
    assert s["mode"] == "idle" and s["runs"] == []
    assert s["settings"]["secret_set"] is False


def test_settings_validation(client):
    client.post("/api/auth", json={"token": TOKEN})
    assert client.post("/api/settings", json={"run_time": "25:00"}).status_code == 400
    assert client.post("/api/settings", json={"webhook_url": "ftp://x"}).status_code == 400
    assert client.post("/api/settings", json={"run_time": "0:30", "webhook_secret": "s"}).json() == {"ok": True}
    st = client.get("/api/status").json()["settings"]
    assert st["run_time"] == "00:30" and st["secret_set"] is True


def test_shots_path_traversal(client):
    client.post("/api/auth", json={"token": TOKEN})
    assert client.get("/api/shots/..%2Fnpoint.db").status_code == 404


def test_cookie_is_not_the_token(client):
    r = client.post("/api/auth", json={"token": TOKEN})
    cookie = r.cookies.get("npoint_auth")
    assert cookie and cookie != TOKEN
    assert cookie == hashlib.sha256(("npoint-cookie:" + TOKEN).encode()).hexdigest()
