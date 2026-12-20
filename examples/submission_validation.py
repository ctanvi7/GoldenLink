"""Reproduce the GoldenLink hackathon validation on labeled synthetic scenarios.

Run from the repository root:
  python -m examples.submission_validation --output docs/validation
No network, patient records, credentials, or production state are used.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import importlib.metadata
import json
import math
from pathlib import Path
import platform
import random
from statistics import mean, median
from time import perf_counter

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import CapabilityMatcher, ConfirmationStatus, ResourceInfo, ResourceStatus
from goldenlink_intelligence.multi_incident_optimizer import MultiIncidentOptimizer
from goldenlink_intelligence.research_benchmark import BenchmarkRunner, BenchmarkScenario, BenchmarkStrategy
from goldenlink_intelligence.rescue_optimizer import OptimizationConfig, RescuePathOptimizer
from goldenlink_intelligence.self_healing_dispatch import (
    DispatchEvent, DispatchEventType, DispatchState, RecoveryPolicy, SelfHealingDispatchManager,
)

SEED = 20271220
AT = datetime(2026, 12, 20, tzinfo=timezone.utc)
# These ranges are scenario-design assumptions, not estimated or measured
# distributions. All durations in seconds, integer-valued for reproducibility.
REGIMES = {
    "urban": {"ambulance": (180, 720), "responder": (60, 480), "transport": (300, 1200), "handover": (60, 240)},
    "rural_distance": {"ambulance": (420, 1500), "responder": (180, 900), "transport": (900, 2400), "handover": (60, 240)},
    "night_delay_proxy": {"ambulance": (240, 1000), "responder": (120, 650), "transport": (420, 1650), "handover": (90, 300)},
    "rain_delay_proxy": {"ambulance": (300, 1200), "responder": (120, 750), "transport": (600, 2100), "handover": (90, 300)},
    "concurrent_capacity": {"ambulance": (180, 1000), "responder": (90, 600), "transport": (360, 1500), "handover": (60, 300)},
}
STRATEGIES = tuple(x.value for x in BenchmarkStrategy)


def generate_case(regime: str, index: int, *, seed=SEED, n=None, ambulances=None, responders=None,
                  hospital_caps=None, assistance=True):
    """Generate named reproducible case, with complete directed candidate edges."""
    ordinal = list(REGIMES).index(regime)
    rng = random.Random(seed + 10000 * ordinal + index)
    range_ = REGIMES[regime]
    if n is None:
        n = rng.randint(4, 5) if regime == "concurrent_capacity" else rng.randint(2, 4)
    if ambulances is None:
        ambulances = n if regime == "concurrent_capacity" else n + rng.randint(0, 1)
    if responders is None:
        responders = n if regime == "concurrent_capacity" else n + 1
    if hospital_caps is None:
        hospital_caps = [max(1, n // 2), n - max(1, n // 2)] if regime == "concurrent_capacity" else [n, max(1, n // 2), max(1, n // 2)]
    case_id = f"{regime}-{index:02d}"
    # Coordinates are arbitrary (not geospatial evidence); graph edge weights
    # are directly supplied by the seeded draw.
    tag = frozenset({"synthetic-care"})
    incidents = tuple(Incident(f"i{k+1}", Coordinate(0, k), tag, priority=rng.randint(1, 5)) for k in range(n))
    resources = tuple(
        [Resource(f"a{k+1}", ResourceKind.AMBULANCE, Coordinate(1, k), tag) for k in range(ambulances)]
        + [Resource(f"r{k+1}", ResourceKind.RESPONDER, Coordinate(2, k), tag) for k in range(responders)]
        + [Resource(f"h{k+1}", ResourceKind.HOSPITAL, Coordinate(3, k), tag, capacity=cap) for k, cap in enumerate(hospital_caps)]
    )
    graph = RescueGraph()
    i_nodes = {i.incident_id: i.incident_id for i in incidents}
    r_nodes = {r.resource_id: r.resource_id for r in resources}
    h_nodes = {r.resource_id: r.resource_id for r in resources if r.kind == ResourceKind.HOSPITAL}
    for node in (*i_nodes, *r_nodes):
        graph.add_location(node)
    edges = []
    def edge(a, b, cost):
        graph.add_route(a, b, cost)
        edges.append({"origin": a, "destination": b, "seconds": cost})
    for incident in incidents:
        for resource in resources:
            if resource.kind == ResourceKind.HOSPITAL:
                edge(incident.incident_id, resource.resource_id, rng.randint(*range_["transport"]))
            else:
                edge(resource.resource_id, incident.incident_id, rng.randint(*range_[resource.kind.value]))
    handover = {h: rng.randint(*range_["handover"]) for h in h_nodes}
    config = OptimizationConfig(dispatch_processing_seconds=30, scene_assessment_seconds=120,
                                hospital_handover_seconds=handover, responder_assistance_required=assistance)
    configs = {i.incident_id: config for i in incidents}
    info = {r.resource_id: ResourceInfo(ResourceStatus.AVAILABLE, ConfirmationStatus.SIMULATED, observed_at=AT,
            hospital_ready=True if r.kind == ResourceKind.HOSPITAL else None) for r in resources}
    matches = {i.incident_id: CapabilityMatcher(graph).match(i, resources, incident_node_id=i.incident_id,
                    location_nodes=r_nodes, resource_info=info, now=AT) for i in incidents}
    paths = {i.incident_id: tuple(sorted(
        RescuePathOptimizer(graph, config).generate_pathway_candidates(matches[i.incident_id],
                    incident_node_id=i.incident_id, hospital_nodes=h_nodes).pathways,
        key=lambda p: (p.estimated_time_to_appropriate_care, p.plan_id))) for i in incidents}
    capacities = {r.resource_id: r.capacity for r in resources if r.kind == ResourceKind.HOSPITAL}
    scenario = BenchmarkScenario(case_id, incidents, resources, paths, matches,
                incident_nodes=i_nodes, hospital_nodes=h_nodes, hospital_capacities=capacities,
                pathway_configs=configs, seed=seed + 10000 * ordinal + index,
                provenance="seeded synthetic assumptions; no patient or emergency-vehicle observations")
    state = DispatchState(incidents, resources, graph, i_nodes, r_nodes, h_nodes, info,
                hospital_capacities=capacities, pathway_configs=configs, simulation_time=AT)
    inputs = {"scenario_id": case_id, "regime": regime, "seed": scenario.seed,
              "incidents": [{"id": i.incident_id, "priority": i.priority} for i in incidents],
              "resources": [{"id": r.resource_id, "kind": r.kind.value, "capacity": r.capacity} for r in resources],
              "edges": edges, "handover_seconds": handover, "dispatch_seconds": 30,
              "scene_seconds": 120, "required_responder": assistance,
              "pathway_counts": {k: len(v) for k, v in paths.items()}}
    return scenario, state, inputs


def percentile(values, q):
    if not values:
        return None
    a = sorted(values)
    pos = (len(a) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return a[lo] + (a[hi] - a[lo]) * (pos - lo)


def benchmark_scenarios(*, seed=SEED, cases_per_regime=10):
    cases, rows, assignments = [], [], []
    for regime in REGIMES:
        for index in range(cases_per_regime):
            scenario, state, inputs = generate_case(regime, index, seed=seed)
            cases.append(inputs)
            report = BenchmarkRunner(MultiIncidentOptimizer(state.graph)).run((scenario,))
            if len(report.results) != len(STRATEGIES):
                raise RuntimeError("Not all five policies ran")
            for result in report.results:
                if result.solver_status in {"UNAVAILABLE", "ERROR", "UNKNOWN", "MODEL_INVALID"}:
                    raise RuntimeError(f"{scenario.scenario_id} {result.strategy}: {result.solver_status} {result.warnings}")
                rows.append({"scenario_id": scenario.scenario_id, "regime": regime,
                    "strategy": result.strategy, "solver_status": result.solver_status,
                    "incidents": len(scenario.incidents), "assigned": len(result.selected_pathways),
                    "unassigned": len(result.unassigned_incidents), "conflicts": result.resource_conflict_count,
                    "total_care_seconds": result.total_care_time_seconds,
                    "runtime_ms": result.algorithm_runtime_ms})
                for iid, path in sorted(result.selected_pathways.items()):
                    assignments.append({"scenario_id": scenario.scenario_id, "regime": regime,
                        "strategy": result.strategy, "incident_id": iid, "ambulance": path.ambulance.resource.resource_id,
                        "responder": path.responder.resource.resource_id if path.responder else "",
                        "hospital": path.hospital.resource.resource_id,
                        "first_assistance_seconds": path.estimated_first_assistance_time,
                        "care_seconds": path.estimated_time_to_appropriate_care})
    return cases, rows, assignments


def summarize(rows, assignments):
    """Compare time only on scenarios solved completely by *all* methods."""
    by_case = {}
    for row in rows:
        by_case.setdefault(row["scenario_id"], {})[row["strategy"]] = row
    complete = {cid for cid, policies in by_case.items() if len(policies) == len(STRATEGIES)
                and all(r["incidents"] == r["assigned"] and r["conflicts"] == 0 for r in policies.values())}
    group = {}
    paired = {}
    for strategy in STRATEGIES:
        rr = [x for x in rows if x["strategy"] == strategy]
        aa = [x for x in assignments if x["strategy"] == strategy and x["scenario_id"] in complete]
        times = [x["care_seconds"] for x in aa]
        first = [x["first_assistance_seconds"] for x in aa]
        group[strategy] = {
            "scenarios": len(rr), "incidents": sum(x["incidents"] for x in rr),
            "assigned": sum(x["assigned"] for x in rr), "unassigned": sum(x["unassigned"] for x in rr),
            "complete_scenarios": sum(x["assigned"] == x["incidents"] for x in rr),
            "conflicts": sum(x["conflicts"] for x in rr), "matched_incidents": len(aa),
            "mean_care_seconds": mean(times) if times else None, "median_care_seconds": median(times) if times else None,
            "p90_care_seconds": percentile(times, .9), "median_first_assistance_seconds": median(first) if first else None,
            "p90_first_assistance_seconds": percentile(first, .9), "median_runtime_ms": median(x["runtime_ms"] for x in rr),
            "p90_runtime_ms": percentile([x["runtime_ms"] for x in rr], .9),
            "solver_status_counts": {s: sum(x["solver_status"] == s for x in rr) for s in sorted({x["solver_status"] for x in rr})}
        }
        if strategy != "goldenlink_joint":
            deltas = [by_case[cid][strategy]["total_care_seconds"] - by_case[cid]["goldenlink_joint"]["total_care_seconds"] for cid in sorted(complete)]
            base_sum = sum(by_case[cid][strategy]["total_care_seconds"] for cid in complete)
            joint_sum = sum(by_case[cid]["goldenlink_joint"]["total_care_seconds"] for cid in complete)
            paired[strategy] = {"matched_scenarios": len(deltas), "joint_better": sum(d>1e-7 for d in deltas),
                "tie": sum(abs(d)<=1e-7 for d in deltas), "joint_worse": sum(d<-1e-7 for d in deltas),
                "reduction_total_care_pct": 100*(base_sum-joint_sum)/base_sum if base_sum else None}
    return {"common_complete_scenarios": len(complete), "strategies": group, "paired_vs_joint": paired}


STRESS_TYPES = [
    "ambulance_failure_with_backup", "responder_failure_with_backup", "hospital_failure_with_backup",
    "single_route_blocked_with_alternative", "ambulance_shortage", "all_hospital_routes_unavailable",
    "capability_mismatch",
]


def stress_scenarios(*, seed=SEED, repeats=5):
    """Check event-driven research recovery: pass means matching the declared expectation.

    No claim that these research events are all wired into the public dispatch API.
    """
    rows = []
    for kind in STRESS_TYPES:
        for index in range(repeats):
            one_hospital = kind == "all_hospital_routes_unavailable"
            n = 1 if one_hospital else 2
            scenario, state, _ = generate_case("urban", index, seed=seed + 900000,
                n=n, ambulances=n if kind == "ambulance_shortage" else n+1, responders=n+1,
                hospital_caps=[n] if one_hospital else [n, n])
            allocator = MultiIncidentOptimizer(state.graph)
            initial = allocator.optimize(state.incidents, scenario.matching_results,
                        incident_nodes=state.incident_nodes, hospital_nodes=state.hospital_nodes,
                        hospital_capacities=state.hospital_capacities, pathway_configs=state.pathway_configs)
            if initial.solver_status not in {"OPTIMAL", "FEASIBLE"} or len(initial.selected_pathways) != n:
                raise RuntimeError(f"Stress setup was not feasible: {kind} {index}")
            state = replace(state, allocation=initial)
            iid = state.incidents[0].incident_id
            selected = initial.selected_pathways[iid]
            if kind in {"ambulance_failure_with_backup","ambulance_shortage"}:
                entity = selected.ambulance.resource.resource_id
                event_type, values = DispatchEventType.RESOURCE_AVAILABILITY_CHANGED, {"available": False}
            elif kind == "responder_failure_with_backup":
                entity = selected.responder.resource.resource_id
                event_type, values = DispatchEventType.RESOURCE_STATUS_CHANGED, {"status": ResourceStatus.OUT_OF_SERVICE.value}
            elif kind == "hospital_failure_with_backup":
                entity = selected.hospital.resource.resource_id
                event_type, values = DispatchEventType.RESOURCE_AVAILABILITY_CHANGED, {"available": False}
            elif kind in {"all_hospital_routes_unavailable","single_route_blocked_with_alternative"}:
                entity = "modeled-edge"
                event_type, values = DispatchEventType.ROAD_EDGE_BLOCKED, {"origin": iid, "destination": selected.hospital.resource.resource_id}
            else:
                entity = iid
                event_type, values = DispatchEventType.INCIDENT_REQUIREMENTS_CHANGED, {"requirements": {"unavailable-synthetic-capability"}}
            expect = "escalation" if kind in {"ambulance_shortage","all_hospital_routes_unavailable","capability_mismatch"} else "recovery"
            event = DispatchEvent(f"{kind}-{index}", event_type.value, AT + timedelta(seconds=1), entity, values)
            start = perf_counter()
            result = SelfHealingDispatchManager(allocator, recovery_policy=RecoveryPolicy.GLOBAL_REPLAN).recover(state,event)
            runtime = (perf_counter()-start)*1000
            proposed = result.proposed_allocation
            conflicts = len(proposed.assignment_conflicts) if proposed is not None else None
            after = proposed.selected_pathways.get(iid) if proposed is not None else None
            if expect == "recovery":
                new_ids = {resource.resource.resource_id for pathway in proposed.selected_pathways.values()
                           for resource in (pathway.ambulance, pathway.responder, pathway.hospital)
                           if resource is not None} if proposed is not None else set()
                avoided = (after.hospital.resource.resource_id != selected.hospital.resource.resource_id
                           if kind == "single_route_blocked_with_alternative" and after else entity not in new_ids)
                passed = result.event_applied and result.success and proposed is not None and len(proposed.selected_pathways)==n and conflicts==0 and avoided
            else:
                passed = result.event_applied and not result.success and proposed is not None and proposed.solver_status=="INFEASIBLE" and proposed.escalation_required
            rows.append({"event_id": event.event_id, "stress_type": kind, "seed": scenario.seed,
                         "expected": expect, "event_applied": result.event_applied, "recovered": result.success,
                         "solver_status": result.solver_status, "resource_conflicts": conflicts,
                         "unassigned": len(result.unassigned_incidents), "affected": len(result.affected_incidents),
                         "unchanged": len(result.unchanged_assignments), "runtime_ms": runtime, "passed": bool(passed)})
    return rows


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("results/submission-validation"))
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--cases-per-regime", type=int, default=10)
    parser.add_argument("--stress-repeats", type=int, default=5)
    args = parser.parse_args()
    if args.cases_per_regime < 1 or args.stress_repeats < 1:
        parser.error("positive case and stress counts required")
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    cases, rows, assignments = benchmark_scenarios(seed=args.seed, cases_per_regime=args.cases_per_regime)
    stress = stress_scenarios(seed=args.seed, repeats=args.stress_repeats)
    summary = summarize(rows, assignments)
    summary.update({"seed": args.seed, "scenario_count": len(cases), "policy_runs": len(rows),
               "stress_cases": len(stress), "stress_passed": sum(r["passed"] for r in stress),
               "recovery_cases": sum(r["expected"] == "recovery" for r in stress),
               "recovery_passed": sum(r["expected"] == "recovery" and r["passed"] for r in stress),
               "escalation_cases": sum(r["expected"] == "escalation" for r in stress),
               "escalation_passed": sum(r["expected"] == "escalation" and r["passed"] for r in stress),
               "stress_buckets": {k: {"cases": sum(r["stress_type"]==k for r in stress),
                                      "passed": sum(r["stress_type"]==k and r["passed"] for r in stress)} for k in STRESS_TYPES},
               "software_versions": {"python": platform.python_version(),
                    "ortools": importlib.metadata.version("ortools"), "networkx": importlib.metadata.version("networkx")},
               "limitations": ["All cases are seeded synthetic, with no real crash, patient, weather, or ambulance ETA data.",
                    "Night and rain are illustrative delay proxies only; longer travel-time ranges are assumptions.",
                    "Times are modeled and evaluated on common complete cases; runtime is machine dependent.",
                    "FCFS consumes the sorted feasible pathways in incident arrival order and therefore matches shortest-feasible greedy on these inputs.",
                    "Joint optimization here is a research advisory, not automatically applied to live dispatch.",
                    "The stress tests exercise the research recovery engine, not real-world emergency operations."]})
    write_csv(output/"scenario_results.csv", rows)
    write_csv(output/"incident_assignments.csv", assignments)
    write_csv(output/"stress_results.csv", stress)
    (output/"scenario_inputs.json").write_text(json.dumps({"seed":args.seed,"ranges_seconds":REGIMES,"scenarios":cases},indent=2,sort_keys=True)+"\n",encoding="utf-8")
    (output/"summary.json").write_text(json.dumps(summary,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps(summary,indent=2,sort_keys=True))
    if summary["stress_cases"] != summary["stress_passed"]:
        raise SystemExit("One or more stress expectations failed; inspect complete raw CSV before making claims.")


if __name__ == "__main__":
    main()
