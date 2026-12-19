"""Simulation event handling, assignment health checks, and global recovery."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import Enum
import math
from types import MappingProxyType
from typing import Mapping, Sequence

from networkx import NetworkXNoPath, NodeNotFound

from .capability_matching import (
    CapabilityMatcher,
    ConfirmationStatus,
    MatchingResult,
    MatchingPolicy,
    ResourceInfo,
    ResourceStatus,
)
from .models import Coordinate, Incident, Resource, ResourceKind
from .multi_incident_optimizer import CommittedAssignment, MultiIncidentOptimizer, MultiIncidentResult
from .rescue_graph import RescueGraph
from .rescue_optimizer import OptimizationConfig, PathwayPlan
from .uncertainty import ObjectivePolicy, TimeInterval


class DispatchEventType(str, Enum):
    """Supported synthetic operational events."""

    RESOURCE_AVAILABILITY_CHANGED = "resource_availability_changed"
    RESOURCE_STATUS_CHANGED = "resource_status_changed"
    RESOURCE_CONFIRMATION_CHANGED = "resource_confirmation_changed"
    RESOURCE_LOCATION_CHANGED = "resource_location_changed"
    INCIDENT_REQUIREMENTS_CHANGED = "incident_requirements_changed"
    INCIDENT_PRIORITY_CHANGED = "incident_priority_changed"
    HOSPITAL_CAPACITY_CHANGED = "hospital_capacity_changed"
    ROAD_EDGE_BLOCKED = "road_edge_blocked"
    ROAD_EDGE_TRAVEL_TIME_CHANGED = "road_edge_travel_time_changed"


class RecoveryPolicy(str, Enum):
    """Scope used when a dispatch state event requires a new allocation."""

    STRICT = "strict"
    REPLAN_AFFECTED = "replan_affected"
    GLOBAL_REPLAN = "global_replan"


@dataclass(frozen=True, slots=True)
class DispatchEvent:
    """A timestamped event with typed values interpreted by its event type."""

    event_id: str
    event_type: str
    occurred_at: datetime
    entity_id: str
    values: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("event_id", "event_type", "entity_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(self.occurred_at, datetime) or self.occurred_at.tzinfo is None:
            raise ValueError("occurred_at must be a timezone-aware datetime")
        if not isinstance(self.values, Mapping):
            raise ValueError("values must be a mapping")
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))


@dataclass(frozen=True, slots=True)
class DispatchState:
    """Immutable simulation snapshot consumed and returned by the manager."""

    incidents: tuple[Incident, ...]
    resources: tuple[Resource, ...]
    graph: RescueGraph
    incident_nodes: Mapping[str, str]
    resource_nodes: Mapping[str, str]
    hospital_nodes: Mapping[str, str]
    resource_info: Mapping[str, ResourceInfo]
    allocation: MultiIncidentResult | None = None
    incident_weights: Mapping[str, float] = field(default_factory=dict)
    required_incident_ids: tuple[str, ...] | None = None
    hospital_capacities: Mapping[str, int] = field(default_factory=dict)
    resource_pair_incompatibilities: Mapping[str, tuple[tuple[str, str], ...]] = field(default_factory=dict)
    pathway_configs: Mapping[str, OptimizationConfig] = field(default_factory=dict)
    pathway_uncertainty: Mapping[str, Mapping[str, Mapping[str, TimeInterval]]] = field(default_factory=dict)
    uncertainty_enabled: bool = False
    objective_policy: ObjectivePolicy = ObjectivePolicy.NOMINAL
    risk_weight: float = 0.0
    simulation_time: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.incidents, tuple) or any(not isinstance(x, Incident) for x in self.incidents):
            raise ValueError("incidents must be a tuple of Incident values")
        if not isinstance(self.resources, tuple) or any(not isinstance(x, Resource) for x in self.resources):
            raise ValueError("resources must be a tuple of Resource values")
        if len({x.incident_id for x in self.incidents}) != len(self.incidents):
            raise ValueError("incident IDs must be unique")
        if len({x.resource_id for x in self.resources}) != len(self.resources):
            raise ValueError("resource IDs must be unique")
        if not isinstance(self.graph, RescueGraph):
            raise ValueError("graph must be a RescueGraph")
        for name in ("incident_nodes", "resource_nodes", "hospital_nodes", "resource_info",
                     "incident_weights", "hospital_capacities", "resource_pair_incompatibilities",
                     "pathway_configs", "pathway_uncertainty"):
            value = getattr(self, name)
            if not isinstance(value, Mapping):
                raise ValueError(f"{name} must be a mapping")
            object.__setattr__(self, name, MappingProxyType(dict(value)))
        incident_ids = {incident.incident_id for incident in self.incidents}
        resource_ids = {resource.resource_id for resource in self.resources}
        if not incident_ids <= set(self.incident_nodes):
            raise ValueError("incident_nodes must contain every incident")
        if not resource_ids <= set(self.resource_nodes):
            raise ValueError("resource_nodes must contain every resource")
        if any(not isinstance(item, ResourceInfo) for item in self.resource_info.values()):
            raise ValueError("resource_info values must be ResourceInfo instances")
        if self.allocation is not None and not isinstance(self.allocation, MultiIncidentResult):
            raise ValueError("allocation must be a MultiIncidentResult or None")
        if self.required_incident_ids is not None and not set(self.required_incident_ids) <= incident_ids:
            raise ValueError("required_incident_ids must be a subset of state incident IDs")
        if self.simulation_time is not None and (
            self.simulation_time.tzinfo is None or self.simulation_time.utcoffset() is None
        ):
            raise ValueError("simulation_time must be timezone-aware")
        if not isinstance(self.uncertainty_enabled, bool):
            raise ValueError("uncertainty_enabled must be a boolean")
        if not isinstance(self.objective_policy, ObjectivePolicy):
            raise ValueError("objective_policy must be an ObjectivePolicy")
        if isinstance(self.risk_weight, bool) or not isinstance(self.risk_weight, (int, float)) or not math.isfinite(self.risk_weight) or self.risk_weight < 0:
            raise ValueError("risk_weight must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class AssignmentIssue:
    """Machine-readable health issue associated with an existing assignment."""

    incident_id: str
    assignment_id: str
    resource_id: str | None
    category: str
    severity: str
    explanation: str
    replan_recommended: bool


@dataclass(frozen=True, slots=True)
class HealthCheckResult:
    """Assignment validation outcome plus refreshed Phase 2 matches."""

    issues: tuple[AssignmentIssue, ...]
    matching_results: Mapping[str, MatchingResult]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResourceChange:
    """One old-to-new resource assignment change for an incident."""

    incident_id: str
    resource_kind: ResourceKind
    previous_resource_id: str | None
    proposed_resource_id: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    """Event application, validation, global replan and simulated outcome."""

    event: DispatchEvent
    event_applied: bool
    validation_issues: tuple[AssignmentIssue, ...]
    affected_incidents: tuple[str, ...]
    previous_allocation: MultiIncidentResult | None
    proposed_allocation: MultiIncidentResult | None
    reassigned_resources: tuple[ResourceChange, ...]
    unchanged_assignments: tuple[str, ...]
    unassigned_incidents: tuple[str, ...]
    infeasibility_reasons: Mapping[str, tuple[str, ...]]
    recovery_policy: RecoveryPolicy
    solver_status: str
    uncertainty_policy: ObjectivePolicy | None
    warnings: tuple[str, ...]
    success: bool
    explanation: tuple[str, ...]
    resulting_state: DispatchState


class AssignmentHealthMonitor:
    """Check current resource, capability, route, capacity, and data health."""

    def __init__(self, *, max_data_age: timedelta | None = None) -> None:
        if max_data_age is not None and (
            not isinstance(max_data_age, timedelta) or max_data_age.total_seconds() < 0
        ):
            raise ValueError("max_data_age must be a non-negative timedelta or None")
        self._max_data_age = max_data_age

    def inspect(self, state: DispatchState, *, at: datetime) -> HealthCheckResult:
        """Regenerate Phase 2 matches and compare each selected assignment."""
        if not isinstance(state, DispatchState):
            raise ValueError("state must be a DispatchState")
        if not isinstance(at, datetime) or at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("at must be a timezone-aware datetime")
        matches: dict[str, MatchingResult] = {}
        warnings: list[str] = []
        for incident in state.incidents:
            matcher = CapabilityMatcher(
                state.graph,
                policy=MatchingPolicy(max_data_age=self._max_data_age),
            )
            matches[incident.incident_id] = matcher.match(
                incident,
                state.resources,
                incident_node_id=state.incident_nodes[incident.incident_id],
                location_nodes=state.resource_nodes,
                resource_info=state.resource_info,
                now=at,
            )
        issues: list[AssignmentIssue] = []
        allocation = state.allocation
        if allocation is None:
            return HealthCheckResult((), MappingProxyType(matches), ("no_current_allocation_to_inspect",))

        resource_by_id = {resource.resource_id: resource for resource in state.resources}
        incident_by_id = {incident.incident_id: incident for incident in state.incidents}
        use_count: dict[str, list[str]] = {}
        for incident_id, pathway in allocation.selected_pathways.items():
            if incident_id not in incident_by_id:
                issues.append(self._issue(incident_id, pathway, None, "incident_missing", "critical",
                                          "Assigned incident is absent from the current state."))
                continue
            current_match = matches[incident_id]
            for kind, candidate in self._pathway_resources(pathway):
                resource_id = candidate.resource.resource_id
                assignment_id = pathway.plan_id
                use_count.setdefault(resource_id, []).append(incident_id)
                resource = resource_by_id.get(resource_id)
                if resource is None:
                    issues.append(self._issue(incident_id, pathway, resource_id, "resource_missing", "critical",
                                              "Assigned resource is absent from the current registry."))
                    continue
                info = state.resource_info.get(resource_id, ResourceInfo())
                if not resource.available or info.status in (ResourceStatus.BUSY, ResourceStatus.OUT_OF_SERVICE):
                    issues.append(self._issue(incident_id, pathway, resource_id, "resource_unavailable", "critical",
                                              "Assigned resource is no longer available."))
                if info.status == ResourceStatus.UNKNOWN or info.confirmation == ConfirmationStatus.UNKNOWN:
                    issues.append(self._issue(incident_id, pathway, resource_id, "resource_unconfirmed", "high",
                                              "Assigned resource status or confirmation is unknown."))
                if self._max_data_age is not None:
                    if info.observed_at is None or at - info.observed_at > self._max_data_age:
                        issues.append(self._issue(incident_id, pathway, resource_id, "resource_data_stale", "high",
                                                  "Assigned resource observation is missing or older than the configured limit."))
                candidate_ids = {
                    item.resource.resource_id for item in getattr(current_match, {
                        ResourceKind.AMBULANCE: "ambulances",
                        ResourceKind.RESPONDER: "responders",
                        ResourceKind.HOSPITAL: "hospitals",
                    }[kind])
                }
                if resource_id not in candidate_ids:
                    rejection = next((item for item in current_match.rejected if item.resource_id == resource_id), None)
                    category = "capability_or_feasibility_mismatch"
                    explanation = (
                        ", ".join(rejection.reasons) if rejection else
                        "Assigned resource is not returned as feasible by the current matcher."
                    )
                    issues.append(self._issue(incident_id, pathway, resource_id, category, "critical", explanation))
                else:
                    candidates = getattr(current_match, {
                        ResourceKind.AMBULANCE: "ambulances",
                        ResourceKind.RESPONDER: "responders",
                        ResourceKind.HOSPITAL: "hospitals",
                    }[kind])
                    current_candidate = next(item for item in candidates if item.resource.resource_id == resource_id)
                    if not math.isclose(current_candidate.travel_time_seconds, candidate.travel_time_seconds,
                                        rel_tol=0, abs_tol=1e-9):
                        issues.append(self._issue(incident_id, pathway, resource_id, "resource_route_changed", "high",
                                                  "Current modeled arrival travel time differs from the assigned pathway."))

            # Compare old hospital leg with current graph travel time.
            hospital_id = pathway.hospital.resource.resource_id
            hospital_node = state.hospital_nodes.get(hospital_id)
            if hospital_node is None or hospital_node not in state.graph.location_ids:
                issues.append(self._issue(incident_id, pathway, hospital_id, "hospital_route_missing", "critical",
                                          "Assigned hospital has no valid current graph node."))
            else:
                try:
                    route = state.graph.shortest_route(state.incident_nodes[incident_id], hospital_node)
                    if not math.isclose(route.travel_time_seconds, pathway.transport_route_time, rel_tol=0, abs_tol=1e-9):
                        issues.append(self._issue(incident_id, pathway, hospital_id, "hospital_route_changed", "high",
                                                  "Current modeled transport time differs from the assigned pathway."))
                except (NetworkXNoPath, NodeNotFound):
                    issues.append(self._issue(incident_id, pathway, hospital_id, "hospital_route_unreachable", "critical",
                                              "Assigned hospital is unreachable in the current road graph."))

        for resource_id, incident_ids in use_count.items():
            resource = resource_by_id.get(resource_id)
            if resource is None or resource.kind != ResourceKind.HOSPITAL:
                continue
            capacity = state.hospital_capacities.get(resource_id, resource.capacity)
            if len(incident_ids) > capacity:
                for incident_id in incident_ids:
                    pathway = allocation.selected_pathways[incident_id]
                    issues.append(self._issue(incident_id, pathway, resource_id, "hospital_capacity_violation", "critical",
                                              f"Assigned use {len(incident_ids)} exceeds configured capacity {capacity}."))
        return HealthCheckResult(tuple(issues), MappingProxyType(matches), tuple(warnings))

    @staticmethod
    def _pathway_resources(pathway: PathwayPlan):
        yield ResourceKind.AMBULANCE, pathway.ambulance
        if pathway.responder is not None:
            yield ResourceKind.RESPONDER, pathway.responder
        yield ResourceKind.HOSPITAL, pathway.hospital

    @staticmethod
    def _issue(incident_id: str, pathway: PathwayPlan, resource_id: str | None,
               category: str, severity: str, explanation: str) -> AssignmentIssue:
        return AssignmentIssue(incident_id, pathway.plan_id, resource_id, category, severity, explanation, True)


class SelfHealingDispatchManager:
    """Apply simulation events, inspect health, and invoke Phase 4 recovery."""

    _REQUIRED_VALUES: Mapping[str, tuple[str, ...]] = {
        DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value: ("available",),
        DispatchEventType.RESOURCE_STATUS_CHANGED.value: ("status",),
        DispatchEventType.RESOURCE_CONFIRMATION_CHANGED.value: ("confirmation",),
        DispatchEventType.RESOURCE_LOCATION_CHANGED.value: ("node_id",),
        DispatchEventType.INCIDENT_REQUIREMENTS_CHANGED.value: ("requirements",),
        DispatchEventType.INCIDENT_PRIORITY_CHANGED.value: ("priority",),
        DispatchEventType.HOSPITAL_CAPACITY_CHANGED.value: ("capacity",),
        DispatchEventType.ROAD_EDGE_BLOCKED.value: ("origin", "destination"),
        DispatchEventType.ROAD_EDGE_TRAVEL_TIME_CHANGED.value: ("origin", "destination", "travel_time_seconds"),
    }

    def __init__(
        self,
        allocator: MultiIncidentOptimizer,
        *,
        recovery_policy: RecoveryPolicy = RecoveryPolicy.GLOBAL_REPLAN,
        max_data_age: timedelta | None = None,
        reassignment_penalty_seconds: float = 0.0,
        stability_enabled: bool = True,
    ) -> None:
        if not isinstance(allocator, MultiIncidentOptimizer):
            raise ValueError("allocator must be a MultiIncidentOptimizer")
        if not isinstance(recovery_policy, RecoveryPolicy):
            raise ValueError("recovery_policy must be a RecoveryPolicy")
        if isinstance(reassignment_penalty_seconds, bool) or not isinstance(reassignment_penalty_seconds, (int, float)) or not math.isfinite(reassignment_penalty_seconds) or reassignment_penalty_seconds < 0:
            raise ValueError("reassignment_penalty_seconds must be finite and non-negative")
        if not isinstance(stability_enabled, bool):
            raise ValueError("stability_enabled must be a boolean")
        self._allocator = allocator
        self._policy = recovery_policy
        self._monitor = AssignmentHealthMonitor(max_data_age=max_data_age)
        self._stability_penalty = float(reassignment_penalty_seconds) if stability_enabled else 0.0

    def recover(self, state: DispatchState, event: DispatchEvent) -> RecoveryReport:
        """Apply one event and return health findings and a proposed allocation."""
        if not isinstance(state, DispatchState) or not isinstance(event, DispatchEvent):
            raise ValueError("state and event must be DispatchState and DispatchEvent values")
        updated_state, event_applied, event_warnings = self._apply_event(state, event)
        validation = self._monitor.inspect(updated_state, at=event.occurred_at)
        issues = validation.issues
        affected = tuple(sorted({issue.incident_id for issue in issues if issue.replan_recommended}))
        warnings = list(event_warnings) + list(validation.warnings)
        previous = state.allocation

        if not event_applied:
            return self._report(event, False, issues, affected, previous, previous, self._policy,
                                warnings, False, ("Event was not applied; no dispatch state was silently changed.",), updated_state)

        if self._policy == RecoveryPolicy.STRICT and issues:
            return self._report(event, True, issues, affected, previous, previous, self._policy,
                                warnings, False,
                                ("Strict policy retained the previous allocation and rejected recovery because it contains invalid assignments.",),
                                updated_state)

        if not issues and previous is not None:
            return self._report(event, True, issues, (), previous, previous, self._policy,
                                warnings, True, ("The event was applied; all current assignments remain valid, so no replan was needed.",), updated_state)

        if previous is None:
            warnings.append("no_previous_allocation; recovery is an initial global allocation")
        commitments: list[CommittedAssignment] = []
        reference: dict[str, str] = {}
        if previous is not None:
            issue_ids = {issue.incident_id for issue in issues}
            for incident_id, pathway in previous.selected_pathways.items():
                reference[incident_id] = pathway.plan_id
                if self._policy == RecoveryPolicy.STRICT:
                    reassignable = False
                elif self._policy == RecoveryPolicy.GLOBAL_REPLAN:
                    reassignable = True
                else:
                    reassignable = incident_id in issue_ids
                commitments.append(CommittedAssignment(incident_id, pathway, reassignable))

        try:
            proposal = self._allocate(updated_state, validation.matching_results, commitments, reference)
        except Exception as error:
            warnings.append(f"recovery_optimizer_error:{type(error).__name__}:{error}")
            return self._report(event, True, issues, affected, previous, None, self._policy,
                                warnings, False, ("Recovery optimization raised an error; no revised allocation was proposed.",), updated_state)

        if proposal.solver_status not in ("OPTIMAL", "FEASIBLE"):
            warnings.append("global_recovery_infeasible_or_solver_unavailable")
            warnings.extend(proposal.warnings)
            warnings.extend(proposal.uncertainty_warnings)
            return self._report(event, True, issues, affected, previous, proposal, self._policy,
                                warnings, False, ("The updated state has no solver-confirmed global replacement allocation.",), updated_state)
        changes, unchanged = self._compare_allocations(previous, proposal, issues)
        warnings.extend(proposal.warnings)
        warnings.extend(proposal.uncertainty_warnings)
        updated_state = replace(updated_state, allocation=proposal)
        explanation = (
            f"{self._policy.value} recovery used the Phase 4 global allocator after refreshing Phase 2 candidates.",
            f"{len(changes)} incident assignments changed and {len(unchanged)} remained unchanged.",
            "All reported results are simulated state-processing outcomes; no real-time or production reliability is claimed.",
        )
        return self._report(event, True, issues, affected, previous, proposal, self._policy,
                            warnings, True, explanation, updated_state, changes, unchanged)

    def _allocate(
        self,
        state: DispatchState,
        matches: Mapping[str, MatchingResult],
        commitments: Sequence[CommittedAssignment],
        references: Mapping[str, str],
    ) -> MultiIncidentResult:
        allocator = self._allocator
        if getattr(allocator, "_graph", state.graph) is not state.graph:
            allocator = MultiIncidentOptimizer(
                state.graph,
                max_solver_time_seconds=getattr(allocator, "_max_solver_time_seconds", 10.0),
            )
        return allocator.optimize(
            state.incidents,
            matches,
            incident_nodes=state.incident_nodes,
            hospital_nodes=state.hospital_nodes,
            incident_weights=state.incident_weights,
            required_incident_ids=state.required_incident_ids,
            committed_assignments=commitments,
            hospital_capacities=state.hospital_capacities,
            resource_pair_incompatibilities=state.resource_pair_incompatibilities,
            pathway_configs=state.pathway_configs,
            uncertainty_enabled=state.uncertainty_enabled,
            objective_policy=state.objective_policy,
            risk_weight=state.risk_weight,
            pathway_uncertainty=state.pathway_uncertainty,
            stability_reference=references if self._stability_penalty else None,
            reassignment_penalty_seconds=self._stability_penalty,
        )

    def _apply_event(self, state: DispatchState, event: DispatchEvent) -> tuple[DispatchState, bool, list[str]]:
        if state.simulation_time is not None and event.occurred_at < state.simulation_time:
            return state, False, ["event_rejected:occurred_at_precedes_current_simulation_time"]
        required = self._REQUIRED_VALUES.get(event.event_type)
        if required is None:
            return state, False, [f"unsupported_event_type:{event.event_type}"]
        missing = [key for key in required if key not in event.values]
        if missing:
            return state, False, [f"malformed_event_missing_values:{','.join(missing)}"]
        warnings: list[str] = []
        try:
            if event.event_type.startswith("road_edge_"):
                graph = __import__("copy").deepcopy(state.graph)
                origin, destination = event.values["origin"], event.values["destination"]
                bidirectional = event.values.get("bidirectional", False)
                if not isinstance(origin, str) or not isinstance(destination, str) or not isinstance(bidirectional, bool):
                    raise ValueError("road event endpoints must be strings and bidirectional a boolean")
                if event.event_type == DispatchEventType.ROAD_EDGE_BLOCKED.value:
                    graph.remove_route(origin, destination, bidirectional=bidirectional)
                else:
                    graph.add_route(origin, destination, self._number(event.values["travel_time_seconds"], "travel_time_seconds"),
                                    bidirectional=bidirectional)
                return replace(state, graph=graph, simulation_time=event.occurred_at), True, warnings

            incidents = list(state.incidents)
            resources = list(state.resources)
            info = dict(state.resource_info)
            resource_nodes = dict(state.resource_nodes)
            hospital_caps = dict(state.hospital_capacities)
            if event.event_type in (DispatchEventType.INCIDENT_REQUIREMENTS_CHANGED.value,
                                    DispatchEventType.INCIDENT_PRIORITY_CHANGED.value):
                index = next((i for i, item in enumerate(incidents) if item.incident_id == event.entity_id), None)
                if index is None:
                    raise ValueError(f"unknown incident: {event.entity_id}")
                incident = incidents[index]
                if event.event_type == DispatchEventType.INCIDENT_REQUIREMENTS_CHANGED.value:
                    requirements = event.values["requirements"]
                    if not isinstance(requirements, (set, frozenset, tuple, list)) or any(
                        not isinstance(value, str) or not value.strip() for value in requirements
                    ):
                        raise ValueError("requirements must contain non-empty strings")
                    incidents[index] = replace(incident, requirements=frozenset(requirements))
                else:
                    priority = event.values["priority"]
                    if isinstance(priority, bool) or not isinstance(priority, int) or priority < 1:
                        raise ValueError("priority must be a positive integer")
                    incidents[index] = replace(incident, priority=priority)
                    warnings.append("incident_priority_updated; optimization weight remains caller-configured")
            else:
                index = next((i for i, item in enumerate(resources) if item.resource_id == event.entity_id), None)
                if index is None:
                    raise ValueError(f"unknown resource: {event.entity_id}")
                resource = resources[index]
                current_info = info.get(event.entity_id, ResourceInfo())
                if event.event_type == DispatchEventType.RESOURCE_AVAILABILITY_CHANGED.value:
                    available = event.values["available"]
                    if not isinstance(available, bool):
                        raise ValueError("available must be a boolean")
                    resources[index] = replace(resource, available=available)
                    info[event.entity_id] = replace(current_info, observed_at=event.occurred_at)
                elif event.event_type == DispatchEventType.RESOURCE_STATUS_CHANGED.value:
                    info[event.entity_id] = replace(
                        current_info,
                        status=self._enum_value(event.values["status"], ResourceStatus, "status"),
                        observed_at=event.occurred_at,
                    )
                elif event.event_type == DispatchEventType.RESOURCE_CONFIRMATION_CHANGED.value:
                    info[event.entity_id] = replace(
                        current_info,
                        confirmation=self._enum_value(event.values["confirmation"], ConfirmationStatus, "confirmation"),
                        observed_at=event.values.get("observed_at", event.occurred_at),
                    )
                elif event.event_type == DispatchEventType.RESOURCE_LOCATION_CHANGED.value:
                    node_id = event.values["node_id"]
                    if not isinstance(node_id, str) or node_id not in state.graph.location_ids:
                        raise ValueError("node_id must identify a location in the current graph")
                    coordinate = event.values.get("coordinate", resource.location)
                    if not isinstance(coordinate, Coordinate):
                        raise ValueError("coordinate must be a Coordinate")
                    resources[index] = replace(resource, location=coordinate)
                    resource_nodes[event.entity_id] = node_id
                elif event.event_type == DispatchEventType.HOSPITAL_CAPACITY_CHANGED.value:
                    if resource.kind != ResourceKind.HOSPITAL:
                        raise ValueError("capacity event target must be a hospital")
                    capacity = event.values["capacity"]
                    if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 0:
                        raise ValueError("capacity must be a non-negative integer")
                    # Dynamic capacity belongs to the scenario override; keep the
                    # immutable resource baseline consistent with prior commitments.
                    hospital_caps[event.entity_id] = capacity
                else:
                    return state, False, [f"unsupported_event_type:{event.event_type}"]
            return replace(
                state, incidents=tuple(incidents), resources=tuple(resources), resource_info=info,
                resource_nodes=resource_nodes, hospital_capacities=hospital_caps,
                simulation_time=event.occurred_at,
            ), True, warnings
        except (TypeError, ValueError, KeyError) as error:
            return state, False, [f"event_rejected:{error}"]

    @staticmethod
    def _number(value: object, name: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
        return float(value)

    @staticmethod
    def _enum_value(value: object, enum_type, name: str):
        try:
            return value if isinstance(value, enum_type) else enum_type(value)
        except (ValueError, TypeError) as error:
            raise ValueError(f"invalid {name}: {value}") from error

    def _report(self, event, applied, issues, affected, previous, proposal, policy, warnings,
                success, explanation, state, changes=(), unchanged=()):
        return RecoveryReport(
            event, applied, tuple(issues), tuple(affected), previous, proposal,
            tuple(changes), tuple(unchanged),
            tuple(proposal.unassigned_incidents) if proposal else (),
            proposal.infeasibility_reasons if proposal else MappingProxyType({}),
            policy, proposal.solver_status if proposal else (previous.solver_status if previous else "NOT_RUN"),
            state.objective_policy if state.uncertainty_enabled else None,
            tuple(warnings), bool(success), tuple(explanation), state,
        )

    @staticmethod
    def _compare_allocations(previous, proposal, issues):
        old = previous.selected_pathways if previous else {}
        new = proposal.selected_pathways if proposal else {}
        issue_categories: dict[str, list[str]] = {}
        for issue in issues:
            issue_categories.setdefault(issue.incident_id, []).append(issue.category)
        changes: list[ResourceChange] = []
        unchanged: list[str] = []
        for incident_id in sorted(set(old) | set(new)):
            before, after = old.get(incident_id), new.get(incident_id)
            if before is not None and after is not None and before.plan_id == after.plan_id:
                unchanged.append(incident_id)
                continue
            reason = ",".join(sorted(set(issue_categories.get(incident_id, [])))) or "global_objective_or_stability_preference"
            for kind, old_id, new_id in (
                (ResourceKind.AMBULANCE, before.ambulance.resource.resource_id if before else None,
                 after.ambulance.resource.resource_id if after else None),
                (ResourceKind.RESPONDER, before.responder.resource.resource_id if before and before.responder else None,
                 after.responder.resource.resource_id if after and after.responder else None),
                (ResourceKind.HOSPITAL, before.hospital.resource.resource_id if before else None,
                 after.hospital.resource.resource_id if after else None),
            ):
                if old_id != new_id:
                    changes.append(ResourceChange(incident_id, kind, old_id, new_id, reason))
        return tuple(changes), tuple(unchanged)
