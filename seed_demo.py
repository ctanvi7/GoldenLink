"""Create or refresh synthetic resources only; run from repository root."""
from datetime import datetime, timezone
from app.database import Base, engine, SessionLocal
from app.models import Resource
Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    for rid,kind,lat,lon in [
        ("R1","responder",12.985,77.59),("R2","responder",12.96,77.60),
        ("A1","ambulance",12.96,77.58),("A2","ambulance",12.95,77.62),
        ("H1","hospital",12.99,77.62),("H2","hospital",13.01,77.57)]:
        row=db.get(Resource,rid)
        if row is None:
            db.add(Resource(id=rid,name="TRAINING "+rid,kind=kind,latitude=lat,longitude=lon,capabilities=["emergency"],verified=True,simulation=True,status="available"))
        elif row.simulation and row.status=="available":
            if kind=="hospital":
                row.latitude, row.longitude=lat,lon
            row.last_seen_at=datetime.now(timezone.utc)
    db.commit()
print("Training resources seeded/refreshed; no real services contacted.")
