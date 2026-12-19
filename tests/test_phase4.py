"""Tests for global allocation across synthetic simultaneous incidents."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from ortools.sat.python import cp_model

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import (
    CapabilityMatcher,
    ConfirmationStatus,
    MatchingResult,
    ResourceInfo,
    ResourceStatus,
)
from goldenlink_intelligence.multi_incident_optimizer import (
    CommittedAssignment,
    MultiIncidentOptimizer,
)
from goldenlink_intelligence.rescue_optimizer import OptimizationConfig, RescuePathOptimizer


def make_case(incident_count: int = 2, *, hospital_capacity: int = 2, with_shared_responder: bool = False):
    incidents = [
        Incident(f"i{index + 1}", Coordinate(0, index), requirements={"scenario-label"})
        for index in range(incident_count)
    ]
    shared = Resource("amb-shared", ResourceKind.AMBULANCE, Coordinate(0, 0), {"scenario-label"})
    backup = Resource("amb-backup", ResourceKind.AMBULANCE, Coordinate(1, 1), {"scenario-label"})
    hospital = Resource("hospital", ResourceKind.HOSPITAL, Coordinate(2, 2), {"scenario-label"}, capacity=hospital_capacity)
    responder = Resource("responder-shared", ResourceKind.RESPONDER, Coordinate(3, 3), {"scenario-label"})
    resources = [shared, backup, hospital]
    if with_shared_responder:
        resources.append(responder)

    graph = RescueGraph()
    graph.add_location("hospital-node")
    for incident in incidents:
        graph.add_location(f"node-{incident.incident_id}")
    for resource in resources:
        graph.add_location(f"node-{resource.resource_id}")
    for index, incident in enumerate(incidents):
        incident_node = f"node-{incident.incident_id}"
        graph.add_route("node-amb-shared", incident_node, 10)
        backup_time = 20 if index == 0 else 10 + index * 5
        graph.add_route("node-amb-backup", incident_node, backup_time)
        graph.add_route(incident_node, "hospital-node", 1)
        if with_shared_responder:
            graph.add_route("node-responder-shared", incident_node, 3 + index)

    matching_results = {}
    for incident in incidents:
        matcher = CapabilityMatcher(graph)
        matching_results[incident.incident_id] = matcher.match(
            incident,
            resources,
            incident_node_id=f"node-{incident.incident_id}",
            location_nodes={resource.resource_id: "hospital-node" if resource.kind == ResourceKind.HOSPITAL else f"node-{resource.resource_id}" for resource in resources},
            resource_info={resource.resource_id: ResourceInfo(
                status=ResourceStatus.AVAILABLE,
                confirmation=ConfirmationStatus.SIMULATED,
                hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
            ) for resource in resources},
        )

    allocator = MultiIncidentOptimizer(graph)
    configs = {incident.incident_id: OptimizationConfig(responder_assistance_required=with_shared_responder)
               for incident in incidents}
    incident_nodes = {incident.incident_id: f"node-{incident.incident_id}" for incident in incidents}
    return incidents, resources, graph, matching_results, allocator, configs, incident_nodes


def allocate(incidents, matching, allocator, configs, incident_nodes, **kwargs):
    return allocator.optimize(
        incidents,
        matching,
        incident_nodes=incident_nodes,
        hospital_nodes={"hospital": "hospital-node"},
        pathway_configs=configs,
        **kwargs,
    )


def test_two_incidents_share_one_ambulance_without_conflict() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case()
    result = allocate(incidents, matching, allocator, configs, nodes)
    assert result.solver_status == "OPTIMAL"
    assert set(result.selected_pathways) == {"i1", "i2"}
    assert result.ambulance_assignments == {
        "amb-shared": ("i1",),
        "amb-backup": ("i2",),
    }
    assert not result.assignment_conflicts
    assert result.total_objective_value == 27  # (10+1) + (15+1)


def test_three_incidents_competing_for_two_ambulances_are_infeasible() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case(3)
    result = allocate(incidents, matching, allocator, configs, nodes)
    assert result.solver_status == "INFEASIBLE"
    assert set(result.unassigned_incidents) == {"i1", "i2", "i3"}
    assert result.escalation_required


def test_shared_responder_cannot_be_assigned_to_two_incidents() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case(with_shared_responder=True)
    result = allocate(incidents, matching, allocator, configs, nodes)
    assert result.solver_status == "INFEASIBLE"
    assert set(result.unassigned_incidents) == {"i1", "i2"}


def test_incident_weights_change_global_resource_choice() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case()
    result = allocate(incidents, matching, allocator, configs, nodes,
                      incident_weights={"i1": 1, "i2": 10})
    # The weighted objective spends the shared ambulance on i2, where using
    # the backup instead would have the larger weighted penalty.
    assert result.ambulance_assignments["amb-shared"] == ("i2",)
    assert result.ambulance_assignments["amb-backup"] == ("i1",)
    assert result.total_objective_value == 131  # 1*(20+1) + 10*(10+1)


def test_hospital_capacity_is_enforced_and_overridable() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case(hospital_capacity=1)
    result = allocate(incidents, matching, allocator, configs, nodes)
    assert result.solver_status == "INFEASIBLE"
    result_with_configured_capacity = allocate(
        incidents, matching, allocator, configs, nodes, hospital_capacities={"hospital": 2}
    )
    assert result_with_configured_capacity.solver_status == "OPTIMAL"
    hospital_use = next(item for item in result_with_configured_capacity.resource_utilization
                        if item.resource_id == "hospital")
    assert (hospital_use.used, hospital_use.capacity) == (2, 2)


def test_incident_without_feasible_pathway_is_reported() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case()
    matching["i2"] = replace(matching["i2"], hospitals=())
    result = allocate(incidents, matching, allocator, configs, nodes)
    assert result.solver_status == "INFEASIBLE"
    assert result.unassigned_incidents == ("i2",)
    assert result.infeasibility_reasons["i2"] == ("required_incident_has_no_feasible_pathway",)


def test_fixed_committed_assignment_is_preserved_and_uses_capacity() -> None:
    incidents, _, graph, matching, allocator, configs, nodes = make_case()
    generator = RescuePathOptimizer(graph, configs["i1"])
    candidates = generator.generate_pathway_candidates(
        matching["i1"], incident_node_id=nodes["i1"], hospital_nodes={"hospital": "hospital-node"}
    )
    committed_path = next(path for path in candidates.pathways
                          if path.ambulance.resource.resource_id == "amb-shared")
    result = allocate(incidents, matching, allocator, configs, nodes,
                      committed_assignments=[CommittedAssignment("i1", committed_path)])
    assert result.selected_pathways["i1"].plan_id == committed_path.plan_id
    assert result.selected_pathways["i2"].ambulance.resource.resource_id == "amb-backup"


def test_committed_assignment_can_change_when_marked_reassignable() -> None:
    incidents, _, graph, matching, allocator, configs, nodes = make_case()
    candidates = RescuePathOptimizer(graph, configs["i1"]).generate_pathway_candidates(
        matching["i1"], incident_node_id=nodes["i1"], hospital_nodes={"hospital": "hospital-node"}
    )
    prior = next(path for path in candidates.pathways
                 if path.ambulance.resource.resource_id == "amb-shared")
    result = allocate(
        incidents, matching, allocator, configs, nodes,
        incident_weights={"i1": 1, "i2": 10},
        committed_assignments=[CommittedAssignment("i1", prior, eligible_for_reassignment=True)],
    )
    assert result.ambulance_assignments["amb-shared"] == ("i2",)
    assert result.selected_pathways["i1"].ambulance.resource.resource_id == "amb-backup"


def test_independent_baseline_can_conflict_while_global_plan_does_not() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case()
    result = allocate(incidents, matching, allocator, configs, nodes)
    assert result.independent_baseline.conflicts
    assert any(conflict.resource_id == "amb-shared"
               for conflict in result.independent_baseline.conflicts)
    assert not result.assignment_conflicts
    assert result.independent_baseline.objective_value == 22
    assert result.total_objective_value == 27


def test_input_validation_rejects_wrong_matching_result_key() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case()
    matching["i1"] = replace(matching["i1"], incident_id="wrong-id")
    with pytest.raises(ValueError, match="does not match"):
        allocate(incidents, matching, allocator, configs, nodes)


class UnknownStatusAllocator(MultiIncidentOptimizer):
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


def test_solver_failure_returns_escalation_without_false_assignments() -> None:
    incidents, _, graph, matching, _, configs, nodes = make_case()
    allocator = UnknownStatusAllocator(graph)
    result = allocate(incidents, matching, allocator, configs, nodes)
    assert result.solver_status == "UNKNOWN"
    assert result.escalation_required
    assert not result.selected_pathways


def test_repeated_solve_is_deterministic() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case()
    first = allocate(incidents, matching, allocator, configs, nodes)
    second = allocate(incidents, matching, allocator, configs, nodes)
    assert {key: value.plan_id for key, value in first.selected_pathways.items()} == {
        key: value.plan_id for key, value in second.selected_pathways.items()
    }
    assert first.total_objective_value == second.total_objective_value


def test_global_optimizer_does_not_mutate_incidents_or_matching_results() -> None:
    incidents, _, _, matching, allocator, configs, nodes = make_case()
    before = deepcopy((incidents, matching, nodes))
    allocate(incidents, matching, allocator, configs, nodes)
    assert (incidents, matching, nodes) == before
