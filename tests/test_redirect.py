from starlette.testclient import TestClient

from openpoker.redirect import https_redirect_app


def get(app, url, **kw):
    return TestClient(app, base_url="http://poker.example.org").get(url, follow_redirects=False, **kw)


def test_redirects_to_https_keeping_path_and_query():
    r = get(https_redirect_app(), "/replay?hand=3")
    assert r.status_code == 308
    assert r.headers["location"] == "https://poker.example.org/replay?hand=3"


def test_non_default_https_port_is_in_the_target():
    r = get(https_redirect_app(8443), "/", headers={"host": "poker.example.org:8080"})
    assert r.headers["location"] == "https://poker.example.org:8443/"


def test_suspicious_host_is_refused():
    assert get(https_redirect_app(), "/", headers={"host": "evil.org/@x"}).status_code == 400


def test_websocket_is_closed_instead_of_left_hanging():
    import pytest
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with TestClient(https_redirect_app()).websocket_connect("/ws/lobby"):
            pass
