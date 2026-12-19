"""Public map directory lookup. Facility identity is not clinical verification."""
import math
import hashlib
from app.config import settings
import time
from threading import Lock
import httpx
from app.services.routing import haversine_km

_cache={}
_lock=Lock()
URLS=("https://overpass-api.de/api/interpreter","https://overpass.private.coffee/api/interpreter")

class DirectoryUnavailable(Exception):
    pass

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

def geoapify(lat,lon):
    response=httpx.get("https://api.geoapify.com/v2/places",params={"categories":"healthcare.hospital","filter":f"circle:{lon},{lat},12000","bias":f"proximity:{lon},{lat}","limit":50,"apiKey":settings.geoapify_api_key},timeout=12)
    response.raise_for_status()
    out=[]
    for feature in response.json()["features"]:
        p=feature.get("properties",{})
        name=p.get("name")
        x,y=p.get("lat"),p.get("lon")
        if not isinstance(name,str) or not name.strip() or not isinstance(x,(int,float)) or not isinstance(y,(int,float)) or not math.isfinite(x) or not math.isfinite(y) or not -90<=x<=90 or not -180<=y<=180: continue
        if any(h["name"].casefold()==name.casefold() and haversine_km(x,y,h["lat"],h["lon"])<.3 for h in out): continue
        ident=hashlib.sha256(str(p.get("place_id") or (name,x,y)).encode()).hexdigest()[:24]
        out.append(dict(id="geo-"+ident,name=name,lat=x,lon=y,distance_km=round(haversine_km(lat,lon,x,y),2),emergency_tag="unknown",source_url=f"https://www.openstreetmap.org/?mlat={x}&mlon={y}#map=17/{x}/{y}",source="Geoapify Places / OpenStreetMap",readiness="unknown",clinical_capabilities_verified=False))
    return sorted(out,key=lambda h:h["distance_km"])[:12]

def discover(lat,lon):
    key=(round(lat,3),round(lon,3))
    with _lock:
        hit=_cache.get(key)
        if hit and time.monotonic()-hit[0]<600: return hit[1]
    # GET avoids networks that block POST to public map services.
    query=f'[out:json][timeout:12];nwr["amenity"="hospital"](around:12000,{lat},{lon});out center;'
    errors=[]
    if settings.geoapify_api_key:
        try:
            records=geoapify(lat,lon)
            with _lock:
                if len(_cache)>100: _cache.clear()
                _cache[key]=(time.monotonic(),records)
            return records
        except httpx.HTTPStatusError as exc:
            errors.append(f"Geoapify: HTTP {exc.response.status_code}")
        except (httpx.RequestError,ValueError,KeyError,TypeError) as exc:
            errors.append(f"Geoapify: {type(exc).__name__}")
    with httpx.Client(timeout=httpx.Timeout(18,connect=5),follow_redirects=True,headers={"User-Agent":"GoldenLinkTrainingPrototype/1.0","Accept":"application/json"}) as client:
        for url in URLS:
            try:
                response=client.get(url,params={"data":query})
                response.raise_for_status()
                data=response.json()
                if not isinstance(data,dict) or not isinstance(data.get("elements"),list) or data.get("remark"):
                    raise ValueError("Incomplete Overpass response")
                records=parse_hospitals(data,lat,lon)
                with _lock:
                    if len(_cache)>100: _cache.clear()
                    _cache[key]=(time.monotonic(),records)
                return records
            except httpx.HTTPStatusError as exc:
                errors.append(f"{exc.request.url.host}: HTTP {exc.response.status_code}")
            except (httpx.RequestError,ValueError,KeyError,TypeError) as exc:
                errors.append(f"{url.split('/')[2]}: {type(exc).__name__}")
    raise DirectoryUnavailable("; ".join(errors))
