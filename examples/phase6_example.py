"""Synthetic demonstration of event-driven recovery and graceful failure."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import (
    CapabilityMatcher,
    ConfirmationStatus,
    ResourceInfo,
    ResourceStatus,
)
from goldenlink_intelligence.multi_incident_optimizer import MultiIncidentOptimizer
from goldenlink_intelligence.rescue_optimizer import OptimizationConfig
from goldenlink_intelligence.self_healing_dispatch import (
    DispatchEvent,
    DispatchEventType,
    DispatchState,
    RecoveryPolicy,
    SelfHealingDispatchManager,
)


def build_synthetic_state():
    incidents = tuple(
        Incident(f"incident-{number}", Coordinate(0, number), {"scenario-label"})
        for number in (1, 2)
    )
    resources = (
        Resource("ambulance-a", ResourceKind.AMBULANCE, Coordinate(1, 1), {"scenario-label"}),
        Resource("ambulance-b", ResourceKind.AMBULANCE, Coordinate(2, 2), {"scenario-label"}),
        Resource("ambulance-c", ResourceKind.AMBULANCE, Coordinate(3, 3), {"scenario-label"}),
        Resource("hospital", ResourceKind.HOSPITAL, Coordinate(4, 4), {"scenario-label"}, capacity=2),
    )
    graph = RescueGraph()
    graph.add_location("hospital-node")
    for incident in incidents:
        graph.add_location(f"node-{incident.incident_id}")
    for resource in resources:
        graph.add_location(f"node-{resource.resource_id}")
    for incident in incidents:
        node = f"node-{incident.incident_id}"
        graph.add_route("node-ambulance-a", node, 10)
        graph.add_route("node-ambulance-b", node, 15)
        graph.add_route("node-ambulance-c", node, 20)
        graph.add_route(node, "hospital-node", 30)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    info = {
        resource.resource_id: ResourceInfo(
            ResourceStatus.AVAILABLE, ConfirmationStatus.SIMULATED, observed_at=now,
            hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
        ) for resource in resources
    }
    state = DispatchState(
        incidents, resources, graph,
        {incident.incident_id: f"node-{incident.incident_id}" for incident in incidents},
        {resource.resource_id: "hospital-node" if resource.kind == ResourceKind.HOSPITAL else f"node-{resource.resource_id}" for resource in resources},
        {"hospital": "hospital-node"}, info,
        hospital_capacities={"hospital": 2},
        pathway_configs={incident.incident_id: OptimizationConfig(responder_assistance_required=False)
                         for incident in incidents},
        simulation_time=now,
    )
    matcher = CapabilityMatcher(graph)
    matches = {
        incident.incident_id: matcher.match(
            incident, resources, incident_node_id=state.incident_nodes[incident.incident_id],
            location_nodes=state.resource_nodes, resource_info=state.resource_info, now=now,
        ) for incident in incidents
    }
    allocation = MultiIncidentOptimizer(graph).optimize(
        incidents, matches, incident_nodes=state.incident_nodes, hospital_nodes=state.hospital_nodes,
        hospital_capacities=state.hospital_capacities, pathway_configs=state.pathway_configs,
    )
    return replace(state, allocation=allocation)


def print_assignments(title, allocation):
    print(title)
    for incident_id, pathway in sorted(allocation.selected_pathways.items()):
        print(f"  {incident_id}: {pathway.ambulance.resource.resource_id} -> {pathway.hospital.resource.resource_id}")


def main() -> None:
    """Show one recovery success and one no-route escalation scenario."""
    state = build_synthetic_state()
    manager = SelfHealingDispatchManager(
        MultiIncidentOptimizer(state.graph),
        recovery_policy=RecoveryPolicy.GLOBAL_REPLAN,
        reassignment_penalty_seconds=5,
    )
    print("Synthetic baseline allocation:")
    print_assignments("Before event", state.allocation)
    victim = state.allocation.selected_pathways["incident-1"].ambulance.resource.resource_id
    now = state.simulation_time
    failure = DispatchEvent(
        "simulated-ambulance-failure", DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value,
        now + timedelta(seconds=1), victim, {"available": False},
    )
    recovered = manager.recover(state, failure)
    print_assignments("After simulated ambulance failure", recovered.proposed_allocation)
    print(f"  success={recovered.success}; conflicts={len(recovered.proposed_allocation.assignment_conflicts)}")

    # Start from the original baseline and block the only hospital approach for
    # incident-1. No route time is fabricated; the manager reports infeasibility.
    blocked = DispatchEvent(
        "simulated-road-block", DispatchEventType.ROAD_EDGE_BLOCKED.value,
        now + timedelta(seconds=2), "road-edge",
        {"origin": "node-incident-1", "destination": "hospital-node"},
    )
    failed = manager.recover(state, blocked)
    print(f"After synthetic route disruption: success={failed.success}; status={failed.solver_status}")
    print(f"  unassigned={failed.unassigned_incidents}; escalation={not failed.success}")
    print("All inputs and results are synthetic simulation data.")


if __name__ == "__main__":
    main()
