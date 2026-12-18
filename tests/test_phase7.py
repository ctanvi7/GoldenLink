"""Tests for regional coverage and descriptive RescueEquity metrics."""

from types import SimpleNamespace

import pytest

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind
from goldenlink_intelligence.rescue_equity import (
    RegionDefinition,
    RescueEquityAnalyzer,
)


def fixture_data():
    incidents = [
        Incident("a", Coordinate(0, 0)),
        Incident("b", Coordinate(0, 1)),
        Incident("c", Coordinate(1, 0)),
    ]
    regions = [
        RegionDefinition("north", "North", population_weight=10, demand_weight=2,
                         service_target_seconds=120, group_label="group-x"),
        RegionDefinition("south", "South", population_weight=30, demand_weight=1,
                         service_target_seconds=60, group_label="group-y"),
        RegionDefinition("empty", "No demand", population_weight=5, demand_weight=0),
    ]
    ambulance = Resource("amb-1", ResourceKind.AMBULANCE, Coordinate(0, 0), available=True)
    responder = Resource("resp-1", ResourceKind.RESPONDER, Coordinate(0, 0), available=True)
    hospital = Resource("hospital-1", ResourceKind.HOSPITAL, Coordinate(0, 0))
    ambulance_candidate = SimpleNamespace(resource=ambulance)
    responder_candidate = SimpleNamespace(resource=responder)
    hospital_candidate = SimpleNamespace(resource=hospital)
    path_a = SimpleNamespace(
        estimated_time_to_appropriate_care=100.0, objective_value=100.0,
        ambulance=ambulance_candidate, responder=responder_candidate, hospital=hospital_candidate,
    )
    path_c = SimpleNamespace(
        estimated_time_to_appropriate_care=50.0, objective_value=50.0,
        ambulance=SimpleNamespace(resource=Resource("amb-2", ResourceKind.AMBULANCE, Coordinate(1, 0))),
        responder=None,
        hospital=SimpleNamespace(resource=Resource("hospital-1", ResourceKind.HOSPITAL, Coordinate(0, 0))),
    )
    estimates = {
        "a": SimpleNamespace(upper=150.0, synthetic_uncertainty=True),
        "c": SimpleNamespace(upper=80.0, synthetic_uncertainty=True),
    }
    allocation = SimpleNamespace(
        selected_pathways={"a": path_a, "c": path_c},
        unassigned_incidents=("b",),
        infeasibility_reasons={"b": ("no_feasible_pathway",)},
        pathway_time_estimates=estimates,
        solver_status="OPTIMAL", simulation=True,
    )
    resources = [ambulance, responder, hospital,
                 Resource("amb-2", ResourceKind.AMBULANCE, Coordinate(1, 0), available=True)]
    return incidents, regions, allocation, resources


def analyze(**kwargs):
    incidents, regions, allocation, resources = fixture_data()
    base = dict(
        incidents=incidents,
        regions=regions,
        incident_regions={"a": "north", "b": "north", "c": "south"},
        allocation_or_recovery=allocation,
        resources=resources,
        resource_regions={"amb-1": "north", "resp-1": "north", "hospital-1": "north", "amb-2": "south"},
        incident_classes={"a": "class-a", "b": "class-a", "c": "class-b"},
    )
    base.update(kwargs)
    return RescueEquityAnalyzer().analyze(**base)


def test_region_model_validates_weights_targets_and_mapping():
    assert RegionDefinition("r", population_weight=0, service_target_seconds=0)
    with pytest.raises(ValueError):
        RegionDefinition("r", demand_weight=-1)
    with pytest.raises(ValueError):
        RegionDefinition(" ")
    with pytest.raises(ValueError):
        RegionDefinition("r", graph_node_ids=["node"])


def test_regional_denominators_coverage_and_unassigned_breakdown():
    report = analyze()
    north = report.regional_results["north"]
    assert (north.incident_count, north.assigned_incidents, north.unassigned_incidents) == (2, 1, 1)
    assert north.coverage_denominator == 2
    assert north.coverage_rate == 0.5
    assert report.unassigned_incident_breakdown["b"] == ("no_feasible_pathway",)


def test_zero_demand_region_uses_none_coverage_without_division_error():
    report = analyze()
    assert report.regional_results["empty"].coverage_rate is None
    assert report.aggregate_metrics.coverage_gap == 0.5
    assert any("zero_demand_regions" in warning for warning in report.warnings)


def test_population_and_demand_weighted_coverage_formulas():
    aggregate = analyze().aggregate_metrics
    assert aggregate.population_weighted_coverage_rate == pytest.approx(0.875)
    assert aggregate.demand_weighted_coverage_rate == pytest.approx(2 / 3)


def test_coverage_gap_and_ratio_between_served_regions():
    aggregate = analyze().aggregate_metrics
    assert aggregate.coverage_gap == 0.5
    assert aggregate.coverage_ratio == 0.5


def test_coverage_ratio_is_undefined_when_all_regions_have_zero_coverage():
    incidents, regions, _, resources = fixture_data()
    allocation = SimpleNamespace(selected_pathways={}, unassigned_incidents=("a", "b", "c"),
                                 infeasibility_reasons={}, pathway_time_estimates={},
                                 solver_status="INFEASIBLE", simulation=True)
    report = RescueEquityAnalyzer().analyze(
        incidents, regions, {"a": "north", "b": "north", "c": "south"}, allocation,
        resources=resources,
        resource_regions={resource.resource_id: "north" for resource in resources},
    )
    assert report.aggregate_metrics.overall_coverage_rate == 0
    assert report.aggregate_metrics.coverage_ratio is None


def test_nominal_and_conservative_time_disparities_and_percentile():
    report = analyze(percentile=100)
    assert report.regional_results["north"].mean_nominal_care_time_seconds == 100
    assert report.regional_results["north"].median_nominal_care_time_seconds == 100
    assert report.regional_results["north"].percentile_nominal_care_time_seconds == 100
    assert report.regional_results["north"].mean_conservative_care_time_seconds == 150
    assert report.aggregate_metrics.nominal_time_disparity_seconds == 50
    assert report.aggregate_metrics.conservative_time_disparity_seconds == 70


def test_service_target_deviation_and_violation_denominators():
    north = analyze().regional_results["north"]
    assert north.service_target_denominator == 1
    assert north.service_target_violations == 0
    assert north.mean_absolute_target_deviation_seconds == 20
    assert analyze().aggregate_metrics.mean_absolute_target_deviation == 15


def test_resource_availability_utilization_and_hospital_distribution():
    north = analyze().regional_results["north"]
    assert north.available_ambulances == 1
    assert north.available_responders == 1
    assert north.utilized_ambulances == 1
    assert north.utilized_responders == 1
    assert north.hospital_assignment_distribution == {"hospital-1": 1}


def test_incident_class_and_population_group_summaries():
    report = analyze()
    assert report.incident_class_results["class-a"]["coverage_rate"] == 0.5
    assert report.group_results["group-y"]["coverage_rate"] == 1.0


def test_incomplete_mappings_warn_and_unmapped_incident_excluded():
    report = analyze(incident_regions={"a": "north", "b": "north"})
    assert any("incidents_missing_region_mapping:c" in warning for warning in report.warnings)
    assert report.aggregate_metrics.incident_count == 2


def test_recovery_report_uses_proposed_allocation_and_validation_issues():
    _, _, allocation, _ = fixture_data()
    issue = SimpleNamespace(incident_id="b", category="resource_unavailable")
    recovery = SimpleNamespace(proposed_allocation=allocation, previous_allocation=None,
                               validation_issues=(issue,))
    report = analyze(allocation_or_recovery=recovery)
    assert report.aggregate_metrics.assigned_incidents == 2
    assert "resource_unavailable" in report.unassigned_incident_breakdown["b"]


def test_recovery_without_proposal_falls_back_to_previous_with_warning():
    _, _, allocation, _ = fixture_data()
    recovery = SimpleNamespace(proposed_allocation=None, previous_allocation=allocation,
                               validation_issues=())
    report = analyze(allocation_or_recovery=recovery)
    assert report.aggregate_metrics.assigned_incidents == 2
    assert any("used_previous_if_available" in warning for warning in report.warnings)


def test_uncertainty_override_requires_valid_incident_keys():
    with pytest.raises(ValueError):
        analyze(uncertainty_estimates={"unknown": SimpleNamespace(upper=2)})


def test_metrics_are_deterministic_and_interpretation_explains_tradeoffs():
    first = analyze()
    second = analyze()
    assert first.aggregate_metrics == second.aggregate_metrics
    assert "none is a universal fairness criterion" in " ".join(first.interpretation_notes)
    assert "not clinical outcomes" in " ".join(first.interpretation_notes)
