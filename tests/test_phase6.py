"""Synthetic event and recovery tests for Phase 6 dispatch management."""

from datetime import datetime, timedelta, timezone
from dataclasses import replace

import pytest

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import (
    ConfirmationStatus, ResourceInfo, ResourceStatus,
)
from goldenlink_intelligence.multi_incident_optimizer import MultiIncidentOptimizer
from goldenlink_intelligence.rescue_optimizer import OptimizationConfig
from goldenlink_intelligence.self_healing_dispatch import (
    AssignmentHealthMonitor,
    DispatchEvent,
    DispatchEventType,
    DispatchState,
    RecoveryPolicy,
    SelfHealingDispatchManager,
)


AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def setup_state(incident_count=1, *, responders=False, hospital_capacity=3):
    incidents = tuple(Incident(f"i{n}", Coordinate(0, n), {"tag-a"}) for n in range(incident_count))
    resources = [
        Resource("amb-1", ResourceKind.AMBULANCE, Coordinate(1, 1), {"tag-a"}),
        Resource("amb-2", ResourceKind.AMBULANCE, Coordinate(2, 2), {"tag-a"}),
        Resource("amb-3", ResourceKind.AMBULANCE, Coordinate(2, 3), {"tag-a"}),
        Resource("hospital", ResourceKind.HOSPITAL, Coordinate(3, 3), {"tag-a"}, capacity=hospital_capacity),
    ]
    if responders:
        resources.extend([
            Resource("res-1", ResourceKind.RESPONDER, Coordinate(4, 4), {"tag-a"}),
            Resource("res-2", ResourceKind.RESPONDER, Coordinate(5, 5), {"tag-a"}),
        ])
    resources = tuple(resources)
    graph = RescueGraph()
    graph.add_location("hospital-node")
    for incident in incidents:
        graph.add_location(f"node-{incident.incident_id}")
    for resource in resources:
        graph.add_location(f"node-{resource.resource_id}")
    for index, incident in enumerate(incidents):
        node = f"node-{incident.incident_id}"
        graph.add_route("node-amb-1", node, 10 + index)
        graph.add_route("node-amb-2", node, 15 + index)
        graph.add_route("node-amb-3", node, 30 + index)
        graph.add_route(node, "hospital-node", 20)
        if responders:
            graph.add_route("node-res-1", node, 5 + index)
            graph.add_route("node-res-2", node, 8 + index)
    info = {
        resource.resource_id: ResourceInfo(
            ResourceStatus.AVAILABLE, ConfirmationStatus.SIMULATED,
            observed_at=AT,
            hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
        ) for resource in resources
    }
    state = DispatchState(
        incidents, resources, graph,
        {incident.incident_id: f"node-{incident.incident_id}" for incident in incidents},
        {resource.resource_id: "hospital-node" if resource.kind == ResourceKind.HOSPITAL else f"node-{resource.resource_id}" for resource in resources},
        {"hospital": "hospital-node"}, info,
        hospital_capacities={"hospital": hospital_capacity},
        pathway_configs={incident.incident_id: OptimizationConfig(responder_assistance_required=responders)
                         for incident in incidents},
        simulation_time=AT,
    )
    allocator = MultiIncidentOptimizer(graph)
    manager = SelfHealingDispatchManager(allocator, recovery_policy=RecoveryPolicy.GLOBAL_REPLAN)
    # An unsupported event is intentionally not used to initialize; build the
    # baseline using the exact Phase 2/4 interfaces used by the manager.
    from goldenlink_intelligence.capability_matching import CapabilityMatcher
    matches = {
        incident.incident_id: CapabilityMatcher(graph).match(
            incident, resources, incident_node_id=state.incident_nodes[incident.incident_id],
            location_nodes=state.resource_nodes, resource_info=state.resource_info, now=AT,
        ) for incident in incidents
    }
    initial = allocator.optimize(
        incidents, matches, incident_nodes=state.incident_nodes, hospital_nodes=state.hospital_nodes,
        hospital_capacities=state.hospital_capacities, pathway_configs=state.pathway_configs,
    )
    return replace(state, allocation=initial), allocator


def event(kind, entity, **values):
    return DispatchEvent("event-1", kind, AT + timedelta(seconds=1), entity, values)


def test_event_schema_validation_and_unsupported_event_warning():
    with pytest.raises(ValueError):
        DispatchEvent("", "x", AT, "id", {})
    with pytest.raises(ValueError):
        DispatchEvent("e", "x", datetime(2026, 1, 1), "id")
    state, allocator = setup_state()
    report = SelfHealingDispatchManager(allocator).recover(
        state, event("future_event_type", "x")
    )
    assert not report.event_applied
    assert any("unsupported_event_type" in warning for warning in report.warnings)


def test_ambulance_failure_detected_and_successfully_reallocated():
    state, allocator = setup_state()
    manager = SelfHealingDispatchManager(allocator, recovery_policy=RecoveryPolicy.GLOBAL_REPLAN)
    assigned = state.allocation.selected_pathways["i0"].ambulance.resource.resource_id
    report = manager.recover(state, event(DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value,
                                          assigned, available=False))
    assert "resource_unavailable" in {issue.category for issue in report.validation_issues}
    assert report.success
    assert report.proposed_allocation.selected_pathways["i0"].ambulance.resource.resource_id != assigned


def test_responder_failure_detected_and_replaced():
    state, allocator = setup_state(responders=True)
    assigned = state.allocation.selected_pathways["i0"].responder.resource.resource_id
    report = SelfHealingDispatchManager(allocator).recover(
        state, event(DispatchEventType.RESOURCE_STATUS_CHANGED.value, assigned,
                     status=ResourceStatus.OUT_OF_SERVICE.value)
    )
    assert report.success
    assert "resource_unavailable" in {issue.category for issue in report.validation_issues}
    assert report.proposed_allocation.selected_pathways["i0"].responder.resource.resource_id != assigned


def test_hospital_capacity_change_detects_violation_and_returns_infeasible():
    state, allocator = setup_state(incident_count=2, hospital_capacity=2)
    report = SelfHealingDispatchManager(allocator).recover(
        state, event(DispatchEventType.HOSPITAL_CAPACITY_CHANGED.value, "hospital", capacity=1)
    )
    assert "hospital_capacity_violation" in {issue.category for issue in report.validation_issues}
    assert not report.success
    assert report.proposed_allocation.solver_status == "INFEASIBLE"


def test_road_block_causes_route_issue_and_graceful_infeasibility():
    state, allocator = setup_state()
    report = SelfHealingDispatchManager(allocator).recover(
        state, event(DispatchEventType.ROAD_EDGE_BLOCKED.value, "road-edge",
                     origin="node-i0", destination="hospital-node")
    )
    assert "hospital_route_unreachable" in {issue.category for issue in report.validation_issues}
    assert not report.success
    assert "i0" in report.unassigned_incidents


def test_changed_requirements_invalidate_existing_candidates():
    state, allocator = setup_state()
    report = SelfHealingDispatchManager(allocator).recover(
        state, event(DispatchEventType.INCIDENT_REQUIREMENTS_CHANGED.value, "i0",
                     requirements={"new-synthetic-label"})
    )
    assert "capability_or_feasibility_mismatch" in {issue.category for issue in report.validation_issues}
    assert not report.success


def test_stale_and_unconfirmed_resource_information_is_reported():
    state, allocator = setup_state()
    manager = SelfHealingDispatchManager(allocator, max_data_age=timedelta(seconds=10))
    assigned = state.allocation.selected_pathways["i0"].ambulance.resource.resource_id
    info = dict(state.resource_info)
    info[assigned] = replace(info[assigned], confirmation=ConfirmationStatus.UNKNOWN,
                             observed_at=AT - timedelta(seconds=100))
    state = replace(state, resource_info=info)
    result = AssignmentHealthMonitor(max_data_age=timedelta(seconds=10)).inspect(state, at=AT)
    categories = {issue.category for issue in result.issues}
    assert {"resource_unconfirmed", "resource_data_stale"} <= categories


def test_strict_policy_rejects_invalid_assignment_without_replanning():
    state, allocator = setup_state()
    assigned = state.allocation.selected_pathways["i0"].ambulance.resource.resource_id
    report = SelfHealingDispatchManager(allocator, recovery_policy=RecoveryPolicy.STRICT).recover(
        state, event(DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value, assigned, available=False)
    )
    assert not report.success
    assert report.proposed_allocation is state.allocation
    assert any(issue.category == "resource_unavailable" for issue in report.validation_issues)


def test_fixed_unaffected_assignment_remains_unchanged():
    state, allocator = setup_state(incident_count=2)
    previous = state.allocation.selected_pathways
    # Fail the ambulance assigned to i0; the unaffected i1 commitment stays fixed.
    failing_resource = previous["i0"].ambulance.resource.resource_id
    report = SelfHealingDispatchManager(allocator, recovery_policy=RecoveryPolicy.REPLAN_AFFECTED).recover(
        state, event(DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value,
                     failing_resource, available=False)
    )
    assert report.success
    assert report.proposed_allocation.selected_pathways["i1"].plan_id == previous["i1"].plan_id
    assert "i1" in report.unchanged_assignments


def test_reassignable_commitments_change_when_failure_requires_it():
    state, allocator = setup_state()
    previous_id = state.allocation.selected_pathways["i0"].ambulance.resource.resource_id
    report = SelfHealingDispatchManager(allocator, recovery_policy=RecoveryPolicy.GLOBAL_REPLAN).recover(
        state, event(DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value,
                     previous_id, available=False)
    )
    assert report.reassigned_resources
    assert report.proposed_allocation.selected_pathways["i0"].ambulance.resource.resource_id != previous_id


def test_stability_penalty_preserves_previous_assignment_when_degradation_is_small():
    state, allocator = setup_state()
    selected = state.allocation.selected_pathways["i0"].ambulance.resource.resource_id
    evt = event(DispatchEventType.ROAD_EDGE_TRAVEL_TIME_CHANGED.value, "edge",
                origin=f"node-{selected}", destination="node-i0", travel_time_seconds=16)
    no_stability = SelfHealingDispatchManager(allocator, reassignment_penalty_seconds=0).recover(state, evt)
    with_stability = SelfHealingDispatchManager(allocator, reassignment_penalty_seconds=10).recover(state, evt)
    assert no_stability.proposed_allocation.selected_pathways["i0"].ambulance.resource.resource_id != selected
    assert with_stability.proposed_allocation.selected_pathways["i0"].ambulance.resource.resource_id == selected
    assert with_stability.proposed_allocation.total_objective_value > no_stability.proposed_allocation.total_objective_value


def test_unavailable_assignment_is_not_retained_by_large_stability_penalty():
    state, allocator = setup_state()
    previous_id = state.allocation.selected_pathways["i0"].ambulance.resource.resource_id
    report = SelfHealingDispatchManager(allocator, reassignment_penalty_seconds=1_000_000).recover(
        state, event(DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value,
                     previous_id, available=False)
    )
    assert report.success
    assert report.proposed_allocation.selected_pathways["i0"].ambulance.resource.resource_id != previous_id


def test_shared_resource_limits_remain_valid_after_global_replan():
    state, allocator = setup_state(incident_count=2)
    report = SelfHealingDispatchManager(allocator).recover(
        state, event(DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value,
                     "amb-1", available=False)
    )
    if report.success:
        assignments = report.proposed_allocation.ambulance_assignments
        assert all(len(incident_ids) <= 1 for incident_ids in assignments.values())


def test_event_without_required_payload_is_rejected_not_discarded():
    state, allocator = setup_state()
    malformed = DispatchEvent("bad", DispatchEventType.HOSPITAL_CAPACITY_CHANGED.value,
                              AT + timedelta(seconds=1), "hospital", {})
    report = SelfHealingDispatchManager(allocator).recover(state, malformed)
    assert not report.event_applied
    assert any("malformed_event_missing_values" in warning for warning in report.warnings)


def test_location_change_updates_simulation_mapping():
    state, allocator = setup_state()
    new_node = "node-amb-2"
    report = SelfHealingDispatchManager(allocator).recover(
        state, event(DispatchEventType.RESOURCE_LOCATION_CHANGED.value, "amb-1", node_id=new_node)
    )
    assert report.event_applied
    assert report.resulting_state.resource_nodes["amb-1"] == new_node


def test_deterministic_recovery_reproduces_same_assignment():
    state, allocator = setup_state()
    assigned = state.allocation.selected_pathways["i0"].ambulance.resource.resource_id
    evt = event(DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value, assigned, available=False)
    manager = SelfHealingDispatchManager(allocator)
    first = manager.recover(state, evt)
    second = manager.recover(state, evt)
    assert {key: path.plan_id for key, path in first.proposed_allocation.selected_pathways.items()} == {
        key: path.plan_id for key, path in second.proposed_allocation.selected_pathways.items()
    }
