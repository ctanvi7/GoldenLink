"""Capability matching and route-based feasibility filtering.

This module only generates feasible candidates. It does not assign resources
or optimize across incidents; that is reserved for a later phase.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import math
from types import MappingProxyType
from typing import Mapping

import networkx as nx

from .models import Incident, Resource, ResourceKind
from .rescue_graph import RescueGraph, Route


class ResourceStatus(str, Enum):
    """Operational status supplied by the resource registry."""

    AVAILABLE = "available"
    BUSY = "busy"
    OUT_OF_SERVICE = "out_of_service"
    UNKNOWN = "unknown"


class ConfirmationStatus(str, Enum):
    """Provenance of resource information, not a measure of clinical quality."""

    CONFIRMED = "confirmed"
    SIMULATED = "simulated"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ResourceInfo:
    """Optional live registry fields not represented by the Phase 1 model.

    Timestamps must be timezone-aware. Hospital readiness is required for a
    hospital to be considered feasible.
    """

    status: ResourceStatus | None = None
    confirmation: ConfirmationStatus = ConfirmationStatus.UNKNOWN
    observed_at: datetime | None = None
    hospital_ready: bool | None = None

    def __post_init__(self) -> None:
        if self.status is not None and not isinstance(self.status, ResourceStatus):
            raise ValueError("status must be ResourceStatus or None")
        if not isinstance(self.confirmation, ConfirmationStatus):
            raise ValueError("confirmation must be ConfirmationStatus")
        if self.observed_at is not None:
            if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
                raise ValueError("observed_at must be timezone-aware")
        if self.hospital_ready is not None and not isinstance(self.hospital_ready, bool):
            raise ValueError("hospital_ready must be a boolean or None")


@dataclass(frozen=True, slots=True)
class MatchingPolicy:
    """Configurable non-clinical hard constraints for candidate filtering."""

    max_travel_time_seconds: Mapping[ResourceKind, float] = field(default_factory=dict)
    minimum_ambulance_capacity: int = 1
    max_data_age: timedelta | None = None
    allow_simulated_information: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.minimum_ambulance_capacity, bool) or not isinstance(
            self.minimum_ambulance_capacity, int
        ) or self.minimum_ambulance_capacity < 1:
            raise ValueError("minimum_ambulance_capacity must be a positive integer")
        if self.max_data_age is not None and (
            not isinstance(self.max_data_age, timedelta) or self.max_data_age.total_seconds() < 0
        ):
            raise ValueError("max_data_age must be a non-negative timedelta or None")
        limits: dict[ResourceKind, float] = {}
        for kind, limit in self.max_travel_time_seconds.items():
            if not isinstance(kind, ResourceKind):
                raise ValueError("travel time limit keys must be ResourceKind values")
            if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not math.isfinite(limit) or limit < 0:
                raise ValueError("travel time limits must be finite and non-negative")
            limits[kind] = float(limit)
        object.__setattr__(self, "max_travel_time_seconds", MappingProxyType(limits))
        if not isinstance(self.allow_simulated_information, bool):
            raise ValueError("allow_simulated_information must be a boolean")


@dataclass(frozen=True, slots=True)
class CapabilityMatch:
    """Capabilities matched against incident-provided labels."""

    matched: frozenset[str]
    missing: frozenset[str]


@dataclass(frozen=True, slots=True)
class FeasibleCandidate:
    """A resource that passed every configured hard constraint."""

    resource: Resource
    travel_time_seconds: float
    route: tuple[str, ...]
    capability_match: CapabilityMatch
    information_status: ConfirmationStatus


@dataclass(frozen=True, slots=True)
class RejectedCandidate:
    """A resource rejected with all applicable machine-readable reasons."""

    resource_id: str
    kind: ResourceKind
    reasons: tuple[str, ...]
    capability_match: CapabilityMatch
    travel_time_seconds: float | None
    information_status: ConfirmationStatus


@dataclass(frozen=True, slots=True)
class MatchingWarning:
    """A non-fatal data quality or provenance warning."""

    resource_id: str
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class MatchingResult:
    """Feasible candidates, rejections, warnings, and incident identifier."""

    incident_id: str
    ambulances: tuple[FeasibleCandidate, ...]
    responders: tuple[FeasibleCandidate, ...]
    hospitals: tuple[FeasibleCandidate, ...]
    rejected: tuple[RejectedCandidate, ...]
    warnings: tuple[MatchingWarning, ...]

    @property
    def has_feasible_candidates(self) -> bool:
        """Whether at least one candidate of any kind passed filtering."""
        return bool(self.ambulances or self.responders or self.hospitals)


class CapabilityMatcher:
    """Filter resources by availability, labels, data quality, and reachability."""

    def __init__(
        self,
        graph: RescueGraph,
        *,
        policy: MatchingPolicy | None = None,
    ) -> None:
        """Create a matcher backed by a Phase 1 road graph."""
        if not isinstance(graph, RescueGraph):
            raise ValueError("graph must be a RescueGraph")
        self._graph = graph
        self._policy = policy or MatchingPolicy()

    def match(
        self,
        incident: Incident,
        resources: list[Resource] | tuple[Resource, ...],
        *,
        incident_node_id: str,
        location_nodes: Mapping[str, str],
        resource_info: Mapping[str, ResourceInfo] | None = None,
        now: datetime | None = None,
    ) -> MatchingResult:
        """Return candidate and rejection details for one incident.

        ``location_nodes`` maps each resource ID to its current graph node.
        Ambulances/responders route to the incident; hospitals route from the
        incident. The information map supplies status, freshness and provenance.
        """
        if not isinstance(incident, Incident):
            raise ValueError("incident must be an Incident")
        if not isinstance(incident_node_id, str) or incident_node_id not in self._graph.location_ids:
            raise ValueError("incident_node_id must identify a location in the graph")
        if not isinstance(resources, (list, tuple)) or any(not isinstance(r, Resource) for r in resources):
            raise ValueError("resources must be a list or tuple of Resource values")
        ids = [resource.resource_id for resource in resources]
        if len(ids) != len(set(ids)):
            raise ValueError("resource IDs must be unique in one matching request")
        if not isinstance(location_nodes, Mapping) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in location_nodes.items()
        ):
            raise ValueError("location_nodes must map resource IDs to graph node IDs")
        info = resource_info or {}
        if not isinstance(info, Mapping) or any(
            not isinstance(key, str) or not isinstance(value, ResourceInfo)
            for key, value in info.items()
        ):
            raise ValueError("resource_info must map resource IDs to ResourceInfo values")
        timestamp = now or datetime.now(timezone.utc)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("now must be timezone-aware")

        feasible: dict[ResourceKind, list[FeasibleCandidate]] = {kind: [] for kind in ResourceKind}
        rejected: list[RejectedCandidate] = []
        warnings: list[MatchingWarning] = []
        for resource in resources:
            resource_info_item = info.get(resource.resource_id, ResourceInfo())
            reasons: list[str] = []
            matched = resource.capabilities & incident.requirements
            missing = incident.requirements - resource.capabilities
            capability_match = CapabilityMatch(frozenset(matched), frozenset(missing))
            travel_time: float | None = None
            route: Route | None = None

            if not resource.available:
                reasons.append("resource_unavailable")
            if resource_info_item.status == ResourceStatus.UNKNOWN:
                reasons.append("resource_status_unknown")
                warnings.append(MatchingWarning(resource.resource_id, "resource_status_unknown", "Operational status is unknown."))
            elif resource_info_item.status is not None and resource_info_item.status != ResourceStatus.AVAILABLE:
                reasons.append("resource_not_available")

            if missing:
                reasons.append("missing_required_capability")

            if resource_info_item.confirmation == ConfirmationStatus.UNKNOWN:
                reasons.append("confirmation_unknown")
                warnings.append(MatchingWarning(resource.resource_id, "confirmation_unknown", "Resource information is not confirmed or explicitly simulated."))
            elif (
                resource_info_item.confirmation == ConfirmationStatus.SIMULATED
                and not self._policy.allow_simulated_information
            ):
                reasons.append("simulated_information_not_allowed")

            if self._policy.max_data_age is not None:
                if resource_info_item.observed_at is None:
                    reasons.append("resource_information_missing")
                    warnings.append(MatchingWarning(resource.resource_id, "resource_information_missing", "No observation timestamp is available."))
                elif timestamp - resource_info_item.observed_at > self._policy.max_data_age:
                    reasons.append("resource_information_stale")
                    warnings.append(MatchingWarning(resource.resource_id, "resource_information_stale", "Resource observation exceeds the configured freshness limit."))

            if resource.kind == ResourceKind.AMBULANCE and resource.capacity < self._policy.minimum_ambulance_capacity:
                reasons.append("ambulance_capacity_insufficient")
            if resource.kind == ResourceKind.HOSPITAL:
                if resource_info_item.hospital_ready is None:
                    reasons.append("hospital_readiness_unknown")
                    warnings.append(MatchingWarning(resource.resource_id, "hospital_readiness_unknown", "Hospital readiness was not supplied."))
                elif not resource_info_item.hospital_ready:
                    reasons.append("hospital_not_ready")

            node_id = location_nodes.get(resource.resource_id)
            if node_id is None or node_id not in self._graph.location_ids:
                reasons.append("resource_location_unknown")
                warnings.append(MatchingWarning(resource.resource_id, "resource_location_unknown", "No valid graph location is available for this resource."))
            else:
                try:
                    if resource.kind == ResourceKind.HOSPITAL:
                        route = self._graph.shortest_route(incident_node_id, node_id)
                    else:
                        route = self._graph.shortest_route(node_id, incident_node_id)
                    travel_time = route.travel_time_seconds
                except nx.NetworkXNoPath:
                    reasons.append("route_unreachable")
                limit = self._policy.max_travel_time_seconds.get(resource.kind)
                if travel_time is not None and limit is not None and travel_time > limit:
                    reasons.append("maximum_travel_time_exceeded")

            if reasons:
                rejected.append(
                    RejectedCandidate(
                        resource.resource_id,
                        resource.kind,
                        tuple(dict.fromkeys(reasons)),
                        capability_match,
                        travel_time,
                        resource_info_item.confirmation,
                    )
                )
            else:
                assert route is not None and travel_time is not None
                feasible[resource.kind].append(
                    FeasibleCandidate(resource, travel_time, route.locations, capability_match, resource_info_item.confirmation)
                )

        return MatchingResult(
            incident.incident_id,
            tuple(feasible[ResourceKind.AMBULANCE]),
            tuple(feasible[ResourceKind.RESPONDER]),
            tuple(feasible[ResourceKind.HOSPITAL]),
            tuple(rejected),
            tuple(warnings),
        )
