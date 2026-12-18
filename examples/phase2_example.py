"""Synthetic capability matching example; labels are scenario supplied."""

from datetime import datetime, timezone

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import (
    CapabilityMatcher,
    ConfirmationStatus,
    ResourceInfo,
    ResourceStatus,
)


def main() -> None:
    incident = Incident("scenario-incident", Coordinate(0, 0), requirements={"scenario-label-a"})
    ambulance = Resource(
        "scenario-ambulance", ResourceKind.AMBULANCE, Coordinate(0, 1),
        capabilities={"scenario-label-a"}, capacity=2,
    )
    graph = RescueGraph()
    graph.add_location("incident")
    graph.add_location("ambulance")
    graph.add_route("ambulance", "incident", 240)
    matcher = CapabilityMatcher(graph)
    result = matcher.match(
        incident,
        [ambulance],
        incident_node_id="incident",
        location_nodes={ambulance.resource_id: "ambulance"},
        resource_info={ambulance.resource_id: ResourceInfo(
            status=ResourceStatus.AVAILABLE,
            confirmation=ConfirmationStatus.SIMULATED,
            observed_at=datetime.now(timezone.utc),
        )},
    )
    for candidate in result.ambulances:
        print(f"{candidate.resource.resource_id}: {candidate.travel_time_seconds:.0f}s, {candidate.information_status.value}")
    for rejected in result.rejected:
        print(f"{rejected.resource_id}: {', '.join(rejected.reasons)}")


if __name__ == "__main__":
    main()
