from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy.orm import Session
from app.models import Assignment, Resource, Incident


def respond_to_assignment(db: Session, assignment_id: str, accepted: bool, reason: str | None = None):
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="Assignment not found")
    if assignment.state != "requested":
        raise HTTPException(status_code=409, detail=f"Assignment is already {assignment.state}")
    incident=db.get(Incident,assignment.incident_id)
    resource=db.get(Resource,assignment.resource_id)
    if not incident or not incident.simulation or incident.status=="closed": raise HTTPException(409,"Incident is not active")
    if accepted and (not resource or resource.status!="available"): raise HTTPException(409,"Resource not available")
    assignment.state = "accepted" if accepted else "rejected"
    assignment.reason = reason
    assignment.responded_at = datetime.now(timezone.utc)
    resource = db.get(Resource, assignment.resource_id)
    if accepted and resource:
        resource.status = "busy"
    db.commit()
    db.refresh(assignment)
    return assignment
