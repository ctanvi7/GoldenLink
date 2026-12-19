"""Isolated DB integration checks; run with pytest."""
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.database import Base
from app.models import Incident, Resource, Assignment
from app.services.optimizer import generate_plan, create_assignments

def test_hospital_failure_preserves_crew():
    engine=create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        incident=Incident(id="I-test",latitude=12.97,longitude=77.59,simulation=True)
        db.add(incident)
        for rid,kind,lat in [("A","ambulance",12.96),("R","responder",12.98),("H1","hospital",12.99),("H2","hospital",13.00)]:
            db.add(Resource(id=rid,name=rid,kind=kind,latitude=lat,longitude=77.59,capabilities=["emergency"],verified=True,simulation=True,status="available"))
        db.commit()
        first=generate_plan(db,incident)
        assert first.status=="proposed"
        create_assignments(db,first)
        for a in db.query(Assignment).all():
            a.state="accepted"
            db.get(Resource,a.resource_id).status="busy"
        db.get(Resource,first.recommendation["hospital_id"]).status="unavailable"
        db.commit()
        revised=generate_plan(db,incident)
        assert revised.status=="proposed"
        assert revised.recommendation["ambulance_id"]==first.recommendation["ambulance_id"]
        assert revised.recommendation["responder_id"]==first.recommendation["responder_id"]
        assert revised.recommendation["hospital_id"]!=first.recommendation["hospital_id"]
        assert create_assignments(db,revised)==[]
        assert db.query(Assignment).count()==2
        assert all(a.plan_id==revised.id and a.state=="accepted" for a in db.query(Assignment).all())
