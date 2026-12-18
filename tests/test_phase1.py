"""Tests for Phase 1 data models and RescueGraph."""

import networkx as nx
import pytest

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph


def test_models_accept_synthetic_inputs() -> None:
    incident = Incident("i-1", Coordinate(0, 0), requirements={"tag-a"})
    resource = Resource("r-1", ResourceKind.AMBULANCE, Coordinate(1, 1))
    assert incident.requirements == frozenset({"tag-a"})
    assert resource.available


@pytest.mark.parametrize("latitude,longitude", [(91, 0), (0, 181), (float("nan"), 0)])
def test_coordinate_rejects_invalid_values(latitude: float, longitude: float) -> None:
    with pytest.raises(ValueError):
        Coordinate(latitude, longitude)


def test_incident_rejects_empty_identifier() -> None:
    with pytest.raises(ValueError):
        Incident(" ", Coordinate(0, 0))


def test_resource_rejects_nonpositive_capacity() -> None:
    with pytest.raises(ValueError):
        Resource("r-1", ResourceKind.HOSPITAL, Coordinate(0, 0), capacity=0)


def test_shortest_route_uses_travel_time() -> None:
    graph = RescueGraph()
    for node in ("a", "b", "c"):
        graph.add_location(node)
    graph.add_route("a", "b", 10, bidirectional=True)
    graph.add_route("b", "c", 10)
    graph.add_route("a", "c", 30)
    assert graph.shortest_route("a", "c").locations == ("a", "b", "c")
    assert graph.shortest_route("a", "c").travel_time_seconds == 20


def test_route_without_path_raises_networkx_error() -> None:
    graph = RescueGraph()
    graph.add_location("a")
    graph.add_location("b")
    with pytest.raises(nx.NetworkXNoPath):
        graph.shortest_route("a", "b")


def test_route_rejects_unknown_endpoints() -> None:
    graph = RescueGraph()
    with pytest.raises(ValueError):
        graph.add_route("missing", "also-missing", 10)
