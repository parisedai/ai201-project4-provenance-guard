import json
from app import app


def run():
    client = app.test_client()

    # Submit a sample
    resp = client.post(
        "/submit",
        data=json.dumps({"creator_id": "unit-test", "text": "This is a unit test submission."}),
        content_type="application/json",
    )
    assert resp.status_code == 200, resp.data
    data = resp.get_json()
    content_id = data["content_id"]
    print("submit ok", data["attribution"], data["attribution_score"])

    # Appeal it
    resp2 = client.post(
        "/appeal",
        data=json.dumps({"content_id": content_id, "creator_reasoning": "I wrote this."}),
        content_type="application/json",
    )
    assert resp2.status_code == 200, resp2.data
    print("appeal ok", resp2.get_json())

    # Fetch log
    resp3 = client.get("/log")
    assert resp3.status_code == 200, resp3.data
    entries = resp3.get_json().get("entries", [])
    assert any(e.get("content_id") == content_id for e in entries)
    print("log ok, entries:", len(entries))


if __name__ == "__main__":
    run()
