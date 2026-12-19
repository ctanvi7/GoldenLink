"""Read-only joint allocation over current unassigned synthetic incidents."""
from datetime import datetime, timezone
from app.models import Incident, Resource, Assignment, RescuePlan
from app.services.routing import estimate_travel_minutes
from app.services.road_matrix import road_matrix
from goldenlink_intelligence.models import Coordinate, Resource as Candidate, ResourceKind, Incident as Case
from goldenlink_intelligence.rescue_graph import RescueGraph
from goldenlink_intelligence.capability_matching import CapabilityMatcher, ResourceInfo, ResourceStatus, ConfirmationStatus
from goldenlink_intelligence.rescue_optimizer import RescuePathOptimizer, OptimizationConfig
from goldenlink_intelligence.multi_incident_optimizer import MultiIncidentOptimizer
from goldenlink_intelligence.uncertainty import TimeInterval, ObjectivePolicy

ACTIVE=("requested","accepted","en_route","arrived","transporting","at_hospital")

def joint_advisory(db, conservative=False):
    active=db.query(Assignment).filter(Assignment.state.in_(ACTIVE)).all()
    locked={a.resource_id for a in active}
    committed_incidents={a.incident_id for a in active}
    candidates=db.query(Incident).filter(Incident.simulation==True,Incident.status!="closed").order_by(Incident.created_at.asc()).all()
    queue=[i for i in candidates if i.id not in committed_incidents]
    chosen=queue[:4]
    rows=[r for r in db.query(Resource).filter_by(simulation=True,verified=True,status="available").all()
          if r.id not in locked and r.kind in ("responder","ambulance","hospital") and "emergency" in (r.capabilities or [])]
    # An approved training destination occupies one assumed receiving slot.
    occupied={p.recommendation.get("hospital_id") for p in db.query(RescuePlan).filter_by(status="approved").all()
              if p.incident_id in committed_incidents}
    rows=[r for r in rows if r.id not in occupied]
    graph=RescueGraph(); nodes={}; hospital_nodes={}; info={}; resources=[]; cases=[]; matching={}; configs={}; intervals={}; provenance={}
    for r in rows:
        point=Coordinate(r.latitude,r.longitude)
        graph.add_location(r.id,point); nodes[r.id]=r.id
        if r.kind=="hospital": hospital_nodes[r.id]=r.id
        resources.append(Candidate(r.id,ResourceKind(r.kind),point,frozenset(r.capabilities),True,1))
        info[r.id]=ResourceInfo(ResourceStatus.AVAILABLE,ConfirmationStatus.SIMULATED,datetime.now(timezone.utc),True if r.kind=="hospital" else None)
    if not chosen: return {"status":"NO_PENDING_INCIDENTS","rows":[],"unassigned":[],"excluded_committed":len(committed_incidents),"notice":"No unassigned active training incidents."}
    incident_nodes={}
    for i in chosen:
        case=Case(i.id,Coordinate(i.latitude,i.longitude),{"emergency"}); cases.append(case)
        node="incident:"+i.id; incident_nodes[i.id]=node; graph.add_location(node,case.location)
        # Honor the latest plan's mapped/practice pool; no discovery or writes from this advisory.
        latest=db.query(RescuePlan).filter_by(incident_id=i.id).order_by(RescuePlan.version.desc()).first()
        mapped=latest and latest.recommendation.get("hospital_mode")=="mapped"
        allowed=set(latest.recommendation.get("mapped_candidate_ids",[])) if mapped else set()
        eligible=[r for r in rows if r.kind!="hospital" or (r.id in allowed if mapped else not r.id.startswith("T-"))]
        matrix,status=road_matrix(i,eligible); provenance[i.id]=status
        for r in eligible:
            if status=="osrm_standard_driving" and r.id not in matrix: continue
            seconds=matrix.get(r.id,60*estimate_travel_minutes(r.latitude,r.longitude,i.latitude,i.longitude,35 if r.kind=="hospital" else 25))
            a,b=(node,r.id) if r.kind=="hospital" else (r.id,node)
            graph.add_route(a,b,max(.001,seconds))
        ids={r.id for r in eligible}
        matching[i.id]=CapabilityMatcher(graph).match(case,[r for r in resources if r.resource_id in ids],incident_node_id=node,location_nodes=nodes,resource_info=info)
        configs[i.id]=OptimizationConfig(responder_assistance_required=bool(matching[i.id].responders),scene_assessment_seconds=180,default_hospital_handover_seconds=120)
        if conservative:
            paths=RescuePathOptimizer(graph,configs[i.id]).generate_pathway_candidates(matching[i.id],incident_node_id=node,hospital_nodes=hospital_nodes).pathways
            intervals[i.id]={}
            for p in paths:
                components={"ambulance_travel":p.ambulance_route_time,"responder_travel":p.responder_route_time or 0,"transport":p.transport_route_time}
                intervals[i.id][p.plan_id]={k:TimeInterval(v,.8*v,1.5*v,"synthetic stress assumption") for k,v in components.items()}
    result=MultiIncidentOptimizer(graph).optimize(cases,matching,incident_nodes=incident_nodes,hospital_nodes=hospital_nodes,pathway_configs=configs,uncertainty_enabled=conservative,objective_policy=ObjectivePolicy.CONSERVATIVE if conservative else ObjectivePolicy.NOMINAL,pathway_uncertainty=intervals)
    names={r.id:r.name.replace("Training proxy: ","") for r in rows}
    def row(i,p,include_stress=True):
        estimate=result.pathway_time_estimates.get(i) if include_stress else None
        return {"incident":i,"ambulance":names[p.ambulance.resource.resource_id],"responder":names[p.responder.resource.resource_id] if p.responder else None,"hospital":names[p.hospital.resource.resource_id],"care_minutes":round(p.estimated_time_to_appropriate_care/60,2),"stress_upper_minutes":round(estimate.upper/60,2) if estimate else None}
    return {"status":result.solver_status,"rows":[row(i,p) for i,p in result.selected_pathways.items()],
            "unassigned":list(result.unassigned_incidents),"independent_conflicts":[{"resource":c.resource_id,"incidents":list(c.incident_ids)} for c in result.independent_baseline.conflicts],
            "independent_rows":[row(i,p,False) for i,p in result.independent_baseline.selected_pathways.items()],
            "solver_ms":result.solver_runtime_ms,"queue_size":len(queue),"evaluated":len(chosen),"excluded_committed":len(committed_incidents),"routing":provenance,
            "policy":"conservative synthetic 0.8–1.5× travel interval" if conservative else "nominal","notice":"Read-only training advisory. Equal incident weights; all selected incidents required; one assumed receiving slot per hospital. No clinical triage or dispatch. If infeasible, dispatcher must review capacity."}
