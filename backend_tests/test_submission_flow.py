"""API lifecycle test against isolated in-memory data; no external services."""
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.database import Base,get_db
from app.main import app
from app.models import Resource
from app.config import settings

def test_complete_training_flow(monkeypatch):
    monkeypatch.setattr(settings,"enable_public_road_routing",False)
    monkeypatch.setattr(settings,"demo_access_token","")
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    def override():
        with Session(engine) as db: yield db
    app.dependency_overrides[get_db]=override
    try:
        with Session(engine) as db:
            for rid,kind,lat in [("A","ambulance",12.96),("R","responder",12.98),("H1","hospital",12.99),("H2","hospital",13.00)]:
                db.add(Resource(id=rid,name=rid,kind=kind,latitude=lat,longitude=77.59,capabilities=["emergency"],verified=True,simulation=True,status="available"))
            db.commit()
        c=TestClient(app); headers={"X-User-Role":"dispatcher"}
        def post(path,data):
            r=c.post(path,json=data,headers=headers); assert r.status_code==200,r.text;return r.json()
        def patch(path,data):
            r=c.patch(path,json=data,headers=headers);assert r.status_code==200,r.text
        i=post("/api/incidents",{"latitude":12.97,"longitude":77.59,"description":"Fictional collision","simulation":True})["incident"]["id"]
        p=post(f"/api/incidents/{i}/optimise",{"hospital_mode":"practice"})
        assert p["status"]=="proposed"
        approved=post(f"/api/incidents/plans/{p['plan_id']}/approve",{})
        a=next(x["id"] for x in approved["assignments"] if x["resource_id"]=="A")
        post(f"/api/assignments/{a}/accept",{})
        patch(f"/api/assignments/{a}/status",{"status":"en_route"})
        patch(f"/api/assignments/{a}/status",{"status":"arrived"})
        h=p["recommendation"]["hospital_id"]
        assert c.post(f"/api/incidents/{i}/handover",headers=headers,json={"receiving_hospital_id":h,"confirmed_by":"test"}).status_code==409
        revised=post("/api/simulation/events",{"incident_id":i,"event":"hospital_unavailable","resource_id":h})
        assert revised["recommendation"]["ambulance_id"]=="A"
        assert revised["recommendation"]["hospital_id"]!=h
        post(f"/api/incidents/plans/{revised['plan_id']}/approve",{})
        h=revised["recommendation"]["hospital_id"]
        post(f"/api/hospitals/{h}/readiness",{"ready":True,"confirmed_capabilities":["emergency"]})
        patch(f"/api/assignments/{a}/status",{"status":"transporting"})
        patch(f"/api/assignments/{a}/status",{"status":"at_hospital"})
        assert post(f"/api/incidents/{i}/handover",{"receiving_hospital_id":h,"confirmed_by":"test"})["status"]=="closed"
        with Session(engine) as db: assert db.get(Resource,"A").status=="available"
    finally:
        app.dependency_overrides.pop(get_db,None)
