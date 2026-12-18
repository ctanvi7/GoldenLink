"""Behavior tests for capability matching and feasibility filtering."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from goldenlink_intelligence import Coordinate, Incident, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.capability_matching import (
    CapabilityMatcher,
    ConfirmationStatus,
    MatchingPolicy,
    ResourceInfo,
    ResourceStatus,
)

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def setup_matcher(
    resources: list[Resource],
    *,
    policy: MatchingPolicy | None = None,
    reachable: set[str] | None = None,
) -> tuple[CapabilityMatcher, Incident, dict[str, str], dict[str, ResourceInfo]]:
    incident = Incident("incident-synthetic", Coordinate(0, 0), requirements={"label-a", "label-b"})
    graph = RescueGraph()
    graph.add_location("incident")
    locations: dict[str, str] = {}
    info: dict[str, ResourceInfo] = {}
    for index, resource in enumerate(resources):
        node = f"resource-{index}"
        locations[resource.resource_id] = node
        graph.add_location(node)
        if reachable is None or resource.resource_id in reachable:
            if resource.kind == ResourceKind.HOSPITAL:
                graph.add_route("incident", node, 60 + index)
            else:
                graph.add_route(node, "incident", 60 + index)
        info[resource.resource_id] = ResourceInfo(
            status=ResourceStatus.AVAILABLE,
            confirmation=ConfirmationStatus.CONFIRMED,
            observed_at=NOW,
            hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
        )
    return CapabilityMatcher(graph, policy=policy), incident, locations, info


def resource(resource_id: str, kind: ResourceKind, *, capabilities: set[str] | None = None,
             available: bool = True, capacity: int = 1) -> Resource:
    return Resource(resource_id, kind, Coordinate(0, 0), capabilities=capabilities or set(),
                    available=available, capacity=capacity)


def run(matcher: CapabilityMatcher, incident: Incident, items: list[Resource], locations: dict[str, str],
        info: dict[str, ResourceInfo], **kwargs):
    return matcher.match(incident, items, incident_node_id="incident", location_nodes=locations,
                         resource_info=info, now=NOW, **kwargs)


def test_fully_compatible_ambulance_is_feasible() -> None:
    ambulance = resource("a", ResourceKind.AMBULANCE, capabilities={"label-a", "label-b"}, capacity=2)
    matcher, incident, locations, info = setup_matcher([ambulance])
    result = run(matcher, incident, [ambulance], locations, info)
    assert [candidate.resource.resource_id for candidate in result.ambulances] == ["a"]
    assert result.ambulances[0].travel_time_seconds == 60
    assert result.ambulances[0].capability_match.missing == frozenset()


def test_ambulance_missing_capability_is_rejected_with_reason() -> None:
    ambulance = resource("a", ResourceKind.AMBULANCE, capabilities={"label-a"})
    matcher, incident, locations, info = setup_matcher([ambulance])
    result = run(matcher, incident, [ambulance], locations, info)
    assert "missing_required_capability" in result.rejected[0].reasons
    assert result.rejected[0].capability_match.missing == {"label-b"}


def test_unavailable_ambulance_is_rejected() -> None:
    ambulance = resource("a", ResourceKind.AMBULANCE, capabilities={"label-a", "label-b"}, available=False)
    matcher, incident, locations, info = setup_matcher([ambulance])
    result = run(matcher, incident, [ambulance], locations, info)
    assert "resource_unavailable" in result.rejected[0].reasons


def test_incompatible_responder_is_rejected() -> None:
    responder = resource("r", ResourceKind.RESPONDER, capabilities={"label-a"})
    matcher, incident, locations, info = setup_matcher([responder])
    result = run(matcher, incident, [responder], locations, info)
    assert "missing_required_capability" in result.rejected[0].reasons
    assert not result.responders


def test_hospital_missing_capability_is_rejected() -> None:
    hospital = resource("h", ResourceKind.HOSPITAL, capabilities={"label-a"})
    matcher, incident, locations, info = setup_matcher([hospital])
    result = run(matcher, incident, [hospital], locations, info)
    assert "missing_required_capability" in result.rejected[0].reasons


def test_hospital_unavailable_is_rejected() -> None:
    hospital = resource("h", ResourceKind.HOSPITAL, capabilities={"label-a", "label-b"}, available=False)
    matcher, incident, locations, info = setup_matcher([hospital])
    result = run(matcher, incident, [hospital], locations, info)
    assert "resource_unavailable" in result.rejected[0].reasons


def test_unknown_confirmation_is_rejected_and_warned() -> None:
    ambulance = resource("a", ResourceKind.AMBULANCE, capabilities={"label-a", "label-b"})
    matcher, incident, locations, info = setup_matcher([ambulance])
    info["a"] = ResourceInfo(status=ResourceStatus.AVAILABLE, observed_at=NOW)
    result = run(matcher, incident, [ambulance], locations, info)
    assert "confirmation_unknown" in result.rejected[0].reasons
    assert any(warning.code == "confirmation_unknown" for warning in result.warnings)


def test_stale_resource_information_is_rejected_and_warned() -> None:
    ambulance = resource("a", ResourceKind.AMBULANCE, capabilities={"label-a", "label-b"})
    policy = MatchingPolicy(max_data_age=timedelta(minutes=5))
    matcher, incident, locations, info = setup_matcher([ambulance], policy=policy)
    info["a"] = ResourceInfo(ResourceStatus.AVAILABLE, ConfirmationStatus.CONFIRMED,
                             observed_at=NOW - timedelta(minutes=6))
    result = run(matcher, incident, [ambulance], locations, info)
    assert "resource_information_stale" in result.rejected[0].reasons
    assert any(warning.code == "resource_information_stale" for warning in result.warnings)


def test_unreachable_resource_is_rejected() -> None:
    ambulance = resource("a", ResourceKind.AMBULANCE, capabilities={"label-a", "label-b"})
    matcher, incident, locations, info = setup_matcher([ambulance], reachable=set())
    result = run(matcher, incident, [ambulance], locations, info)
    assert "route_unreachable" in result.rejected[0].reasons


def test_multiple_feasible_candidates_are_returned() -> None:
    a1 = resource("a1", ResourceKind.AMBULANCE, capabilities={"label-a", "label-b"})
    a2 = resource("a2", ResourceKind.AMBULANCE, capabilities={"label-a", "label-b"})
    matcher, incident, locations, info = setup_matcher([a1, a2])
    result = run(matcher, incident, [a1, a2], locations, info)
    assert {candidate.resource.resource_id for candidate in result.ambulances} == {"a1", "a2"}


def test_empty_candidate_set_is_explicit() -> None:
    matcher, incident, locations, info = setup_matcher([])
    result = run(matcher, incident, [], locations, info)
    assert not result.has_feasible_candidates
    assert result.ambulances == result.responders == result.hospitals == ()


def test_matching_does_not_mutate_phase1_models_or_inputs() -> None:
    ambulance = resource("a", ResourceKind.AMBULANCE, capabilities={"label-a", "label-b"})
    matcher, incident, locations, info = setup_matcher([ambulance])
    before = deepcopy((incident, ambulance, locations, info))
    run(matcher, incident, [ambulance], locations, info)
    assert (incident, ambulance, locations, info) == before


def test_hospital_readiness_and_route_are_required() -> None:
    hospital = resource("h", ResourceKind.HOSPITAL, capabilities={"label-a", "label-b"})
    matcher, incident, locations, info = setup_matcher([hospital])
    info["h"] = ResourceInfo(ResourceStatus.AVAILABLE, ConfirmationStatus.CONFIRMED,
                             observed_at=NOW, hospital_ready=False)
    result = run(matcher, incident, [hospital], locations, info)
    assert "hospital_not_ready" in result.rejected[0].reasons


def test_capacity_and_travel_limit_are_configurable() -> None:
    ambulance = resource("a", ResourceKind.AMBULANCE, capabilities={"label-a", "label-b"}, capacity=1)
    policy = MatchingPolicy(
        max_travel_time_seconds={ResourceKind.AMBULANCE: 30}, minimum_ambulance_capacity=2
    )
    matcher, incident, locations, info = setup_matcher([ambulance], policy=policy)
    result = run(matcher, incident, [ambulance], locations, info)
    assert "ambulance_capacity_insufficient" in result.rejected[0].reasons
    assert "maximum_travel_time_exceeded" in result.rejected[0].reasons
