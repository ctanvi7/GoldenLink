"""Synthetic tests for Rescue Desert accessibility and placement analysis."""

from types import MappingProxyType

import pytest

from goldenlink_intelligence import Coordinate, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.rescue_equity import RegionDefinition, RescueEquityReport
from goldenlink_intelligence.rescue_desert_mapping import (
    CandidatePlacement,
    RescueDesertAnalyzer,
)


def scenario():
    graph = RescueGraph()
    for node in ("station", "near-a", "far-a", "far-b", "unused"):
        graph.add_location(node)
    graph.add_route("station", "near-a", 10)
    graph.add_route("station", "far-a", 50)
    graph.add_route("station", "far-b", 80)
    regions = (
        RegionDefinition("a", demand_weight=2, graph_node_ids=("near-a", "far-a")),
        RegionDefinition("b", demand_weight=1, graph_node_ids=("far-b",)),
        RegionDefinition("empty", demand_weight=0, graph_node_ids=()),
    )
    resources = (Resource("amb", ResourceKind.AMBULANCE, Coordinate(0, 0)),)
    return graph, regions, resources


def test_underserved_regions_use_caller_threshold_and_demand():
    graph, regions, resources = scenario()
    report = RescueDesertAnalyzer().analyze(
        graph, regions, resource_nodes={"amb": "station"}, resources=resources,
        service_threshold_seconds=30,
    )
    assert report.underserved_region_ids == ("a", "b")
    assert report.baseline_regional_accessibility["empty"].underserved is None
    assert report.baseline_regional_accessibility["a"].accessibility_rate == 0.5


def test_region_meeting_threshold_is_not_underserved():
    graph, regions, resources = scenario()
    report = RescueDesertAnalyzer().analyze(
        graph, regions[:1], resource_nodes={"amb": "station"}, resources=resources,
        service_threshold_seconds=50,
    )
    assert report.baseline_regional_accessibility["a"].underserved is False


def test_zero_demand_is_not_classified_as_desert():
    graph, regions, resources = scenario()
    result = RescueDesertAnalyzer().analyze(
        graph, regions, resource_nodes={"amb": "station"}, resources=resources,
        service_threshold_seconds=10,
    )
    empty = result.baseline_regional_accessibility["empty"]
    assert empty.status == "no_demand_nodes"
    assert empty.underserved is None


def test_missing_graph_node_and_unreachable_node_warn_and_remain_distinct():
    graph, _, resources = scenario()
    regions = (
        RegionDefinition("missing", demand_weight=1, graph_node_ids=("not-in-graph",)),
        RegionDefinition("isolated", demand_weight=1, graph_node_ids=("unused",)),
    )
    report = RescueDesertAnalyzer().analyze(
        graph, regions, resource_nodes={"amb": "station"}, resources=resources,
        service_threshold_seconds=30,
    )
    assert report.baseline_regional_accessibility["missing"].status == "missing_graph_nodes"
    assert report.baseline_regional_accessibility["isolated"].status == "no_reachable_resource"
    assert any("region_graph_node_missing" in warning for warning in report.warnings)
    assert any("no_reachable_response_resource" in warning for warning in report.warnings)


def test_severity_ranking_uses_explicit_demand_weighted_deficit():
    graph, regions, resources = scenario()
    report = RescueDesertAnalyzer().analyze(
        graph, regions[:2], resource_nodes={"amb": "station"}, resources=resources,
        service_threshold_seconds=30,
    )
    # Region A: 1/2 accessible, worst deficit 20, weight 2 => 20.
    # Region B: 0/1 accessible, worst deficit 50, weight 1 => 50.
    assert report.severity_ranking == ("b", "a")
    assert report.baseline_regional_accessibility["a"].severity_score == 20
    assert report.baseline_regional_accessibility["b"].severity_score == 50


def test_candidate_placement_improves_access_and_reports_change():
    graph, regions, resources = scenario()
    report = RescueDesertAnalyzer().analyze(
        graph, regions, resource_nodes={"amb": "station"}, resources=resources,
        candidate_placements=[CandidatePlacement("new-unit", "far-b")],
        service_threshold_seconds=30,
    )
    evaluation = report.candidate_evaluations[0]
    assert evaluation.regional_accessibility["b"].accessibility_rate == 1
    assert "b" in evaluation.improved_regions
    assert evaluation.overall_demand_weighted_accessibility_change == pytest.approx(1 / 3)


def test_relocation_can_improve_one_region_and_worsen_another():
    graph, _, resources = scenario()
    regions = (
        RegionDefinition("source", demand_weight=1, graph_node_ids=("near-a",)),
        RegionDefinition("target", demand_weight=1, graph_node_ids=("far-b",)),
    )
    report = RescueDesertAnalyzer().analyze(
        graph, regions, resource_nodes={"amb": "station"}, resources=resources,
        resource_regions={"amb": "source"},
        candidate_placements=[CandidatePlacement("move", "far-b", relocate_resource_id="amb")],
        service_threshold_seconds=40,
    )
    evaluation = report.candidate_evaluations[0]
    assert "target" in evaluation.improved_regions
    assert "source" in evaluation.deteriorated_regions


def test_invalid_candidate_location_and_relocation_are_rejected():
    graph, regions, resources = scenario()
    with pytest.raises(ValueError, match="not in graph"):
        RescueDesertAnalyzer().analyze(
            graph, regions, resource_nodes={"amb": "station"}, resources=resources,
            candidate_placements=[CandidatePlacement("bad", "unknown")],
        )
    with pytest.raises(ValueError, match="unknown"):
        RescueDesertAnalyzer().analyze(
            graph, regions, resource_nodes={"amb": "station"}, resources=resources,
            candidate_placements=[CandidatePlacement("move", "far-b", relocate_resource_id="missing")],
        )


def test_missing_threshold_and_resource_mapping_are_reported_as_incomplete():
    graph, regions, resources = scenario()
    report = RescueDesertAnalyzer().analyze(graph, regions, resource_nodes={}, resources=resources)
    assert report.baseline_regional_accessibility["a"].status == "threshold_missing"
    assert any("resource_node_mapping_missing" in warning for warning in report.warnings)


def test_input_validation_covers_thresholds_mapping_and_provenance():
    graph, regions, resources = scenario()
    analyzer = RescueDesertAnalyzer()
    with pytest.raises(ValueError):
        analyzer.analyze(graph, regions, resource_nodes={"amb": "station"}, resources=resources,
                         service_threshold_seconds=-1)
    with pytest.raises(ValueError):
        analyzer.analyze(graph, regions, resource_nodes={"unknown": "station"}, resources=resources)
    with pytest.raises(ValueError):
        analyzer.analyze(graph, regions, resource_nodes={"amb": "station"}, resources=resources,
                         input_provenance=" ")


def test_analysis_does_not_mutate_graph_resources_or_equity_input():
    graph, regions, resources = scenario()
    original_nodes = graph.location_ids
    original_resources = resources
    equity = RescueEquityReport(
        MappingProxyType({}), None, MappingProxyType({}), MappingProxyType({}),
        MappingProxyType({}), (), (), (), 90, "OPTIMAL",
    )
    report = RescueDesertAnalyzer().analyze(
        graph, regions, resource_nodes={"amb": "station"}, resources=resources,
        candidate_placements=[CandidatePlacement("new", "far-b")],
        service_threshold_seconds=30, equity_analysis=equity,
    )
    assert graph.location_ids == original_nodes
    assert resources is original_resources
    assert report.equity_analysis is equity


def test_identical_inputs_reproduce_same_report():
    graph, regions, resources = scenario()
    analyzer = RescueDesertAnalyzer()
    kwargs = dict(resource_nodes={"amb": "station"}, resources=resources,
                  candidate_placements=[CandidatePlacement("new", "far-b")],
                  service_threshold_seconds=30)
    first = analyzer.analyze(graph, regions, **kwargs)
    second = analyzer.analyze(graph, regions, **kwargs)
    assert first == second
