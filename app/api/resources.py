from datetime import datetime, timezone
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Resource, Incident, Assignment
from app.schemas import ResourceCreate, LocationUpdate, StatusUpdate
from app.security import require_role
from app.services.events import record_event

router = APIRouter(prefix="/api/resources", tags=["resources"])


@router.post("")
def create_resource(data: ResourceCreate, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin"))):
    if not data.simulation: raise HTTPException(400,"Training resources only")
    resource_id = data.id or f"RS-{uuid4().hex[:10].upper()}"
    if db.get(Resource, resource_id):
        raise HTTPException(status_code=409, detail="Resource ID already exists")
    resource = Resource(
        id=resource_id, name=data.name, kind=data.kind,
        latitude=data.latitude, longitude=data.longitude,
        capabilities=data.capabilities, status=data.status,
        verified=data.verified, simulation=data.simulation,
        metadata_json=data.metadata,
    )
    db.add(resource)
    db.commit()
    db.refresh(resource)
    return resource


@router.get("")
def list_resources(db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin", "hospital", "ambulance", "responder"))):
    return db.query(Resource).all()


@router.patch("/{resource_id}/status")
async def update_status(resource_id: str, data: StatusUpdate, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin", "hospital", "ambulance", "responder"))):
    resource = db.get(Resource, resource_id)
    if not resource:
        raise HTTPException(status_code=404, detail="Resource not found")
    if not resource.simulation: raise HTTPException(409,"Training resources only")
    if db.query(Assignment).filter(Assignment.resource_id==resource.id,Assignment.state.in_(["requested","accepted","en_route","arrived","transporting","at_hospital"])).first():
        raise HTTPException(409,"Resource has an active request; use assignment or failure controls")
    resource.status = data.status
    resource.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    incidents = db.query(Incident).filter(Incident.status != "closed").all()
    for incident in incidents:
        await record_event(db, incident.id, "RESOURCE_STATUS_UPDATED", {"resource_id": resource_id, "status": data.status}, role)
    return resource


@router.post("/{resource_id}/location")
async def update_location(resource_id: str, data: LocationUpdate, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin", "ambulance", "responder"))):
    resource = db.get(Resource, resource_id)
    if not resource:
        raise HTTPException(status_code=404, detail="Resource not found")
    if not resource.simulation: raise HTTPException(409,"Training resources only")
    if resource.kind == "hospital":
        raise HTTPException(409, "Hospital coordinates are fixed; GPS updates are for mobile training resources only")
    resource.latitude = data.latitude
    resource.longitude = data.longitude
    resource.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    incidents = db.query(Incident).filter(Incident.status != "closed").all()
    for incident in incidents:
        await record_event(db, incident.id, "LOCATION_UPDATED", {"resource_id": resource_id, "latitude": data.latitude, "longitude": data.longitude, "accuracy_m": data.accuracy_m}, role)
    return {"resource_id": resource_id, "updated": True}
