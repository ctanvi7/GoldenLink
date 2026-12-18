"""Tests for deterministic, source-grounded optimization explanations."""

from copy import deepcopy
from types import MappingProxyType, SimpleNamespace

import pytest

from goldenlink_intelligence.capability_matching import ConfirmationStatus, ResourceKind
from goldenlink_intelligence.explainable_optimization import OptimizationExplainer
from goldenlink_intelligence.rescue_desert_mapping import (
    CandidatePlacement,
    RegionalAccessibility,
    PlacementEvaluation,
    RescueDesertReport,
)
from goldenlink_intelligence.rescue_equity import (
    AggregateMetrics,
    RegionalMetrics,
    RescueEquityReport,
)


def candidate(resource_id, kind, seconds, matched=("label-a",), missing=()):
    resource = SimpleNamespace(resource_id=resource_id, kind=kind, available=True)
    capability = SimpleNamespace(matched=frozenset(matched), missing=frozenset(missing))
    return SimpleNamespace(
        resource=resource,
        travel_time_seconds=seconds,
        route=(f"node-{resource_id}", "incident"),
        capability_match=capability,
        information_status=ConfirmationStatus.SIMULATED,
    )


def pathway(plan_id="p1", ambulance="amb-a", responder="resp-a", hospital="hosp-a", objective=80):
    return SimpleNamespace(
        plan_id=plan_id,
        ambulance=candidate(ambulance, ResourceKind.AMBULANCE, 10),
        responder=candidate(responder, ResourceKind.RESPONDER, 5) if responder else None,
        hospital=candidate(hospital, ResourceKind.HOSPITAL, 20),
        estimated_dispatch_time=2,
        estimated_first_assistance_time=7,
        ambulance_route_time=10,
        responder_route_time=5 if responder else None,
        scene_completion_time=27,
        transport_route_time=20,
        hospital_handover_time=3,
        additional_transfer_time=0,
        estimated_time_to_appropriate_care=80,
        objective_value=objective,
    )


def selected_result():
    selected = pathway()
    alternative = pathway("p2", "amb-b", "resp-a", "hosp-b", objective=95)
    return SimpleNamespace(
        incident_id="incident-1", plan_id="p1", solver_status="OPTIMAL",
        selected_pathway=selected, alternative_pathways=(alternative,),
        objective_value=80, feasible=True, warnings=(),
        explanation=("solver chose selected",),
    ), selected, alternative


def test_explains_selected_path_and_correct_resource_ids():
    result, _, _ = selected_result()
    report = OptimizationExplainer().explain(result)
    explanation = report.pathways[0]
    assert explanation.incident_id == "incident-1"
    assert explanation.responder_id == "resp-a"
    assert explanation.ambulance_id == "amb-a"
    assert explanation.hospital_id == "hosp-a"


def test_solver_status_objective_and_components_are_preserved():
    result, _, _ = selected_result()
    report = OptimizationExplainer().explain(result)
    item = report.pathways[0]
    assert report.solver_status == item.solver_status == "OPTIMAL"
    assert item.objective_value == 80
    assert item.modeled_components_seconds["ambulance_travel"] == 10
    assert item.modeled_components_seconds["transport"] == 20
    assert item.nominal_care_time_seconds == 80


def test_alternatives_are_compared_using_actual_times_and_resources():
    result, _, _ = selected_result()
    comparison = OptimizationExplainer().explain(result).pathways[0].alternatives[0]
    assert comparison.alternative_id == "p2"
    assert comparison.objective_value == 95
    assert comparison.care_time_difference_seconds == 0
    assert comparison.different_resources == {
        "ambulance": ("amb-a", "amb-b"),
        "hospital": ("hosp-a", "hosp-b"),
    }
    assert "15 seconds" in comparison.evidence[0]


def test_no_alternatives_available_is_explicit():
    result, _, _ = selected_result()
    result = SimpleNamespace(**{**vars(result), "alternative_pathways": ()})
    explained = OptimizationExplainer().explain(result).pathways[0]
    assert not explained.alternatives
    assert any("No valid alternative" in item for item in explained.limitations)


def test_phase2_rejection_reasons_are_used_without_inference():
    result, _, _ = selected_result()
    rejected = SimpleNamespace(resource_id="amb-x", kind=ResourceKind.AMBULANCE,
                               reasons=("missing_required_capability", "route_unreachable"))
    match = SimpleNamespace(ambulances=(result.selected_pathway.ambulance,), responders=(), hospitals=(),
                            rejected=(rejected,), warnings=())
    report = OptimizationExplainer().explain(result, matching_results={"incident-1": match})
    evidence = " ".join(report.pathways[0].feasibility_evidence)
    assert "missing_required_capability" in evidence
    assert "route_unreachable" in evidence


def test_unassigned_incident_uses_reported_reasons_and_phase2_rejections():
    allocation = SimpleNamespace(
        incident_ids=("i1", "i2"), selected_pathways={"i1": pathway()},
        unassigned_incidents=("i2",), infeasibility_reasons={"i2": ("required_incident_has_no_feasible_pathway",)},
        solver_status="INFEASIBLE", total_objective_value=None,
    )
    match = SimpleNamespace(ambulances=(), responders=(), hospitals=(),
                            rejected=(SimpleNamespace(reasons=("resource_unavailable",)),))
    report = OptimizationExplainer().explain(allocation, matching_results={"i2": match})
    assert "required_incident_has_no_feasible_pathway" in report.unassigned_incidents["i2"]
    assert "phase2_candidate_set_incomplete:ambulances,responders,hospitals" in report.unassigned_incidents["i2"]
    assert "resource_unavailable" in report.unassigned_incidents["i2"]


def test_uncertainty_bounds_policy_and_provenance_are_preserved():
    result, _, _ = selected_result()
    estimate = SimpleNamespace(nominal=80, lower=60, upper=130, uncertainty_magnitude=50,
                               objective_cost=105, policy="risk_adjusted", risk_weight=0.5,
                               uncertainty_sources=("synthetic-range",), synthetic_uncertainty=True)
    result = SimpleNamespace(**{**vars(result), "pathway_time_estimates":{"incident-1": estimate}})
    uncertainty = OptimizationExplainer().explain(result).pathways[0].uncertainty
    assert uncertainty["lower"] == 60
    assert uncertainty["upper"] == 130
    assert uncertainty["objective_cost"] == 105
    assert uncertainty["synthetic"] is True


def test_multi_incident_allocation_summary_and_global_scope_warning():
    p1, p2 = pathway("p1"), pathway("p2", "amb-b", "resp-b", "hosp-a", 100)
    allocation = SimpleNamespace(
        incident_ids=("i1", "i2"), selected_pathways={"i1": p1, "i2": p2},
        alternative_pathways={"i1": (pathway("candidate-only", "amb-c", "resp-a", "hosp-a", 70),), "i2": ()},
        total_objective_value=180, solver_status="OPTIMAL", unassigned_incidents=(),
        assignment_conflicts=(), objective_policy="nominal", risk_weight=0,
    )
    report = OptimizationExplainer().explain(allocation)
    assert len(report.pathways) == 2
    assert report.allocation_summary["total_objective_value"] == 180
    assert "global feasibility not established" in report.pathways[0].alternatives[0].comparison_scope
    assert "were not proven globally feasible" in report.pathways[0].selection_basis


def test_recovery_event_and_resource_changes_are_explained_from_report():
    previous = SimpleNamespace(selected_pathways={"i1": pathway(ambulance="amb-a")})
    proposed = SimpleNamespace(
        incident_ids=("i1",), selected_pathways={"i1": pathway(ambulance="amb-b")},
        total_objective_value=90, solver_status="OPTIMAL", unassigned_incidents=(),
        infeasibility_reasons={}, assignment_conflicts=(),
    )
    recovery = SimpleNamespace(
        proposed_allocation=proposed, previous_allocation=previous,
        event=SimpleNamespace(event_id="evt", event_type="resource_availability_changed", entity_id="amb-a"),
        event_applied=True, recovery_policy="global_replan", success=True, solver_status="OPTIMAL",
        affected_incidents=("i1",), unchanged_assignments=(),
        reassigned_resources=(SimpleNamespace(incident_id="i1", resource_kind=ResourceKind.AMBULANCE,
                                              previous_resource_id="amb-a", proposed_resource_id="amb-b",
                                              reason="resource_unavailable"),),
        unassigned_incidents=(), validation_issues=(), warnings=(),
    )
    report = OptimizationExplainer().explain(recovery)
    assert report.recovery_summary["event_id"] == "evt"
    assert report.recovery_summary["resource_changes"][0]["proposed_resource_id"] == "amb-b"


def test_equity_and_desert_reports_are_optional_context_only():
    metric = SimpleNamespace(coverage_rate=0.5, mean_nominal_care_time_seconds=70, unassigned_incidents=1)
    equity = SimpleNamespace(
        regional_results={"north": metric},
        aggregate_metrics=SimpleNamespace(coverage_gap=0.5, coverage_ratio=0.5,
                                          nominal_time_disparity_seconds=20),
    )
    desert_metric = RegionalAccessibility("north", 1, 1, 0, 0, 100, 100, 1, True, 40, 40, "underserved")
    placement = PlacementEvaluation(CandidatePlacement("move", "node"), {"north": desert_metric},
                                    {"north": 0.5}, {"north": -20}, 0, 0.5, 0.5,
                                    ("north",), (), (), ())
    desert = RescueDesertReport({"north": desert_metric}, ("north",), ("north",), (placement,), (),
                                "synthetic", ())
    result, _, _ = selected_result()
    report = OptimizationExplainer().explain(result, equity_report=equity, desert_report=desert)
    assert report.regional_access_context["coverage_gap"] == 0.5
    assert report.desert_mapping_context["severity_ranking"] == ("north",)
    assert "not a dispatch" in report.desert_mapping_context["scope_note"]


def test_missing_fields_and_unsupported_optional_reports_warn():
    partial = SimpleNamespace(incident_id="i", selected_pathway=SimpleNamespace(),
                              alternative_pathways=None, solver_status=None)
    report = OptimizationExplainer().explain(partial, equity_report=object(), desert_report=object())
    assert report.pathways[0].ambulance_id is None
    assert report.solver_status is None
    assert "unsupported_or_incomplete_equity_report" in report.warnings
    assert "unsupported_or_incomplete_desert_report" in report.warnings
    assert report.pathways[0].uncertainty is None


def test_json_compatible_output_and_deterministic_repeatability():
    result, _, _ = selected_result()
    first = OptimizationExplainer().explain(result)
    second = OptimizationExplainer().explain(result)
    assert first == second
    serialized = first.to_dict()
    assert isinstance(serialized, dict)
    assert serialized["pathways"][0]["ambulance_id"] == "amb-a"


def test_explanation_never_mutates_result_or_matching_input():
    result, _, _ = selected_result()
    match = SimpleNamespace(ambulances=(result.selected_pathway.ambulance,), responders=(), hospitals=(),
                            rejected=(), warnings=())
    before = deepcopy((vars(result), vars(match)))
    OptimizationExplainer().explain(result, matching_results={"incident-1": match})
    assert (vars(result), vars(match)) == before


def test_empty_recovery_does_not_claim_a_decision():
    recovery = SimpleNamespace(proposed_allocation=None, previous_allocation=None,
                               warnings=("solver_unavailable",))
    report = OptimizationExplainer().explain(recovery)
    assert not report.pathways
    assert "recovery_report_contains_no_proposed_or_previous_allocation" in report.warnings
    assert "No allocation is available" in report.narrative[0]


def test_input_validation_for_none_mapping_and_provenance():
    explainer = OptimizationExplainer()
    with pytest.raises(ValueError):
        explainer.explain(None)
    result, _, _ = selected_result()
    with pytest.raises(ValueError):
        explainer.explain(result, matching_results=[])
    with pytest.raises(ValueError):
        explainer.explain(result, input_provenance=" ")
