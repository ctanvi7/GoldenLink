from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.database import Base
from app.models import Incident,Resource
from app.services.joint_advisory import joint_advisory
from app.config import settings

def test_joint_advisory_keeps_resources_unique(monkeypatch):
    monkeypatch.setattr(settings,"enable_public_road_routing",False)
    engine=create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for n in (1,2):
            db.add(Incident(id=f"I{n}",latitude=12.97+n*.001,longitude=77.59,simulation=True))
            for prefix,kind in (("A","ambulance"),("R","responder"),("H","hospital")):
                db.add(Resource(id=f"{prefix}{n}",name=f"{prefix}{n}",kind=kind,latitude=12.96+n*.02,longitude=77.59,status="available",simulation=True,verified=True,capabilities=["emergency"]))
        db.commit()
        for stress in (False,True):
            result=joint_advisory(db,stress)
            assert result["status"] in ("OPTIMAL","FEASIBLE"),result
            assert len(result["rows"])==2
            assert len({r["ambulance"] for r in result["rows"]})==2
            assert len({r["hospital"] for r in result["rows"]})==2
            if stress: assert all(r["stress_upper_minutes"]>=r["care_minutes"] for r in result["rows"])
