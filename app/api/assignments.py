from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Assignment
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
    return assignment
