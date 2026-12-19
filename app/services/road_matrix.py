"""Optional standard-driving road network travel times for synthetic scenarios."""
import httpx
import math
from app.config import settings

def road_matrix(incident, resources):
    if not settings.enable_public_road_routing: return {}, "disabled"
    if len(resources)>30: return {}, "too_many_resources"
    points=[(incident.longitude,incident.latitude)]+[(r.longitude,r.latitude) for r in resources]
    coords=";".join(f"{x:.6f},{y:.6f}" for x,y in points)
    try:
        response=httpx.get(settings.osrm_base_url.rstrip("/")+"/table/v1/driving/"+coords,params={"annotations":"duration"},timeout=8,headers={"User-Agent":"GoldenLinkTrainingPrototype/1.0"})
        response.raise_for_status()
        data=response.json()
        if data.get("code")!="Ok": return {}, "routing_unavailable"
        matrix=data["durations"]
        result={}
        for i,r in enumerate(resources,1):
            value=matrix[0][i] if r.kind=="hospital" else matrix[i][0]
            if isinstance(value,(int,float)) and math.isfinite(value) and value>=0: result[r.id]=float(value)
        return result,"osrm_standard_driving"
    except (httpx.HTTPError,ValueError,KeyError,IndexError,TypeError):
        return {},"routing_unavailable"
