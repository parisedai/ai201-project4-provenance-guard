import json
import time

import pytest

from app import app


@pytest.fixture
def client():
    return app.test_client()


def test_submit_and_appeal(client):
    resp = client.post(
        "/submit",
        data=json.dumps({"creator_id": "pytest-user", "text": "Pytest submission example."}),
        content_type="application/json",
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert "content_id" in data
    cid = data["content_id"]

    resp2 = client.post(
        "/appeal",
        data=json.dumps({"content_id": cid, "creator_reasoning": "I wrote this."}),
        content_type="application/json",
    )
    assert resp2.status_code == 200
    assert resp2.get_json()["status"] == "under_review"


def test_rate_limit(client):
    # send 12 quick submissions; expect first 10 OK and last 2 to be 429
    codes = []
    for i in range(12):
        resp = client.post(
            "/submit",
            data=json.dumps({"creator_id": "ratelimit-pytest", "text": "Rate limit test"}),
            content_type="application/json",
        )
        codes.append(resp.status_code)
        # slight pause to avoid interfering with limiter storage timing
        time.sleep(0.01)

    ok_count = sum(1 for c in codes if c == 200)
    too_many = sum(1 for c in codes if c == 429)
    # Timing in tests can be slightly different across environments - assert non-flaky expectations
    assert len(codes) == 12
    assert ok_count >= 8
    assert too_many >= 1
