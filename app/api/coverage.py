"""Scenario-only modeled access grid; not verified emergency service coverage."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Resource, Assignment
from app.security import require_role
from app.services.routing import estimate_travel_minutes

router=APIRouter(prefix="/api/coverage", tags=["coverage"])

@router.get("")
def coverage(db: Session=Depends(get_db),role: str=Depends(require_role("dispatcher","admin"))):
    locked={a.resource_id for a in db.query(Assignment).filter(Assignment.state.in_(["requested","accepted","en_route","arrived","transporting","at_hospital"])).all()}
    fleet=[r for r in db.query(Resource).filter_by(kind="ambulance",simulation=True,status="available",verified=True).all() if r.id not in locked]
    zones=[]
    for i in range(7):
        for j in range(7):
            lat,lon=12.82+i*.05,77.44+j*.05
            minutes=min((estimate_travel_minutes(r.latitude,r.longitude,lat,lon) for r in fleet),default=None)
            zones.append(dict(id=f"Z{i}-{j}",lat=lat,lon=lon,response_minutes=round(minutes,2) if minutes is not None else None))
    return dict(zones=zones,provenance="Synthetic Bengaluru grid; modeled distance and assumed speed; ambulance access only",available_ambulances=len(fleet),simulation=True)
