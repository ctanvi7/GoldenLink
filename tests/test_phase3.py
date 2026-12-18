"""Tests for single-incident RescuePath pathway optimization."""

from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from ortools.sat.python import cp_model

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import (
    CapabilityMatch,
    CapabilityMatcher,
    ConfirmationStatus,
    FeasibleCandidate,
    MatchingResult,
    ResourceInfo,
    ResourceStatus,
)
from goldenlink_intelligence.rescue_optimizer import (
    OptimizationConfig,
    RescuePathOptimizer,
)


def build_scenario():
    incident = Incident("synthetic-incident", Coordinate(0, 0), requirements={"scenario-label"})
    resources = [
        Resource("near-ambulance", ResourceKind.AMBULANCE, Coordinate(0, 0), {"scenario-label"}),
        Resource("far-ambulance", ResourceKind.AMBULANCE, Coordinate(0, 0), {"scenario-label"}),
        Resource("fast-responder", ResourceKind.RESPONDER, Coordinate(0, 0), {"scenario-label"}),
        Resource("slow-responder", ResourceKind.RESPONDER, Coordinate(0, 0), {"scenario-label"}),
        Resource("far-hospital", ResourceKind.HOSPITAL, Coordinate(0, 0), {"scenario-label"}),
        Resource("near-hospital", ResourceKind.HOSPITAL, Coordinate(0, 0), {"scenario-label"}),
    ]
    graph = RescueGraph()
    graph.add_location("incident")
    for resource in resources:
        graph.add_location(resource.resource_id)
    for resource_id, seconds in (
        ("near-ambulance", 10), ("far-ambulance", 20),
        ("fast-responder", 3), ("slow-responder", 5),
    ):
        graph.add_route(resource_id, "incident", seconds)
    graph.add_route("incident", "far-hospital", 100)
    graph.add_route("incident", "near-hospital", 40)

    observed = datetime(2026, 1, 1, tzinfo=timezone.utc)
    info = {
        resource.resource_id: ResourceInfo(
            status=ResourceStatus.AVAILABLE,
            confirmation=ConfirmationStatus.SIMULATED,
            observed_at=observed,
            hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
        )
        for resource in resources
    }
    matching = CapabilityMatcher(graph).match(
        incident, resources, incident_node_id="incident",
        location_nodes={r.resource_id: r.resource_id for r in resources},
        resource_info=info, now=observed,
    )
    config = OptimizationConfig(
        dispatch_processing_seconds=5,
        scene_assessment_seconds=15,
        hospital_handover_seconds={"far-hospital": 30, "near-hospital": 2},
        additional_transfer_seconds={"far-hospital": 1, "near-hospital": 4},
        responder_assistance_required=True,
        max_alternatives=5,
    )
    optimizer = RescuePathOptimizer(graph, config)
    hospital_nodes = {"far-hospital": "far-hospital", "near-hospital": "near-hospital"}
    # Prevent same-name pairings so the nearest ambulance's valid alternative
    # includes the slower hospital, creating a joint pathway trade-off.
    incompatible = [("near-ambulance", "near-hospital"), ("far-ambulance", "far-hospital")]
    return incident, resources, graph, matching, optimizer, hospital_nodes, incompatible, ()


def test_optimal_joint_path_uses_ambulance_responder_and_hospital() -> None:
    _, _, _, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    result = optimizer.optimize(
        matching, incident_node_id="incident", hospital_nodes=hospital_nodes,
    )
    assert result.feasible
    assert result.solver_status == "OPTIMAL"
    assert result.selected_ambulance.resource_id == "near-ambulance"
    assert result.selected_responder.resource_id == "fast-responder"
    assert result.selected_hospital.resource_id == "near-hospital"
    # T_d 5 + max(T_a 10, T_r 3) + T_s 15 + T_t 40 + T_h 2 + T_x 4
    assert result.objective_value == 76


def test_nearest_ambulance_can_lose_on_complete_pathway_cost() -> None:
    _, _, _, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    # Only cross-pairings are allowed: the nearer ambulance is forced to the
    # far hospital while the farther ambulance can use the closer hospital.
    result = optimizer.optimize(
        matching, incident_node_id="incident", hospital_nodes=hospital_nodes,
        incompatible_pairs=incompatible,
    )
    assert result.selected_ambulance.resource_id == "far-ambulance"
    # Given the scenario costs, far ambulance + near hospital has the smaller
    # overall pathway (5 + 20 + 15 + 40 + 2 + 4 = 86 vs 5 + 10 + 15 + 100 + 30 + 1 = 161).
    assert result.selected_ambulance.resource_id == "far-ambulance"
    assert result.selected_hospital.resource_id == "near-hospital"
    assert result.objective_value == 86


def test_responder_is_selected_jointly_and_arrival_affects_scene_time() -> None:
    _, _, _, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    result = optimizer.optimize(matching, incident_node_id="incident", hospital_nodes=hospital_nodes,
                                incompatible_pairs=incompatible)
    assert result.selected_responder.resource_id == "fast-responder"
    assert result.selected_pathway.responder_route_time == 3
    assert result.estimated_first_assistance_time == 8


def test_hospital_is_selected_using_transport_and_handover_costs() -> None:
    _, _, _, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    result = optimizer.optimize(matching, incident_node_id="incident", hospital_nodes=hospital_nodes,
                                incompatible_pairs=incompatible)
    assert result.selected_hospital.resource_id == "near-hospital"
    assert result.transport_route_time == 40
    assert result.selected_pathway.hospital_handover_time == 2


def test_phase2_capability_constraints_are_respected() -> None:
    _, _, _, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    bad_candidate = FeasibleCandidate(
        resource=Resource("bad-ambulance", ResourceKind.AMBULANCE, Coordinate(0, 0), {"wrong-label"}),
        travel_time_seconds=1,
        route=("bad", "incident"),
        capability_match=CapabilityMatch(frozenset(), frozenset({"scenario-label"})),
        information_status=ConfirmationStatus.SIMULATED,
    )
    augmented = MatchingResult(matching.incident_id, matching.ambulances + (bad_candidate,),
                               matching.responders, matching.hospitals, matching.rejected, matching.warnings)
    result = optimizer.optimize(augmented, incident_node_id="incident", hospital_nodes=hospital_nodes,
                                incompatible_pairs=incompatible)
    assert result.feasible
    assert any("required_capabilities_missing" in warning for warning in result.warnings)
    assert result.selected_ambulance.resource_id != "bad-ambulance"


def test_unreachable_hospital_is_not_used() -> None:
    _, _, graph, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    graph.add_location("isolated-hospital")
    unreachable = FeasibleCandidate(
        Resource("isolated", ResourceKind.HOSPITAL, Coordinate(0, 0), {"scenario-label"}),
        0, ("incident", "isolated-hospital"), CapabilityMatch(frozenset({"scenario-label"}), frozenset()),
        ConfirmationStatus.SIMULATED,
    )
    augmented = MatchingResult(matching.incident_id, matching.ambulances, matching.responders,
                               matching.hospitals + (unreachable,), matching.rejected, matching.warnings)
    result = optimizer.optimize(augmented, incident_node_id="incident",
                                hospital_nodes={**hospital_nodes, "isolated": "isolated-hospital"},
                                incompatible_pairs=incompatible)
    assert result.feasible
    assert "hospital isolated: hospital_route_unreachable" in result.warnings


def test_missing_hospital_route_time_is_reported_not_imputed() -> None:
    _, _, _, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    result = optimizer.optimize(matching, incident_node_id="incident", hospital_nodes={
        "far-hospital": "far-hospital",
    }, incompatible_pairs=incompatible)
    assert result.feasible
    assert "hospital near-hospital: hospital_route_node_missing" in result.warnings


def test_no_feasible_pathway_returns_infeasible_result() -> None:
    _, _, _, matching, optimizer, hospital_nodes, _, _ = build_scenario()
    result = optimizer.optimize(matching, incident_node_id="incident", hospital_nodes=hospital_nodes,
                                incompatible_pairs=[("near-ambulance", "far-hospital"),
                                                   ("near-ambulance", "near-hospital"),
                                                   ("far-ambulance", "far-hospital"),
                                                   ("far-ambulance", "near-hospital")])
    assert not result.feasible
    assert result.solver_status == "INFEASIBLE"
    assert result.plan_id is None


class UnknownStatusOptimizer(RescuePathOptimizer):
    def _new_solver(self):
        class UnknownSolver:
            parameters = SimpleNamespace()

            @staticmethod
            def Solve(model):
                return cp_model.UNKNOWN

            @staticmethod
            def StatusName(status):
                return "UNKNOWN"

        return UnknownSolver()


def test_solver_timeout_or_unknown_status_returns_no_false_plan() -> None:
    _, _, graph, matching, _, hospital_nodes, incompatible, _ = build_scenario()
    result = UnknownStatusOptimizer(graph).optimize(matching, incident_node_id="incident",
                                                     hospital_nodes=hospital_nodes,
                                                     incompatible_pairs=incompatible)
    assert not result.feasible
    assert result.solver_status == "UNKNOWN"
    assert result.selected_pathway is None


def test_alternatives_are_complete_and_sorted_by_cost() -> None:
    _, _, _, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    result = optimizer.optimize(matching, incident_node_id="incident", hospital_nodes=hospital_nodes,
                                incompatible_pairs=incompatible)
    assert result.alternative_pathways
    costs = [result.objective_value] + [path.objective_value for path in result.alternative_pathways]
    assert costs == sorted(costs)
    assert all(path.ambulance and path.hospital for path in result.alternative_pathways)


def test_explanation_uses_cost_components_and_alternative_comparison() -> None:
    _, _, _, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    result = optimizer.optimize(matching, incident_node_id="incident", hospital_nodes=hospital_nodes,
                                incompatible_pairs=incompatible)
    full_explanation = " ".join(result.explanation)
    assert "CP-SAT" in full_explanation
    assert "Time calculation" in full_explanation
    assert "next best returned alternative" in full_explanation


@pytest.mark.parametrize("kwargs", [
    {"incident_node_id": "unknown", "hospital_nodes": {}},
    {"incident_node_id": "incident", "hospital_nodes": {"h": 5}},
    {"incident_node_id": "incident", "hospital_nodes": {}, "incompatible_pairs": [("a",)]},
])
def test_invalid_inputs_are_rejected(kwargs) -> None:
    _, _, _, matching, optimizer, _, _, _ = build_scenario()
    with pytest.raises(ValueError):
        optimizer.optimize(matching, **kwargs)


def test_optimizer_does_not_mutate_phase1_or_phase2_inputs() -> None:
    _, resources, _, matching, optimizer, hospital_nodes, incompatible, _ = build_scenario()
    before = deepcopy((resources, matching, hospital_nodes))
    optimizer.optimize(matching, incident_node_id="incident", hospital_nodes=hospital_nodes,
                       incompatible_pairs=incompatible)
    assert (resources, matching, hospital_nodes) == before


def test_optional_responder_configuration_allows_ambulance_only_pathway() -> None:
    _, _, _, matching, _, hospital_nodes, incompatible, _ = build_scenario()
    no_responders = MatchingResult(matching.incident_id, matching.ambulances, (), matching.hospitals,
                                   matching.rejected, matching.warnings)
    _, _, graph, _, _, _, _, _ = build_scenario()
    optimizer = RescuePathOptimizer(graph, OptimizationConfig(responder_assistance_required=False))
    result = optimizer.optimize(no_responders, incident_node_id="incident", hospital_nodes=hospital_nodes,
                                incompatible_pairs=incompatible)
    assert result.feasible
    assert result.selected_responder is None
