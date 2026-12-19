from fastapi.testclient import TestClient
from app.main import app
from app import public_limits

def test_password_free_demo():
    client=TestClient(app)
    assert client.get("/api/incidents",headers={"X-User-Role":"dispatcher"}).status_code==200
    assert client.post("/api/voice/extract",headers={"X-User-Role":"dispatcher"},json={"text":"Test","consent":False,"simulation":True}).status_code==400

def test_voice_request_budget(monkeypatch):
    from collections import defaultdict, deque
    monkeypatch.setattr(public_limits,"_windows",defaultdict(deque))
    for _ in range(30):
        assert public_limits.allow_public_request("POST","/api/voice/extract")
    assert not public_limits.allow_public_request("POST","/api/voice/extract")
    assert public_limits.allow_public_request("GET","/api/incidents")
