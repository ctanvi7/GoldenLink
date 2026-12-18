"""Reproducible, constraint-aware benchmarking for synthetic GoldenLink cases.

Sequential baselines consume the same caller-supplied complete Phase 3 pathway
candidates, Phase 2 feasible match sets, and shared resource capacities. They
do not claim to optimize jointly. GoldenLink joint allocation is delegated to
the existing Phase 4 optimizer when one is supplied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
from statistics import mean, median, pstdev
import time
from types import MappingProxyType, SimpleNamespace
from typing import Any, Mapping, Sequence

from .capability_matching import ConfirmationStatus, MatchingResult
from .models import Incident, Resource, ResourceKind
from .rescue_equity import RegionDefinition, RescueEquityAnalyzer


class BenchmarkStrategy(str, Enum):
    """Built-in dispatch/allocation policies compared by the runner."""

    NEAREST_AVAILABLE_AMBULANCE = "nearest_available_ambulance"
    FCFS = "fcfs"
    PRIORITY_GREEDY = "priority_greedy"
    SHORTEST_FEASIBLE_GREEDY = "shortest_feasible_greedy"
    GOLDENLINK_JOINT = "goldenlink_joint"


@dataclass(frozen=True, slots=True)
class BenchmarkScenario:
    """One identical scenario and Phase 3 candidate set shared by all methods."""

    scenario_id: str
    incidents: tuple[Incident, ...]
    resources: tuple[Resource, ...]
    pathway_candidates: Mapping[str, tuple[object, ...]]
    matching_results: Mapping[str, MatchingResult]
    incident_nodes: Mapping[str, str] = field(default_factory=dict)
    hospital_nodes: Mapping[str, str] = field(default_factory=dict)
    incident_weights: Mapping[str, float] = field(default_factory=dict)
    required_incident_ids: tuple[str, ...] | None = None
    hospital_capacities: Mapping[str, int] = field(default_factory=dict)
    incompatible_pairs: Mapping[str, tuple[tuple[str, str], ...]] = field(default_factory=dict)
    pathway_configs: Mapping[str, object] = field(default_factory=dict)
    uncertainty_estimates: Mapping[str, object] = field(default_factory=dict)
    regions: tuple[RegionDefinition, ...] = ()
    incident_regions: Mapping[str, str] = field(default_factory=dict)
    resource_regions: Mapping[str, str] = field(default_factory=dict)
    seed: int | None = None
    provenance: str = "caller-supplied synthetic scenario"
    recovery_report: object | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.scenario_id, str) or not self.scenario_id.strip():
            raise ValueError("scenario_id must be a non-empty string")
        if not isinstance(self.incidents, tuple) or any(not isinstance(x, Incident) for x in self.incidents):
            raise ValueError("incidents must be a tuple of Incident values")
        if not self.incidents or len({x.incident_id for x in self.incidents}) != len(self.incidents):
            raise ValueError("scenario must contain uniquely identified incidents")
        if not isinstance(self.resources, tuple) or any(not isinstance(x, Resource) for x in self.resources):
            raise ValueError("resources must be a tuple of Resource values")
        if len({x.resource_id for x in self.resources}) != len(self.resources):
            raise ValueError("resource IDs must be unique")
        incident_ids = {item.incident_id for item in self.incidents}
        resource_ids = {item.resource_id for item in self.resources}
        for name in ("pathway_candidates", "matching_results", "incident_nodes", "hospital_nodes",
                     "incident_weights", "hospital_capacities", "incompatible_pairs", "pathway_configs",
                     "uncertainty_estimates", "incident_regions", "resource_regions"):
            value = getattr(self, name)
            if not isinstance(value, Mapping):
                raise ValueError(f"{name} must be a mapping")
            object.__setattr__(self, name, MappingProxyType(dict(value)))
        if not set(self.pathway_candidates) <= incident_ids:
            raise ValueError("pathway_candidates contains an unknown incident ID")
        if any(not isinstance(paths, tuple) for paths in self.pathway_candidates.values()):
            raise ValueError("pathway candidate collections must be tuples")
        if set(self.matching_results) != incident_ids or any(
            not isinstance(result, MatchingResult) or result.incident_id != incident_id
            for incident_id, result in self.matching_results.items()
        ):
            raise ValueError("matching_results must contain one Phase 2 result per incident, keyed by incident ID")
        if self.required_incident_ids is not None and (
            not isinstance(self.required_incident_ids, tuple)
            or len(set(self.required_incident_ids)) != len(self.required_incident_ids)
            or not set(self.required_incident_ids) <= incident_ids
        ):
            raise ValueError("required_incident_ids must be a unique tuple subset of scenario incidents")
        if not isinstance(self.regions, tuple) or any(not isinstance(region, RegionDefinition) for region in self.regions):
            raise ValueError("regions must be a tuple of RegionDefinition values")
        if self.seed is not None and (isinstance(self.seed, bool) or not isinstance(self.seed, int)):
            raise ValueError("seed must be an integer or None")
        if not isinstance(self.provenance, str) or not self.provenance.strip():
            raise ValueError("provenance must be a non-empty string")
        if not set(self.incident_regions) <= incident_ids or not set(self.resource_regions) <= resource_ids:
            raise ValueError("regional mappings contain unknown incident or resource IDs")


@dataclass(frozen=True, slots=True)
class ScenarioMethodResult:
    """One method's allocation and measured metrics on a scenario."""

    scenario_id: str
    strategy: str
    solver_status: str
    objective_value: float | None
    selected_pathways: Mapping[str, object]
    unassigned_incidents: tuple[str, ...]
    unassigned_reasons: Mapping[str, tuple[str, ...]]
    modeled_care_times_seconds: Mapping[str, float]
    mean_care_time_seconds: float | None
    median_care_time_seconds: float | None
    worst_care_time_seconds: float | None
    total_care_time_seconds: float
    assignment_rate: float
    complete_pathway_feasibility_rate: float
    resource_conflict_count: int
    ambulance_utilization: Mapping[str, int]
    responder_utilization: Mapping[str, int]
    hospital_utilization: Mapping[str, int]
    nominal_time_total_seconds: float
    upper_time_total_seconds: float | None
    algorithm_runtime_ms: float
    regional_metrics: Mapping[str, object]
    recovery_metrics: Mapping[str, Any] | None
    warnings: tuple[str, ...]
    provenance: str


@dataclass(frozen=True, slots=True)
class PairedComparison:
    """Same-scenario metric difference, defined as left method minus right."""

    scenario_id: str
    left_strategy: str
    right_strategy: str
    assigned_mean_time_difference_seconds: float | None
    assignment_rate_difference: float | None
    unassigned_count_difference: int


@dataclass(frozen=True, slots=True)
class MetricSummary:
    """Aggregate distribution over scenario results for one strategy."""

    scenario_count: int
    mean: float | None
    median: float | None
    population_standard_deviation: float | None
    percentile_90: float | None


@dataclass(frozen=True, slots=True)
class BenchmarkReport:
    """Per-scenario outcomes, paired comparisons, aggregate summaries, notes."""

    results: tuple[ScenarioMethodResult, ...]
    aggregate_summaries: Mapping[str, Mapping[str, MetricSummary]]
    paired_comparisons: tuple[PairedComparison, ...]
    assumptions: tuple[str, ...]
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible mapping without external serializers."""
        return _json_value(self)


class BenchmarkRunner:
    """Run deterministic sequential baselines and optional Phase 4 optimizer."""

    def __init__(self, goldenlink_optimizer: object | None = None) -> None:
        """Accept an existing Phase 4 optimizer instance, without duplicating it."""
        self._optimizer = goldenlink_optimizer

    def run(
        self,
        scenarios: Sequence[BenchmarkScenario],
        *,
        strategies: Sequence[BenchmarkStrategy] = (
            BenchmarkStrategy.NEAREST_AVAILABLE_AMBULANCE,
            BenchmarkStrategy.FCFS,
            BenchmarkStrategy.PRIORITY_GREEDY,
            BenchmarkStrategy.SHORTEST_FEASIBLE_GREEDY,
            BenchmarkStrategy.GOLDENLINK_JOINT,
        ),
        compare_pairs: Sequence[tuple[BenchmarkStrategy, BenchmarkStrategy]] | None = None,
    ) -> BenchmarkReport:
        """Run each method against each same scenario and summarize outcomes."""
        scenario_list = self._validate_scenarios(scenarios)
        strategy_list = self._validate_strategies(strategies)
        results: list[ScenarioMethodResult] = []
        warnings: list[str] = []
        for scenario in scenario_list:
            for strategy in strategy_list:
                if strategy == BenchmarkStrategy.GOLDENLINK_JOINT:
                    result = self._run_goldenlink(scenario)
                else:
                    result = self._run_baseline(scenario, strategy)
                results.append(result)
                warnings.extend(result.warnings)
        pairs = compare_pairs if compare_pairs is not None else self._default_pairs(strategy_list)
        paired = self._paired(results, pairs)
        summaries = self._summaries(results)
        assumptions = (
            "All sequential baselines consume the same caller-supplied Phase 3 complete pathway candidates and Phase 2 match results.",
            "FCFS processes supplied incident order and chooses the first feasible candidate in candidate tuple order.",
            "Priority greedy sorts by caller priority descending, breaking ties by supplied incident order.",
            "Nearest ambulance processes incidents in supplied order, then ranks complete candidates by ambulance route time and care time; this is not complete-pathway optimization.",
            "Shortest feasible greedy processes incidents in supplied order and selects the lowest nominal care-time candidate still available; sequential choices need not be globally optimal.",
            "GoldenLink joint results are delegated to the supplied Phase 4 optimizer; status and objective are retained as returned.",
            "Unassigned incidents are excluded from time averages and retained in assignment and feasibility metrics.",
            "All durations are modeled synthetic pathway times, not observed emergency response times or clinical outcomes.",
            "No statistical significance tests are performed; aggregate summaries are descriptive over paired scenarios.",
        )
        return BenchmarkReport(tuple(results), MappingProxyType(summaries), tuple(paired), assumptions,
                               tuple(dict.fromkeys(warnings)))

    def _run_baseline(self, scenario: BenchmarkScenario, strategy: BenchmarkStrategy) -> ScenarioMethodResult:
        start = time.perf_counter()
        resources = {resource.resource_id: resource for resource in scenario.resources}
        matching_members = self._matching_members(scenario)
        capacities = {resource.resource_id: resource.capacity for resource in scenario.resources
                      if resource.kind == ResourceKind.HOSPITAL}
        capacities.update(scenario.hospital_capacities)
        required = set(scenario.required_incident_ids or (item.incident_id for item in scenario.incidents))
        selected: dict[str, object] = {}
        reasons: dict[str, tuple[str, ...]] = {}
        used: dict[tuple[ResourceKind, str], set[str]] = {}
        remaining_hospital = dict(capacities)
        validation_warnings: list[str] = []

        incident_order = list(scenario.incidents)
        if strategy == BenchmarkStrategy.PRIORITY_GREEDY:
            incident_order.sort(key=lambda item: (-item.priority, scenario.incidents.index(item)))
        for incident in incident_order:
            incident_id = incident.incident_id
            candidates, exclusions = self._validated_candidates(scenario, incident_id, resources, matching_members)
            validation_warnings.extend(f"{incident_id}:{reason}" for reason in exclusions)
            candidates = [path for path in candidates if self._available(path, used, remaining_hospital)]
            if strategy == BenchmarkStrategy.NEAREST_AVAILABLE_AMBULANCE:
                candidates.sort(key=lambda path: (
                    self._number(getattr(getattr(path, "ambulance", None), "travel_time_seconds", None), math.inf),
                    self._care_time(path, math.inf), getattr(path, "plan_id", ""),
                ))
            elif strategy == BenchmarkStrategy.SHORTEST_FEASIBLE_GREEDY:
                candidates.sort(key=lambda path: (self._care_time(path, math.inf), getattr(path, "plan_id", "")))
            # FCFS and priority use the supplied phase-3 candidate order.
            chosen = candidates[0] if candidates else None
            if chosen is not None:
                selected[incident_id] = chosen
                self._reserve(chosen, incident_id, used, remaining_hospital)
            elif incident_id in required:
                reasons[incident_id] = self._unassigned_reasons(scenario, incident_id, exclusions)

        elapsed = (time.perf_counter() - start) * 1000
        return self._make_result(scenario, strategy.value, "HEURISTIC", selected, reasons,
                                 used, elapsed, validation_warnings)

    def _run_goldenlink(self, scenario: BenchmarkScenario) -> ScenarioMethodResult:
        start = time.perf_counter()
        if self._optimizer is None:
            return self._make_result(
                scenario, BenchmarkStrategy.GOLDENLINK_JOINT.value, "UNAVAILABLE", {}, {}, {},
                (time.perf_counter() - start) * 1000,
                ["goldenlink_optimizer_not_supplied; no joint solver run"],
            )
        if not scenario.incident_nodes or not scenario.hospital_nodes:
            return self._make_result(
                scenario, BenchmarkStrategy.GOLDENLINK_JOINT.value, "UNAVAILABLE", {}, {}, {},
                (time.perf_counter() - start) * 1000,
                ["scenario_missing_incident_or_hospital_graph_mappings"],
            )
        try:
            allocation = self._optimizer.optimize(
                scenario.incidents,
                scenario.matching_results,
                incident_nodes=scenario.incident_nodes,
                hospital_nodes=scenario.hospital_nodes,
                incident_weights=scenario.incident_weights,
                required_incident_ids=scenario.required_incident_ids,
                hospital_capacities=scenario.hospital_capacities,
                resource_pair_incompatibilities=scenario.incompatible_pairs,
                pathway_configs=scenario.pathway_configs,
                uncertainty_enabled=bool(scenario.uncertainty_estimates),
                pathway_uncertainty=scenario.uncertainty_estimates or None,
            )
        except Exception as error:
            return self._make_result(
                scenario, BenchmarkStrategy.GOLDENLINK_JOINT.value, "ERROR", {}, {}, {},
                (time.perf_counter() - start) * 1000,
                [f"goldenlink_optimizer_error:{type(error).__name__}:{error}"],
            )
        selected = dict(getattr(allocation, "selected_pathways", {}) or {})
        unassigned = set(getattr(allocation, "unassigned_incidents", ()) or ())
        reasons = {key: tuple(value) for key, value in getattr(allocation, "infeasibility_reasons", {}).items()}
        used, conflicts = self._resource_use(selected)
        result = self._make_result(
            scenario, BenchmarkStrategy.GOLDENLINK_JOINT.value,
            str(getattr(getattr(allocation, "solver_status", "UNKNOWN"), "value",
                        getattr(allocation, "solver_status", "UNKNOWN"))), selected, reasons,
            used, (time.perf_counter() - start) * 1000,
            list(getattr(allocation, "uncertainty_warnings", ())),
            allocation=allocation,
            objective_value=getattr(allocation, "objective_value", None),
        )
        if conflicts:
            return self._with_warning(result, f"optimizer_result_contains_resource_conflicts:{conflicts}")
        if unassigned != set(result.unassigned_incidents):
            return self._with_warning(result, "optimizer_unassigned_set_differs_from_selected_pathway_derived_set")
        return result

    def _make_result(self, scenario, strategy, status, selected, reasons, used, runtime_ms,
                     warnings, allocation=None, objective_value=None):
        incident_ids = {item.incident_id for item in scenario.incidents}
        known_selected = {key: path for key, path in selected.items() if key in incident_ids and path is not None}
        selected_ids = set(known_selected)
        required = set(scenario.required_incident_ids or (item.incident_id for item in scenario.incidents))
        unassigned = tuple(sorted(required - selected_ids))
        clean_reasons = dict(reasons)
        for incident_id in unassigned:
            if incident_id not in clean_reasons:
                clean_reasons[incident_id] = self._unassigned_reasons(scenario, incident_id, ())
        time_map = {incident_id: self._care_time(path, None)
                    for incident_id, path in known_selected.items()}
        time_values = [value for value in time_map.values() if value is not None]
        nominal_total = sum(time_values)
        estimates = getattr(allocation, "pathway_time_estimates", {}) if allocation is not None else scenario.uncertainty_estimates
        uppers = []
        for incident_id, path in known_selected.items():
            estimate = estimates.get(incident_id)
            if isinstance(estimate, Mapping):
                estimate = estimate.get(getattr(path, "plan_id", ""))
            uppers.append(self._number(getattr(estimate, "upper", None), None))
        upper_total = sum(value for value in uppers if value is not None) if any(value is not None for value in uppers) else None
        use = used if isinstance(used, dict) else self._resource_use(known_selected)[0]
        conflicts = self._conflict_count(known_selected, scenario)
        regional = self._regional_metrics(scenario, known_selected, allocation)
        recovery_metrics = self._recovery_metrics(scenario.recovery_report)
        return ScenarioMethodResult(
            scenario.scenario_id, strategy, status, self._number(objective_value, None),
            MappingProxyType(known_selected), unassigned,
            MappingProxyType(clean_reasons), MappingProxyType(time_map),
            mean(time_values) if time_values else None,
            median(time_values) if time_values else None,
            max(time_values) if time_values else None,
            nominal_total,
            len(known_selected) / len(required) if required else 1.0,
            len(known_selected) / len(required) if required else 1.0,
            conflicts,
            MappingProxyType(self._utilization_by_kind(use, ResourceKind.AMBULANCE)),
            MappingProxyType(self._utilization_by_kind(use, ResourceKind.RESPONDER)),
            MappingProxyType(self._utilization_by_kind(use, ResourceKind.HOSPITAL)),
            nominal_total, upper_total, runtime_ms,
            MappingProxyType(regional), recovery_metrics, tuple(warnings), scenario.provenance,
        )

    @staticmethod
    def _matching_members(scenario):
        output = {}
        for incident_id, matching in scenario.matching_results.items():
            output[incident_id] = {
                kind: {item.resource.resource_id for item in getattr(matching, attr, ())}
                for kind, attr in ((ResourceKind.AMBULANCE, "ambulances"),
                                   (ResourceKind.RESPONDER, "responders"),
                                   (ResourceKind.HOSPITAL, "hospitals"))
            }
        return output

    @classmethod
    def _validated_candidates(cls, scenario, incident_id, resources, matching_members):
        candidates = scenario.pathway_candidates.get(incident_id, ())
        feasible = []
        exclusions = []
        for path in candidates:
            reason = cls._candidate_invalid_reason(path, resources, matching_members.get(incident_id))
            if reason is None:
                feasible.append(path)
            else:
                exclusions.append(f"benchmark_candidate_excluded:{getattr(path, 'plan_id', 'unknown')}:{reason}")
        return feasible, exclusions

    @staticmethod
    def _candidate_invalid_reason(path, resources, matching):
        ids: list[tuple[ResourceKind, object]] = []
        for kind, attr in ((ResourceKind.AMBULANCE, "ambulance"),
                           (ResourceKind.RESPONDER, "responder"),
                           (ResourceKind.HOSPITAL, "hospital")):
            candidate = getattr(path, attr, None)
            if candidate is not None:
                ids.append((kind, candidate))
        required = {ResourceKind.AMBULANCE, ResourceKind.HOSPITAL}
        if not required <= {kind for kind, _ in ids}:
            return "incomplete_pathway"
        resource_ids = []
        for kind, candidate in ids:
            resource = getattr(candidate, "resource", None)
            rid = getattr(resource, "resource_id", None)
            if rid not in resources:
                return "resource_missing_from_scenario"
            if resource.kind != kind or not resource.available:
                return "resource_kind_or_availability_invalid"
            capability = getattr(candidate, "capability_match", None)
            if capability is not None and getattr(capability, "missing", ()):
                return "required_capability_missing"
            info_status = getattr(candidate, "information_status", None)
            if info_status == ConfirmationStatus.UNKNOWN:
                return "resource_confirmation_unknown"
            if matching is not None and rid not in matching.get(kind, set()):
                return "not_in_phase2_feasible_candidates"
            resource_ids.append(rid)
            route_time = getattr(candidate, "travel_time_seconds", None)
            if route_time is not None and (
                isinstance(route_time, bool) or not isinstance(route_time, (int, float))
                or not math.isfinite(route_time) or route_time < 0
            ):
                return "invalid_candidate_route_time"
        if len(resource_ids) != len(set(resource_ids)):
            return "same_resource_used_for_multiple_roles"
        care_time = getattr(path, "estimated_time_to_appropriate_care", getattr(path, "objective_value", None))
        if isinstance(care_time, bool) or not isinstance(care_time, (int, float)) or not math.isfinite(care_time) or care_time < 0:
            return "invalid_pathway_care_time"
        return None

    @classmethod
    def _available(cls, path, used, hospital_remaining):
        for kind, attr in ((ResourceKind.AMBULANCE, "ambulance"),
                           (ResourceKind.RESPONDER, "responder"),
                           (ResourceKind.HOSPITAL, "hospital")):
            candidate = getattr(path, attr, None)
            if candidate is None:
                continue
            rid = candidate.resource.resource_id
            if kind == ResourceKind.HOSPITAL:
                if hospital_remaining.get(rid, candidate.resource.capacity) <= 0:
                    return False
            elif used.get((kind, rid)):
                return False
        return True

    @staticmethod
    def _reserve(path, incident_id, used, hospital_remaining):
        for kind, attr in ((ResourceKind.AMBULANCE, "ambulance"),
                           (ResourceKind.RESPONDER, "responder"),
                           (ResourceKind.HOSPITAL, "hospital")):
            candidate = getattr(path, attr, None)
            if candidate is None:
                continue
            resource_id = candidate.resource.resource_id
            used.setdefault((kind, resource_id), set()).add(incident_id)
            if kind == ResourceKind.HOSPITAL:
                hospital_remaining[resource_id] = hospital_remaining.get(
                    resource_id, candidate.resource.capacity
                ) - 1

    @staticmethod
    def _care_time(path, default):
        value = getattr(path, "estimated_time_to_appropriate_care", None)
        if value is None:
            value = getattr(path, "objective_value", default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            return default
        return float(value)

    @staticmethod
    def _number(value, default):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            return default
        return float(value)

    @staticmethod
    def _resource_use(selected):
        use: dict[tuple[ResourceKind, str], set[str]] = {}
        for incident_id, path in selected.items():
            for kind, attr in ((ResourceKind.AMBULANCE, "ambulance"),
                               (ResourceKind.RESPONDER, "responder"),
                               (ResourceKind.HOSPITAL, "hospital")):
                candidate = getattr(path, attr, None)
                if candidate is not None:
                    use.setdefault((kind, candidate.resource.resource_id), set()).add(incident_id)
        conflicts = sum(max(0, len(incidents) - 1) for (kind, _), incidents in use.items()
                        if kind != ResourceKind.HOSPITAL)
        return use, conflicts

    @staticmethod
    def _conflict_count(selected, scenario):
        use, _ = BenchmarkRunner._resource_use(selected)
        resources = {item.resource_id: item for item in scenario.resources}
        capacities = {item.resource_id: item.capacity for item in scenario.resources if item.kind == ResourceKind.HOSPITAL}
        capacities.update(scenario.hospital_capacities)
        conflicts = 0
        for (kind, resource_id), assignments in use.items():
            capacity = capacities.get(resource_id, resources[resource_id].capacity) if kind == ResourceKind.HOSPITAL else 1
            conflicts += max(0, len(assignments) - capacity)
        return conflicts

    @staticmethod
    def _utilization_by_kind(use, kind):
        return {resource_id: len(incidents) for (resource_kind, resource_id), incidents in use.items()
                if resource_kind == kind}

    @staticmethod
    def _unassigned_reasons(scenario, incident_id, exclusions):
        result = list(exclusions)
        matching = scenario.matching_results.get(incident_id)
        if matching is not None:
            result.extend(reason for candidate in matching.rejected for reason in candidate.reasons)
        if not result:
            result.append("no_remaining_feasible_pathway_under_shared_resource_constraints")
        return tuple(dict.fromkeys(result))

    @staticmethod
    def _regional_metrics(scenario, selected, allocation):
        if not scenario.regions or not scenario.incident_regions:
            return {}
        adapter = SimpleNamespace(
            selected_pathways=selected,
            unassigned_incidents=tuple(set(item.incident_id for item in scenario.incidents) - set(selected)),
            infeasibility_reasons={},
            pathway_time_estimates=getattr(allocation, "pathway_time_estimates", {}) if allocation else {},
            solver_status=getattr(allocation, "solver_status", None) if allocation else None,
            simulation=getattr(allocation, "simulation", False) if allocation else False,
        )
        report = RescueEquityAnalyzer().analyze(
            scenario.incidents, scenario.regions, scenario.incident_regions, adapter,
            resources=scenario.resources, resource_regions=scenario.resource_regions,
            input_provenance=scenario.provenance,
        )
        return {region_id: metric for region_id, metric in report.regional_results.items()}

    @staticmethod
    def _recovery_metrics(recovery):
        if recovery is None:
            return None
        return {
            "event_applied": getattr(recovery, "event_applied", None),
            "success": getattr(recovery, "success", None),
            "solver_status": getattr(recovery, "solver_status", None),
            "affected_incidents": tuple(getattr(recovery, "affected_incidents", ())),
            "unassigned_incidents": tuple(getattr(recovery, "unassigned_incidents", ())),
        }

    @staticmethod
    def _with_warning(result, warning):
        return ScenarioMethodResult(
            result.scenario_id, result.strategy, result.solver_status, result.objective_value,
            result.selected_pathways,
            result.unassigned_incidents, result.unassigned_reasons, result.modeled_care_times_seconds,
            result.mean_care_time_seconds, result.median_care_time_seconds,
            result.worst_care_time_seconds, result.total_care_time_seconds,
            result.assignment_rate, result.complete_pathway_feasibility_rate,
            result.resource_conflict_count, result.ambulance_utilization, result.responder_utilization,
            result.hospital_utilization, result.nominal_time_total_seconds, result.upper_time_total_seconds,
            result.algorithm_runtime_ms, result.regional_metrics, result.recovery_metrics,
            (*result.warnings, warning), result.provenance,
        )

    @classmethod
    def _summaries(cls, results):
        output = {}
        for result in results:
            strategy = result.strategy
            output.setdefault(strategy, {})
            for metric_name in ("mean_care_time_seconds", "assignment_rate", "total_care_time_seconds",
                                "unassigned_count", "algorithm_runtime_ms", "resource_conflict_count"):
                value = len(result.unassigned_incidents) if metric_name == "unassigned_count" else getattr(result, metric_name)
                if metric_name in ("unassigned_count", "resource_conflict_count"):
                    value = float(value)
                output[strategy].setdefault(metric_name, []).append(value)
        return {
            strategy: MappingProxyType({name: cls._summary(values) for name, values in metrics.items()})
            for strategy, metrics in output.items()
        }

    @staticmethod
    def _summary(values):
        defined = [value for value in values if value is not None and math.isfinite(value)]
        if not defined:
            return MetricSummary(0, None, None, None, None)
        return MetricSummary(len(defined), mean(defined), median(defined), pstdev(defined), _quantile(defined, 90))

    @staticmethod
    def _validate_scenarios(scenarios):
        if not isinstance(scenarios, Sequence) or not scenarios or any(not isinstance(item, BenchmarkScenario) for item in scenarios):
            raise ValueError("scenarios must be a non-empty sequence of BenchmarkScenario values")
        if len({item.scenario_id for item in scenarios}) != len(scenarios):
            raise ValueError("scenario IDs must be unique")
        return tuple(scenarios)

    @staticmethod
    def _validate_strategies(strategies):
        if not isinstance(strategies, Sequence) or not strategies or any(not isinstance(x, BenchmarkStrategy) for x in strategies):
            raise ValueError("strategies must be a non-empty sequence of BenchmarkStrategy values")
        if len(set(strategies)) != len(strategies):
            raise ValueError("strategies must be unique")
        return tuple(strategies)

    @staticmethod
    def _default_pairs(strategies):
        if BenchmarkStrategy.GOLDENLINK_JOINT not in strategies:
            return ()
        return tuple((strategy, BenchmarkStrategy.GOLDENLINK_JOINT) for strategy in strategies
                     if strategy != BenchmarkStrategy.GOLDENLINK_JOINT)

    @classmethod
    def _paired(cls, results, pairs):
        indexed = {(item.scenario_id, item.strategy): item for item in results}
        comparisons = []
        for left, right in pairs:
            if not isinstance(left, BenchmarkStrategy) or not isinstance(right, BenchmarkStrategy):
                raise ValueError("compare_pairs must contain BenchmarkStrategy pairs")
            scenarios = sorted({key[0] for key in indexed})
            for scenario_id in scenarios:
                first = indexed.get((scenario_id, left.value))
                second = indexed.get((scenario_id, right.value))
                if first is None or second is None:
                    continue
                comparisons.append(PairedComparison(
                    scenario_id, left.value, right.value,
                    (first.mean_care_time_seconds - second.mean_care_time_seconds)
                    if first.mean_care_time_seconds is not None and second.mean_care_time_seconds is not None else None,
                    first.assignment_rate - second.assignment_rate,
                    len(first.unassigned_incidents) - len(second.unassigned_incidents),
                ))
        return comparisons


def _quantile(values, percentile):
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile / 100
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] if low == high else ordered[low] * (high - position) + ordered[high] * (position - low)


def _json_value(value):
    if hasattr(value, "__dataclass_fields__"):
        return {name: _json_value(getattr(value, name)) for name in value.__dataclass_fields__}
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_json_value(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
