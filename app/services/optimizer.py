from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy.orm import Session
from app.models import Incident, Resource, RescuePlan, Assignment
from app.services.routing import estimate_travel_minutes


def generate_plan(db: Session, incident: Incident):
    resources = db.query(Resource).filter(Resource.status == "available").all()
    fresh = []
    now = datetime.now(timezone.utc)
    for resource in resources:
        seen = resource.last_seen_at
        if seen and seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        age = (now - seen).total_seconds() if seen else 10**9
        if age <= 180:
            fresh.append(resource)

    ambulances = [r for r in fresh if r.kind == "ambulance"]
    responders = [r for r in fresh if r.kind == "responder"]
    hospitals = [r for r in fresh if r.kind == "hospital" and r.verified]

    ambulance = min(
        ambulances,
        key=lambda r: estimate_travel_minutes(r.latitude, r.longitude, incident.latitude, incident.longitude),
        default=None,
    )
    responder = min(
        responders,
        key=lambda r: estimate_travel_minutes(r.latitude, r.longitude, incident.latitude, incident.longitude),
        default=None,
    )

    required = set()
    if incident.reported_victims >= 1:
        required.add("emergency")
    suitable_hospitals = [
        h for h in hospitals
        if not required or required.issubset(set(h.capabilities or []))
    ]
    hospital = min(
        suitable_hospitals,
        key=lambda r: estimate_travel_minutes(incident.latitude, incident.longitude, r.latitude, r.longitude, 35),
        default=None,
    )

    if ambulance is None:
        status = "infeasible"
        explanation = "No fresh available ambulance resource was found. Escalation is required."
    elif hospital is None:
        status = "infeasible"
        explanation = "No verified, fresh hospital with the configured required capability was found. Dispatcher escalation is required."
    else:
        status = "proposed"
        explanation = "Selected the nearest fresh available ambulance and a verified hospital matching the prototype capability requirement. A dispatcher must review and approve this proposal."

    recommendation = {
        "responder_id": responder.id if responder else None,
        "ambulance_id": ambulance.id if ambulance else None,
        "hospital_id": hospital.id if hospital else None,
        "estimated_ambulance_to_scene_min": round(estimate_travel_minutes(ambulance.latitude, ambulance.longitude, incident.latitude, incident.longitude), 1) if ambulance else None,
        "estimated_scene_to_hospital_min": round(estimate_travel_minutes(incident.latitude, incident.longitude, hospital.latitude, hospital.longitude, 35), 1) if hospital else None,
        "resource_status": "fresh_at_plan_time",
        "simulation": incident.simulation,
        "algorithm": "prototype_feasibility_then_nearest",
    }
    version = db.query(RescuePlan).filter_by(incident_id=incident.id).count() + 1
    plan = RescuePlan(
        id=f"PL-{uuid4().hex[:10].upper()}",
        incident_id=incident.id,
        version=version,
        status=status,
        recommendation=recommendation,
        explanation=explanation,
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


def create_assignments(db: Session, plan: RescuePlan):
    created = []
    for key in ("responder_id", "ambulance_id"):
        resource_id = plan.recommendation.get(key)
        if not resource_id:
            continue
        assignment = Assignment(
            id=f"AS-{uuid4().hex[:10].upper()}",
            incident_id=plan.incident_id,
            plan_id=plan.id,
            resource_id=resource_id,
            state="requested",
        )
        db.add(assignment)
        created.append(assignment)
    db.commit()
    return created
