"""Synthetic comparison of nominal and uncertainty-aware allocation policies."""

from datetime import datetime, timezone

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import (
    CapabilityMatcher,
    ConfirmationStatus,
    ResourceInfo,
    ResourceStatus,
)
from goldenlink_intelligence.multi_incident_optimizer import MultiIncidentOptimizer
from goldenlink_intelligence.rescue_optimizer import OptimizationConfig, RescuePathOptimizer
from goldenlink_intelligence.uncertainty import ObjectivePolicy, TimeInterval


def main() -> None:
    """Run identical synthetic candidates with three transparent objectives."""
    incident = Incident("synthetic-incident", Coordinate(0, 0), {"scenario-label"})
    resources = [
        Resource("fast-ambulance", ResourceKind.AMBULANCE, Coordinate(1, 0), {"scenario-label"}),
        Resource("robust-ambulance", ResourceKind.AMBULANCE, Coordinate(2, 0), {"scenario-label"}),
        Resource("responder", ResourceKind.RESPONDER, Coordinate(3, 0), {"scenario-label"}),
        Resource("hospital", ResourceKind.HOSPITAL, Coordinate(4, 0), {"scenario-label"}, capacity=1),
    ]
    graph = RescueGraph()
    graph.add_location("incident")
    graph.add_location("hospital-node")
    for resource in resources:
        graph.add_location(resource.resource_id)
    graph.add_route("fast-ambulance", "incident", 10)
    graph.add_route("robust-ambulance", "incident", 12)
    graph.add_route("responder", "incident", 5)
    graph.add_route("incident", "hospital-node", 20)
    now = datetime.now(timezone.utc)
    info = {
        resource.resource_id: ResourceInfo(
            ResourceStatus.AVAILABLE,
            ConfirmationStatus.SIMULATED,
            observed_at=now,
            hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
        ) for resource in resources
    }
    matching = CapabilityMatcher(graph).match(
        incident, resources, incident_node_id="incident",
        location_nodes={resource.resource_id: "hospital-node" if resource.kind == ResourceKind.HOSPITAL else resource.resource_id for resource in resources},
        resource_info=info, now=now,
    )
    config = OptimizationConfig(dispatch_processing_seconds=1, scene_assessment_seconds=2)
    generated = RescuePathOptimizer(graph, config).generate_pathway_candidates(
        matching, incident_node_id="incident", hospital_nodes={"hospital": "hospital-node"}
    )
    uncertainty = {incident.incident_id: {}}
    for pathway in generated.pathways:
        ambulance_id = pathway.ambulance.resource.resource_id
        interval = (
            TimeInterval(10, 5, 40, "synthetic-high-variability")
            if ambulance_id == "fast-ambulance"
            else TimeInterval(12, 10, 14, "synthetic-low-variability")
        )
        uncertainty[incident.incident_id][pathway.plan_id] = {
            "ambulance_travel": interval,
        }

    allocator = MultiIncidentOptimizer(graph)
    for policy, weight in (
        (ObjectivePolicy.NOMINAL, 0.0),
        (ObjectivePolicy.CONSERVATIVE, 0.0),
        (ObjectivePolicy.RISK_ADJUSTED, 0.5),
    ):
        result = allocator.optimize(
            [incident], {incident.incident_id: matching},
            incident_nodes={incident.incident_id: "incident"},
            hospital_nodes={"hospital": "hospital-node"},
            pathway_configs={incident.incident_id: config},
            uncertainty_enabled=True,
            objective_policy=policy,
            risk_weight=weight,
            pathway_uncertainty=uncertainty,
        )
        estimate = result.pathway_time_estimates[incident.incident_id]
        selected = result.selected_pathways[incident.incident_id]
        print(
            f"{policy.value:12} selected={selected.ambulance.resource.resource_id:17} "
            f"nominal={estimate.nominal:.0f}s interval=[{estimate.lower:.0f}, {estimate.upper:.0f}]s "
            f"objective={estimate.objective_cost:.0f}s"
        )
    print("All intervals above are illustrative synthetic inputs, not field statistics.")


if __name__ == "__main__":
    main()
