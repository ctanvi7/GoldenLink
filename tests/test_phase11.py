"""Focused, deterministic tests for Phase 11 reporting and paired variants."""

from dataclasses import dataclass
import json
from types import SimpleNamespace

from goldenlink_intelligence.capability_matching import (
    CapabilityMatch, ConfirmationStatus, FeasibleCandidate, MatchingResult,
)
from goldenlink_intelligence.models import Coordinate, Incident, Resource, ResourceKind
from goldenlink_intelligence.research_benchmark import BenchmarkScenario
from goldenlink_intelligence.ablation_studies import AblationRunner, AblationVariant


@dataclass(frozen=True)
class Path:
    plan_id: str
    ambulance: object
    responder: object
    hospital: object
    estimated_time_to_appropriate_care: float


def scenario(sid="s1", seed=123, with_region=False, recovery=None):
    incident = Incident(f"{sid}-i", Coordinate(0, 0), priority=1)
    resources = tuple(Resource(rid, kind, Coordinate(0, 0), capacity=2 if kind == ResourceKind.HOSPITAL else 1)
                      for rid, kind in (("a", ResourceKind.AMBULANCE), ("r", ResourceKind.RESPONDER),
                                        ("h", ResourceKind.HOSPITAL)))
    lookup = {r.resource_id: r for r in resources}

    def candidate(rid):
        return FeasibleCandidate(lookup[rid], 5.0, (rid,),
            CapabilityMatch(frozenset(), frozenset()), ConfirmationStatus.SIMULATED)

    match = MatchingResult(incident.incident_id, (candidate("a"),), (candidate("r"),),
                           (candidate("h"),), (), ())
    path = Path(f"{sid}-plan", candidate("a"), candidate("r"), candidate("h"), 20.0)
    kwargs = {}
    if with_region:
        from goldenlink_intelligence.rescue_equity import RegionDefinition
        kwargs.update(regions=(RegionDefinition("north", demand_weight=1.0),),
                      incident_regions={incident.incident_id: "north"})
    return BenchmarkScenario(sid, (incident,), resources,
        {incident.incident_id: (path,)}, {incident.incident_id: match},
        seed=seed, provenance="fixed-seed synthetic test", recovery_report=recovery, **kwargs)


def outcome(report, variant):
    return next(item for item in report.outcomes if item.variant == variant.value)


def test_full_configuration_and_joint_disabled_reuse_identical_scenarios():
    item = scenario()
    report = AblationRunner().run((item,))
    full = outcome(report, AblationVariant.FULL_BENCHMARK)
    no_joint = outcome(report, AblationVariant.JOINT_OPTIMIZATION_DISABLED)
    assert report.scenario_ids == ("s1",) and report.seeds == (123,)
    assert full.status == "PARTIALLY_UNAVAILABLE"  # no solver adapter supplied
    assert no_joint.status == "AVAILABLE"
    assert {r["scenario_id"] for r in no_joint.per_scenario} == {"s1"}
    assert "phase4_joint_optimization" in no_joint.disabled_components


def test_uncertainty_and_recovery_variants_are_honestly_unsupported_without_controls():
    report = AblationRunner().run((scenario(),))
    assert outcome(report, AblationVariant.UNCERTAINTY_DISABLED).status == "UNSUPPORTED"
    assert outcome(report, AblationVariant.RECOVERY_DISABLED).status == "UNSUPPORTED"


def test_recovery_report_is_recorded_without_inventing_static_counterfactual():
    recovery = SimpleNamespace(event_applied=True, success=True,
        reassigned_resources=("change-1",), unassigned_incidents=(), solver_status="FEASIBLE")
    result = outcome(AblationRunner().run((scenario(recovery=recovery),)), AblationVariant.RECOVERY_DISABLED)
    assert result.status == "PARTIALLY_AVAILABLE"
    assert result.per_scenario[0]["recovered_assignment_count"] == 1
    assert "not computed" in result.per_scenario[0]["static_baseline"]


def test_equity_is_reporting_only_and_keeps_overall_metrics():
    result = outcome(AblationRunner().run((scenario(with_region=True),)),
                     AblationVariant.EQUITY_ANALYSIS_DISABLED)
    assert result.status == "AVAILABLE"
    row = result.per_scenario[0]
    assert row["overall_assignment_rate"] == 1.0
    assert "north" in row["regional_metrics"]
    assert row["regional_analysis_disabled_dispatch_outcome"].startswith("identical")


def test_repeated_paired_scenarios_aggregate_and_serialize_deterministically():
    items = (scenario("small", 11), scenario("medium", 11))
    first = AblationRunner().run(items, explainability_evidence={"small": {"summary": "synthetic"}})
    serialized = first.to_dict()
    assert json.dumps(serialized) == json.dumps(first.to_dict())
    assert first.scenario_ids == ("small", "medium")
    assert first.seeds == (11, 11)
    assert first.explainability_evidence["small"]["summary"] == "synthetic"
    assert all(row["unassigned_incident_count"] == 0 for row in
        outcome(first, AblationVariant.JOINT_OPTIMIZATION_DISABLED).per_scenario)


def test_unassigned_care_times_are_not_zero_and_source_models_are_unchanged():
    item = scenario()
    original = item.pathway_candidates[item.incidents[0].incident_id]
    no_candidates = BenchmarkScenario("empty-feasible", item.incidents, item.resources,
        {item.incidents[0].incident_id: ()}, item.matching_results, seed=item.seed)
    result = AblationRunner().run((no_candidates,))
    row = next(x for x in outcome(result, AblationVariant.JOINT_OPTIMIZATION_DISABLED).per_scenario
               if x["strategy"] == "fcfs")
    assert row["mean_care_time_seconds"] is None
    assert row["total_care_time_seconds"] == 0
    assert row["unassigned_incident_count"] == 1
    assert item.pathway_candidates[item.incidents[0].incident_id] is original


def test_failed_joint_run_is_recorded_not_replaced_by_a_baseline():
    class BrokenBenchmark:
        def run(self, scenarios, *, strategies):
            from goldenlink_intelligence.research_benchmark import BenchmarkRunner
            return BenchmarkRunner().run(scenarios, strategies=strategies)

    report = AblationRunner(BrokenBenchmark()).run((scenario(),))
    full = outcome(report, AblationVariant.FULL_BENCHMARK)
    joint = next(row for row in full.per_scenario if row["strategy"] == "goldenlink_joint")
    assert full.status == "PARTIALLY_UNAVAILABLE"
    assert joint["solver_status"] == "UNAVAILABLE"
    assert joint["assigned_incident_count"] == 0
