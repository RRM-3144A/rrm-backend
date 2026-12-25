import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.rate_limit import rate_limiter


@pytest.fixture(autouse=True)
def _reset_limiter():
    rate_limiter.reset()
    yield
    rate_limiter.reset()


def test_rate_limit_blocks_after_threshold(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_requests", 5)
    monkeypatch.setattr(settings, "rate_limit_window_seconds", 10)

    for i in range(5):
        response = client.post("/reservations/1/waitlist")
        assert response.status_code == 404
        assert response.headers["x-ratelimit-limit"] == "5"
        assert response.headers["x-ratelimit-remaining"] == str(4 - i)

    blocked = client.post("/reservations/1/waitlist")
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "Too many requests. Please try again later."
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["x-ratelimit-remaining"] == "0"


def test_tc88_burst_of_50_requests_triggers_429(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_requests", 30)
    monkeypatch.setattr(settings, "rate_limit_window_seconds", 10)

    statuses = [client.post("/reservations/1/waitlist").status_code for _ in range(50)]
    assert statuses[:30] == [404] * 30
    assert statuses[30:] == [429] * 20


def test_health_is_exempt_from_rate_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_requests", 2)
    monkeypatch.setattr(settings, "rate_limit_window_seconds", 10)

    statuses = [client.get("/health").status_code for _ in range(5)]
    assert statuses == [200] * 5


def test_rate_limit_is_isolated_per_client_ip(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_requests", 2)
    monkeypatch.setattr(settings, "rate_limit_window_seconds", 10)

    with (
        TestClient(app, client=("10.0.0.1", 1000)) as client_a,
        TestClient(app, client=("10.0.0.2", 1000)) as client_b,
    ):
        assert client_a.post("/reservations/1/waitlist").status_code == 404
        assert client_a.post("/reservations/1/waitlist").status_code == 404
        assert client_a.post("/reservations/1/waitlist").status_code == 429

        assert client_b.post("/reservations/1/waitlist").status_code == 404


def test_cors_headers_and_preflight_with_rate_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_requests", 1)
    monkeypatch.setattr(settings, "rate_limit_window_seconds", 10)

    origin = settings.cors_origin_list[0]
    assert client.post("/reservations/1/waitlist", headers={"Origin": origin}).status_code == 404

    blocked = client.post("/reservations/1/waitlist", headers={"Origin": origin})
    assert blocked.status_code == 429
    assert blocked.headers.get("access-control-allow-origin") == origin

    preflight = client.options(
        "/reservations/1/waitlist",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )
    assert preflight.status_code == 200
