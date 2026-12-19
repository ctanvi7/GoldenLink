from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Assignment, Incident, Resource
from app.schemas import RejectRequest
from app.security import require_role
from app.services.events import record_event
from app.services.handshake import respond_to_assignment

router = APIRouter(prefix="/api/assignments", tags=["assignments"])


@router.get("")
def list_assignments(db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin", "ambulance", "responder"))):
    return db.query(Assignment).order_by(Assignment.requested_at.desc()).all()


@router.post("/{assignment_id}/accept")
async def accept_assignment(assignment_id: str, db: Session = Depends(get_db), role: str = Depends(require_role("ambulance", "responder", "dispatcher", "admin"))):
    assignment = respond_to_assignment(db, assignment_id, True)
    await record_event(db, assignment.incident_id, "ASSIGNMENT_ACCEPTED", {"assignment_id": assignment.id, "resource_id": assignment.resource_id}, role)
    return assignment


@router.post("/{assignment_id}/reject")
async def reject_assignment(assignment_id: str, data: RejectRequest, db: Session = Depends(get_db), role: str = Depends(require_role("ambulance", "responder", "dispatcher", "admin"))):
    assignment = respond_to_assignment(db, assignment_id, False, data.reason)
    await record_event(db, assignment.incident_id, "ASSIGNMENT_REJECTED", {"assignment_id": assignment.id, "resource_id": assignment.resource_id, "reason": data.reason}, role)
    await record_event(db, assignment.incident_id, "REPLAN_REQUIRED", {"reason": "assignment_rejected"}, "system")
    resource=db.get(Resource,assignment.resource_id)
    if resource and resource.simulation: resource.status="unavailable"; db.commit()
    from app.services.optimizer import generate_plan
    incident=db.get(Incident,assignment.incident_id)
    plan=generate_plan(db,incident)
    await record_event(db, incident.id, "PLAN_REVISED", {"plan_id":plan.id,"status":plan.status}, "system")
    return assignment

@router.patch("/{assignment_id}/status")
async def progress(assignment_id: str, data: dict, db: Session = Depends(get_db), role: str = Depends(require_role("ambulance","responder","dispatcher"))):
    a = db.get(Assignment, assignment_id)
    if not a:
        raise HTTPException(404, "Assignment not found")
    target = data.get("status")
    if (a.state, target) not in {("accepted","en_route"),("en_route","arrived")}:
        raise HTTPException(409, "Invalid transition")
    a.state = target
    db.commit()
    await record_event(db, a.incident_id, "ASSIGNMENT_"+target.upper(), {"assignment_id":a.id,"resource_id":a.resource_id}, role)
    return a
