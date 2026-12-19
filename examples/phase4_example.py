"""Synthetic demonstration of conflict-free multi-incident allocation."""

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import (
    CapabilityMatcher,
    ConfirmationStatus,
    ResourceInfo,
    ResourceStatus,
)
from goldenlink_intelligence.multi_incident_optimizer import MultiIncidentOptimizer
from goldenlink_intelligence.rescue_optimizer import OptimizationConfig


def main() -> None:
    incidents = [
        Incident("incident-1", Coordinate(0, 0), requirements={"scenario-label"}),
        Incident("incident-2", Coordinate(1, 1), requirements={"scenario-label"}),
    ]
    resources = [
        Resource("ambulance-shared", ResourceKind.AMBULANCE, Coordinate(2, 2), {"scenario-label"}),
        Resource("ambulance-backup", ResourceKind.AMBULANCE, Coordinate(3, 3), {"scenario-label"}),
        Resource("hospital", ResourceKind.HOSPITAL, Coordinate(4, 4), {"scenario-label"}, capacity=2),
    ]
    graph = RescueGraph()
    graph.add_location("hospital-node")
    for incident in incidents:
        graph.add_location(f"node-{incident.incident_id}")
    for resource in resources:
        graph.add_location(f"node-{resource.resource_id}")
    graph.add_route("node-ambulance-shared", "node-incident-1", 10)
    graph.add_route("node-ambulance-shared", "node-incident-2", 10)
    graph.add_route("node-ambulance-backup", "node-incident-1", 20)
    graph.add_route("node-ambulance-backup", "node-incident-2", 15)
    graph.add_route("node-incident-1", "hospital-node", 1)
    graph.add_route("node-incident-2", "hospital-node", 1)

    now_info = {
        resource.resource_id: ResourceInfo(
            status=ResourceStatus.AVAILABLE,
            confirmation=ConfirmationStatus.SIMULATED,
            hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
        )
        for resource in resources
    }
    matching_results = {
        incident.incident_id: CapabilityMatcher(graph).match(
            incident,
            resources,
            incident_node_id=f"node-{incident.incident_id}",
            location_nodes={resource.resource_id: "hospital-node" if resource.kind == ResourceKind.HOSPITAL else f"node-{resource.resource_id}" for resource in resources},
            resource_info=now_info,
        )
        for incident in incidents
    }
    configs = {
        incident.incident_id: OptimizationConfig(responder_assistance_required=False)
        for incident in incidents
    }
    result = MultiIncidentOptimizer(graph).optimize(
        incidents,
        matching_results,
        incident_nodes={item.incident_id: f"node-{item.incident_id}" for item in incidents},
        hospital_nodes={"hospital": "hospital-node"},
        pathway_configs=configs,
    )

    print(f"Global status: {result.solver_status}")
    for incident_id, pathway in result.selected_pathways.items():
        print(
            f"{incident_id}: {pathway.ambulance.resource.resource_id} -> "
            f"{pathway.hospital.resource.resource_id}; "
            f"{pathway.objective_value:.0f}s"
        )
    print(f"Global weighted care-time sum: {result.total_objective_value:.0f}s")
    print(
        f"Independent baseline: {result.independent_baseline.objective_value:.0f}s, "
        f"{len(result.independent_baseline.conflicts)} resource conflict(s)."
    )
    print("The global plan avoids the conflict; its total is higher because the conflicting baseline reused one ambulance.")


if __name__ == "__main__":
    main()
