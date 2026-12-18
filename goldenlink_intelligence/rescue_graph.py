"""Road-network representation and deterministic travel-time routing."""

from __future__ import annotations

from dataclasses import dataclass
import math

import networkx as nx

from .models import Coordinate


@dataclass(frozen=True, slots=True)
class Route:
    """A shortest route and its total modeled travel time in seconds."""

    locations: tuple[str, ...]
    travel_time_seconds: float


class RescueGraph:
    """A directed graph whose route weights are travel times in seconds."""

    def __init__(self) -> None:
        """Create an empty road graph."""
        self._graph: nx.DiGraph = nx.DiGraph()

    @property
    def location_ids(self) -> tuple[str, ...]:
        """Return known location identifiers in insertion order."""
        return tuple(self._graph.nodes)

    def add_location(self, location_id: str, coordinate: Coordinate | None = None) -> None:
        """Add a unique location node, optionally with geographic coordinates."""
        if not isinstance(location_id, str) or not location_id.strip():
            raise ValueError("location_id must be a non-empty string")
        if coordinate is not None and not isinstance(coordinate, Coordinate):
            raise ValueError("coordinate must be a Coordinate or None")
        if location_id in self._graph:
            raise ValueError(f"location already exists: {location_id}")
        self._graph.add_node(location_id, coordinate=coordinate)

    def add_route(
        self,
        origin: str,
        destination: str,
        travel_time_seconds: float,
        *,
        bidirectional: bool = False,
    ) -> None:
        """Connect existing locations with a positive travel-time edge."""
        if origin not in self._graph or destination not in self._graph:
            raise ValueError("both route endpoints must be added locations")
        if not math.isfinite(travel_time_seconds) or travel_time_seconds <= 0:
            raise ValueError("travel_time_seconds must be finite and positive")
        if not isinstance(bidirectional, bool):
            raise ValueError("bidirectional must be a boolean")
        self._graph.add_edge(origin, destination, travel_time_seconds=float(travel_time_seconds))
        if bidirectional:
            self._graph.add_edge(destination, origin, travel_time_seconds=float(travel_time_seconds))

    def remove_route(self, origin: str, destination: str, *, bidirectional: bool = False) -> None:
        """Remove one modeled directed edge, optionally removing its reverse."""
        if origin not in self._graph or destination not in self._graph:
            raise ValueError("both route endpoints must be added locations")
        if not isinstance(bidirectional, bool):
            raise ValueError("bidirectional must be a boolean")
        if not self._graph.has_edge(origin, destination):
            raise ValueError(f"route does not exist: {origin} -> {destination}")
        self._graph.remove_edge(origin, destination)
        if bidirectional and self._graph.has_edge(destination, origin):
            self._graph.remove_edge(destination, origin)

    def shortest_route(self, origin: str, destination: str) -> Route:
        """Return the minimum-travel-time route; raise NetworkXNoPath if absent."""
        if origin not in self._graph or destination not in self._graph:
            raise ValueError("origin and destination must be known locations")
        path = nx.shortest_path(
            self._graph, origin, destination, weight="travel_time_seconds", method="dijkstra"
        )
        duration = nx.path_weight(self._graph, path, weight="travel_time_seconds") if len(path) > 1 else 0.0
        return Route(tuple(path), float(duration))
