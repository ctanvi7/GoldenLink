from uuid import uuid4
from typing import Literal
from pydantic import BaseModel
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
from app.models import Assignment, Resource

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


@router.post("")
async def create_incident(data: IncidentCreate, db: Session = Depends(get_db), role: str = Depends(require_role("witness", "dispatcher"))):
    if not data.simulation:
        raise HTTPException(status_code=400, detail="Training incidents only")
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




class OptimiseRequest(BaseModel):
    hospital_mode: Literal["mapped","practice"] | None = None

@router.post("/{incident_id}/optimise")
async def optimise(
    incident_id: str,
    data: OptimiseRequest | None = None,
    db: Session = Depends(get_db),
    role: str = Depends(require_role("dispatcher", "admin"))
):
    incident = db.get(Incident, incident_id)

    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")

    plan = generate_plan(db, incident, data.hospital_mode if data else None)

    created_assignments = []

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
        "explanation": plan.explanation,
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
    assignments = create_assignments(db, plan)
    plan.status = "approved"
    db.commit()
    await record_event(db, plan.incident_id, "PLAN_APPROVED", {"plan_id": plan.id}, role)
    for assignment in assignments:
        await record_event(db, plan.incident_id, "ASSIGNMENT_REQUESTED", {"assignment_id": assignment.id, "resource_id": assignment.resource_id}, "system")
    db.refresh(plan)
    for assignment in assignments: db.refresh(assignment)
    return {"plan": {"id":plan.id,"incident_id":plan.incident_id,"status":plan.status,"recommendation":plan.recommendation,"explanation":plan.explanation}, "assignments": [{"id":a.id,"resource_id":a.resource_id,"incident_id":a.incident_id,"plan_id":a.plan_id,"state":a.state} for a in assignments]}


@router.post("/{incident_id}/handover")
async def handover(incident_id: str, data: HandoverRequest, db: Session = Depends(get_db), role: str = Depends(require_role("hospital", "dispatcher", "admin"))):
    incident = db.get(Incident, incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    if not incident.simulation or incident.status=="closed":
        raise HTTPException(409,"Only active training incidents can be handed over")
    plan=db.query(RescuePlan).filter_by(incident_id=incident_id).order_by(RescuePlan.version.desc()).first()
    if plan and plan.status!="approved": raise HTTPException(409,"Review and approve the latest rescue plan before handover")
    if not plan or plan.recommendation.get("hospital_id")!=data.receiving_hospital_id:
        raise HTTPException(409,"Handover requires the approved receiving hospital")
    hospital=db.get(Resource,data.receiving_hospital_id)
    if not plan.recommendation.get("hospital_readiness_confirmed"): raise HTTPException(409,"Receiving hospital must confirm test readiness for the approved plan")
    if not hospital or hospital.status!="available":
        raise HTTPException(409,"Receiving hospital is unavailable")
    ambulance=db.query(Assignment).filter_by(plan_id=plan.id,resource_id=plan.recommendation.get("ambulance_id")).first()
    if not ambulance or ambulance.state!="at_hospital": raise HTTPException(409,"Ambulance must acknowledge arrival at receiving hospital before test handover")
    for a in db.query(Assignment).filter_by(incident_id=incident_id).all():
        if a.state in ("requested","accepted","en_route","arrived","transporting","at_hospital"):
            a.state="completed" if a.state in ("arrived","at_hospital") else "cancelled"
            resource=db.get(Resource,a.resource_id)
            if resource and resource.status=="busy":
                resource.status="available"
    incident.status = "closed"
    db.commit()
    await record_event(db, incident_id, "PATIENT_HANDOVER_CONFIRMED", {"receiving_hospital_id": data.receiving_hospital_id, "confirmed_by": data.confirmed_by, "notes": data.notes}, role)
    await record_event(db, incident_id, "INCIDENT_CLOSED", {}, "system")
    return {"incident_id": incident_id, "status": "closed"}

@router.get("/{incident_id}/plans")
def list_plans(incident_id: str, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher","hospital","ambulance","responder"))):
    plans=db.query(RescuePlan).filter_by(incident_id=incident_id).order_by(RescuePlan.version.desc()).all()
    active=("requested","accepted","en_route","arrived","transporting","at_hospital")
    return [dict(id=p.id, incident_id=p.incident_id,status=p.status,recommendation=p.recommendation,explanation=p.explanation,
        assignments=[dict(id=a.id,resource_id=a.resource_id,incident_id=a.incident_id,state=a.state) for a in
        (db.query(Assignment).filter(Assignment.incident_id==incident_id,Assignment.state.in_(active)).all()
         if i==0 and p.status in ("proposed","infeasible") else db.query(Assignment).filter_by(plan_id=p.id).all())])
        for i,p in enumerate(plans)]


@router.post("/{incident_id}/end-test")
async def end_test(incident_id: str, db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher","admin"))):
    incident=db.get(Incident,incident_id)
    if not incident or not incident.simulation:
        raise HTTPException(404,"Training incident not found")
    states=("requested","accepted","en_route","arrived","transporting","at_hospital")
    assignments=db.query(Assignment).filter(Assignment.incident_id==incident_id,Assignment.state.in_(states)).all()
    was_closed=incident.status=="closed"
    released=[]
    for a in assignments:
        a.state="cancelled"
        resource=db.get(Resource,a.resource_id)
        other=db.query(Assignment).filter(Assignment.resource_id==a.resource_id,Assignment.incident_id!=incident_id,Assignment.state.in_(states)).first()
        if resource and resource.simulation and resource.status=="busy" and not other:
            resource.status="available"
            released.append(resource.id)
    if not was_closed:
        for p in db.query(RescuePlan).filter(RescuePlan.incident_id==incident_id,RescuePlan.status.in_(["approved","proposed","infeasible"])).all():
            p.status="cancelled"
        incident.status="closed"
    db.commit()
    await record_event(db,incident_id,"STALE_TRAINING_ASSIGNMENTS_RELEASED" if was_closed else "TRAINING_INCIDENT_ENDED",{"cancelled_assignments":len(assignments),"released_resources":released,"note":"Training exercise ended; no patient handover claimed."},role)
    return {"incident_id":incident_id,"status":"closed","released_resources":released,"cancelled_assignments":len(assignments)}
