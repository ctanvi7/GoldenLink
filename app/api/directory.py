from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Incident, Resource
from app.security import require_role
from app.services.facility_discovery import discover, DirectoryUnavailable
from pydantic import BaseModel
import httpx

router=APIRouter(prefix="/api/directory",tags=["directory"])
class ImportRequest(BaseModel):
    incident_id:str
    facility_id:str
    acknowledge_simulation:bool=False

def incident_for(db,id):
    row=db.get(Incident,id)
    if not row or not row.simulation or row.status=="closed":
        raise HTTPException(409,"Choose an active training incident")
    return row

def nearby(row):
    try: return discover(row.latitude,row.longitude)
    except DirectoryUnavailable as exc:
        raise HTTPException(503,f"Public hospital lookup failed: {exc}. No fictional results substituted.") from exc

@router.get("/hospitals")
def hospitals(incident_id:str=Query(...),db:Session=Depends(get_db),role:str=Depends(require_role("dispatcher","admin"))):
    row=incident_for(db,incident_id)
    return {"facilities":nearby(row),"source":"Public map directory (Geoapify or Overpass)","readiness":"unknown","notice":"Map listings are not verified trauma facilities. No hospital has been contacted."}

@router.post("/training-hospital")
def import_hospital(data:ImportRequest,db:Session=Depends(get_db),role:str=Depends(require_role("dispatcher","admin"))):
    if not data.acknowledge_simulation: raise HTTPException(400,"Explicit training assumption required")
    row=incident_for(db,data.incident_id)
    facility=next((h for h in nearby(row) if h["id"]==data.facility_id),None)
    if not facility: raise HTTPException(404,"Facility not found in current directory results")
    rid="T-"+facility["id"]
    resource=db.get(Resource,rid)
    if not resource:
        resource=Resource(id=rid,name="Training proxy: "+facility["name"],kind="hospital",latitude=facility["lat"],longitude=facility["lon"],simulation=True,verified=True,status="available",capabilities=["emergency"],metadata_json={"directory":facility,"readiness_provenance":"assumed for training only","actual_readiness":"unknown"})
        db.add(resource);db.commit()
    elif not resource.simulation: raise HTTPException(409,"Cannot modify real resource")
    return {"id":rid,"name":resource.name,"status":resource.status,"notice":"Training proxy only; actual clinical capability and readiness unknown"}
