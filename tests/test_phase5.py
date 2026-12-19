"""Tests for interval estimates and uncertainty-aware global optimization."""

from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from ortools.sat.python import cp_model

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import (
    CapabilityMatcher,
    ConfirmationStatus,
    ResourceInfo,
    ResourceStatus,
)
from goldenlink_intelligence.multi_incident_optimizer import MultiIncidentOptimizer
from goldenlink_intelligence.rescue_optimizer import OptimizationConfig, RescuePathOptimizer
from goldenlink_intelligence.uncertainty import (
    ObjectivePolicy,
    TimeInterval,
    estimate_pathway_time,
)


def setup_case():
    incident = Incident("case-1", Coordinate(0, 0), requirements={"synthetic-label"})
    resources = [
        Resource("amb-fast", ResourceKind.AMBULANCE, Coordinate(1, 0), {"synthetic-label"}),
        Resource("amb-robust", ResourceKind.AMBULANCE, Coordinate(2, 0), {"synthetic-label"}),
        Resource("responder", ResourceKind.RESPONDER, Coordinate(3, 0), {"synthetic-label"}),
        Resource("hospital", ResourceKind.HOSPITAL, Coordinate(4, 0), {"synthetic-label"}, capacity=1),
    ]
    graph = RescueGraph()
    graph.add_location("incident")
    graph.add_location("hospital-node")
    for resource in resources:
        graph.add_location(resource.resource_id)
    graph.add_route("amb-fast", "incident", 10)
    graph.add_route("amb-robust", "incident", 12)
    graph.add_route("responder", "incident", 5)
    graph.add_route("incident", "hospital-node", 20)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    info = {
        resource.resource_id: ResourceInfo(
            status=ResourceStatus.AVAILABLE,
            confirmation=ConfirmationStatus.SIMULATED,
            observed_at=now,
            hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
        ) for resource in resources
    }
    matching = CapabilityMatcher(graph).match(
        incident, resources, incident_node_id="incident",
        location_nodes={resource.resource_id: "hospital-node" if resource.kind == ResourceKind.HOSPITAL else resource.resource_id for resource in resources},
        resource_info=info, now=now,
    )
    optimizer = RescuePathOptimizer(graph, OptimizationConfig(
        dispatch_processing_seconds=1,
        scene_assessment_seconds=2,
        responder_assistance_required=True,
    ))
    candidates = optimizer.generate_pathway_candidates(
        matching, incident_node_id="incident", hospital_nodes={"hospital": "hospital-node"}
    )
    robust_path = next(path for path in candidates.pathways
                       if path.ambulance.resource.resource_id == "amb-robust")
    fast_path = next(path for path in candidates.pathways
                     if path.ambulance.resource.resource_id == "amb-fast")
    uncertainty = {
        incident.incident_id: {
            fast_path.plan_id: {
                "ambulance_travel": TimeInterval(10, 5, 40, "synthetic-fast-range"),
            },
            robust_path.plan_id: {
                "ambulance_travel": TimeInterval(12, 10, 14, "synthetic-robust-range"),
            },
        }
    }
    allocator = MultiIncidentOptimizer(graph)
    return incident, graph, matching, candidates.pathways, allocator, uncertainty


def test_uncertainty_interval_validation() -> None:
    assert TimeInterval(5, 2, 9, "scenario")
    with pytest.raises(ValueError):
        TimeInterval(1, 2, 3)
    with pytest.raises(ValueError):
        TimeInterval(float("nan"), 0, 1)
    with pytest.raises(ValueError):
        TimeInterval(1, 0, 2, " ")


def test_pathway_interval_aggregation_uses_deterministic_fallback() -> None:
    _, _, _, pathways, _, _ = setup_case()
    estimate = estimate_pathway_time(pathways[0])
    assert estimate.nominal == pathways[0].objective_value
    assert estimate.lower == estimate.upper == estimate.nominal
    assert set(estimate.fallback_components) == {
        "dispatch", "ambulance_travel", "responder_travel", "scene", "transport",
        "hospital_handover", "additional_transfer",
    }


def test_interval_aggregation_sums_bounds_without_independence_assumption() -> None:
    _, _, _, pathways, _, _ = setup_case()
    path = pathways[0]
    estimate = estimate_pathway_time(path, component_intervals={
        "ambulance_travel": TimeInterval(path.ambulance_route_time, 8, 15, "synthetic"),
        "transport": TimeInterval(path.transport_route_time, 18, 25, "synthetic"),
    })
    assert estimate.nominal == path.objective_value
    assert estimate.lower <= estimate.nominal <= estimate.upper
    assert estimate.uncertainty_magnitude == estimate.upper - estimate.nominal
    assert "ambulance_travel" not in estimate.fallback_components
    assert "transport" not in estimate.fallback_components


def run_policy(policy: ObjectivePolicy, risk_weight: float = 0.0):
    incident, graph, matching, _, allocator, uncertainty = setup_case()
    return allocator.optimize(
        [incident], {incident.incident_id: matching},
        incident_nodes={incident.incident_id: "incident"},
        hospital_nodes={"hospital": "hospital-node"},
        pathway_configs={incident.incident_id: OptimizationConfig()},
        uncertainty_enabled=True,
        objective_policy=policy,
        risk_weight=risk_weight,
        pathway_uncertainty=uncertainty,
    )


def test_nominal_policy_reproduces_deterministic_costs() -> None:
    incident, _, matching, _, allocator, uncertainty = setup_case()
    args = dict(
        incidents=[incident], matching_results={incident.incident_id: matching},
        incident_nodes={incident.incident_id: "incident"}, hospital_nodes={"hospital": "hospital-node"},
        pathway_configs={incident.incident_id: OptimizationConfig()},
    )
    deterministic = allocator.optimize(**args)
    nominal = allocator.optimize(**args, uncertainty_enabled=True, objective_policy=ObjectivePolicy.NOMINAL,
                                 pathway_uncertainty=uncertainty)
    assert deterministic.total_objective_value == nominal.total_objective_value


def test_conservative_policy_selects_lower_upper_bound_tradeoff() -> None:
    nominal = run_policy(ObjectivePolicy.NOMINAL)
    conservative = run_policy(ObjectivePolicy.CONSERVATIVE)
    assert nominal.selected_pathways["case-1"].ambulance.resource.resource_id == "amb-fast"
    assert conservative.selected_pathways["case-1"].ambulance.resource.resource_id == "amb-robust"
    selected = conservative.pathway_time_estimates["case-1"]
    assert conservative.total_objective_value == selected.upper
    assert conservative.estimated_care_times["case-1"] == selected.nominal


def test_risk_adjusted_policy_responds_to_risk_weight() -> None:
    low = run_policy(ObjectivePolicy.RISK_ADJUSTED, 0.0)
    high = run_policy(ObjectivePolicy.RISK_ADJUSTED, 1.0)
    assert low.selected_pathways["case-1"].ambulance.resource.resource_id == "amb-fast"
    assert high.selected_pathways["case-1"].ambulance.resource.resource_id == "amb-robust"
    assert high.pathway_time_estimates["case-1"].objective_cost == high.total_objective_value


def test_missing_uncertainty_emits_fallback_warning() -> None:
    incident, _, matching, _, allocator, _ = setup_case()
    result = allocator.optimize(
        [incident], {incident.incident_id: matching},
        incident_nodes={incident.incident_id: "incident"}, hospital_nodes={"hospital": "hospital-node"},
        uncertainty_enabled=True,
    )
    assert any("deterministic_uncertainty_fallback" in warning for warning in result.uncertainty_warnings)
    assert result.pathway_time_estimates[incident.incident_id].lower == result.pathway_time_estimates[incident.incident_id].upper


def test_synthetic_provenance_flag_and_objective_explanation() -> None:
    result = run_policy(ObjectivePolicy.CONSERVATIVE)
    assert result.synthetic_uncertainty
    assert result.objective_policy == ObjectivePolicy.CONSERVATIVE
    assert "upper" in " ".join(result.explanation).lower()


def test_uncertainty_inputs_are_validated() -> None:
    incident, _, matching, _, allocator, _ = setup_case()
    with pytest.raises(ValueError):
        allocator.optimize(
            [incident], {incident.incident_id: matching},
            incident_nodes={incident.incident_id: "incident"}, hospital_nodes={"hospital": "hospital-node"},
            uncertainty_enabled=True, pathway_uncertainty={incident.incident_id: {"unknown-plan": {"typo": TimeInterval(1, 0, 2)}}},
        )


def test_repeated_uncertainty_optimization_is_reproducible() -> None:
    first = run_policy(ObjectivePolicy.RISK_ADJUSTED, 0.5)
    second = run_policy(ObjectivePolicy.RISK_ADJUSTED, 0.5)
    assert first.selected_pathways["case-1"].plan_id == second.selected_pathways["case-1"].plan_id
    assert first.total_objective_value == second.total_objective_value


def test_hospital_capacity_and_shared_resources_still_constrain_global_solution() -> None:
    incident, graph, matching, pathways, allocator, uncertainty = setup_case()
    second = replace(incident, incident_id="case-2")
    second_matching = replace(matching, incident_id=second.incident_id)
    result = allocator.optimize(
        [incident, second], {incident.incident_id: matching, second.incident_id: second_matching},
        incident_nodes={"case-1": "incident", "case-2": "incident"},
        hospital_nodes={"hospital": "hospital-node"}, uncertainty_enabled=True,
        pathway_uncertainty={"case-1": uncertainty["case-1"], "case-2": uncertainty["case-1"]},
    )
    assert result.solver_status == "INFEASIBLE"  # same ambulance, responder and capacity-1 hospital
    assert result.escalation_required


def test_phase4_infeasibility_reporting_is_preserved_when_no_candidates() -> None:
    incident, _, matching, _, allocator, _ = setup_case()
    empty = replace(matching, ambulances=())
    result = allocator.optimize(
        [incident], {incident.incident_id: empty},
        incident_nodes={incident.incident_id: "incident"}, hospital_nodes={"hospital": "hospital-node"},
        uncertainty_enabled=True,
    )
    assert result.solver_status == "INFEASIBLE"
    assert result.unassigned_incidents == (incident.incident_id,)


def test_solver_failure_keeps_uncertainty_mode_explicit():
    class FailedOptimizer(MultiIncidentOptimizer):
        def _new_solver(self):
            class Failed:
                parameters = SimpleNamespace()
                @staticmethod
                def Solve(model): return cp_model.UNKNOWN
                @staticmethod
                def StatusName(status): return "UNKNOWN"
            return Failed()

    incident, graph, matching, _, _, _ = setup_case()
    result = FailedOptimizer(graph).optimize(
        [incident], {incident.incident_id: matching},
        incident_nodes={incident.incident_id: "incident"}, hospital_nodes={"hospital": "hospital-node"},
        uncertainty_enabled=True, objective_policy=ObjectivePolicy.CONSERVATIVE,
    )
    assert not result.selected_pathways
    assert result.escalation_required
