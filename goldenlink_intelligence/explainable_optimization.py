"""Deterministic, evidence-grounded explanations for GoldenLink result objects.

This module reads optimizer, recovery, equity, and desert reports without
altering them. It does not infer solver internals or add an LLM dependency.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class AlternativeComparison:
    """Computed comparison between one selected plan and an exposed alternative."""

    alternative_id: str
    objective_value: float | None
    care_time_seconds: float | None
    care_time_difference_seconds: float | None
    different_resources: Mapping[str, tuple[str | None, str | None]]
    comparison_scope: str
    evidence: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PathwayExplanation:
    """Explanation evidence for one incident's selected pathway."""

    incident_id: str
    plan_id: str | None
    responder_id: str | None
    ambulance_id: str | None
    hospital_id: str | None
    solver_status: str | None
    objective_value: float | None
    modeled_components_seconds: Mapping[str, float | None]
    nominal_care_time_seconds: float | None
    uncertainty: Mapping[str, Any] | None
    feasibility_evidence: tuple[str, ...]
    alternatives: tuple[AlternativeComparison, ...]
    selection_basis: str
    limitations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ExplainabilityReport:
    """Structured result suitable for display, export, or research records."""

    result_type: str
    solver_status: str | None
    pathways: tuple[PathwayExplanation, ...]
    unassigned_incidents: Mapping[str, tuple[str, ...]]
    allocation_summary: Mapping[str, Any]
    recovery_summary: Mapping[str, Any] | None
    regional_access_context: Mapping[str, Any] | None
    desert_mapping_context: Mapping[str, Any] | None
    warnings: tuple[str, ...]
    input_provenance: tuple[str, ...]
    narrative: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation using only standard types."""
        return _json_value(self)


class OptimizationExplainer:
    """Explain existing solver decisions using reported data and constraints."""

    def explain(
        self,
        result_or_recovery: object,
        *,
        matching_results: Mapping[str, object] | None = None,
        equity_report: object | None = None,
        desert_report: object | None = None,
        input_provenance: str | None = None,
    ) -> ExplainabilityReport:
        """Explain a Phase 3 result, Phase 4 allocation, or Phase 6 recovery.

        Supporting matching/equity/desert records are optional. Explanations
        state when evidence is absent and never infer why a feasible candidate
        was not selected. A RecoveryReport is recognized through its existing
        ``proposed_allocation`` and ``previous_allocation`` fields.
        """
        if result_or_recovery is None:
            raise ValueError("result_or_recovery must be a result object")
        if matching_results is not None and not isinstance(matching_results, Mapping):
            raise ValueError("matching_results must be a mapping")
        if input_provenance is not None and (
            not isinstance(input_provenance, str) or not input_provenance.strip()
        ):
            raise ValueError("input_provenance must be a non-empty string or None")

        recovery = result_or_recovery if hasattr(result_or_recovery, "proposed_allocation") else None
        allocation = (
            getattr(recovery, "proposed_allocation", None) or getattr(recovery, "previous_allocation", None)
            if recovery is not None else result_or_recovery
        )
        if allocation is None:
            warnings = ["recovery_report_contains_no_proposed_or_previous_allocation"]
            recovery_summary = self._recovery_summary(recovery) if recovery is not None else None
            return ExplainabilityReport(
                type(result_or_recovery).__name__, None, (), {}, {}, recovery_summary,
                self._equity_context(equity_report), self._desert_context(desert_report),
                tuple(warnings), self._provenance(result_or_recovery, input_provenance),
                ("No allocation is available to explain.",),
            )

        warnings: list[str] = []
        selected_map = getattr(allocation, "selected_pathways", None)
        if selected_map is None:
            selected_path = getattr(allocation, "selected_pathway", None)
            incident_id = getattr(allocation, "incident_id", "unknown")
            selected_map = {incident_id: selected_path} if selected_path is not None else {}
        if not isinstance(selected_map, Mapping):
            raise ValueError("result selected_pathways must be a mapping")
        status = getattr(allocation, "solver_status", None)
        explanations: list[PathwayExplanation] = []
        for incident_id, pathway in selected_map.items():
            if pathway is None:
                warnings.append(f"selected_pathway_missing:{incident_id}")
                continue
            matching = (matching_results or {}).get(incident_id)
            uncertainty = self._uncertainty_for(allocation, incident_id)
            evidence = self._feasibility_evidence(pathway, matching)
            alternatives, alternative_note = self._alternatives(allocation, incident_id, pathway)
            limitations: list[str] = []
            if matching is None:
                limitations.append("Phase 2 matching result was not supplied; individual rejection reasons are unavailable.")
            if not alternatives:
                limitations.append(alternative_note)
            if uncertainty is None:
                limitations.append("No pathway uncertainty estimate is exposed for this incident.")
            limitations.append("No sensitivity run was supplied; changes in scenario inputs may change the selected pathway.")
            if status not in ("OPTIMAL", "FEASIBLE"):
                limitations.append("Solver status does not confirm an optimized feasible incumbent.")
            basis = self._selection_basis(status, pathway, alternatives)
            explanations.append(self._pathway_explanation(incident_id, pathway, status, uncertainty,
                                                          evidence, alternatives, basis, limitations))

        unassigned = self._unassigned(allocation, recovery, selected_map, matching_results or {})
        allocation_summary = self._allocation_summary(allocation)
        recovery_summary = self._recovery_summary(recovery) if recovery is not None else None
        if recovery is not None:
            warnings.extend(getattr(recovery, "warnings", ()))
        if not selected_map:
            warnings.append("result_contains_no_selected_pathways")
        if status is None:
            warnings.append("solver_status_unavailable")
        regional_context = self._equity_context(equity_report)
        desert_context = self._desert_context(desert_report)
        if equity_report is not None and regional_context is None:
            warnings.append("unsupported_or_incomplete_equity_report")
        if desert_report is not None and desert_context is None:
            warnings.append("unsupported_or_incomplete_desert_report")
        narrative = self._narrative(allocation, explanations, unassigned, recovery)
        return ExplainabilityReport(
            type(allocation).__name__, status, tuple(explanations), unassigned,
            allocation_summary, recovery_summary, regional_context, desert_context,
            tuple(dict.fromkeys(warnings)), self._provenance(allocation, input_provenance),
            narrative,
        )

    @staticmethod
    def _pathway_explanation(incident_id, pathway, status, uncertainty, evidence,
                             alternatives, basis, limitations):
        responder = getattr(pathway, "responder", None)
        ambulance = getattr(pathway, "ambulance", None)
        hospital = getattr(pathway, "hospital", None)
        components = {
            "dispatch": _number(getattr(pathway, "estimated_dispatch_time", None)),
            "ambulance_travel": _number(getattr(pathway, "ambulance_route_time", None)),
            "responder_travel": _number(getattr(pathway, "responder_route_time", None)),
            "scene_completion": _number(getattr(pathway, "scene_completion_time", None)),
            "transport": _number(getattr(pathway, "transport_route_time", None)),
            "hospital_handover": _number(getattr(pathway, "hospital_handover_time", None)),
            "additional_transfer": _number(getattr(pathway, "additional_transfer_time", None)),
        }
        return PathwayExplanation(
            str(incident_id), getattr(pathway, "plan_id", None),
            _resource_id(responder), _resource_id(ambulance), _resource_id(hospital),
            status, _number(getattr(pathway, "objective_value", None)), components,
            _number(getattr(pathway, "estimated_time_to_appropriate_care", None)),
            uncertainty, tuple(evidence), tuple(alternatives), basis, tuple(limitations),
        )

    @staticmethod
    def _feasibility_evidence(pathway, matching):
        evidence: list[str] = []
        for label, candidate in (("ambulance", getattr(pathway, "ambulance", None)),
                                 ("responder", getattr(pathway, "responder", None)),
                                 ("hospital", getattr(pathway, "hospital", None))):
            if candidate is None:
                if label == "responder":
                    evidence.append("No responder is present in the selected pathway.")
                else:
                    evidence.append(f"Selected {label} data is unavailable.")
                continue
            resource = getattr(candidate, "resource", None)
            rid = getattr(resource, "resource_id", "unknown")
            evidence.append(f"{label} {rid} appears in the selected complete pathway.")
            available = getattr(resource, "available", None)
            if available is not None:
                evidence.append(f"Phase 1 resource availability field for {rid}: {available}.")
            information_status = _enum_text(getattr(candidate, "information_status", None))
            if information_status is not None:
                evidence.append(f"Phase 2 information provenance for {rid}: {information_status}.")
            match = getattr(candidate, "capability_match", None)
            missing = tuple(getattr(match, "missing", ())) if match is not None else ()
            if match is not None:
                evidence.append(f"Capability evidence for {label} {rid}: matched={sorted(getattr(match, 'matched', ()))}, missing={sorted(missing)}.")
            time_value = _number(getattr(candidate, "travel_time_seconds", None))
            if time_value is not None:
                evidence.append(f"Reported {label} route time: {time_value:g} seconds.")
        if matching is not None:
            rejected = getattr(matching, "rejected", ())
            for candidate in rejected:
                evidence.append(
                    f"Phase 2 rejected {getattr(candidate, 'resource_id', 'unknown')} "
                    f"({getattr(getattr(candidate, 'kind', None), 'value', getattr(candidate, 'kind', 'unknown'))}): "
                    f"{', '.join(getattr(candidate, 'reasons', ())) or 'reason unavailable'}."
                )
            if getattr(matching, "warnings", ()):
                evidence.extend(f"Phase 2 warning: {getattr(warning, 'code', 'unknown')}" for warning in matching.warnings)
        return tuple(evidence)

    @staticmethod
    def _alternatives(allocation, incident_id, selected):
        raw = getattr(allocation, "alternative_pathways", None)
        scope = "single_incident_optimizer"
        if isinstance(raw, Mapping):
            raw = raw.get(incident_id, ())
            scope = "per_incident_candidate_only; global feasibility not established"
        if raw is None:
            return (), "The result does not expose alternative pathways; no alternative comparison was performed."
        comparisons = []
        for alternative in raw:
            if alternative is None or getattr(alternative, "plan_id", None) == getattr(selected, "plan_id", None):
                continue
            alt_cost = _number(getattr(alternative, "objective_value", None))
            selected_cost = _number(getattr(selected, "objective_value", None))
            alt_care = _number(getattr(alternative, "estimated_time_to_appropriate_care", None))
            selected_care = _number(getattr(selected, "estimated_time_to_appropriate_care", None))
            differences = {}
            for kind in ("ambulance", "responder", "hospital"):
                old, new = _resource_id(getattr(selected, kind, None)), _resource_id(getattr(alternative, kind, None))
                if old != new:
                    differences[kind] = (old, new)
            facts = []
            if alt_cost is not None and selected_cost is not None:
                facts.append(f"Alternative objective minus selected objective: {alt_cost - selected_cost:g} seconds.")
            comparisons.append(AlternativeComparison(
                getattr(alternative, "plan_id", "unknown"), alt_cost, alt_care,
                (alt_care - selected_care) if alt_care is not None and selected_care is not None else None,
                differences, scope, tuple(facts),
            ))
        return tuple(comparisons), ("No valid alternative pathways were exposed." if not comparisons else "")

    @staticmethod
    def _uncertainty_for(allocation, incident_id):
        estimates = getattr(allocation, "pathway_time_estimates", None)
        if isinstance(estimates, Mapping) and incident_id in estimates:
            estimate = estimates[incident_id]
            return {
                "nominal": _number(getattr(estimate, "nominal", None)),
                "lower": _number(getattr(estimate, "lower", None)),
                "upper": _number(getattr(estimate, "upper", None)),
                "uncertainty_magnitude": _number(getattr(estimate, "uncertainty_magnitude", None)),
                "objective_cost": _number(getattr(estimate, "objective_cost", None)),
                "policy": _enum_text(getattr(estimate, "policy", None)),
                "risk_weight": _number(getattr(estimate, "risk_weight", None)),
                "sources": tuple(getattr(estimate, "uncertainty_sources", ())),
                "synthetic": getattr(estimate, "synthetic_uncertainty", None),
            }
        return None

    @staticmethod
    def _unassigned(allocation, recovery, selected, matching_results):
        reasons = getattr(allocation, "infeasibility_reasons", {}) or {}
        explicit = set(getattr(allocation, "unassigned_incidents", ()) or ())
        if recovery is not None:
            explicit.update(getattr(recovery, "unassigned_incidents", ()) or ())
        incident_ids = set(getattr(allocation, "incident_ids", ()) or ())
        incident_ids.update(matching_results)
        incident_ids.update(explicit)
        output = {}
        for incident_id in sorted((incident_ids - set(selected)) | explicit):
            why = list(reasons.get(incident_id, ())) if isinstance(reasons, Mapping) else []
            if recovery is not None:
                why.extend(issue.category for issue in getattr(recovery, "validation_issues", ())
                           if getattr(issue, "incident_id", None) == incident_id)
            match = matching_results.get(incident_id)
            if match is not None:
                feasible_counts = [len(getattr(match, name, ())) for name in ("ambulances", "responders", "hospitals")]
                if not all(feasible_counts):
                    why.append("phase2_candidate_set_incomplete:" + ",".join(
                        name for name, count in zip(("ambulances", "responders", "hospitals"), feasible_counts) if not count
                    ))
                why.extend(reason for rejection in getattr(match, "rejected", ()) for reason in getattr(rejection, "reasons", ()))
            output[incident_id] = tuple(dict.fromkeys(why or ["no_specific_unassignment_reason_exposed"]))
        return output

    @staticmethod
    def _allocation_summary(allocation):
        conflicts = getattr(allocation, "assignment_conflicts", ()) or ()
        return {
            "total_objective_value": _number(getattr(allocation, "total_objective_value", None)
                                              if hasattr(allocation, "total_objective_value")
                                              else getattr(allocation, "objective_value", None)),
            "objective_policy": _enum_text(getattr(allocation, "objective_policy", None)),
            "risk_weight": _number(getattr(allocation, "risk_weight", None)),
            "resource_conflict_count": len(conflicts),
            "resource_conflicts": tuple({
                "resource_id": getattr(item, "resource_id", None),
                "resource_kind": _enum_text(getattr(item, "resource_kind", None)),
                "incident_ids": tuple(getattr(item, "incident_ids", ())),
                "capacity": getattr(item, "capacity", None),
            } for item in conflicts),
            "unassigned_incidents": tuple(getattr(allocation, "unassigned_incidents", ()) or ()),
            "warnings": tuple(getattr(allocation, "warnings", ()) or ()),
        }

    @staticmethod
    def _recovery_summary(recovery):
        if recovery is None:
            return None
        event = getattr(recovery, "event", None)
        changes = getattr(recovery, "reassigned_resources", ()) or ()
        return {
            "event_id": getattr(event, "event_id", None),
            "event_type": getattr(event, "event_type", None),
            "event_entity_id": getattr(event, "entity_id", None),
            "event_applied": getattr(recovery, "event_applied", None),
            "recovery_policy": _enum_text(getattr(recovery, "recovery_policy", None)),
            "success": getattr(recovery, "success", None),
            "solver_status": getattr(recovery, "solver_status", None),
            "affected_incidents": tuple(getattr(recovery, "affected_incidents", ()) or ()),
            "unchanged_assignments": tuple(getattr(recovery, "unchanged_assignments", ()) or ()),
            "resource_changes": tuple({
                "incident_id": getattr(change, "incident_id", None),
                "resource_kind": _enum_text(getattr(change, "resource_kind", None)),
                "previous_resource_id": getattr(change, "previous_resource_id", None),
                "proposed_resource_id": getattr(change, "proposed_resource_id", None),
                "reason": getattr(change, "reason", None),
            } for change in changes),
            "limitations": tuple(getattr(recovery, "warnings", ()) or ()),
        }

    @staticmethod
    def _equity_context(report):
        if report is None or not hasattr(report, "regional_results") or not hasattr(report, "aggregate_metrics"):
            return None
        aggregate = report.aggregate_metrics
        return {
            "coverage_gap": _number(getattr(aggregate, "coverage_gap", None)),
            "coverage_ratio": _number(getattr(aggregate, "coverage_ratio", None)),
            "nominal_time_disparity_seconds": _number(getattr(aggregate, "nominal_time_disparity_seconds", None)),
            "regions": tuple({
                "region_id": region_id,
                "coverage_rate": _number(getattr(metric, "coverage_rate", None)),
                "mean_nominal_care_time_seconds": _number(getattr(metric, "mean_nominal_care_time_seconds", None)),
                "unassigned_incidents": getattr(metric, "unassigned_incidents", None),
            } for region_id, metric in sorted(report.regional_results.items())),
            "scope_note": "Regional descriptive context; it did not alter individual assignments.",
        }

    @staticmethod
    def _desert_context(report):
        if report is None or not hasattr(report, "baseline_regional_accessibility"):
            return None
        return {
            "underserved_region_ids": tuple(getattr(report, "underserved_region_ids", ())),
            "severity_ranking": tuple(getattr(report, "severity_ranking", ())),
            "regions": tuple({
                "region_id": region_id,
                "accessibility_rate": _number(getattr(metric, "accessibility_rate", None)),
                "mean_nearest_response_seconds": _number(getattr(metric, "mean_nearest_response_seconds", None)),
                "status": getattr(metric, "status", None),
            } for region_id, metric in sorted(report.baseline_regional_accessibility.items())),
            "placement_tradeoffs": tuple({
                "placement_id": getattr(getattr(item, "placement", None), "placement_id", None),
                "improved_regions": tuple(getattr(item, "improved_regions", ())),
                "deteriorated_regions": tuple(getattr(item, "deteriorated_regions", ())),
                "remaining_underserved_regions": tuple(getattr(item, "remaining_underserved_regions", ())),
            } for item in getattr(report, "candidate_evaluations", ())),
            "scope_note": "Modeled regional network access; not a dispatch or deployment recommendation.",
        }

    @staticmethod
    def _selection_basis(status, selected, alternatives):
        if status == "OPTIMAL":
            if alternatives and any("global feasibility not established" in item.comparison_scope
                                    for item in alternatives):
                return (
                    "CP-SAT reported OPTIMAL for the global allocation objective and constraints; "
                    "listed per-incident alternatives are candidates only and were not proven globally feasible."
                )
            lower_costs = [item.objective_value for item in alternatives if item.objective_value is not None]
            selected_cost = _number(getattr(selected, "objective_value", None))
            if lower_costs and selected_cost is not None:
                return (
                    "CP-SAT reported OPTIMAL for the modeled objective and supplied constraints; "
                    f"the lowest-cost exposed alternative costs {min(lower_costs):g} seconds "
                    f"versus selected cost {selected_cost:g} seconds."
                )
            return "CP-SAT reported OPTIMAL for the modeled objective and supplied constraints."
        if status == "FEASIBLE":
            return "CP-SAT reported FEASIBLE; optimality is not established."
        if status is not None:
            return f"Solver status {status!r} does not establish an optimal assignment."
        return "Solver status unavailable; selection basis cannot be confirmed."

    @staticmethod
    def _narrative(allocation, pathways, unassigned, recovery):
        result = []
        status = getattr(allocation, "solver_status", None)
        if status == "OPTIMAL":
            result.append("The solver reports an optimal solution for its modeled objective and constraints.")
        elif status == "FEASIBLE":
            result.append("The solver reports a feasible solution; optimality is not established.")
        elif status:
            result.append(f"Solver status is {status}; do not interpret the result as an optimized feasible assignment.")
        if pathways:
            result.append(f"The result exposes {len(pathways)} selected incident pathway(s).")
        if unassigned:
            result.append(f"Unassigned incidents: {', '.join(sorted(unassigned))}.")
        if recovery is not None:
            result.append("Recovery context describes the event and changes reported by Phase 6; no additional event was inferred.")
        return tuple(result)

    @staticmethod
    def _provenance(result, supplied):
        values = []
        if supplied:
            values.append(supplied)
        for name in ("input_provenance", "simulation"):
            value = getattr(result, name, None)
            if isinstance(value, str) and value:
                values.append(value)
            elif name == "simulation" and value is True:
                values.append("result includes simulated resource information")
        if not values:
            values.append("input provenance not exposed")
        return tuple(dict.fromkeys(values))


def _resource_id(candidate):
    resource = getattr(candidate, "resource", None) if candidate is not None else None
    return getattr(resource, "resource_id", None)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _enum_text(value):
    return getattr(value, "value", value) if value is not None else None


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
