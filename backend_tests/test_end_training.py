from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.database import Base,get_db
from app.main import app
from app.models import Incident, Resource, Assignment, RescuePlan, IncidentEvent
from app.config import settings

def test_end_training_releases_only_selected_reservations(monkeypatch):
    monkeypatch.setattr(settings,"demo_access_token","")
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    def override():
        with Session(engine) as db: yield db
    app.dependency_overrides[get_db]=override
    try:
        with Session(engine) as db:
            for n in (1,2):
                db.add(Incident(id=f"I{n}",latitude=12.97,longitude=77.59,simulation=True))
                db.add(Resource(id=f"A{n}",name=f"A{n}",kind="ambulance",latitude=12.96,longitude=77.59,simulation=True,status="busy"))
                db.add(RescuePlan(id=f"P{n}",incident_id=f"I{n}",status="approved"))
                db.add(Assignment(id=f"AS{n}",incident_id=f"I{n}",plan_id=f"P{n}",resource_id=f"A{n}",state="accepted"))
            db.commit()
        response=TestClient(app).post("/api/incidents/I1/end-test",headers={"X-User-Role":"dispatcher"},json={})
        assert response.status_code==200,response.text
        with Session(engine) as db:
            assert db.get(Resource,"A1").status=="available"
            assert db.get(Resource,"A2").status=="busy"
            assert db.get(Assignment,"AS1").state=="cancelled"
            assert db.get(Assignment,"AS2").state=="accepted"
            assert db.get(RescuePlan,"P1").status=="cancelled"
            assert db.get(Incident,"I1").status=="closed"
            assert db.get(Incident,"I2").status!="closed"
            assert not db.query(IncidentEvent).filter_by(event_type="PATIENT_HANDOVER_CONFIRMED").count()
    finally:
        app.dependency_overrides.pop(get_db,None)
