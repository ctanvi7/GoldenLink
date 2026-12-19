from fastapi.testclient import TestClient
from app.main import app
from app.config import settings

def test_private_demo_gate(monkeypatch):
    monkeypatch.setattr(settings,"demo_access_token","test-only-access")
    client=TestClient(app)
    assert client.get("/api/incidents",headers={"X-User-Role":"dispatcher"}).status_code==401
    assert client.get("/api/incidents",headers={"X-User-Role":"dispatcher","X-Demo-Token":"test-only-access"}).status_code==200
    assert client.post("/api/voice/extract",headers={"X-User-Role":"dispatcher","X-Demo-Token":"test-only-access"},json={"text":"Test","consent":False,"simulation":True}).status_code==400
