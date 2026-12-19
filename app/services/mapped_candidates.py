"""Automatic mapped destinations for explicitly synthetic exercises only."""
import re
from app.models import Resource
from app.services.facility_discovery import discover, DirectoryUnavailable

SPECIALTY=re.compile(r"\b(eye|ophthalm\w*|nethralaya|netralaya|dental|dentist|ayurved\w*|homeopath\w*|clinic|primary health\w*|fertility|ivf|dialysis|physiotherapy|psychiatr\w*|maternity|children|paediatric|pediatric)\b",re.I)
GENERAL=re.compile(r"\b(hospitals?|medical college|multispeciality|multispecialty|multi speciality|multi specialty|trauma cent(?:re|er))\b",re.I)

def screen(facility):
    name=facility.get("name","")
    if SPECIALTY.search(name): return "specialty or clinic listing; manual review required"
    if not GENERAL.search(name): return "facility type unclear; manual review required"
    return None

def prepare_mapped(db,incident):
    facilities=discover(incident.latitude,incident.longitude)
    ids=[]
    excluded=[]
    for f in facilities:
        reason=screen(f)
        if reason:
            excluded.append({"name":f["name"],"reason":reason})
            continue
        if len(ids)>=8: continue
        rid="T-"+f["id"]
        row=db.get(Resource,rid)
        if row is None:
            row=Resource(id=rid,name=("Training proxy: "+f["name"])[:120],kind="hospital",
                latitude=f["lat"],longitude=f["lon"],simulation=True,verified=True,
                status="available",capabilities=["emergency"],
                metadata_json={"directory":f,"readiness_provenance":"assumed for training only","actual_readiness":"unknown"})
            db.add(row)
        if row.simulation and row.kind=="hospital": ids.append(rid)
    db.commit()
    return ids,excluded
