from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Incident, Resource
from app.schemas import SimulationEvent
from app.security import require_role
from app.services.events import record_event

router = APIRouter(prefix="/api/simulation", tags=["simulation"])


@router.post("/events")
async def inject_event(data: SimulationEvent, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin"))):
    incident = db.get(Incident, data.incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    if not incident.simulation:
        raise HTTPException(status_code=400, detail="Simulation events cannot be applied to a non-simulation incident")
    resource = db.get(Resource, data.resource_id) if data.resource_id else None
    if data.event != "new_incident" and not resource:
        raise HTTPException(status_code=404, detail="Resource not found")
    if resource:
        resource.status = "unavailable"
        db.commit()
    event_type = data.event.upper()
    await record_event(db, incident.id, event_type, {"resource_id": data.resource_id, "note": data.note, "replan_required": True}, role)
    await record_event(db, incident.id, "REPLAN_REQUIRED", {"trigger": event_type}, "system")
    return {"accepted": True, "event": event_type, "replan_required": True}
