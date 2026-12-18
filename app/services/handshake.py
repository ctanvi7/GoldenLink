from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy.orm import Session
from app.models import Assignment, Resource


def respond_to_assignment(db: Session, assignment_id: str, accepted: bool, reason: str | None = None):
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="Assignment not found")
    if assignment.state != "requested":
        raise HTTPException(status_code=409, detail=f"Assignment is already {assignment.state}")
    assignment.state = "accepted" if accepted else "rejected"
    assignment.reason = reason
    assignment.responded_at = datetime.now(timezone.utc)
    resource = db.get(Resource, assignment.resource_id)
    if accepted and resource:
        resource.status = "busy"
    db.commit()
    db.refresh(assignment)
    return assignment
