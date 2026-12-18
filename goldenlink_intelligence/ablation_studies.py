"""Paired ablation orchestration and cautious research-result reporting.

This module reuses Phase 10 benchmark outputs. It does not alter dispatch
objectives or infer unsupported nominal-only or recovery-disabled outcomes.
All results describe caller-supplied synthetic or otherwise labeled inputs.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping, Sequence

from .research_benchmark import (
    BenchmarkReport, BenchmarkRunner, BenchmarkScenario, BenchmarkStrategy,
    ScenarioMethodResult,
)


class AblationVariant(str, Enum):
    """Named component comparisons included in a report."""

    FULL_BENCHMARK = "full_benchmark"
    JOINT_OPTIMIZATION_DISABLED = "joint_optimization_disabled"
    UNCERTAINTY_DISABLED = "uncertainty_awareness_disabled"
    RECOVERY_DISABLED = "self_healing_disabled"
    EQUITY_ANALYSIS_DISABLED = "regional_equity_analysis_disabled"


@dataclass(frozen=True, slots=True)
class AblationOutcome:
    """Availability, component switches, outputs, and notes for one variant."""

    variant: str
    status: str
    enabled_components: tuple[str, ...]
    disabled_components: tuple[str, ...]
    metrics: Mapping[str, Any]
    per_scenario: tuple[Mapping[str, Any], ...]
    paired_differences: tuple[Mapping[str, Any], ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AblationReport:
    """Serializable experiment record with provenance and measured findings."""

    experiment_name: str
    description: str
    scenario_ids: tuple[str, ...]
    seeds: tuple[int | None, ...]
    provenance: tuple[str, ...]
    outcomes: tuple[AblationOutcome, ...]
    assumptions: tuple[str, ...]
    findings: tuple[str, ...]
    explainability_evidence: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe representation suitable for later analysis."""
        return _plain(self)


class AblationRunner:
    """Run comparable Phase 10 variants without changing optimizer behavior.

    The full and joint-disabled comparisons are executable through Phase 10.
    Uncertainty-off and recovery-off runs require controlled interfaces that
    Phase 10 does not expose, so they are recorded as unsupported rather than
    approximated. Equity is a reporting-only comparison.
    """

    def __init__(self, benchmark_runner: BenchmarkRunner | None = None) -> None:
        self._benchmark = benchmark_runner or BenchmarkRunner()

    def run(
        self,
        scenarios: Sequence[BenchmarkScenario],
        *,
        experiment_name: str = "goldenlink_phase11_ablation",
        explainability_evidence: Mapping[str, Any] | None = None,
    ) -> AblationReport:
        """Evaluate supported variants on identical ordered scenarios and seeds."""
        if not isinstance(scenarios, Sequence) or not scenarios or any(
            not isinstance(scenario, BenchmarkScenario) for scenario in scenarios
        ):
            raise ValueError("scenarios must be a non-empty sequence of BenchmarkScenario")
        if len({scenario.scenario_id for scenario in scenarios}) != len(scenarios):
            raise ValueError("scenario IDs must be unique")
        if not isinstance(experiment_name, str) or not experiment_name.strip():
            raise ValueError("experiment_name must be non-empty")
        evidence = {} if explainability_evidence is None else explainability_evidence
        if not isinstance(evidence, Mapping):
            raise ValueError("explainability_evidence must be a mapping")

        strategies = tuple(BenchmarkStrategy)
        full = self._benchmark.run(tuple(scenarios), strategies=strategies)
        baseline_strategies = tuple(strategy for strategy in strategies
                                    if strategy != BenchmarkStrategy.GOLDENLINK_JOINT)
        sequential = self._benchmark.run(tuple(scenarios), strategies=baseline_strategies)
        outcomes: list[AblationOutcome] = []
        golden_results = [result for result in full.results
                          if result.strategy == BenchmarkStrategy.GOLDENLINK_JOINT.value]
        full_available = bool(golden_results) and all(
            result.solver_status not in {"UNAVAILABLE", "ERROR"} for result in golden_results
        )
        enabled = ["phase2_feasibility", "phase3_pathway_candidates", "phase10_benchmark_baselines"]
        disabled = []
        if full_available:
            enabled.append("phase4_joint_optimizer")
        else:
            disabled.append("phase4_joint_optimizer_unavailable")
        if any(s.uncertainty_estimates for s in scenarios) and full_available:
            enabled.append("phase5_uncertainty_inputs")
        else:
            disabled.append("phase5_uncertainty_optimization_not_executed")
        if any(s.recovery_report is not None for s in scenarios):
            enabled.append("phase6_recovery_report_input")
        if any(result.regional_metrics for result in full.results):
            enabled.append("phase7_regional_analysis")
        else:
            disabled.append("phase7_regional_analysis_no_mappings")
        if evidence:
            enabled.append("phase9_explainability_evidence")
        outcomes.append(AblationOutcome(
            AblationVariant.FULL_BENCHMARK.value,
            "AVAILABLE" if full_available else "PARTIALLY_UNAVAILABLE",
            tuple(enabled), tuple(disabled), MappingProxyType({"scenario_count": len(scenarios),
                "strategy_summaries": full.aggregate_summaries,
                "solver_statuses": tuple((r.scenario_id, r.solver_status) for r in golden_results)}),
            tuple(_result_data(result) for result in full.results),
            tuple(_pair_data(pair) for pair in full.paired_comparisons),
            full.warnings,
        ))
        outcomes.append(AblationOutcome(
            AblationVariant.JOINT_OPTIMIZATION_DISABLED.value, "AVAILABLE",
            ("phase2_feasibility", "phase3_pathway_candidates", "sequential_baselines"),
            ("phase4_joint_optimization",),
            MappingProxyType({"scenario_count": len(scenarios),
                              "strategy_summaries": sequential.aggregate_summaries}),
            tuple(_result_data(result) for result in sequential.results), (),
            ("Sequential methods process incidents one at a time; they are not global allocation.",),
        ))
        outcomes.append(self._unsupported(AblationVariant.UNCERTAINTY_DISABLED,
            "Phase 10 exposes uncertainty-enabled optimization when estimates are supplied, but has no paired nominal-only control."))
        outcomes.append(self._recovery_outcome(scenarios))
        outcomes.append(self._equity_outcome(full))

        findings = _findings(full, sequential)
        assumptions = (
            "Every executable comparison reuses the same caller-supplied scenarios, seeds, Phase 2 matches, and Phase 3 pathway candidates.",
            "Care-time statistics use assigned incidents only; assignment and unassigned counts are reported separately.",
            "Aggregate summaries are descriptive; no confidence intervals or significance tests are produced.",
            "An unavailable joint solver is not substituted with a baseline and is not labeled a GoldenLink result.",
            "Regional equity is a reporting analysis and does not change dispatch outcomes.",
            "All modeled times and scenarios are synthetic or caller-provided and are not clinical validation.",
        )
        return AblationReport(experiment_name, "Paired component ablations over Phase 10 benchmark scenarios.",
            tuple(s.scenario_id for s in scenarios), tuple(s.seed for s in scenarios),
            tuple(s.provenance for s in scenarios), tuple(outcomes), assumptions, findings,
            MappingProxyType({str(key): value for key, value in evidence.items()}))

    @staticmethod
    def _unsupported(variant: AblationVariant, reason: str) -> AblationOutcome:
        return AblationOutcome(variant.value, "UNSUPPORTED", (), (variant.value,),
            MappingProxyType({}), (), (), (reason,))

    @classmethod
    def _recovery_outcome(cls, scenarios: Sequence[BenchmarkScenario]) -> AblationOutcome:
        supplied = [scenario for scenario in scenarios if scenario.recovery_report is not None]
        if not supplied:
            return cls._unsupported(AblationVariant.RECOVERY_DISABLED,
                "No Phase 6 recovery reports were supplied; Phase 11 will not synthesize failure outcomes.")
        rows = []
        for scenario in supplied:
            report = scenario.recovery_report
            rows.append(MappingProxyType({"scenario_id": scenario.scenario_id,
                "event_applied": getattr(report, "event_applied", None),
                "recovery_success": getattr(report, "success", None),
                "recovered_assignment_count": len(getattr(report, "reassigned_resources", ()) or ()),
                "unassigned_incident_count": len(getattr(report, "unassigned_incidents", ()) or ()),
                "solver_status": getattr(report, "solver_status", None),
                "static_baseline": "not computed: no validated failure-state allocation interface"}))
        return AblationOutcome(AblationVariant.RECOVERY_DISABLED.value, "PARTIALLY_AVAILABLE",
            ("phase6_recovery_report",), ("recovery_disabled_counterfactual",),
            MappingProxyType({"reports_supplied": len(rows)}), tuple(rows), (),
            ("Phase 6 outcomes are recorded as supplied; no-recovery counterfactual is unsupported without rerunning failure-state feasibility.",))

    @staticmethod
    def _equity_outcome(full: BenchmarkReport) -> AblationOutcome:
        rows = []
        for result in full.results:
            rows.append(MappingProxyType({"scenario_id": result.scenario_id,
                "strategy": result.strategy,
                "overall_assignment_rate": result.assignment_rate,
                "assigned_mean_care_time_seconds": result.mean_care_time_seconds,
                "regional_metrics": result.regional_metrics,
                "regional_analysis_disabled_dispatch_outcome": "identical; reporting-only ablation"}))
        available = any(result.regional_metrics for result in full.results)
        return AblationOutcome(AblationVariant.EQUITY_ANALYSIS_DISABLED.value,
            "AVAILABLE" if available else "PARTIALLY_UNAVAILABLE",
            ("overall_benchmark_metrics", "regional_analysis" if available else "overall_benchmark_metrics"),
            ("regional_reporting",), MappingProxyType({"scenario_count": len(full.results)}),
            tuple(rows), (), (() if available else ("No regional mappings were supplied; regional trade-offs cannot be measured.",)))


def _result_data(result: ScenarioMethodResult) -> Mapping[str, Any]:
    return MappingProxyType({
        "scenario_id": result.scenario_id, "strategy": result.strategy,
        "solver_status": result.solver_status, "objective_value": result.objective_value,
        "seed_provenance": result.provenance,
        "assigned_incident_count": len(result.selected_pathways),
        "unassigned_incident_count": len(result.unassigned_incidents),
        "unassigned_incidents": result.unassigned_incidents,
        "assignment_rate_denominator": "required incidents",
        "care_time_average_denominator": "assigned incidents only",
        "assignment_rate": result.assignment_rate,
        "complete_pathway_feasibility_rate": result.complete_pathway_feasibility_rate,
        "mean_care_time_seconds": result.mean_care_time_seconds,
        "median_care_time_seconds": result.median_care_time_seconds,
        "total_care_time_seconds": result.total_care_time_seconds,
        "worst_care_time_seconds": result.worst_care_time_seconds,
        "upper_time_total_seconds": result.upper_time_total_seconds,
        "resource_conflict_count": result.resource_conflict_count,
        "ambulance_utilization": result.ambulance_utilization,
        "responder_utilization": result.responder_utilization,
        "hospital_utilization": result.hospital_utilization,
        "algorithm_runtime_ms": result.algorithm_runtime_ms,
        "selected_pathway_ids": {incident_id: getattr(path, "plan_id", None)
                                  for incident_id, path in result.selected_pathways.items()},
        "regional_metrics": result.regional_metrics,
        "recovery_metrics": result.recovery_metrics,
        "warnings": result.warnings,
    })


def _pair_data(pair: object) -> Mapping[str, Any]:
    return MappingProxyType({name: getattr(pair, name) for name in (
        "scenario_id", "left_strategy", "right_strategy",
        "assigned_mean_time_difference_seconds", "assignment_rate_difference",
        "unassigned_count_difference")})


def _findings(full: BenchmarkReport, sequential: BenchmarkReport) -> tuple[str, ...]:
    joint = {(r.scenario_id): r for r in full.results
             if r.strategy == BenchmarkStrategy.GOLDENLINK_JOINT.value}
    greedy = {(r.scenario_id, r.strategy): r for r in sequential.results}
    findings = []
    for scenario_id, result in joint.items():
        if result.solver_status in {"UNAVAILABLE", "ERROR"}:
            continue
        options = [greedy[(scenario_id, strategy.value)] for strategy in (
            BenchmarkStrategy.SHORTEST_FEASIBLE_GREEDY, BenchmarkStrategy.FCFS)
            if (scenario_id, strategy.value) in greedy]
        for baseline in options:
            if result.assignment_rate > baseline.assignment_rate:
                findings.append(f"{scenario_id}: joint optimization improved modeled assignment rate versus {baseline.strategy}.")
            elif (result.mean_care_time_seconds is not None and baseline.mean_care_time_seconds is not None
                  and result.mean_care_time_seconds < baseline.mean_care_time_seconds):
                findings.append(f"{scenario_id}: joint optimization reduced assigned-incident mean modeled care time versus {baseline.strategy}.")
            elif result.algorithm_runtime_ms > baseline.algorithm_runtime_ms:
                findings.append(f"{scenario_id}: joint optimization increased measured runtime versus {baseline.strategy}.")
    return tuple(findings) or ("No supported measured improvement or trade-off was detected by the implemented comparisons.",)


def _plain(value: Any) -> Any:
    if hasattr(value, "__dataclass_fields__"):
        return {key: _plain(getattr(value, key)) for key in value.__dataclass_fields__}
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_plain(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "to_dict"):
        return _plain(value.to_dict())
    return str(value)
