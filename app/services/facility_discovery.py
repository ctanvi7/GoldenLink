"""Public map directory lookup. Facility identity is not clinical verification."""
import math
import time
from threading import Lock
import httpx
from app.services.routing import haversine_km

_cache={}
_lock=Lock()
URL="https://overpass-api.de/api/interpreter"

def parse_hospitals(data, lat, lon):
    out=[]
    for item in data.get("elements",[]):
        tags=item.get("tags",{})
        name=tags.get("name:en") or tags.get("name")
        center=item.get("center",item)
        x,y=center.get("lat"),center.get("lon")
        if not isinstance(name,str) or not name.strip() or not isinstance(x,(float,int)) or not isinstance(y,(float,int)) or not math.isfinite(x) or not math.isfinite(y) or not -90<=x<=90 or not -180<=y<=180: continue
        if any(h["name"].casefold()==name.casefold() and haversine_km(x,y,h["lat"],h["lon"])<.3 for h in out): continue
        kind=item.get("type")
        if kind not in ("node","way","relation"): continue
        out.append(dict(id=f"osm-{kind}-{item['id']}",name=name,lat=x,lon=y,
            distance_km=round(haversine_km(lat,lon,x,y),2),
            emergency_tag=tags.get("emergency","unknown"),
            source_url=f"https://www.openstreetmap.org/{kind}/{item['id']}",
            source="OpenStreetMap community-contributed directory",
            readiness="unknown",clinical_capabilities_verified=False))
    return sorted(out,key=lambda h:h["distance_km"])[:12]

def discover(lat,lon):
    key=(round(lat,3),round(lon,3))
    with _lock:
        hit=_cache.get(key)
        if hit and time.monotonic()-hit[0]<600: return hit[1]
    query=f'[out:json][timeout:20];(nwr["amenity"="hospital"](around:12000,{lat},{lon});nwr["healthcare"="hospital"](around:12000,{lat},{lon}););out center;'
    with httpx.Client(timeout=25,headers={"User-Agent":"GoldenLinkTrainingPrototype/1.0"}) as client:
        response=client.post(URL,data={"data":query});response.raise_for_status()
    records=parse_hospitals(response.json(),lat,lon)
    with _lock:
        if len(_cache)>100: _cache.clear()
        _cache[key]=(time.monotonic(),records)
    return records
