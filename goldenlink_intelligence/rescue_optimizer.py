"""CP-SAT selection of complete rescue pathways for a single incident.

Candidate generation remains the responsibility of ``CapabilityMatcher``.
This module joins already feasible candidates into complete pathways, uses the
road graph for hospital legs, and selects a minimum-time pathway with CP-SAT.
Pathway enumeration is O(A * R * H), intended for small single-incident
demonstrations; a later multi-incident phase should use a shared allocation
model rather than enumerating the cross product for every incident.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import time
from types import MappingProxyType
from typing import Mapping

import networkx as nx
from ortools.sat.python import cp_model

from .capability_matching import (
    ConfirmationStatus,
    FeasibleCandidate,
    MatchingResult,
)
from .models import Resource, ResourceKind
from .rescue_graph import RescueGraph


@dataclass(frozen=True, slots=True)
class OptimizationConfig:
    """Durations and solver controls for one-incident RescuePath optimization.

    All durations are seconds. Missing per-hospital handover and transfer
    delays default to zero, which is a configurable scenario assumption.
    """

    dispatch_processing_seconds: float = 0.0
    scene_assessment_seconds: float = 0.0
    hospital_handover_seconds: Mapping[str, float] = field(default_factory=dict)
    additional_transfer_seconds: Mapping[str, float] = field(default_factory=dict)
    default_hospital_handover_seconds: float = 0.0
    default_additional_transfer_seconds: float = 0.0
    responder_assistance_required: bool = True
    max_solver_time_seconds: float = 5.0
    max_alternatives: int = 3

    def __post_init__(self) -> None:
        for name in (
            "dispatch_processing_seconds",
            "scene_assessment_seconds",
            "default_hospital_handover_seconds",
            "default_additional_transfer_seconds",
            "max_solver_time_seconds",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number")
            if value < 0 or (name == "max_solver_time_seconds" and value == 0):
                raise ValueError(f"{name} must be {'positive' if name == 'max_solver_time_seconds' else 'non-negative'}")
        for name in ("hospital_handover_seconds", "additional_transfer_seconds"):
            values = getattr(self, name)
            if not isinstance(values, Mapping):
                raise ValueError(f"{name} must be a mapping from hospital ID to seconds")
            checked: dict[str, float] = {}
            for key, value in values.items():
                if not isinstance(key, str) or not key.strip():
                    raise ValueError(f"{name} keys must be non-empty hospital IDs")
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                    raise ValueError(f"{name} values must be finite and non-negative")
                checked[key] = float(value)
            object.__setattr__(self, name, MappingProxyType(checked))
        if not isinstance(self.responder_assistance_required, bool):
            raise ValueError("responder_assistance_required must be a boolean")
        if isinstance(self.max_alternatives, bool) or not isinstance(self.max_alternatives, int) or self.max_alternatives < 0:
            raise ValueError("max_alternatives must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class PathwayPlan:
    """A complete feasible pathway and its modeled duration components."""

    ambulance: FeasibleCandidate
    responder: FeasibleCandidate | None
    hospital: FeasibleCandidate
    estimated_dispatch_time: float
    estimated_first_assistance_time: float
    ambulance_route_time: float
    responder_route_time: float | None
    scene_completion_time: float
    transport_route_time: float
    hospital_handover_time: float
    additional_transfer_time: float
    estimated_time_to_appropriate_care: float
    objective_value: float
    selected_pathway: tuple[str, ...]

    @property
    def plan_id(self) -> str:
        """Return a stable ID derived from the selected resource identifiers."""
        responder_id = self.responder.resource.resource_id if self.responder else "none"
        return "plan-" + "-".join((
            self.ambulance.resource.resource_id,
            responder_id,
            self.hospital.resource.resource_id,
        ))


@dataclass(frozen=True, slots=True)
class PathwayCandidateSet:
    """Complete feasible pathways generated before optimization."""

    incident_id: str
    pathways: tuple[PathwayPlan, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OptimizationResult:
    """Solver status, chosen pathway, alternatives, and generated rationale."""

    incident_id: str
    plan_id: str | None
    solver_status: str
    selected_ambulance: Resource | None
    selected_responder: Resource | None
    selected_hospital: Resource | None
    estimated_dispatch_time: float | None
    estimated_first_assistance_time: float | None
    estimated_time_to_appropriate_care: float | None
    ambulance_route_time: float | None
    transport_route_time: float | None
    objective_value: float | None
    feasible: bool
    selected_pathway: PathwayPlan | None
    alternative_pathways: tuple[PathwayPlan, ...]
    warnings: tuple[str, ...]
    explanation: tuple[str, ...]
    solver_runtime_ms: float


class RescuePathOptimizer:
    """Optimize a single incident's full pathway using OR-Tools CP-SAT."""

    def __init__(
        self,
        graph: RescueGraph,
        config: OptimizationConfig | None = None,
    ) -> None:
        """Create an optimizer using the supplied Phase 1 route graph."""
        if not isinstance(graph, RescueGraph):
            raise ValueError("graph must be a RescueGraph")
        self._graph = graph
        self._config = config or OptimizationConfig()

    def optimize(
        self,
        matching_result: MatchingResult,
        *,
        incident_node_id: str,
        hospital_nodes: Mapping[str, str],
        incompatible_pairs: tuple[tuple[str, str], ...] | list[tuple[str, str]] = (),
    ) -> OptimizationResult:
        """Select a minimum-time complete pathway from Phase 2 candidates.

        ``incompatible_pairs`` encodes externally supplied operational pairing
        restrictions. Phase 2 has no cross-resource compatibility field, so no
        such pair restrictions are inferred here.

        Responder assistance, when required, must also be present before scene
        work is complete. Thus scene completion is dispatch plus the later of
        ambulance/responder arrival plus scene duration. When no responder is
        required, the scene begins at ambulance arrival.
        """
        started = time.perf_counter()
        generated = self.generate_pathway_candidates(
            matching_result,
            incident_node_id=incident_node_id,
            hospital_nodes=hospital_nodes,
            incompatible_pairs=incompatible_pairs,
        )
        warnings = list(generated.warnings)
        pathways = list(generated.pathways)

        if not pathways:
            runtime = (time.perf_counter() - started) * 1000
            status = "INFEASIBLE"
            explanation = (
                "No complete pathway satisfies the available Phase 2 candidates, resource uniqueness, and modeled hospital routes.",
                "Hospital travel times were taken from RescueGraph; no missing route time was estimated or imputed.",
            )
            return self._empty_result(matching_result.incident_id, status, tuple(warnings), explanation, runtime)

        try:
            model = cp_model.CpModel()
            choices = [model.NewBoolVar(f"pathway_{index}") for index in range(len(pathways))]
            model.AddExactlyOne(choices)
            # Integer microseconds preserve sub-second differences from route data.
            model.Minimize(sum(
                round(path.objective_value * 1_000_000) * var
                for path, var in zip(pathways, choices)
            ))

            solver = self._new_solver()
            solver.parameters.max_time_in_seconds = float(self._config.max_solver_time_seconds)
            solver.parameters.num_search_workers = 1
            solver.parameters.random_seed = 0
            status_code = solver.Solve(model)
        except Exception as error:
            runtime = (time.perf_counter() - started) * 1000
            warnings.append(f"solver_error:{type(error).__name__}:{error}")
            return self._empty_result(
                matching_result.incident_id,
                "SOLVER_ERROR",
                tuple(warnings),
                ("CP-SAT failed while building or solving the pathway selection model; no plan was reported.",),
                runtime,
            )
        status = solver.StatusName(status_code)
        if status_code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            runtime = (time.perf_counter() - started) * 1000
            explanations = (
                f"CP-SAT returned {status}; no incumbent pathway is available.",
                "No plan was reported as feasible because the solver did not return a solution.",
            )
            return self._empty_result(matching_result.incident_id, status, tuple(warnings), explanations, runtime)

        selected_index = next(index for index, variable in enumerate(choices) if solver.BooleanValue(variable))
        selected = pathways[selected_index]
        alternatives = tuple(
            path for index, path in sorted(
                enumerate(pathways), key=lambda item: (item[1].objective_value, item[1].plan_id)
            ) if index != selected_index
        )[: self._config.max_alternatives]
        explanation = self._explain(selected, pathways, alternatives)
        runtime = (time.perf_counter() - started) * 1000
        return OptimizationResult(
            incident_id=matching_result.incident_id,
            plan_id=selected.plan_id,
            solver_status=status,
            selected_ambulance=selected.ambulance.resource,
            selected_responder=selected.responder.resource if selected.responder else None,
            selected_hospital=selected.hospital.resource,
            estimated_dispatch_time=selected.estimated_dispatch_time,
            estimated_first_assistance_time=selected.estimated_first_assistance_time,
            estimated_time_to_appropriate_care=selected.estimated_time_to_appropriate_care,
            ambulance_route_time=selected.ambulance_route_time,
            transport_route_time=selected.transport_route_time,
            objective_value=selected.objective_value,
            feasible=True,
            selected_pathway=selected,
            alternative_pathways=alternatives,
            warnings=tuple(warnings),
            explanation=explanation,
            solver_runtime_ms=runtime,
        )

    def generate_pathway_candidates(
        self,
        matching_result: MatchingResult,
        *,
        incident_node_id: str,
        hospital_nodes: Mapping[str, str],
        incompatible_pairs: tuple[tuple[str, str], ...] | list[tuple[str, str]] = (),
    ) -> PathwayCandidateSet:
        """Generate reusable complete pathways without running a solver.

        This backward-compatible interface lets global optimizers share Phase
        3's route checks, compatibility filtering, and cost calculation.
        """
        if not isinstance(matching_result, MatchingResult):
            raise ValueError("matching_result must be a MatchingResult")
        if not isinstance(incident_node_id, str) or incident_node_id not in self._graph.location_ids:
            raise ValueError("incident_node_id must identify a location in the graph")
        if not isinstance(hospital_nodes, Mapping) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in hospital_nodes.items()
        ):
            raise ValueError("hospital_nodes must map hospital resource IDs to graph node IDs")
        if not isinstance(incompatible_pairs, (tuple, list)) or any(
            not isinstance(pair, tuple) or len(pair) != 2
            or any(not isinstance(resource_id, str) or not resource_id.strip() for resource_id in pair)
            or pair[0] == pair[1]
            for pair in incompatible_pairs
        ):
            raise ValueError("incompatible_pairs must contain pairs of distinct resource IDs")
        incompatible = {frozenset(pair) for pair in incompatible_pairs}
        warnings: list[str] = []
        ambulances = self._valid_candidates(matching_result.ambulances, ResourceKind.AMBULANCE, warnings)
        responders = self._valid_candidates(matching_result.responders, ResourceKind.RESPONDER, warnings)
        hospitals = self._valid_candidates(matching_result.hospitals, ResourceKind.HOSPITAL, warnings)

        reachable_hospitals: list[tuple[FeasibleCandidate, float, tuple[str, ...]]] = []
        for candidate in hospitals:
            hospital_id = candidate.resource.resource_id
            node_id = hospital_nodes.get(hospital_id)
            if node_id is None or node_id not in self._graph.location_ids:
                warnings.append(f"hospital {hospital_id}: hospital_route_node_missing")
                continue
            try:
                route = self._graph.shortest_route(incident_node_id, node_id)
            except nx.NetworkXNoPath:
                warnings.append(f"hospital {hospital_id}: hospital_route_unreachable")
                continue
            reachable_hospitals.append((candidate, route.travel_time_seconds, route.locations))

        if not ambulances:
            warnings.append("no_feasible_ambulance_candidates")
        if self._config.responder_assistance_required and not responders:
            warnings.append("required_responder_candidates_missing")
        if not reachable_hospitals:
            warnings.append("no_hospital_with_a_modeled_transport_route")

        responder_options: tuple[FeasibleCandidate | None, ...] = (
            tuple(responders) if self._config.responder_assistance_required else (None,)
        )
        pathways: list[PathwayPlan] = []
        for ambulance in ambulances:
            for responder in responder_options:
                for hospital, transport_time, hospital_route in reachable_hospitals:
                    ids = [ambulance.resource.resource_id, hospital.resource.resource_id]
                    if responder is not None:
                        ids.append(responder.resource.resource_id)
                    if len(ids) != len(set(ids)):
                        continue
                    paired_ids = [(ambulance.resource.resource_id, hospital.resource.resource_id)]
                    if responder is not None:
                        paired_ids.extend((
                            (ambulance.resource.resource_id, responder.resource.resource_id),
                            (responder.resource.resource_id, hospital.resource.resource_id),
                        ))
                    if any(frozenset(pair) in incompatible for pair in paired_ids):
                        continue
                    pathways.append(self._make_pathway(ambulance, responder, hospital, transport_time, hospital_route))
        return PathwayCandidateSet(matching_result.incident_id, tuple(pathways), tuple(warnings))

    def _new_solver(self) -> cp_model.CpSolver:
        """Create CP-SAT solver; kept as a seam for deterministic failure tests."""
        return cp_model.CpSolver()

    @staticmethod
    def _valid_candidates(
        candidates: tuple[FeasibleCandidate, ...],
        expected_kind: ResourceKind,
        warnings: list[str],
    ) -> list[FeasibleCandidate]:
        """Defensively validate Phase 2 candidates before building pathways."""
        valid: list[FeasibleCandidate] = []
        for candidate in candidates:
            resource = candidate.resource
            reason: str | None = None
            if resource.kind != expected_kind:
                reason = "resource_kind_mismatch"
            elif candidate.capability_match.missing:
                reason = "required_capabilities_missing"
            elif candidate.information_status == ConfirmationStatus.UNKNOWN:
                reason = "confirmation_unknown"
            elif (
                isinstance(candidate.travel_time_seconds, bool)
                or not isinstance(candidate.travel_time_seconds, (int, float))
                or not math.isfinite(candidate.travel_time_seconds)
                or candidate.travel_time_seconds < 0
            ):
                reason = "candidate_route_time_missing_or_invalid"
            if reason:
                warnings.append(f"resource {resource.resource_id}: candidate_excluded:{reason}")
            else:
                valid.append(candidate)
        return valid

    def _make_pathway(
        self,
        ambulance: FeasibleCandidate,
        responder: FeasibleCandidate | None,
        hospital: FeasibleCandidate,
        transport_time: float,
        hospital_route: tuple[str, ...],
    ) -> PathwayPlan:
        """Compute configured pathway components in seconds."""
        dispatch = float(self._config.dispatch_processing_seconds)
        ambulance_time = float(ambulance.travel_time_seconds)
        responder_time = float(responder.travel_time_seconds) if responder else None
        first_arrival = min(ambulance_time, responder_time) if responder_time is not None else ambulance_time
        scene_arrival = max(ambulance_time, responder_time) if responder_time is not None else ambulance_time
        first_assistance = dispatch + first_arrival
        scene_completion = dispatch + scene_arrival + float(self._config.scene_assessment_seconds)
        hospital_id = hospital.resource.resource_id
        handover = float(self._config.hospital_handover_seconds.get(
            hospital_id, self._config.default_hospital_handover_seconds
        ))
        transfer = float(self._config.additional_transfer_seconds.get(
            hospital_id, self._config.default_additional_transfer_seconds
        ))
        total = scene_completion + transport_time + handover + transfer
        pathway = (
            *ambulance.route,
            *hospital_route[1:],
        )
        return PathwayPlan(
            ambulance,
            responder,
            hospital,
            dispatch,
            first_assistance,
            ambulance_time,
            responder_time,
            scene_completion,
            float(transport_time),
            handover,
            transfer,
            total,
            total,
            tuple(pathway),
        )

    @staticmethod
    def _explain(
        selected: PathwayPlan,
        all_pathways: list[PathwayPlan],
        alternatives: tuple[PathwayPlan, ...],
    ) -> tuple[str, ...]:
        """Build concise deterministic rationale from candidate and solver data."""
        responder_id = selected.responder.resource.resource_id if selected.responder else "not required"
        ambulance_id = selected.ambulance.resource.resource_id
        hospital_id = selected.hospital.resource.resource_id
        pieces = (
            f"Ambulance {ambulance_id} is a Phase 2 feasible candidate with all incident capability labels matched and a modeled incident route of {selected.ambulance_route_time:g} seconds.",
            (
                f"Responder {responder_id} is a Phase 2 feasible candidate with all incident capability labels matched;"
                f" its modeled arrival leg is {selected.responder_route_time:g} seconds."
                if selected.responder else "Responder assistance was not required by the configuration."
            ),
            f"Hospital {hospital_id} is a Phase 2 feasible candidate and has a directed modeled transport route of {selected.transport_route_time:g} seconds.",
            (
                f"Time calculation: dispatch {selected.estimated_dispatch_time:g} + scene completion {selected.scene_completion_time - selected.estimated_dispatch_time:g} + transport {selected.transport_route_time:g} + handover {selected.hospital_handover_time:g} + additional transfer {selected.additional_transfer_time:g} = {selected.objective_value:g} seconds."
            ),
            f"CP-SAT selected the minimum-cost pathway among {len(all_pathways)} valid complete combinations.",
        )
        if alternatives:
            next_best = min(alternatives, key=lambda path: path.objective_value)
            delta = next_best.objective_value - selected.objective_value
            pieces += (
                f"The next best returned alternative costs {next_best.objective_value:g} seconds, {delta:g} seconds more.",
            )
        else:
            pieces += ("No other complete pathway was available as an alternative.",)
        pieces += (
            "Assumption: the scene duration starts after the later of ambulance and required responder arrival; unspecified handover and transfer delays use their configured defaults.",
        )
        return pieces

    @staticmethod
    def _empty_result(
        incident_id: str,
        status: str,
        warnings: tuple[str, ...],
        explanation: tuple[str, ...],
        runtime_ms: float,
    ) -> OptimizationResult:
        """Create a consistent result when no solution is available."""
        return OptimizationResult(
            incident_id, None, status, None, None, None, None, None, None, None,
            None, None, False, None, (), warnings, explanation, runtime_ms
        )
