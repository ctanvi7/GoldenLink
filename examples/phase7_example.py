"""Calculate regional metrics before and after a synthetic resource failure."""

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
from goldenlink_intelligence.rescue_equity import RegionDefinition, RescueEquityAnalyzer
from goldenlink_intelligence.self_healing_dispatch import (
    DispatchEvent,
    DispatchEventType,
    DispatchState,
    RecoveryPolicy,
    SelfHealingDispatchManager,
)


def main() -> None:
    """Run a small synthetic global allocation and recovery analysis."""
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    incidents = (
        Incident("incident-a", Coordinate(0, 0), {"scenario-label"}),
        Incident("incident-b", Coordinate(1, 1), {"scenario-label"}),
    )
    resources = (
        Resource("ambulance-a1", ResourceKind.AMBULANCE, Coordinate(0, 1), {"scenario-label"}),
        Resource("ambulance-a2", ResourceKind.AMBULANCE, Coordinate(0, 2), {"scenario-label"}),
        Resource("ambulance-b1", ResourceKind.AMBULANCE, Coordinate(1, 2), {"scenario-label"}),
        Resource("hospital", ResourceKind.HOSPITAL, Coordinate(2, 2), {"scenario-label"}, capacity=2),
    )
    graph = RescueGraph()
    graph.add_location("incident-a-node")
    graph.add_location("incident-b-node")
    graph.add_location("hospital-node")
    for resource in resources:
        graph.add_location(f"node-{resource.resource_id}")
    for resource_id, node_a, node_b in (
        ("ambulance-a1", 10, 10),
        ("ambulance-a2", 12, 20),
        ("ambulance-b1", 30, 15),
    ):
        graph.add_route(f"node-{resource_id}", "incident-a-node", node_a)
        graph.add_route(f"node-{resource_id}", "incident-b-node", node_b)
    graph.add_route("incident-a-node", "hospital-node", 20)
    graph.add_route("incident-b-node", "hospital-node", 25)

    incident_nodes = {"incident-a": "incident-a-node", "incident-b": "incident-b-node"}
    resource_nodes = {resource.resource_id: f"node-{resource.resource_id}" for resource in resources}
    hospital_nodes = {"hospital": "hospital-node"}
    resource_info = {
        resource.resource_id: ResourceInfo(
            ResourceStatus.AVAILABLE,
            ConfirmationStatus.SIMULATED,
            observed_at=now,
            hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
        ) for resource in resources
    }
    configs = {incident.incident_id: OptimizationConfig(responder_assistance_required=False)
               for incident in incidents}
    matches = {
        incident.incident_id: CapabilityMatcher(graph).match(
            incident, resources, incident_node_id=incident_nodes[incident.incident_id],
            location_nodes=resource_nodes, resource_info=resource_info, now=now,
        ) for incident in incidents
    }
    allocator = MultiIncidentOptimizer(graph)
    initial = allocator.optimize(
        incidents, matches, incident_nodes=incident_nodes, hospital_nodes=hospital_nodes,
        pathway_configs=configs,
    )
    state = DispatchState(
        incidents, resources, graph, incident_nodes, resource_nodes, hospital_nodes,
        resource_info, allocation=initial,
        hospital_capacities={"hospital": 2}, pathway_configs=configs, simulation_time=now,
    )
    manager = SelfHealingDispatchManager(allocator, recovery_policy=RecoveryPolicy.GLOBAL_REPLAN)
    first_ambulance = initial.selected_pathways["incident-a"].ambulance.resource.resource_id
    event = DispatchEvent(
        "synthetic-failure", DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value,
        now + timedelta(seconds=1), first_ambulance, {"available": False},
    )
    recovery = manager.recover(state, event)

    regions = (
        RegionDefinition("region-a", "Region A", population_weight=8, demand_weight=2,
                         service_target_seconds=45, group_label="synthetic-group-1"),
        RegionDefinition("region-b", "Region B", population_weight=3, demand_weight=1,
                         service_target_seconds=60, group_label="synthetic-group-2"),
        RegionDefinition("region-empty", "No incidents", population_weight=1, demand_weight=0),
    )
    incident_regions = {"incident-a": "region-a", "incident-b": "region-b"}
    resource_regions = {
        "ambulance-a1": "region-a", "ambulance-a2": "region-a",
        "ambulance-b1": "region-b", "hospital": "region-b",
    }
    analyzer = RescueEquityAnalyzer()
    before = analyzer.analyze(
        incidents, regions, incident_regions, initial,
        resources=resources, resource_regions=resource_regions,
        input_provenance="synthetic demonstration scenario",
    )
    after = analyzer.analyze(
        incidents, regions, incident_regions, recovery,
        resources=recovery.resulting_state.resources, resource_regions=resource_regions,
        input_provenance="synthetic scenario after simulated availability event",
    )

    print("Synthetic allocation and descriptive coverage analysis")
    for title, report in (("Before event", before), ("After recovery", after)):
        print(f"{title}: coverage={report.aggregate_metrics.overall_coverage_rate}, "
              f"coverage_gap={report.aggregate_metrics.coverage_gap}, "
              f"nominal_time_disparity_s={report.aggregate_metrics.nominal_time_disparity_seconds}")
        for region_id, metrics in report.regional_results.items():
            print(f"  {region_id}: incidents={metrics.incident_count}, assigned={metrics.assigned_incidents}, "
                  f"coverage={metrics.coverage_rate}, mean_pathway_s={metrics.mean_nominal_care_time_seconds}")
    print("Coverage and time measures describe separate trade-offs; no fairness or clinical conclusion is implied.")
    print("All region weights, targets, resources, and event data are illustrative synthetic inputs.")


if __name__ == "__main__":
    main()
