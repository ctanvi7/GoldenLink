from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.database import get_db
from app.models import Incident, Resource, Assignment, RescuePlan
from app.security import require_role

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/summary")
def summary(db: Session = Depends(get_db), role: str = Depends(require_role("dispatcher", "admin"))):
    return {
        "incidents_total": db.query(func.count(Incident.id)).scalar() or 0,
        "incidents_active": db.query(func.count(Incident.id)).filter(Incident.status != "closed").scalar() or 0,
        "resources_total": db.query(func.count(Resource.id)).scalar() or 0,
        "resources_available": db.query(func.count(Resource.id)).filter(Resource.status == "available").scalar() or 0,
        "assignments_total": db.query(func.count(Assignment.id)).scalar() or 0,
        "assignments_accepted": db.query(func.count(Assignment.id)).filter(Assignment.state == "accepted").scalar() or 0,
        "plans_proposed": db.query(func.count(RescuePlan.id)).filter(RescuePlan.status == "proposed").scalar() or 0,
        "plans_infeasible": db.query(func.count(RescuePlan.id)).filter(RescuePlan.status == "infeasible").scalar() or 0,
    }


@router.get("/research")
def research(role: str = Depends(require_role("dispatcher","admin"))):
    from goldenlink_intelligence.integration import run_research_workflow
    return run_research_workflow().to_dict()


@router.get("/joint-advisory")
def joint(conservative:bool=False,db:Session=Depends(get_db),role:str=Depends(require_role("dispatcher","admin"))):
    from app.services.joint_advisory import joint_advisory
    return joint_advisory(db,conservative)
