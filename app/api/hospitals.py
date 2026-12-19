from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Resource, Incident, RescuePlan
from app.schemas import ReadinessUpdate
from app.security import require_role
from app.services.events import record_event

router = APIRouter(prefix="/api/hospitals", tags=["hospitals"])


@router.post("/{hospital_id}/readiness")
async def update_readiness(hospital_id: str, data: ReadinessUpdate, db: Session = Depends(get_db), role: str = Depends(require_role("hospital", "dispatcher", "admin"))):
    hospital = db.get(Resource, hospital_id)
    if not hospital or hospital.kind != "hospital":
        raise HTTPException(status_code=404, detail="Hospital resource not found")
    if not hospital.simulation: raise HTTPException(409,"Training hospitals only")
    hospital.status = "available" if data.ready else "unavailable"
    hospital.capabilities = data.confirmed_capabilities
    hospital.last_seen_at = datetime.now(timezone.utc)
    hospital.verified = True
    db.commit()
    active_incidents = db.query(Incident).filter(Incident.status != "closed").all()
    for incident in active_incidents:
        plan=db.query(RescuePlan).filter_by(incident_id=incident.id).order_by(RescuePlan.version.desc()).first()
        if plan and plan.status=="approved" and plan.recommendation.get("hospital_id")==hospital_id:
            plan.recommendation={**plan.recommendation,"hospital_readiness_confirmed":data.ready}
            db.commit()
        await record_event(db, incident.id, "HOSPITAL_READINESS_UPDATED", {"hospital_id": hospital_id, "ready": data.ready, "capabilities": data.confirmed_capabilities, "note": data.note}, role)
        if not data.ready and plan and plan.status=="approved" and plan.recommendation.get("hospital_id")==hospital_id:
            from app.services.optimizer import generate_plan
            revised=generate_plan(db,incident)
            await record_event(db,incident.id,"PLAN_REVISED",{"plan_id":revised.id,"status":revised.status},"system")
    return {"hospital_id": hospital_id, "ready": data.ready, "capabilities": hospital.capabilities}
