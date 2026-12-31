from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app)
def test_root() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["service"] == "TradingLearningAI API"
def test_liveness() -> None:
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
def test_readiness() -> None:
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
