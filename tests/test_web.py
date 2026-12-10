import time

from fastapi.testclient import TestClient

from app.web.server import create_app


def _client(settings):
    return TestClient(create_app(settings, dry_run=True))


def test_pages_and_empty_overview(settings):
    c = _client(settings)
    assert c.get("/").status_code == 200
    assert c.get("/console").status_code == 200
    ov = c.get("/api/overview").json()
    assert ov["mode"] != "live"
    assert ov["counts"]["runs"] == 0
    assert c.get("/api/learning").status_code == 200


def test_run_feedback_and_distill(settings):
    c = _client(settings)
    assert c.post("/api/runs").status_code in (200, 202)
    for _ in range(240):
        if not c.get("/api/overview").json()["pipeline"]["running"]:
            break
        time.sleep(0.5)
    runs = c.get("/api/runs").json()
    assert runs and runs[0]["status"] == "done"
    rid = runs[0]["id"]

    detail = c.get(f"/api/runs/{rid}").json()
    assert detail["video_url"] and detail["keyframes"]
    assert c.get(detail["video_url"]).status_code == 200

    body = {"overall": 4, "ratings": {"script": 5}, "critique": "Hook could be punchier."}
    assert c.post(f"/api/runs/{rid}/feedback", json=body).status_code in (200, 201)
    assert c.post(f"/api/runs/{rid}/feedback", json={"overall": 6}).status_code == 422
    assert len(c.get(f"/api/runs/{rid}").json()["feedback"]) == 1
    assert c.post("/api/distill").status_code == 200
    assert c.get("/api/stories").status_code == 200
