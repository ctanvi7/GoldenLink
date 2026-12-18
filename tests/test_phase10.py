"""Tests for reproducible Phase 10 benchmark policies."""

from dataclasses import dataclass
from types import SimpleNamespace

from goldenlink_intelligence.capability_matching import (
    CapabilityMatch, ConfirmationStatus, FeasibleCandidate, MatchingResult,
)
from goldenlink_intelligence.models import Coordinate, Incident, Resource, ResourceKind
from goldenlink_intelligence.rescue_equity import RegionDefinition
from goldenlink_intelligence.research_benchmark import (
    BenchmarkRunner, BenchmarkScenario, BenchmarkStrategy,
)


@dataclass(frozen=True)
class Path:
    plan_id: str
    ambulance: object
    responder: object
    hospital: object
    estimated_time_to_appropriate_care: float


def build_scenario():
    incidents = (Incident("i1", Coordinate(0, 0), priority=1),
                 Incident("i2", Coordinate(0, 1), priority=5))
    resources = tuple(Resource(rid, kind, Coordinate(0, 0), capacity=cap)
                      for rid, kind, cap in (("a1", ResourceKind.AMBULANCE, 1),
                                             ("a2", ResourceKind.AMBULANCE, 1),
                                             ("r1", ResourceKind.RESPONDER, 1),
                                             ("r2", ResourceKind.RESPONDER, 1),
                                             ("h1", ResourceKind.HOSPITAL, 2)))
    by_id = {resource.resource_id: resource for resource in resources}

    def candidate(rid):
        return FeasibleCandidate(by_id[rid], 10.0, (), CapabilityMatch(frozenset(), frozenset()),
                                 ConfirmationStatus.SIMULATED)

    matches = {}
    paths = {}
    for incident in incidents:
        responder_id = "r1" if incident.incident_id == "i1" else "r2"
        matches[incident.incident_id] = MatchingResult(
            incident.incident_id, (candidate("a1"), candidate("a2")),
            (candidate(responder_id),), (candidate("h1"),), (), (),
        )
        paths[incident.incident_id] = (
            Path(f"{incident.incident_id}-slow", candidate("a1"), candidate(responder_id), candidate("h1"), 30),
            Path(f"{incident.incident_id}-fast", candidate("a2"), candidate(responder_id), candidate("h1"), 20),
        )
    return BenchmarkScenario("synthetic-small", incidents, resources, paths, matches,
                             provenance="test synthetic", seed=7)


def test_nearest_ambulance_ranks_by_modeled_ambulance_time():
    scenario = build_scenario()
    # Make a1 nearer; nearest policy must follow route time, not total pathway time.
    paths = dict(scenario.pathway_candidates)
    paths["i1"] = (Path("near-slow", scenario.matching_results["i1"].ambulances[0],
                         scenario.matching_results["i1"].responders[0],
                         scenario.matching_results["i1"].hospitals[0], 30),
                    paths["i1"][1])
    # Candidate is immutable; construct a route-time-specific candidate wrapper.
    near = SimpleNamespace(resource=paths["i1"][0].ambulance.resource, travel_time_seconds=1,
                           capability_match=CapabilityMatch(frozenset(), frozenset()),
                           information_status=ConfirmationStatus.SIMULATED)
    paths["i1"] = (Path("near-slow", near, paths["i1"][0].responder, paths["i1"][0].hospital, 30), paths["i1"][1])
    scenario = BenchmarkScenario(scenario.scenario_id, scenario.incidents, scenario.resources, paths,
                                 scenario.matching_results, provenance=scenario.provenance, seed=scenario.seed)
    result = BenchmarkRunner().run((scenario,), strategies=(BenchmarkStrategy.NEAREST_AVAILABLE_AMBULANCE,)).results[0]
    assert result.selected_pathways["i1"].plan_id == "near-slow"
    assert result.selected_pathways["i2"].plan_id == "i2-fast"
    assert result.resource_conflict_count == 0


def test_fcfs_and_priority_process_order_and_prevent_conflicts():
    scenario = build_scenario()
    results = BenchmarkRunner().run((scenario,), strategies=(BenchmarkStrategy.FCFS,
        BenchmarkStrategy.PRIORITY_GREEDY)).results
    fcfs, priority = results
    assert fcfs.selected_pathways["i1"].plan_id == "i1-slow"  # tuple order
    assert priority.selected_pathways["i2"].plan_id == "i2-slow"  # high priority first
    assert len({p.ambulance.resource.resource_id for p in fcfs.selected_pathways.values()}) == 2
    assert fcfs.resource_conflict_count == priority.resource_conflict_count == 0


def test_shortest_greedy_selects_shortest_feasible_and_correct_metrics():
    result = BenchmarkRunner().run((build_scenario(),), strategies=(
        BenchmarkStrategy.SHORTEST_FEASIBLE_GREEDY,)).results[0]
    assert [result.selected_pathways[x].plan_id for x in ("i1", "i2")] == ["i1-fast", "i2-slow"]
    assert result.mean_care_time_seconds == 25
    assert result.total_care_time_seconds == 50
    assert result.assignment_rate == result.complete_pathway_feasibility_rate == 1


def test_optimizer_adapter_delegates_and_keeps_solver_status():
    scenario = build_scenario()

    class Optimizer:
        def optimize(self, incidents, matching_results, **kwargs):
            assert tuple(incidents) == scenario.incidents
            assert matching_results is scenario.matching_results
            return SimpleNamespace(selected_pathways={"i1": scenario.pathway_candidates["i1"][0]},
                                   unassigned_incidents=("i2",), infeasibility_reasons={},
                                   solver_status="FEASIBLE", uncertainty_warnings=(),
                                   objective_value=30)

    scenario = BenchmarkScenario(scenario.scenario_id, scenario.incidents, scenario.resources,
        scenario.pathway_candidates, scenario.matching_results,
        incident_nodes={"i1": "n1", "i2": "n2"}, hospital_nodes={"h1": "nh"})
    result = BenchmarkRunner(Optimizer()).run((scenario,), strategies=(BenchmarkStrategy.GOLDENLINK_JOINT,)).results[0]
    assert result.solver_status == "FEASIBLE"
    assert result.objective_value == 30
    assert result.unassigned_incidents == ("i2",)


def test_empty_and_infeasible_candidate_sets_are_reported_not_zero_time():
    scenario = build_scenario()
    empty = BenchmarkScenario("empty", scenario.incidents, scenario.resources,
                              {"i1": (), "i2": ()}, scenario.matching_results)
    result = BenchmarkRunner().run((empty,), strategies=(BenchmarkStrategy.FCFS,)).results[0]
    assert result.unassigned_incidents == ("i1", "i2")
    assert result.mean_care_time_seconds is None
    assert result.unassigned_reasons["i1"]


def test_scenario_is_not_mutated_and_report_is_serializable_and_repeatable():
    scenario = build_scenario()
    original = scenario.pathway_candidates["i1"]
    runner = BenchmarkRunner()
    first = runner.run((scenario,), strategies=(BenchmarkStrategy.FCFS,))
    second = runner.run((scenario,), strategies=(BenchmarkStrategy.FCFS,))
    assert scenario.pathway_candidates["i1"] is original
    assert first.results[0].selected_pathways == second.results[0].selected_pathways
    assert first.results[0].modeled_care_times_seconds == second.results[0].modeled_care_times_seconds
    assert first.results[0].algorithm_runtime_ms >= 0


def test_paired_comparisons_and_aggregate_summaries_keep_denominators():
    report = BenchmarkRunner().run((build_scenario(),), strategies=(BenchmarkStrategy.FCFS,
        BenchmarkStrategy.SHORTEST_FEASIBLE_GREEDY))
    assert report.paired_comparisons == ()  # comparisons are explicit when no joint solver is requested
    summary = report.aggregate_summaries[BenchmarkStrategy.FCFS.value]["assignment_rate"]
    assert summary.scenario_count == 1
    assert summary.mean == 1.0


def test_regional_uncertainty_and_recovery_inputs_are_reported_when_supplied():
    scenario = build_scenario()
    paths = dict(scenario.pathway_candidates)
    paths["i1"] = (SimpleNamespace(**{
        "plan_id": scenario.pathway_candidates["i1"][0].plan_id,
        "ambulance": scenario.pathway_candidates["i1"][0].ambulance,
        "responder": scenario.pathway_candidates["i1"][0].responder,
        "hospital": scenario.pathway_candidates["i1"][0].hospital,
        "estimated_time_to_appropriate_care": 30,
    }), *scenario.pathway_candidates["i1"][1:])
    scenario = BenchmarkScenario("regional", scenario.incidents, scenario.resources, paths,
        scenario.matching_results, regions=(RegionDefinition("region-a", demand_weight=1.0),),
        incident_regions={"i1": "region-a", "i2": "region-a"},
        uncertainty_estimates={"i1": {paths["i1"][0].plan_id: SimpleNamespace(upper=45.0)}},
        recovery_report=SimpleNamespace(success=True, solver_status="FEASIBLE",
            affected_incidents=("i1",), unassigned_incidents=()))
    result = BenchmarkRunner().run((scenario,), strategies=(BenchmarkStrategy.FCFS,)).results[0]
    assert result.upper_time_total_seconds == 45.0
    assert "region-a" in result.regional_metrics
    assert result.recovery_metrics["success"] is True


def test_missing_joint_optimizer_is_explicit_and_does_not_claim_assignments():
    result = BenchmarkRunner().run((build_scenario(),),
        strategies=(BenchmarkStrategy.GOLDENLINK_JOINT,)).results[0]
    assert result.solver_status == "UNAVAILABLE"
    assert result.selected_pathways == {}
    assert result.warnings == ("goldenlink_optimizer_not_supplied; no joint solver run",)
