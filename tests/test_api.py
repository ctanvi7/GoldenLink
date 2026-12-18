from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
DISPATCH = {"X-User-Role": "dispatcher"}
WITNESS = {"X-User-Role": "witness"}


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_incident_create_and_fetch():
    response = client.post(
        "/api/incidents",
        headers=WITNESS,
        json={
            "latitude": 12.9716,
            "longitude": 77.5946,
            "description": "Test collision",
            "reported_victims": 1,
            "simulation": True,
        },
    )
    assert response.status_code == 200
    incident_id = response.json()["incident"]["id"]
    fetched = client.get(f"/api/incidents/{incident_id}", headers=DISPATCH)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == incident_id


def test_resource_registration():
    response = client.post(
        "/api/resources",
        headers=DISPATCH,
        json={
            "name": "Test ambulance",
            "kind": "ambulance",
            "latitude": 12.97,
            "longitude": 77.59,
            "capabilities": ["basic"],
            "status": "available",
            "verified": True,
            "simulation": True,
        },
    )
    assert response.status_code == 200
    assert response.json()["kind"] == "ambulance"
