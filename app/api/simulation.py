from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Incident, Resource, Assignment, RescuePlan
from app.schemas import SimulationEvent
from app.security import require_role
from app.services.events import record_event

router = APIRouter(prefix="/api/simulation", tags=["simulation"])


@router.post("/events")
async def inject_event(data: SimulationEvent, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin"))):
    incident = db.get(Incident, data.incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    if not incident.simulation or incident.status=="closed":
        raise HTTPException(status_code=400, detail="Simulation events cannot be applied to a non-simulation incident")
    resource = db.get(Resource, data.resource_id) if data.resource_id else None
    if data.event != "new_incident" and not resource:
        raise HTTPException(status_code=404, detail="Resource not found")
    if resource and not resource.simulation:
        raise HTTPException(400, "Training resources only")
    if resource:
        if db.query(Assignment).filter(Assignment.resource_id==resource.id,Assignment.incident_id!=incident.id,Assignment.state.in_(["requested","accepted","en_route","arrived","transporting","at_hospital"])).first():
            raise HTTPException(409,"Resource is committed to another incident")
        expected={"hospital_unavailable":"hospital","ambulance_unavailable":"ambulance","responder_unavailable":"responder"}.get(data.event)
        if resource.kind!=expected:
            raise HTTPException(400,"Resource type does not match failure")
        resource.status = "unavailable"
        for a in db.query(Assignment).filter_by(incident_id=incident.id,resource_id=resource.id).all():
            if a.state in ("requested","accepted","en_route","arrived","transporting","at_hospital"):
                a.state="failed"
        db.commit()
    event_type = data.event.upper()
    await record_event(db, incident.id, event_type, {"resource_id": data.resource_id, "note": data.note, "replan_required": True}, role)
    await record_event(db, incident.id, "REPLAN_REQUIRED", {"trigger": event_type}, "system")
    if data.event == "new_incident":
        return {"accepted": True, "event": event_type, "replan_required": True, "note":"Create a second test SOS to model a separate incident."}
    from app.services.optimizer import generate_plan
    plan = generate_plan(db, incident)
    await record_event(db, incident.id, "PLAN_REVISED", {"plan_id":plan.id,"status":plan.status}, "system")
    return {"accepted": True, "event": event_type, "plan_id": plan.id, "status":plan.status, "recommendation":plan.recommendation}


@router.post("/run")
def run_synthetic_benchmark(role: str = Depends(require_role("dispatcher","admin"))):
    from goldenlink_intelligence.integration import run_research_workflow
    return run_research_workflow().to_dict()
