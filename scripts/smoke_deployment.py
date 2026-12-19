"""Run against a fresh, private training deployment. No real patient data.
Optional --live checks Geoapify, OSRM and Gemini using a fictional incident.
Access token is read from the environment, never printed or sent in a URL.
"""
import argparse
import os
import re
import time
from urllib.parse import urlsplit
import httpx
from websockets.sync.client import connect

def check(condition, message):
    if not condition:
        raise RuntimeError(message)
    print("PASS:",message,flush=True)

def run(base, live):
    parts=urlsplit(base)
    local=parts.hostname in ("127.0.0.1","localhost")
    if parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("","/") or not (parts.scheme=="https" or local and parts.scheme=="http"):
        raise RuntimeError("Use an HTTPS origin (or local HTTP for isolated testing).")
    token=os.environ.get("DEMO_ACCESS_TOKEN","")
    if not re.fullmatch(r"[A-Za-z0-9_-]{24,}",token):
        raise RuntimeError("Missing valid private demo access token")
    base=base.rstrip("/")
    headers={"X-Demo-Token":token,"X-User-Role":"dispatcher"}
    with httpx.Client(base_url=base,timeout=90,follow_redirects=False) as c:
        def request(method,path,body=None):
            response=c.request(method,path,headers=headers,json=body)
            if response.status_code!=200:
                raise RuntimeError(f"{method} {path}: HTTP {response.status_code}")
            return response.json()
        check(c.get("/health").json().get("status")=="ok","Health endpoint")
        root=c.get("/")
        check(root.status_code==200 and 'id="root"' in root.text,"Same-origin frontend served")
        check(c.get("/api/incidents",headers={"X-User-Role":"dispatcher"}).status_code==401,"Anonymous API access blocked")
        incidents=request("GET","/api/incidents")
        check(not any(i["status"]!="closed" for i in incidents),"No active exercises; safe to run isolated smoke test")
        resources=request("GET","/api/resources")
        check(any(r["kind"]=="ambulance" and r["status"]=="available" and r["simulation"] for r in resources),"Training ambulance available")
        incident=None
        failed_hospital=None
        try:
            if live:
                ai=request("POST","/api/voice/extract",{"text":"ಎರಡು ಬೈಕ್‌ಗಳು ಡಿಕ್ಕಿಯಾಗಿವೆ. ಮೂರು ಜನರು ಗಾಯಗೊಂಡಿದ್ದಾರೆ. ರಸ್ತೆ ಭಾಗಶಃ ಮುಚ್ಚಿದೆ.","simulation":True,"consent":True})
                check(ai["report"]["reported_victims"]==3 and bool(ai["report"]["english_summary"]),"Gemini fictional Kannada extraction")
            incident=request("POST","/api/incidents",{"latitude":12.9716,"longitude":77.5946,"description":"Automated fictional smoke test collision","reported_victims":1,"simulation":True})["incident"]["id"]
            wsbase=("wss" if parts.scheme=="https" else "ws")+"://"+parts.netloc
            with connect(wsbase+"/ws/incidents/"+incident,subprotocols=["goldenlink",token],open_timeout=20,close_timeout=3) as ws:
                import json
                check(json.loads(ws.recv(timeout=15))["event_type"]=="INCIDENT_CREATED","Authenticated WebSocket event replay")
                if live:
                    directory=request("GET","/api/directory/hospitals?incident_id="+incident)
                    check(bool(directory["facilities"]) and all(f["readiness"]=="unknown" for f in directory["facilities"]),"Live mapped hospital discovery")
                plan=request("POST",f"/api/incidents/{incident}/optimise",{"hospital_mode":"mapped" if live else "practice"})
                rec=plan["recommendation"]
                check(plan["status"]=="proposed" and rec["solver_status"] in ("OPTIMAL","FEASIBLE"),"Feasible CP-SAT plan")
                if live:
                    check(rec["hospital_id"].startswith("T-") and rec["route_sources"].get(rec["hospital_id"])=="OSRM standard driving" and rec["route_sources"].get(rec["ambulance_id"])=="OSRM standard driving","Selected mapped hospital and road-network estimates")
                approved=request("POST",f"/api/incidents/plans/{plan['plan_id']}/approve",{})
                ambulance=next(a for a in approved["assignments"] if a["resource_id"]==rec["ambulance_id"])
                for assignment in approved["assignments"]:
                    request("POST",f"/api/assignments/{assignment['id']}/accept",{})
                aid=ambulance["id"]
                request("PATCH",f"/api/assignments/{aid}/status",{"status":"en_route"})
                request("PATCH",f"/api/assignments/{aid}/status",{"status":"arrived"})
                failed_hospital=rec["hospital_id"]
                revised=request("POST","/api/simulation/events",{"incident_id":incident,"event":"hospital_unavailable","resource_id":failed_hospital})
                rr=revised["recommendation"]
                check(revised["status"]=="proposed" and rr["hospital_id"]!=failed_hospital and rr["ambulance_id"]==rec["ambulance_id"],"Hospital failure recovery preserves ambulance")
                request("POST",f"/api/incidents/plans/{revised['plan_id']}/approve",{})
                request("POST",f"/api/hospitals/{rr['hospital_id']}/readiness",{"ready":True,"confirmed_capabilities":["emergency"]})
                request("PATCH",f"/api/assignments/{aid}/status",{"status":"transporting"})
                request("PATCH",f"/api/assignments/{aid}/status",{"status":"at_hospital"})
                handover=request("POST",f"/api/incidents/{incident}/handover",{"receiving_hospital_id":rr["hospital_id"],"confirmed_by":"Automated training test"})
                check(handover["status"]=="closed","Training handover completed")
                check(any(r["id"]==rec["ambulance_id"] and r["status"]=="available" for r in request("GET","/api/resources")),"Ambulance released")
                incident=None
            print("Smoke test passed. Training only.",flush=True)
        finally:
            if incident:
                request("POST",f"/api/incidents/{incident}/end-test",{})
            if failed_hospital:
                request("PATCH",f"/api/resources/{failed_hospital}/status",{"status":"available"})

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--url",default=os.environ.get("GOLDENLINK_URL","http://127.0.0.1:8000"))
    parser.add_argument("--live",action="store_true")
    args=parser.parse_args()
    run(args.url,args.live)
