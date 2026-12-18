"""Minimal synthetic example for Phase 1 models and RescueGraph."""

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph


def main() -> None:
    incident = Incident("incident-1", Coordinate(13.0827, 80.2707), requirements={"scenario-tag"})
    ambulance = Resource(
        "ambulance-1", ResourceKind.AMBULANCE, Coordinate(13.0878, 80.2785),
        capabilities={"scenario-tag"},
    )

    graph = RescueGraph()
    graph.add_location("station", ambulance.location)
    graph.add_location("junction")
    graph.add_location("incident", incident.location)
    graph.add_route("station", "junction", 180)
    graph.add_route("junction", "incident", 240)

    route = graph.shortest_route("station", "incident")
    print(f"{ambulance.resource_id} -> {incident.incident_id}: {route.locations}")
    print(f"Modeled travel time: {route.travel_time_seconds:.0f} seconds")


if __name__ == "__main__":
    main()
