"""Global CP-SAT resource allocation across simultaneous incidents."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import time
from types import MappingProxyType
from typing import Mapping, Sequence

from ortools.sat.python import cp_model

from .capability_matching import ConfirmationStatus, MatchingResult
from .models import Incident, Resource, ResourceKind
from .rescue_graph import RescueGraph
from .rescue_optimizer import (
    OptimizationConfig,
    PathwayPlan,
    RescuePathOptimizer,
)
from .uncertainty import ObjectivePolicy, PathwayTimeEstimate, TimeInterval, estimate_pathway_time


@dataclass(frozen=True, slots=True)
class CommittedAssignment:
    """A previously selected pathway and whether the caller allows replacing it."""

    incident_id: str
    pathway: PathwayPlan
    eligible_for_reassignment: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.incident_id, str) or not self.incident_id.strip():
            raise ValueError("incident_id must be a non-empty string")
        if not isinstance(self.pathway, PathwayPlan):
            raise ValueError("pathway must be a Phase 3 PathwayPlan")
        if not isinstance(self.eligible_for_reassignment, bool):
            raise ValueError("eligible_for_reassignment must be a boolean")


@dataclass(frozen=True, slots=True)
class AssignmentConflict:
    """A resource over-allocation detected in an independent baseline."""

    resource_kind: ResourceKind
    resource_id: str
    incident_ids: tuple[str, ...]
    capacity: int
    excess_assignments: int


@dataclass(frozen=True, slots=True)
class ResourceUtilization:
    """Selected use count compared with configured resource capacity."""

    resource_kind: ResourceKind
    resource_id: str
    incident_ids: tuple[str, ...]
    used: int
    capacity: int


@dataclass(frozen=True, slots=True)
class IndependentBaseline:
    """Per-incident choices made without enforcing shared-resource limits."""

    selected_pathways: Mapping[str, PathwayPlan]
    objective_value: float
    unassigned_incidents: tuple[str, ...]
    conflicts: tuple[AssignmentConflict, ...]


@dataclass(frozen=True, slots=True)
class MultiIncidentResult:
    """Global allocation, utilization, baseline comparison, and explanation."""

    incident_ids: tuple[str, ...]
    selected_pathways: Mapping[str, PathwayPlan]
    ambulance_assignments: Mapping[str, tuple[str, ...]]
    responder_assignments: Mapping[str, tuple[str, ...]]
    hospital_assignments: Mapping[str, tuple[str, ...]]
    estimated_care_times: Mapping[str, float]
    total_objective_value: float | None
    solver_status: str
    unassigned_incidents: tuple[str, ...]
    infeasibility_reasons: Mapping[str, tuple[str, ...]]
    resource_utilization: tuple[ResourceUtilization, ...]
    assignment_conflicts: tuple[AssignmentConflict, ...]
    alternative_pathways: Mapping[str, tuple[PathwayPlan, ...]]
    simulation: bool
    escalation_required: bool
    explanation: tuple[str, ...]
    solver_runtime_ms: float
    independent_baseline: IndependentBaseline
    objective_policy: ObjectivePolicy = ObjectivePolicy.NOMINAL
    risk_weight: float = 0.0
    pathway_time_estimates: Mapping[str, PathwayTimeEstimate] = field(default_factory=dict)
    uncertainty_warnings: tuple[str, ...] = ()
    synthetic_uncertainty: bool = False
    warnings: tuple[str, ...] = ()


class MultiIncidentOptimizer:
    """Allocate shared resources globally across a set of incidents.

    Phase 3 generates each incident's candidate pathways. This module creates
    one binary decision variable per incident/pathway and adds shared-resource
    and hospital-capacity constraints. Candidate generation is O(sum A_i R_i
    H_i); the CP-SAT model has O(sum |P_i|) Boolean variables. The pathway
    cross-products suit small demonstrations, while the shared constraints are
    global and do not merge independent solutions after the fact.
    """

    def __init__(
        self,
        graph: RescueGraph,
        *,
        max_solver_time_seconds: float = 10.0,
    ) -> None:
        """Create an allocator backed by a shared Phase 1 road graph."""
        if not isinstance(graph, RescueGraph):
            raise ValueError("graph must be a RescueGraph")
        if isinstance(max_solver_time_seconds, bool) or not isinstance(
            max_solver_time_seconds, (int, float)
        ) or not math.isfinite(max_solver_time_seconds) or max_solver_time_seconds <= 0:
            raise ValueError("max_solver_time_seconds must be finite and positive")
        self._graph = graph
        self._max_solver_time_seconds = float(max_solver_time_seconds)

    def optimize(
        self,
        incidents: Sequence[Incident],
        matching_results: Mapping[str, MatchingResult],
        *,
        incident_nodes: Mapping[str, str],
        hospital_nodes: Mapping[str, str],
        incident_weights: Mapping[str, float] | None = None,
        required_incident_ids: Sequence[str] | None = None,
        committed_assignments: Sequence[CommittedAssignment] = (),
        hospital_capacities: Mapping[str, int] | None = None,
        resource_pair_incompatibilities: Mapping[str, Sequence[tuple[str, str]]] | None = None,
        pathway_configs: Mapping[str, OptimizationConfig] | None = None,
        uncertainty_enabled: bool = False,
        objective_policy: ObjectivePolicy = ObjectivePolicy.NOMINAL,
        risk_weight: float = 0.0,
        pathway_uncertainty: Mapping[str, Mapping[str, Mapping[str, TimeInterval]]] | None = None,
        stability_reference: Mapping[str, str] | None = None,
        reassignment_penalty_seconds: float = 0.0,
    ) -> MultiIncidentResult:
        """Build and solve one global assignment model.

        Unspecified incident weights default to 1.0. By default every supplied
        incident is required; callers can explicitly list a smaller required
        subset to permit other incidents to remain unassigned.
        """
        started = time.perf_counter()
        if not isinstance(uncertainty_enabled, bool):
            raise ValueError("uncertainty_enabled must be a boolean")
        if not isinstance(objective_policy, ObjectivePolicy):
            raise ValueError("objective_policy must be an ObjectivePolicy")
        if isinstance(risk_weight, bool) or not isinstance(risk_weight, (int, float)) or not math.isfinite(risk_weight) or risk_weight < 0:
            raise ValueError("risk_weight must be finite and non-negative")
        if isinstance(reassignment_penalty_seconds, bool) or not isinstance(reassignment_penalty_seconds, (int, float)) or not math.isfinite(reassignment_penalty_seconds) or reassignment_penalty_seconds < 0:
            raise ValueError("reassignment_penalty_seconds must be finite and non-negative")
        if not isinstance(pathway_uncertainty if pathway_uncertainty is not None else {}, Mapping):
            raise ValueError("pathway_uncertainty must map incident IDs to pathway interval mappings")
        uncertainty_input = {} if pathway_uncertainty is None else pathway_uncertainty
        incident_list = self._validate_incidents(incidents)
        incident_ids = tuple(item.incident_id for item in incident_list)
        id_set = set(incident_ids)
        matching = self._validate_mapping(matching_results, "matching_results")
        nodes = self._validate_mapping(incident_nodes, "incident_nodes")
        hospitals = self._validate_mapping(hospital_nodes, "hospital_nodes")
        for incident_id in incident_ids:
            if incident_id not in matching or not isinstance(matching[incident_id], MatchingResult):
                raise ValueError(f"a MatchingResult is required for incident {incident_id}")
            if matching[incident_id].incident_id != incident_id:
                raise ValueError(f"MatchingResult key does not match incident ID: {incident_id}")
            node = nodes.get(incident_id)
            if node is None or node not in self._graph.location_ids:
                raise ValueError(f"incident_nodes must map {incident_id} to a graph location")
        weights = self._validate_weights({} if incident_weights is None else incident_weights, id_set)
        if required_incident_ids is not None and (
            not isinstance(required_incident_ids, Sequence)
            or isinstance(required_incident_ids, (str, bytes))
        ):
            raise ValueError("required_incident_ids must be a sequence of incident IDs")
        required = set(incident_ids if required_incident_ids is None else required_incident_ids)
        if not required <= id_set:
            raise ValueError("required_incident_ids must be a subset of incident IDs")
        committed = self._validate_commitments(committed_assignments, id_set)
        required.update(
            incident_id for incident_id, assignment in committed.items()
            if not assignment.eligible_for_reassignment
        )
        capacities = self._validate_capacities({} if hospital_capacities is None else hospital_capacities)
        pair_rules = self._validate_pair_rules(
            {} if resource_pair_incompatibilities is None else resource_pair_incompatibilities, id_set
        )
        configs = self._validate_configs({} if pathway_configs is None else pathway_configs, id_set)
        references = {} if stability_reference is None else stability_reference
        if not isinstance(references, Mapping) or not set(references) <= id_set or any(
            not isinstance(plan_id, str) or not plan_id.strip() for plan_id in references.values()
        ):
            raise ValueError("stability_reference must map supplied incident IDs to plan IDs")
        if not set(uncertainty_input) <= id_set or any(
            not isinstance(path_map, Mapping)
            or any(not isinstance(plan_id, str) or not isinstance(components, Mapping)
                   or any(not isinstance(component, str) or not isinstance(interval, TimeInterval)
                          for component, interval in components.items())
                   for plan_id, components in path_map.items())
            for path_map in uncertainty_input.values()
        ):
            raise ValueError(
                "pathway_uncertainty must map incident IDs to plan IDs to component TimeIntervals"
            )

        candidate_map: dict[str, list[PathwayPlan]] = {}
        pathway_estimates: dict[str, dict[str, PathwayTimeEstimate]] = {}
        warnings: list[str] = []
        uncertainty_warnings: list[str] = []
        for incident in incident_list:
            incident_id = incident.incident_id
            generator = RescuePathOptimizer(self._graph, configs.get(incident_id, OptimizationConfig()))
            generated = generator.generate_pathway_candidates(
                matching[incident_id],
                incident_node_id=nodes[incident_id],
                hospital_nodes=hospitals,
                incompatible_pairs=pair_rules.get(incident_id, ()),
            )
            warnings.extend(f"{incident_id}:{warning}" for warning in generated.warnings)
            valid = [path for path in generated.pathways if self._path_is_available(path)]
            if len(valid) != len(generated.pathways):
                warnings.append(f"{incident_id}:unavailable_resource_candidate_excluded")
            candidate_map[incident_id] = valid

        # Preserve fixed commitments exactly. Reassignable commitments remain
        # available as a candidate alongside newly generated alternatives.
        for incident_id, assignment in committed.items():
            current = assignment.pathway
            options = candidate_map[incident_id]
            if not assignment.eligible_for_reassignment:
                if not self._path_is_available(current):
                    candidate_map[incident_id] = []
                    warnings.append(f"{incident_id}:fixed_commitment_uses_unavailable_resource")
                elif self._path_violates_pair_rules(current, pair_rules.get(incident_id, ())):
                    candidate_map[incident_id] = []
                    warnings.append(f"{incident_id}:fixed_commitment_violates_resource_pair_constraint")
                else:
                    candidate_map[incident_id] = [current]
                continue
            if current.plan_id not in {path.plan_id for path in options}:
                warnings.append(f"{incident_id}:eligible_commitment_must_match_current_feasible_candidates")

        for incident_id, plan_intervals in uncertainty_input.items():
            known_plans = {path.plan_id for path in candidate_map[incident_id]}
            unknown_plans = set(plan_intervals) - known_plans
            if unknown_plans:
                raise ValueError(
                    f"pathway_uncertainty references unknown or infeasible plan IDs for {incident_id}: "
                    f"{sorted(unknown_plans)}"
                )

        if uncertainty_enabled:
            for incident_id, paths in candidate_map.items():
                pathway_estimates[incident_id] = {}
                for path in paths:
                    estimate = estimate_pathway_time(
                        path,
                        component_intervals=uncertainty_input.get(incident_id, {}).get(path.plan_id, {}),
                        policy=objective_policy,
                        risk_weight=float(risk_weight),
                    )
                    pathway_estimates[incident_id][path.plan_id] = estimate
                missing = sorted({name for estimate in pathway_estimates[incident_id].values()
                                  for name in estimate.fallback_components})
                if missing:
                    uncertainty_warnings.append(
                        f"{incident_id}:deterministic_uncertainty_fallback:{','.join(missing)}"
                    )
                if any(estimate.synthetic_uncertainty for estimate in pathway_estimates[incident_id].values()):
                    warnings.append(f"{incident_id}:synthetic_uncertainty_inputs_used")

        alternatives = {
            incident_id: tuple(path for path in paths)
            for incident_id, paths in candidate_map.items()
        }
        cost_map = {
            incident_id: {
                path.plan_id: (pathway_estimates[incident_id][path.plan_id].objective_cost
                if uncertainty_enabled else path.objective_value
                ) + (float(reassignment_penalty_seconds)
                     if incident_id in references and path.plan_id != references[incident_id] else 0.0)
                for path in paths
            }
            for incident_id, paths in candidate_map.items()
        }
        baseline = self._independent_baseline(
            incident_ids, candidate_map, required, weights, committed, capacities, cost_map
        )
        warnings.extend(self._capacity_consistency_warnings(candidate_map, committed, capacities))

        without_candidates = [incident_id for incident_id in incident_ids
                              if incident_id in required and not candidate_map[incident_id]]
        if without_candidates:
            reasons = {
                incident_id: ("required_incident_has_no_feasible_pathway",)
                for incident_id in without_candidates
            }
            return self._empty_result(
                incident_ids, "INFEASIBLE", without_candidates, reasons, alternatives,
                baseline, tuple(warnings),
                ("At least one required incident has no feasible pathway; no partial global plan was reported.",),
                (time.perf_counter() - started) * 1000,
                objective_policy if uncertainty_enabled else ObjectivePolicy.NOMINAL,
                float(risk_weight) if uncertainty_enabled else 0.0,
                tuple(uncertainty_warnings),
            )

        try:
            model = cp_model.CpModel()
            variables: dict[tuple[str, int], cp_model.IntVar] = {}
            for incident_id in incident_ids:
                options = candidate_map[incident_id]
                selected = [model.NewBoolVar(f"x_{self._safe(incident_id)}_{index}")
                            for index in range(len(options))]
                variables.update({(incident_id, index): variable for index, variable in enumerate(selected)})
                if incident_id in required:
                    model.AddExactlyOne(selected)
                else:
                    model.AddAtMostOne(selected)

            objective_terms = []
            for incident_id, paths in candidate_map.items():
                for index, path in enumerate(paths):
                    # CP-SAT requires integer coefficients; seconds are scaled
                    # to microseconds and rounded to the nearest integer.
                    scaled_cost = round(weights[incident_id] * cost_map[incident_id][path.plan_id] * 1_000_000)
                    objective_terms.append(scaled_cost * variables[(incident_id, index)])
            model.Minimize(sum(objective_terms) if objective_terms else 0)

            usage: dict[tuple[ResourceKind, str], list[cp_model.IntVar]] = {}
            hospital_usage: dict[str, list[cp_model.IntVar]] = {}
            for incident_id, paths in candidate_map.items():
                for index, path in enumerate(paths):
                    variable = variables[(incident_id, index)]
                    for kind, resource in self._path_resources(path):
                        key = (kind, resource.resource_id)
                        if kind == ResourceKind.HOSPITAL:
                            hospital_usage.setdefault(resource.resource_id, []).append(variable)
                        else:
                            usage.setdefault(key, []).append(variable)
            for selected_vars in usage.values():
                model.AddAtMostOne(selected_vars)
            hospital_resources = self._hospital_resources(candidate_map, committed)
            for hospital_id, selected_vars in hospital_usage.items():
                resource_capacity = capacities.get(hospital_id, hospital_resources[hospital_id].capacity)
                model.Add(sum(selected_vars) <= resource_capacity)

            solver = self._new_solver()
            solver.parameters.max_time_in_seconds = self._max_solver_time_seconds
            solver.parameters.num_search_workers = 1
            solver.parameters.random_seed = 0
            status_code = solver.Solve(model)
        except Exception as error:
            warning_tuple = tuple(warnings + [f"solver_error:{type(error).__name__}:{error}"])
            return self._empty_result(
                incident_ids, "SOLVER_ERROR", incident_ids,
                {incident_id: ("global_solver_error",) for incident_id in incident_ids},
                alternatives, baseline, warning_tuple,
                ("CP-SAT failed while building or solving the global allocation; no plan was reported.",),
                (time.perf_counter() - started) * 1000,
                objective_policy if uncertainty_enabled else ObjectivePolicy.NOMINAL,
                float(risk_weight) if uncertainty_enabled else 0.0,
                tuple(uncertainty_warnings),
            )

        status = solver.StatusName(status_code)
        if status_code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            reasons = {incident_id: ("global_allocation_infeasible_or_no_incumbent",)
                       for incident_id in incident_ids if incident_id in required}
            return self._empty_result(
                incident_ids, status, tuple(incident_ids), reasons, alternatives,
                baseline, tuple(warnings),
                (f"CP-SAT returned {status}; no global assignment was reported.",),
                (time.perf_counter() - started) * 1000,
                objective_policy if uncertainty_enabled else ObjectivePolicy.NOMINAL,
                float(risk_weight) if uncertainty_enabled else 0.0,
                tuple(uncertainty_warnings),
            )

        selected_pathways: dict[str, PathwayPlan] = {}
        for incident_id, paths in candidate_map.items():
            for index, path in enumerate(paths):
                if solver.BooleanValue(variables[(incident_id, index)]):
                    selected_pathways[incident_id] = path
                    break
        unassigned = tuple(incident_id for incident_id in incident_ids if incident_id not in selected_pathways)
        reasons = {incident_id: ("not_selected_optional_incident",) for incident_id in unassigned}
        objective = sum(weights[incident_id] * cost_map[incident_id][path.plan_id]
                        for incident_id, path in selected_pathways.items())
        assignments = self._assignment_maps(selected_pathways)
        utilization = self._utilization(selected_pathways, capacities, committed)
        simulated = any(
            candidate.information_status == ConfirmationStatus.SIMULATED
            for path in selected_pathways.values()
            for candidate in (path.ambulance, path.responder, path.hospital)
            if candidate is not None
        )
        explanation = (
            f"CP-SAT selected {len(selected_pathways)} pathways jointly across {len(incident_ids)} incidents.",
            f"Weighted optimization objective: {objective:g} seconds under policy '{objective_policy.value if uncertainty_enabled else 'nominal deterministic'}'; displayed nominal care times remain separate.",
            f"Stability preference added {reassignment_penalty_seconds:g} seconds to each changed assignment with a supplied reference.",
            f"Risk weight: {float(risk_weight):g}; risk-adjusted cost uses nominal + weight × (upper − nominal)." if uncertainty_enabled and objective_policy == ObjectivePolicy.RISK_ADJUSTED else "",
            "Conservative cost minimizes the weighted upper bound of modeled pathway time." if uncertainty_enabled and objective_policy == ObjectivePolicy.CONSERVATIVE else "",
            "Ambulance and responder use is limited to one selected incident per resource; hospital assignments respect configured or Phase 1 capacity.",
            (
                f"Independent best-per-incident baseline costs {baseline.objective_value:g} weighted seconds and has {len(baseline.conflicts)} resource conflicts."
                if baseline.conflicts else
                f"Independent best-per-incident baseline costs {baseline.objective_value:g} weighted seconds and has no resource conflicts."
            ),
            "Alternative pathways are per-incident candidates; selecting one later may require rerunning the global allocation.",
        )
        selected_estimates = {
            incident_id: pathway_estimates[incident_id][path.plan_id]
            for incident_id, path in selected_pathways.items()
        } if uncertainty_enabled else {}
        return MultiIncidentResult(
            incident_ids,
            MappingProxyType(selected_pathways),
            assignments[ResourceKind.AMBULANCE],
            assignments[ResourceKind.RESPONDER],
            assignments[ResourceKind.HOSPITAL],
            MappingProxyType({key: path.estimated_time_to_appropriate_care
                              for key, path in selected_pathways.items()}),
            float(objective), status, unassigned, MappingProxyType(reasons), utilization,
            (), MappingProxyType({key: tuple(path for path in candidate_map[key]
                                             if key not in selected_pathways
                                             or path.plan_id != selected_pathways[key].plan_id)
                                  for key in incident_ids}),
            simulated, False, explanation, (time.perf_counter() - started) * 1000, baseline,
            objective_policy if uncertainty_enabled else ObjectivePolicy.NOMINAL,
            float(risk_weight) if uncertainty_enabled else 0.0,
            MappingProxyType(selected_estimates), tuple(uncertainty_warnings),
            any(estimate.synthetic_uncertainty for estimate in selected_estimates.values()),
            tuple(warnings),
        )

    def _new_solver(self) -> cp_model.CpSolver:
        """Create the CP-SAT solver; override in tests to model solver failure."""
        return cp_model.CpSolver()

    @staticmethod
    def _validate_incidents(incidents: Sequence[Incident]) -> tuple[Incident, ...]:
        if not isinstance(incidents, Sequence) or isinstance(incidents, (str, bytes)) or not incidents:
            raise ValueError("incidents must be a non-empty sequence of Incident values")
        if any(not isinstance(incident, Incident) for incident in incidents):
            raise ValueError("incidents must contain only Incident values")
        ids = [incident.incident_id for incident in incidents]
        if len(ids) != len(set(ids)):
            raise ValueError("incident IDs must be unique")
        return tuple(incidents)

    @staticmethod
    def _validate_mapping(value: Mapping, name: str) -> Mapping:
        if not isinstance(value, Mapping):
            raise ValueError(f"{name} must be a mapping")
        return value

    @staticmethod
    def _validate_weights(weights: Mapping[str, float], incident_ids: set[str]) -> dict[str, float]:
        if not isinstance(weights, Mapping) or not set(weights) <= incident_ids:
            raise ValueError("incident_weights keys must be supplied incident IDs")
        result = {incident_id: 1.0 for incident_id in incident_ids}
        for incident_id, weight in weights.items():
            if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight < 0:
                raise ValueError("incident weights must be finite and non-negative")
            result[incident_id] = float(weight)
        return result

    @staticmethod
    def _validate_commitments(
        commitments: Sequence[CommittedAssignment], incident_ids: set[str]
    ) -> dict[str, CommittedAssignment]:
        if not isinstance(commitments, Sequence):
            raise ValueError("committed_assignments must be a sequence")
        result: dict[str, CommittedAssignment] = {}
        for assignment in commitments:
            if not isinstance(assignment, CommittedAssignment):
                raise ValueError("committed_assignments must contain CommittedAssignment values")
            if assignment.incident_id not in incident_ids:
                raise ValueError("committed assignment references an unknown incident")
            if assignment.incident_id in result:
                raise ValueError("only one committed assignment may be supplied per incident")
            result[assignment.incident_id] = assignment
        return result

    @staticmethod
    def _validate_capacities(capacities: Mapping[str, int]) -> dict[str, int]:
        if not isinstance(capacities, Mapping):
            raise ValueError("hospital_capacities must be a mapping")
        result: dict[str, int] = {}
        for hospital_id, capacity in capacities.items():
            if not isinstance(hospital_id, str) or not hospital_id.strip():
                raise ValueError("hospital capacity keys must be non-empty IDs")
            if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 0:
                raise ValueError("hospital capacities must be non-negative integers")
            result[hospital_id] = capacity
        return result

    @staticmethod
    def _validate_pair_rules(
        rules: Mapping[str, Sequence[tuple[str, str]]], incident_ids: set[str]
    ) -> dict[str, tuple[tuple[str, str], ...]]:
        if not isinstance(rules, Mapping) or not set(rules) <= incident_ids:
            raise ValueError("resource_pair_incompatibilities must be keyed by supplied incident IDs")
        output: dict[str, tuple[tuple[str, str], ...]] = {}
        for incident_id, pairs in rules.items():
            if not isinstance(pairs, Sequence) or any(
                not isinstance(pair, tuple) or len(pair) != 2 or pair[0] == pair[1]
                or any(not isinstance(resource_id, str) or not resource_id.strip() for resource_id in pair)
                for pair in pairs
            ):
                raise ValueError("each incompatible resource pair must contain two distinct non-empty IDs")
            output[incident_id] = tuple(pairs)
        return output

    @staticmethod
    def _validate_configs(
        configs: Mapping[str, OptimizationConfig], incident_ids: set[str]
    ) -> dict[str, OptimizationConfig]:
        if not isinstance(configs, Mapping) or not set(configs) <= incident_ids:
            raise ValueError("pathway_configs keys must be supplied incident IDs")
        if any(not isinstance(config, OptimizationConfig) for config in configs.values()):
            raise ValueError("pathway_configs values must be OptimizationConfig values")
        return dict(configs)

    @staticmethod
    def _path_resources(pathway: PathwayPlan) -> tuple[tuple[ResourceKind, Resource], ...]:
        resources: list[tuple[ResourceKind, Resource]] = [
            (ResourceKind.AMBULANCE, pathway.ambulance.resource),
            (ResourceKind.HOSPITAL, pathway.hospital.resource),
        ]
        if pathway.responder is not None:
            resources.append((ResourceKind.RESPONDER, pathway.responder.resource))
        return tuple(resources)

    @classmethod
    def _path_is_available(cls, pathway: PathwayPlan) -> bool:
        return all(resource.available for _, resource in cls._path_resources(pathway))

    @classmethod
    def _path_violates_pair_rules(
        cls, pathway: PathwayPlan, pairs: Sequence[tuple[str, str]]
    ) -> bool:
        ids = {resource.resource_id for _, resource in cls._path_resources(pathway)}
        return any(first in ids and second in ids for first, second in pairs)

    @classmethod
    def _independent_baseline(
        cls,
        incident_ids: tuple[str, ...],
        candidate_map: Mapping[str, list[PathwayPlan]],
        required: set[str],
        weights: Mapping[str, float],
        committed: Mapping[str, CommittedAssignment],
        capacities: Mapping[str, int],
        costs: Mapping[str, Mapping[str, float]],
    ) -> IndependentBaseline:
        chosen: dict[str, PathwayPlan] = {}
        for incident_id in incident_ids:
            commitment = committed.get(incident_id)
            if commitment is not None and not commitment.eligible_for_reassignment:
                chosen[incident_id] = commitment.pathway
            elif candidate_map[incident_id]:
                chosen[incident_id] = min(
                    candidate_map[incident_id],
                    key=lambda pathway: (costs[incident_id][pathway.plan_id], pathway.plan_id),
                )
        unassigned = tuple(incident_id for incident_id in incident_ids
                           if incident_id in required and incident_id not in chosen)
        conflicts = cls._find_conflicts(chosen, capacities, committed)
        objective = sum(weights[incident_id] * costs[incident_id][path.plan_id]
                        for incident_id, path in chosen.items())
        return IndependentBaseline(MappingProxyType(chosen), float(objective), unassigned, conflicts)

    @classmethod
    def _find_conflicts(
        cls,
        selected: Mapping[str, PathwayPlan],
        capacities: Mapping[str, int],
        committed: Mapping[str, CommittedAssignment],
    ) -> tuple[AssignmentConflict, ...]:
        use: dict[tuple[ResourceKind, str], list[str]] = {}
        hospital_cap: dict[str, int] = {}
        for incident_id, pathway in selected.items():
            for kind, resource in cls._path_resources(pathway):
                use.setdefault((kind, resource.resource_id), []).append(incident_id)
                if kind == ResourceKind.HOSPITAL:
                    capacity = capacities.get(resource.resource_id, resource.capacity)
                    if resource.resource_id in hospital_cap and hospital_cap[resource.resource_id] != capacity:
                        capacity = min(capacity, hospital_cap[resource.resource_id])
                    hospital_cap[resource.resource_id] = capacity
        conflicts: list[AssignmentConflict] = []
        for (kind, resource_id), incident_list in use.items():
            capacity = hospital_cap[resource_id] if kind == ResourceKind.HOSPITAL else 1
            if len(incident_list) > capacity:
                conflicts.append(AssignmentConflict(
                    kind, resource_id, tuple(incident_list), capacity, len(incident_list) - capacity
                ))
        return tuple(conflicts)

    @classmethod
    def _assignment_maps(
        cls, selected: Mapping[str, PathwayPlan]
    ) -> dict[ResourceKind, Mapping[str, tuple[str, ...]]]:
        result: dict[ResourceKind, dict[str, list[str]]] = {
            kind: {} for kind in ResourceKind
        }
        for incident_id, pathway in selected.items():
            for kind, resource in cls._path_resources(pathway):
                result[kind].setdefault(resource.resource_id, []).append(incident_id)
        return {
            kind: MappingProxyType({resource_id: tuple(ids) for resource_id, ids in entries.items()})
            for kind, entries in result.items()
        }

    @classmethod
    def _utilization(
        cls,
        selected: Mapping[str, PathwayPlan],
        capacities: Mapping[str, int],
        committed: Mapping[str, CommittedAssignment],
    ) -> tuple[ResourceUtilization, ...]:
        maps = cls._assignment_maps(selected)
        resources: dict[tuple[ResourceKind, str], Resource] = {}
        for pathway in selected.values():
            for kind, resource in cls._path_resources(pathway):
                resources[(kind, resource.resource_id)] = resource
        values: list[ResourceUtilization] = []
        for (kind, resource_id), resource in sorted(
            resources.items(), key=lambda item: (item[0][0].value, item[0][1])
        ):
            ids = maps[kind][resource_id]
            cap = capacities.get(resource_id, resource.capacity) if kind == ResourceKind.HOSPITAL else 1
            values.append(ResourceUtilization(kind, resource_id, ids, len(ids), cap))
        return tuple(values)

    @classmethod
    def _hospital_resources(
        cls,
        candidate_map: Mapping[str, list[PathwayPlan]],
        committed: Mapping[str, CommittedAssignment],
    ) -> dict[str, Resource]:
        resources: dict[str, Resource] = {}
        all_paths = [path for paths in candidate_map.values() for path in paths]
        all_paths.extend(assignment.pathway for assignment in committed.values())
        for pathway in all_paths:
            resource = pathway.hospital.resource
            prior = resources.get(resource.resource_id)
            if prior is not None and prior.capacity != resource.capacity:
                raise ValueError(f"inconsistent Phase 1 capacity for hospital {resource.resource_id}")
            resources[resource.resource_id] = resource
        return resources

    @classmethod
    def _capacity_consistency_warnings(
        cls,
        candidate_map: Mapping[str, list[PathwayPlan]],
        committed: Mapping[str, CommittedAssignment],
        capacities: Mapping[str, int],
    ) -> list[str]:
        # Validate matching copies of the same hospital do not disagree on
        # their Phase 1 capacity; explicit per-hospital overrides take priority.
        cls._hospital_resources(candidate_map, committed)
        return [f"hospital_capacity_override:{hospital_id}={capacity}"
                for hospital_id, capacity in capacities.items()]

    @classmethod
    def _empty_result(
        cls,
        incident_ids: tuple[str, ...],
        status: str,
        unassigned: Sequence[str],
        reasons: Mapping[str, tuple[str, ...]],
        alternatives: Mapping[str, tuple[PathwayPlan, ...]],
        baseline: IndependentBaseline,
        warnings: tuple[str, ...],
        explanation: tuple[str, ...],
        runtime_ms: float,
        objective_policy: ObjectivePolicy = ObjectivePolicy.NOMINAL,
        risk_weight: float = 0.0,
        uncertainty_warnings: tuple[str, ...] = (),
    ) -> MultiIncidentResult:
        empty = MappingProxyType({})
        return MultiIncidentResult(
            incident_ids, empty, empty, empty, empty, empty, None, status,
            tuple(unassigned), MappingProxyType(dict(reasons)), (), (),
            MappingProxyType(dict(alternatives)), False, True, explanation, runtime_ms, baseline,
            objective_policy, risk_weight, MappingProxyType({}), uncertainty_warnings, False, warnings,
        )

    @staticmethod
    def _safe(value: str) -> str:
        return "".join(character if character.isalnum() else "_" for character in value)
