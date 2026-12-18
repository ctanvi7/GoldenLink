"""Run a fully synthetic RescuePath joint optimization scenario."""

from datetime import datetime, timezone

from goldenlink_intelligence import (
    Coordinate,
    Incident,
    Resource,
    ResourceKind,
    RescueGraph,
)
from goldenlink_intelligence.capability_matching import (
    CapabilityMatcher,
    ConfirmationStatus,
    ResourceInfo,
    ResourceStatus,
)
from goldenlink_intelligence.rescue_optimizer import OptimizationConfig, RescuePathOptimizer


def main() -> None:
    incident = Incident("synthetic-incident", Coordinate(0, 0), requirements={"scenario-label"})
    resources = [
        Resource("near-ambulance", ResourceKind.AMBULANCE, Coordinate(0, 0), {"scenario-label"}),
        Resource("far-ambulance", ResourceKind.AMBULANCE, Coordinate(0, 0), {"scenario-label"}),
        Resource("responder", ResourceKind.RESPONDER, Coordinate(0, 0), {"scenario-label"}),
        Resource("slow-hospital", ResourceKind.HOSPITAL, Coordinate(0, 0), {"scenario-label"}),
        Resource("fast-hospital", ResourceKind.HOSPITAL, Coordinate(0, 0), {"scenario-label"}),
    ]
    graph = RescueGraph()
    graph.add_location("incident")
    for item in resources:
        graph.add_location(item.resource_id)
    graph.add_route("near-ambulance", "incident", 10)
    graph.add_route("far-ambulance", "incident", 20)
    graph.add_route("responder", "incident", 7)
    graph.add_route("incident", "slow-hospital", 100)
    graph.add_route("incident", "fast-hospital", 40)

    now = datetime.now(timezone.utc)
    info = {
        item.resource_id: ResourceInfo(
            ResourceStatus.AVAILABLE, ConfirmationStatus.SIMULATED, now,
            hospital_ready=True if item.kind == ResourceKind.HOSPITAL else None,
        )
        for item in resources
    }
    matching = CapabilityMatcher(graph).match(
        incident, resources, incident_node_id="incident",
        location_nodes={item.resource_id: item.resource_id for item in resources},
        resource_info=info, now=now,
    )
    optimizer = RescuePathOptimizer(graph, OptimizationConfig(
        dispatch_processing_seconds=5,
        scene_assessment_seconds=15,
        hospital_handover_seconds={"slow-hospital": 30, "fast-hospital": 2},
        additional_transfer_seconds={"slow-hospital": 1, "fast-hospital": 4},
    ))
    result = optimizer.optimize(
        matching,
        incident_node_id="incident",
        hospital_nodes={"slow-hospital": "slow-hospital", "fast-hospital": "fast-hospital"},
        incompatible_pairs=[("near-ambulance", "fast-hospital")],
    )
    if not result.feasible:
        print(f"No plan: {result.solver_status}; {'; '.join(result.warnings)}")
        return
    print(f"Selected {result.plan_id}: {result.objective_value:.0f} seconds ({result.solver_status})")
    print(" -> ".join(result.selected_pathway.selected_pathway))
    for line in result.explanation:
        print(f"- {line}")


if __name__ == "__main__":
    main()
