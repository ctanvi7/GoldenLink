from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Incident, IncidentEvent, RescuePlan
from app.schemas import IncidentCreate, HandoverRequest
from app.security import require_role
from app.services.events import record_event
from app.services.deduplication import find_possible_duplicates
from app.services.optimizer import generate_plan, create_assignments
from uuid import uuid4
from app.models import Assignment

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


@router.post("")
async def create_incident(data: IncidentCreate, db: Session = Depends(get_db), role: str = Depends(require_role("witness", "dispatcher"))):
    incident_id = f"GL-{uuid4().hex[:10].upper()}"
    duplicates = find_possible_duplicates(db, data.latitude, data.longitude)
    incident = Incident(id=incident_id, **data.model_dump())
    db.add(incident)
    db.commit()
    db.refresh(incident)
    await record_event(db, incident_id, "INCIDENT_CREATED", {"reported_victims": data.reported_victims, "possible_duplicates": duplicates}, role)
    if duplicates:
        await record_event(db, incident_id, "POSSIBLE_DUPLICATE_FOUND", {"matches": duplicates}, "system")
    return {
    "incident": {
        "id": incident.id,
        "latitude": incident.latitude,
        "longitude": incident.longitude,
        "location_accuracy_m": incident.location_accuracy_m,
        "description": incident.description,
        "reported_victims": incident.reported_victims,
        "status": incident.status,
        "simulation": incident.simulation,
        "created_at": incident.created_at.isoformat()
    },
        "possible_duplicates": duplicates
}


@router.get("")
def list_incidents(db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin", "hospital", "ambulance", "responder"))):
    return db.query(Incident).order_by(Incident.created_at.desc()).all()


@router.get("/{incident_id}")
def get_incident(incident_id: str, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin", "hospital", "ambulance", "responder", "witness"))):
    incident = db.get(Incident, incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident


@router.get("/{incident_id}/timeline")
def timeline(incident_id: str, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin", "hospital", "ambulance", "responder"))):
    if not db.get(Incident, incident_id):
        raise HTTPException(status_code=404, detail="Incident not found")
    return db.query(IncidentEvent).filter_by(incident_id=incident_id).order_by(IncidentEvent.id).all()




@router.post("/{incident_id}/optimise")
async def optimise(
    incident_id: str,
    db: Session = Depends(get_db),
    role: str = Depends(require_role("dispatcher", "admin"))
):
    incident = db.get(Incident, incident_id)

    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")

    plan = generate_plan(db, incident)

    created_assignments = []

    if plan.status == "proposed":
        recommendation = plan.recommendation or {}

        resource_ids = [
            recommendation.get("ambulance_id"),
            recommendation.get("responder_id")
        ]

        for resource_id in dict.fromkeys(resource_ids):
            if not resource_id:
                continue

            existing = db.query(Assignment).filter_by(
                plan_id=plan.id,
                resource_id=resource_id
            ).first()

            if existing:
                created_assignments.append(existing)
                continue

            assignment = Assignment(
                id=f"AS-{uuid4().hex[:10].upper()}",
                incident_id=incident_id,
                plan_id=plan.id,
                resource_id=resource_id,
                state="requested"
            )

            db.add(assignment)
            db.flush()

            created_assignments.append(assignment)

            await record_event(
                db,
                incident_id,
                "ASSIGNMENT_REQUESTED",
                {
                    "assignment_id": assignment.id,
                    "resource_id": resource_id,
                    "plan_id": plan.id
                },
                role
            )

    db.commit()

    await record_event(
        db,
        incident_id,
        "PLAN_GENERATED",
        {
            "plan_id": plan.id,
            "status": plan.status,
            "recommendation": plan.recommendation
        },
        role
    )

    return {
        "plan_id": plan.id,
        "incident_id": incident_id,
        "status": plan.status,
        "recommendation": plan.recommendation,
        "assignments": [
            {
                "assignment_id": a.id,
                "resource_id": a.resource_id,
                "state": a.state
            }
            for a in created_assignments
        ]
    }


@router.post("/plans/{plan_id}/approve")
async def approve_plan(plan_id: str, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin"))):
    plan = db.get(RescuePlan, plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    if plan.status != "proposed":
        raise HTTPException(status_code=409, detail=f"Plan cannot be approved from state: {plan.status}")
    plan.status = "approved"
    db.commit()
    assignments = create_assignments(db, plan)
    await record_event(db, plan.incident_id, "PLAN_APPROVED", {"plan_id": plan.id}, role)
    for assignment in assignments:
        await record_event(db, plan.incident_id, "ASSIGNMENT_REQUESTED", {"assignment_id": assignment.id, "resource_id": assignment.resource_id}, "system")
    return {"plan": plan, "assignments": assignments}


@router.post("/{incident_id}/handover")
async def handover(incident_id: str, data: HandoverRequest, db: Session = Depends(get_db), role: str = Depends(require_role("hospital", "dispatcher", "admin"))):
    incident = db.get(Incident, incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    incident.status = "closed"
    db.commit()
    await record_event(db, incident_id, "PATIENT_HANDOVER_CONFIRMED", {"receiving_hospital_id": data.receiving_hospital_id, "confirmed_by": data.confirmed_by, "notes": data.notes}, role)
    await record_event(db, incident_id, "INCIDENT_CLOSED", {}, "system")
    return {"incident_id": incident_id, "status": "closed"}
