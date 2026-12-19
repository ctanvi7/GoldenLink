"""Bridge database resources to Member 2's actual CP-SAT RescuePath solver.
Travel times are modeled from straight-line distance, NOT emergency vehicle routing.
"""
from datetime import datetime, timezone, timedelta
from dataclasses import replace
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy.orm import Session
from app.models import Incident, Resource, RescuePlan, Assignment
from app.services.routing import estimate_travel_minutes
from app.services.road_matrix import road_matrix
from goldenlink_intelligence.models import Incident as Case, Resource as Candidate, Coordinate, ResourceKind
from goldenlink_intelligence.rescue_graph import RescueGraph
from goldenlink_intelligence.capability_matching import CapabilityMatcher, MatchingPolicy, ResourceInfo, ResourceStatus, ConfirmationStatus
from goldenlink_intelligence.rescue_optimizer import RescuePathOptimizer, OptimizationConfig

def generate_plan(db: Session, incident: Incident):
    if not incident.simulation or incident.status == "closed":
        raise HTTPException(409, "Only active training incidents may be optimized")
    now = datetime.now(timezone.utc)
    # Synthetic registry records are scenario inputs, not live provider telemetry.
    # Do not expire explicitly simulated availability merely due to elapsed demo time.
    graph = RescueGraph()
    node = "incident:" + incident.id
    point = Coordinate(incident.latitude, incident.longitude)
    graph.add_location(node, point)
    candidates, info, locations, hospitals = [], {}, {}, {}
    active_states=("requested","accepted","en_route","arrived")
    active=db.query(Assignment).filter(Assignment.state.in_(active_states)).all()
    own={a.resource_id:a for a in active if a.incident_id==incident.id}
    locked={a.resource_id for a in active if a.incident_id!=incident.id}
    fixed={}
    for rid,a in own.items():
        row=db.get(Resource,rid)
        if row and row.status in ("available","busy"):
            fixed[row.kind]=rid
    # Preserve all viable existing assignments; do not silently substitute a committed crew.
    rows=db.query(Resource).filter_by(simulation=True).all()
    matrix, routing_status=road_matrix(incident,rows)
    route_sources={}
    for row in rows:
        if row.kind not in ("ambulance","responder","hospital"):
            continue
        kind = ResourceKind(row.kind)
        pos = Coordinate(row.latitude, row.longitude)
        rid = row.id
        graph.add_location(rid, pos)
        locations[rid] = rid
        is_hospital = kind == ResourceKind.HOSPITAL
        if is_hospital:
            hospitals[rid] = rid
        source, target = (node,rid) if is_hospital else (rid,node)
        minutes = estimate_travel_minutes(row.latitude,row.longitude,incident.latitude,incident.longitude,35 if is_hospital else 25)
        seconds=matrix.get(rid)
        route_sources[rid]="OSRM standard driving" if seconds is not None else "modeled distance and assumed speed"
        graph.add_route(source,target,max(0.001,seconds if seconds is not None else minutes*60))
        available = (row.status == "available" or (rid in own and row.status == "busy")) and rid not in locked and (row.kind not in fixed or fixed[row.kind]==rid)
        seen = row.last_seen_at
        if seen and seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        candidates.append(Candidate(rid,kind,pos,frozenset(row.capabilities or []),available))
        info[rid] = ResourceInfo(ResourceStatus.AVAILABLE if available else ResourceStatus.OUT_OF_SERVICE,
            ConfirmationStatus.SIMULATED if row.verified else ConfirmationStatus.UNKNOWN,seen,
            bool(row.verified and available) if is_hospital else None)
    # Shared nonclinical capability label supplied by the demo registry.
    case = Case(incident.id,point,{"emergency"})
    matched = CapabilityMatcher(graph,policy=MatchingPolicy(allow_simulated_information=True)).match(
        case,candidates,incident_node_id=node,location_nodes=locations,resource_info=info,now=now)
    # The existing solver treats responders as required when selected. Retain this
    # documented assumption for now rather than silently changing research semantics.
    result = RescuePathOptimizer(graph,OptimizationConfig(
        responder_assistance_required=bool(matched.responders),scene_assessment_seconds=180,
        default_hospital_handover_seconds=120)).optimize(matched,incident_node_id=node,hospital_nodes=hospitals)
    def mins(seconds):
        return round(seconds/60,2) if seconds is not None else None
    def ident(resource):
        return resource.resource_id if resource else None
    recommendation = dict(algorithm="member2_rescuepath_cp_sat",solver_status=result.solver_status,
        responder_id=ident(result.selected_responder),ambulance_id=ident(result.selected_ambulance),
        hospital_id=ident(result.selected_hospital),first_assistance_minutes=mins(result.estimated_first_assistance_time),
        appropriate_care_minutes=mins(result.estimated_time_to_appropriate_care),
        estimated_ambulance_to_scene_min=mins(result.ambulance_route_time),
        estimated_scene_to_hospital_min=mins(result.transport_route_time),
        route_provenance="OSRM standard driving where available; explicit modeled fallback",route_sources=route_sources,routing_status=routing_status,simulation=True,
        preserved_resource_ids=list(fixed.values()),warnings=list(result.warnings),rejections=[{"resource_id":x.resource_id,"reasons":list(x.reasons)} for x in matched.rejected],solver_runtime_ms=result.solver_runtime_ms,
        alternatives=[{"responder_id":p.responder.resource.resource_id if p.responder else None,"ambulance_id":p.ambulance.resource.resource_id,"hospital_id":p.hospital.resource.resource_id,
            "appropriate_care_minutes":mins(p.estimated_time_to_appropriate_care)} for p in result.alternative_pathways])
    for old in db.query(RescuePlan).filter_by(incident_id=incident.id,status="proposed").all():
        old.status="superseded"
    version=db.query(RescuePlan).filter_by(incident_id=incident.id).count()+1
    plan=RescuePlan(id=f"PL-{uuid4().hex[:10].upper()}",incident_id=incident.id,version=version,
        status="proposed" if result.feasible else "infeasible",recommendation=recommendation,
        explanation=" ".join(result.explanation)+" Training assumptions only; dispatcher review required.")
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan

def create_assignments(db: Session, plan: RescuePlan):
    if plan.status != "proposed":
        raise HTTPException(409,"Plan not proposed")
    incident=db.get(Incident,plan.incident_id)
    if not incident or incident.status=="closed" or not incident.simulation:
        raise HTTPException(409,"Incident is not active")
    created=[]
    pending=[]
    for key in ("responder_id","ambulance_id","hospital_id"):
        rid=plan.recommendation.get(key)
        if not rid:
            continue
        resource=db.get(Resource,rid)
        if not resource or not resource.simulation or resource.status not in ("available","busy"):
            raise HTTPException(409,"Resource no longer available; replan")
        if key=="hospital_id":
            if resource.status!="available": raise HTTPException(409,"Hospital unavailable; replan")
            continue
        existing=db.query(Assignment).filter(Assignment.resource_id==rid,Assignment.state.in_(["requested","accepted","en_route","arrived"])).first()
        if existing:
            if existing.incident_id!=plan.incident_id: raise HTTPException(409,"Resource already assigned; replan")
            pending.append(existing)
            continue
        if resource.status!="available": raise HTTPException(409,"Resource busy; replan")
        assignment=Assignment(id=f"AS-{uuid4().hex[:10].upper()}",incident_id=plan.incident_id,plan_id=plan.id,resource_id=rid,state="requested")
        db.add(assignment)
        created.append(assignment)
    for existing in pending:
        existing.plan_id=plan.id
    for old in db.query(RescuePlan).filter_by(incident_id=plan.incident_id,status="approved").all():
        old.status="superseded"
    plan.status="approved"
    db.commit()
    return created
