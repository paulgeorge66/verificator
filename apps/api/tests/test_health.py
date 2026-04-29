from fastapi.testclient import TestClient

from app.main import app


def test_health_ok():
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_semantic_health_ok():
    client = TestClient(app)
    response = client.get("/api/semantic-health")
    assert response.status_code == 200
    body = response.json()
    assert "status" in body
    assert "provider" in body
    assert "status_message" in body
    assert "recommended_action" in body
    assert "timeout_sec" in body
    assert "probe_policy" in body
    assert "timeout_sec" in body
