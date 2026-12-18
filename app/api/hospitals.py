from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Resource, Incident
from app.schemas import ReadinessUpdate
from app.security import require_role
from app.services.events import record_event

router = APIRouter(prefix="/api/hospitals", tags=["hospitals"])


@router.post("/{hospital_id}/readiness")
async def update_readiness(hospital_id: str, data: ReadinessUpdate, db: Session = Depends(get_db), role: str = Depends(require_role("hospital", "dispatcher", "admin"))):
    hospital = db.get(Resource, hospital_id)
    if not hospital or hospital.kind != "hospital":
        raise HTTPException(status_code=404, detail="Hospital resource not found")
    hospital.status = "available" if data.ready else "unavailable"
    hospital.capabilities = data.confirmed_capabilities
    hospital.last_seen_at = datetime.now(timezone.utc)
    hospital.verified = True
    db.commit()
    active_incidents = db.query(Incident).filter(Incident.status != "closed").all()
    for incident in active_incidents:
        await record_event(db, incident.id, "HOSPITAL_READINESS_UPDATED", {"hospital_id": hospital_id, "ready": data.ready, "capabilities": data.confirmed_capabilities, "note": data.note}, role)
    return {"hospital_id": hospital_id, "ready": data.ready, "capabilities": hospital.capabilities}
