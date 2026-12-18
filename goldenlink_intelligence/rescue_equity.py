"""Regional coverage and fairness measurements for synthetic dispatch results.

This module evaluates completed allocations; it does not change dispatch
decisions. All regions, weights, group labels, mappings, and targets are
caller-supplied scenario inputs, not inferred population or clinical data.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median
from types import MappingProxyType
from typing import Mapping, Sequence

from .models import Incident, Resource, ResourceKind


@dataclass(frozen=True, slots=True)
class RegionDefinition:
    """Caller-defined service region and optional synthetic weighting data."""

    region_id: str
    label: str | None = None
    population_weight: float | None = None
    demand_weight: float | None = None
    service_target_seconds: float | None = None
    graph_node_ids: tuple[str, ...] = ()
    group_label: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.region_id, str) or not self.region_id.strip():
            raise ValueError("region_id must be a non-empty string")
        for name in ("label", "group_label"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string or None")
        for name in ("population_weight", "demand_weight", "service_target_seconds"):
            value = getattr(self, name)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0
            ):
                raise ValueError(f"{name} must be finite and non-negative or None")
        if not isinstance(self.graph_node_ids, tuple) or any(
            not isinstance(node, str) or not node.strip() for node in self.graph_node_ids
        ):
            raise ValueError("graph_node_ids must be a tuple of non-empty strings")


@dataclass(frozen=True, slots=True)
class RegionalMetrics:
    """Outcome metrics for one region, with explicit denominator fields."""

    region_id: str
    label: str | None
    group_label: str | None
    incident_count: int
    assigned_incidents: int
    unassigned_incidents: int
    coverage_rate: float | None
    coverage_denominator: int
    demand_weight: float | None
    population_weight: float | None
    mean_nominal_care_time_seconds: float | None
    median_nominal_care_time_seconds: float | None
    percentile_nominal_care_time_seconds: float | None
    mean_conservative_care_time_seconds: float | None
    conservative_estimate_count: int
    available_ambulances: int
    available_responders: int
    utilized_ambulances: int
    utilized_responders: int
    hospital_assignment_distribution: Mapping[str, int]
    service_target_seconds: float | None
    service_target_violations: int
    service_target_denominator: int
    mean_absolute_target_deviation_seconds: float | None
    feasibility_failure_categories: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class AggregateMetrics:
    """Transparent aggregate coverage, target, and disparity summaries."""

    incident_count: int
    assigned_incidents: int
    unassigned_incidents: int
    overall_coverage_rate: float | None
    population_weighted_coverage_rate: float | None
    demand_weighted_coverage_rate: float | None
    coverage_gap: float | None
    coverage_ratio: float | None
    mean_absolute_target_deviation: float | None
    nominal_time_disparity_seconds: float | None
    conservative_time_disparity_seconds: float | None


@dataclass(frozen=True, slots=True)
class RescueEquityReport:
    """Regional outcomes, fairness metrics, warnings, and input provenance."""

    regional_results: Mapping[str, RegionalMetrics]
    aggregate_metrics: AggregateMetrics
    unassigned_incident_breakdown: Mapping[str, tuple[str, ...]]
    incident_class_results: Mapping[str, Mapping[str, float | int | None]]
    group_results: Mapping[str, Mapping[str, float | int | None]]
    warnings: tuple[str, ...]
    interpretation_notes: tuple[str, ...]
    input_provenance: tuple[str, ...]
    percentile: float
    allocation_status: str | None


class RescueEquityAnalyzer:
    """Compute region-level coverage and descriptive fairness indicators."""

    def analyze(
        self,
        incidents: Sequence[Incident],
        regions: Sequence[RegionDefinition],
        incident_regions: Mapping[str, str],
        allocation_or_recovery: object,
        *,
        resources: Sequence[Resource] = (),
        resource_regions: Mapping[str, str] | None = None,
        uncertainty_estimates: Mapping[str, object] | None = None,
        service_targets: Mapping[str, float] | None = None,
        incident_classes: Mapping[str, str] | None = None,
        percentile: float = 90.0,
        input_provenance: str = "caller-supplied synthetic scenario",
    ) -> RescueEquityReport:
        """Analyze an allocation or Phase 6 RecoveryReport.

        Coverage denominator is the count of incidents mapped to the region.
        Zero-demand regions have ``coverage_rate=None`` and are excluded from
        regional gap/ratio and weighted-coverage calculations. Weighted
        coverage is ``sum(weight_r * coverage_r) / sum(weight_r)`` across
        defined regions with a supplied weight. Coverage gap is maximum minus
        minimum regional coverage; coverage ratio is minimum divided by maximum
        (undefined if the maximum is zero). Target deviation is the mean of
        region-level mean ``abs(nominal_time - target_seconds)``. Time disparity
        is maximum minus minimum regional mean nominal or conservative time.
        Percentiles use linear interpolation between adjacent sorted values.
        """
        incident_list = self._validate_incidents(incidents)
        region_list = self._validate_regions(regions)
        resource_list = self._validate_resources(resources)
        ids = {incident.incident_id for incident in incident_list}
        region_map = {region.region_id: region for region in region_list}
        incident_region_map = self._validate_region_mapping(incident_regions, ids, region_map, "incident_regions")
        resource_ids = {resource.resource_id for resource in resource_list}
        resource_region_map = self._validate_region_mapping(
            {} if resource_regions is None else resource_regions,
            resource_ids,
            region_map,
            "resource_regions",
        )
        if isinstance(percentile, bool) or not isinstance(percentile, (int, float)) or not math.isfinite(percentile) or not 0 <= percentile <= 100:
            raise ValueError("percentile must be between 0 and 100")
        if not isinstance(input_provenance, str) or not input_provenance.strip():
            raise ValueError("input_provenance must be a non-empty string")
        targets = self._validate_targets({} if service_targets is None else service_targets, region_map)
        classes = self._validate_classes({} if incident_classes is None else incident_classes, ids)
        estimates = {} if uncertainty_estimates is None else uncertainty_estimates
        if not isinstance(estimates, Mapping) or not set(estimates) <= ids:
            raise ValueError("uncertainty_estimates must map supplied incident IDs to estimates")

        allocation, recovery_warnings = self._select_allocation(allocation_or_recovery)
        selected = getattr(allocation, "selected_pathways", None) if allocation is not None else None
        selected = {} if selected is None else selected
        if not isinstance(selected, Mapping):
            raise ValueError("allocation.selected_pathways must be a mapping")
        status = getattr(allocation, "solver_status", None)
        warnings = list(recovery_warnings)
        if allocation is None:
            warnings.append("allocation_unavailable")
        selected_ids = set(selected)
        unknown_selected = selected_ids - ids
        if unknown_selected:
            warnings.append(f"allocation_contains_unknown_incidents:{','.join(sorted(unknown_selected))}")
        unmapped_incidents = ids - set(incident_region_map)
        if unmapped_incidents:
            warnings.append(f"incidents_missing_region_mapping:{','.join(sorted(unmapped_incidents))}")
        unmapped_resources = resource_ids - set(resource_region_map)
        if unmapped_resources:
            warnings.append(f"resources_missing_region_mapping:{','.join(sorted(unmapped_resources))}")
        if not selected:
            warnings.append("allocation_has_no_selected_pathways")
        if not estimates and getattr(allocation, "pathway_time_estimates", None):
            estimates = allocation.pathway_time_estimates
        if not estimates:
            warnings.append("conservative_time_estimates_unavailable")

        reasons = getattr(allocation, "infeasibility_reasons", {}) if allocation is not None else {}
        recovery_issues = getattr(allocation_or_recovery, "validation_issues", ())
        if hasattr(allocation_or_recovery, "unassigned_incidents"):
            if getattr(allocation_or_recovery, "proposed_allocation", None) is None:
                report_unassigned = set(getattr(allocation, "unassigned_incidents", ())) if allocation else set()
            else:
                report_unassigned = set(getattr(allocation_or_recovery, "unassigned_incidents", ()))
        else:
            report_unassigned = set(getattr(allocation, "unassigned_incidents", ())) if allocation else set()
        unassigned = (ids - selected_ids) | (report_unassigned & ids)
        breakdown: dict[str, tuple[str, ...]] = {}
        for incident_id in sorted(unassigned):
            categories = list(reasons.get(incident_id, ())) if isinstance(reasons, Mapping) else []
            categories.extend(
                issue.category for issue in recovery_issues
                if getattr(issue, "incident_id", None) == incident_id
            )
            if not categories:
                categories.append("unassigned_or_missing_from_allocation")
            breakdown[incident_id] = tuple(sorted(set(categories)))

        region_incidents: dict[str, list[str]] = {region_id: [] for region_id in region_map}
        for incident_id, region_id in incident_region_map.items():
            region_incidents[region_id].append(incident_id)
        resources_by_region_kind: dict[tuple[str, ResourceKind], list[Resource]] = {}
        for resource in resource_list:
            region_id = resource_region_map.get(resource.resource_id)
            if region_id is not None:
                resources_by_region_kind.setdefault((region_id, resource.kind), []).append(resource)

        utilized: dict[tuple[str, ResourceKind], set[str]] = {}
        assigned_resource_ids: set[str] = set()
        hospital_by_incident: dict[str, str] = {}
        nominal_by_region: dict[str, list[float]] = {region_id: [] for region_id in region_map}
        conservative_by_region: dict[str, list[float]] = {region_id: [] for region_id in region_map}
        failure_categories: dict[str, dict[str, int]] = {region_id: {} for region_id in region_map}
        failure_by_incident: dict[str, set[str]] = {
            incident_id: set(categories) for incident_id, categories in breakdown.items()
        }
        for issue in recovery_issues:
            incident_id = getattr(issue, "incident_id", None)
            category = getattr(issue, "category", None)
            if incident_id in ids and isinstance(category, str) and category:
                failure_by_incident.setdefault(incident_id, set()).add(category)
        for incident_id, categories in failure_by_incident.items():
            region_id = incident_region_map.get(incident_id)
            if region_id is None:
                continue
            for category in categories:
                counts = failure_categories[region_id]
                counts[category] = counts.get(category, 0) + 1

        for incident_id, pathway in selected.items():
            region_id = incident_region_map.get(incident_id)
            if region_id is None or incident_id not in ids:
                continue
            nominal = self._nominal_time(pathway)
            if nominal is None:
                warnings.append(f"nominal_pathway_time_missing:{incident_id}")
            else:
                nominal_by_region[region_id].append(nominal)
            estimate = estimates.get(incident_id)
            upper = getattr(estimate, "upper", None) if estimate is not None else None
            if self._valid_time(upper):
                conservative_by_region[region_id].append(float(upper))
            for kind, candidate in self._pathway_resources(pathway):
                resource_id = candidate.resource.resource_id
                assigned_resource_ids.add(resource_id)
                mapped_region = resource_region_map.get(resource_id, region_id)
                utilized.setdefault((mapped_region, kind), set()).add(resource_id)
                if kind == ResourceKind.HOSPITAL:
                    hospital_by_incident[incident_id] = resource_id

        missing_assigned_resources = assigned_resource_ids - resource_ids
        if missing_assigned_resources:
            warnings.append(f"assigned_resources_missing_from_resource_input:{','.join(sorted(missing_assigned_resources))}")
        if classes and set(classes) != ids:
            warnings.append(f"incidents_missing_class_mapping:{','.join(sorted(ids - set(classes)))}")

        if any(not self._valid_time(getattr(estimate, "upper", None)) for estimate in estimates.values()):
            warnings.append("some_uncertainty_estimates_missing_upper_bound")

        regional: dict[str, RegionalMetrics] = {}
        regional_time_means: list[float] = []
        regional_upper_means: list[float] = []
        target_deviations: list[float] = []
        for region_id, definition in region_map.items():
            incident_ids = region_incidents[region_id]
            assigned = sum(incident_id in selected_ids for incident_id in incident_ids)
            total = len(incident_ids)
            rate = assigned / total if total else None
            nominal_values = nominal_by_region[region_id]
            upper_values = conservative_by_region[region_id]
            nominal_mean = self._mean(nominal_values)
            if nominal_mean is not None:
                regional_time_means.append(nominal_mean)
            upper_mean = self._mean(upper_values)
            if upper_mean is not None:
                regional_upper_means.append(upper_mean)
            target = targets.get(region_id, definition.service_target_seconds)
            target_denominator = len(nominal_values) if target is not None else 0
            violations = sum(value > target for value in nominal_values) if target is not None else 0
            target_deviation = self._mean([abs(value - target) for value in nominal_values]) if target is not None else None
            if target_deviation is not None:
                target_deviations.append(target_deviation)
            hospital_distribution: dict[str, int] = {}
            for incident_id in incident_ids:
                hospital_id = hospital_by_incident.get(incident_id)
                if hospital_id:
                    hospital_distribution[hospital_id] = hospital_distribution.get(hospital_id, 0) + 1
            regional[region_id] = RegionalMetrics(
                region_id, definition.label, definition.group_label, total, assigned, total - assigned,
                rate, total, definition.demand_weight, definition.population_weight,
                nominal_mean, median(nominal_values) if nominal_values else None,
                self._quantile(nominal_values, float(percentile)), upper_mean, len(upper_values),
                sum(resource.available for resource in resources_by_region_kind.get((region_id, ResourceKind.AMBULANCE), ())),
                sum(resource.available for resource in resources_by_region_kind.get((region_id, ResourceKind.RESPONDER), ())),
                len(utilized.get((region_id, ResourceKind.AMBULANCE), set())),
                len(utilized.get((region_id, ResourceKind.RESPONDER), set())),
                MappingProxyType(hospital_distribution), target, violations, target_denominator,
                target_deviation,
                MappingProxyType(failure_categories[region_id]),
            )

        active = [item for item in regional.values() if item.coverage_rate is not None]
        rates = [item.coverage_rate for item in active if item.coverage_rate is not None]
        gap = max(rates) - min(rates) if rates else None
        ratio = (min(rates) / max(rates)) if rates and max(rates) > 0 else None
        population_weighted = self._weighted_coverage(active, "population_weight")
        demand_weighted = self._weighted_coverage(active, "demand_weight")
        nominal_disparity = max(regional_time_means) - min(regional_time_means) if regional_time_means else None
        upper_disparity = max(regional_upper_means) - min(regional_upper_means) if regional_upper_means else None
        total_incidents = sum(item.incident_count for item in regional.values())
        assigned_count = sum(item.assigned_incidents for item in regional.values())
        aggregate = AggregateMetrics(
            total_incidents, assigned_count, total_incidents - assigned_count,
            assigned_count / total_incidents if total_incidents else None,
            population_weighted, demand_weighted, gap, ratio,
            self._mean(target_deviations), nominal_disparity, upper_disparity,
        )
        class_results = self._class_metrics(classes, incident_region_map, selected, incident_list)
        group_results = self._group_metrics(regional)
        if any(item.incident_count == 0 for item in regional.values()):
            warnings.append("zero_demand_regions_excluded_from_coverage_comparisons")
        if any(item.coverage_rate is None for item in regional.values()):
            warnings.append("zero_demand_regions_have_undefined_coverage")
        if any(item.population_weight is None for item in active):
            warnings.append("population_weighted_coverage_omits_regions_without_population_weight")
        if any(item.demand_weight is None for item in active):
            warnings.append("demand_weighted_coverage_omits_regions_without_demand_weight")
        provenance = [input_provenance]
        if bool(getattr(allocation, "simulation", False)):
            provenance.append("allocation_contains_simulated_resource_information")
        if any(bool(getattr(estimate, "synthetic_uncertainty", False)) for estimate in estimates.values()):
            provenance.append("synthetic_uncertainty_estimates_supplied")
        notes = (
            "Coverage denominator is mapped incident count within each region; zero-demand regions have undefined coverage.",
            "Coverage gap = max(region coverage) - min(region coverage); coverage ratio = min/max when max > 0.",
            "Weighted coverage = sum(region weight × coverage) / sum(region weights) for regions with mapped incidents and supplied weights.",
            "Target deviation = mean of each eligible region's mean absolute nominal-time difference from its caller-supplied target.",
            "Nominal and conservative time disparity = max(region mean time) - min(region mean time) over regions with that estimate.",
            "Coverage gap, ratio, weighted coverage, target deviation, and time disparity describe different trade-offs; none is a universal fairness criterion.",
            "Modeled pathway durations are operational estimates, not clinical outcomes or real-world equity validation.",
            "The analyzer does not change the Phase 4 objective or assignment.",
        )
        return RescueEquityReport(
            MappingProxyType(regional), aggregate, MappingProxyType(breakdown),
            MappingProxyType(class_results), MappingProxyType(group_results),
            tuple(dict.fromkeys(warnings)), notes,
            tuple(dict.fromkeys(provenance)), float(percentile), status,
        )

    @staticmethod
    def _select_allocation(value: object) -> tuple[object | None, list[str]]:
        if value is None:
            return None, ["allocation_input_is_none"]
        if hasattr(value, "proposed_allocation"):
            allocation = getattr(value, "proposed_allocation")
            if allocation is None:
                allocation = getattr(value, "previous_allocation", None)
                return allocation, ["recovery_has_no_proposed_allocation_used_previous_if_available"]
            return allocation, []
        if hasattr(value, "selected_pathways"):
            return value, []
        raise ValueError("allocation_or_recovery must expose selected_pathways or proposed_allocation")

    @staticmethod
    def _nominal_time(pathway: object) -> float | None:
        value = getattr(pathway, "estimated_time_to_appropriate_care", None)
        if value is None:
            value = getattr(pathway, "objective_value", None)
        return float(value) if RescueEquityAnalyzer._valid_time(value) else None

    @staticmethod
    def _valid_time(value: object) -> bool:
        return (not isinstance(value, bool) and isinstance(value, (int, float))
                and math.isfinite(value) and value >= 0)

    @staticmethod
    def _pathway_resources(pathway: object):
        for kind, name in ((ResourceKind.AMBULANCE, "ambulance"),
                           (ResourceKind.RESPONDER, "responder"),
                           (ResourceKind.HOSPITAL, "hospital")):
            candidate = getattr(pathway, name, None)
            if candidate is not None and getattr(candidate, "resource", None) is not None:
                yield kind, candidate

    @staticmethod
    def _validate_incidents(incidents: Sequence[Incident]) -> tuple[Incident, ...]:
        if not isinstance(incidents, Sequence) or isinstance(incidents, (str, bytes)):
            raise ValueError("incidents must be a sequence")
        if any(not isinstance(item, Incident) for item in incidents):
            raise ValueError("incidents must contain Incident values")
        if len({item.incident_id for item in incidents}) != len(incidents):
            raise ValueError("incident IDs must be unique")
        return tuple(incidents)

    @staticmethod
    def _validate_regions(regions: Sequence[RegionDefinition]) -> tuple[RegionDefinition, ...]:
        if not isinstance(regions, Sequence) or not regions:
            raise ValueError("regions must be a non-empty sequence")
        if any(not isinstance(item, RegionDefinition) for item in regions):
            raise ValueError("regions must contain RegionDefinition values")
        if len({item.region_id for item in regions}) != len(regions):
            raise ValueError("region IDs must be unique")
        return tuple(regions)

    @staticmethod
    def _validate_resources(resources: Sequence[Resource]) -> tuple[Resource, ...]:
        if not isinstance(resources, Sequence) or isinstance(resources, (str, bytes)):
            raise ValueError("resources must be a sequence")
        if any(not isinstance(item, Resource) for item in resources):
            raise ValueError("resources must contain Resource values")
        if len({item.resource_id for item in resources}) != len(resources):
            raise ValueError("resource IDs must be unique")
        return tuple(resources)

    @staticmethod
    def _validate_region_mapping(mapping, entity_ids, regions, name):
        if not isinstance(mapping, Mapping):
            raise ValueError(f"{name} must be a mapping")
        if not set(mapping) <= entity_ids:
            raise ValueError(f"{name} contains unknown entity IDs")
        if any(not isinstance(region_id, str) or region_id not in regions for region_id in mapping.values()):
            raise ValueError(f"{name} values must reference defined regions")
        return dict(mapping)

    @staticmethod
    def _validate_targets(targets, regions):
        if not isinstance(targets, Mapping) or not set(targets) <= set(regions):
            raise ValueError("service_targets must map defined region IDs to seconds")
        result = {}
        for region_id, value in targets.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError("service targets must be finite and non-negative")
            result[region_id] = float(value)
        return result

    @staticmethod
    def _validate_classes(classes, incident_ids):
        if not isinstance(classes, Mapping) or not set(classes) <= incident_ids:
            raise ValueError("incident_classes must map supplied incident IDs to labels")
        if any(not isinstance(label, str) or not label.strip() for label in classes.values()):
            raise ValueError("incident class labels must be non-empty strings")
        return dict(classes)

    @staticmethod
    def _weighted_coverage(regions, weight_attribute):
        weighted = [(getattr(region, weight_attribute), region.coverage_rate)
                    for region in regions if getattr(region, weight_attribute) is not None]
        denominator = sum(weight for weight, _ in weighted)
        if denominator <= 0:
            return None
        return sum(float(weight) * float(rate) for weight, rate in weighted) / denominator

    @staticmethod
    def _mean(values):
        return sum(values) / len(values) if values else None

    @staticmethod
    def _quantile(values, percentile):
        if not values:
            return None
        ordered = sorted(values)
        position = (len(ordered) - 1) * percentile / 100
        lower = math.floor(position)
        upper = math.ceil(position)
        if lower == upper:
            return ordered[lower]
        return ordered[lower] * (upper - position) + ordered[upper] * (position - lower)

    @staticmethod
    def _class_metrics(classes, incident_regions, selected, incidents):
        grouped: dict[str, list[str]] = {}
        for incident in incidents:
            label = classes.get(incident.incident_id)
            if label is not None:
                grouped.setdefault(label, []).append(incident.incident_id)
        result = {}
        for label, ids in grouped.items():
            assigned = sum(incident_id in selected for incident_id in ids)
            times = [RescueEquityAnalyzer._nominal_time(selected[incident_id])
                     for incident_id in ids if incident_id in selected]
            values = [time_value for time_value in times if time_value is not None]
            result[label] = MappingProxyType({
                "incident_count": len(ids),
                "assigned_incidents": assigned,
                "coverage_rate": assigned / len(ids) if ids else None,
                "mean_nominal_care_time_seconds": RescueEquityAnalyzer._mean(values),
            })
        return result

    @staticmethod
    def _group_metrics(regional):
        grouped = {}
        for item in regional.values():
            if item.group_label is not None:
                grouped.setdefault(item.group_label, []).append(item)
        results = {}
        for label, items in grouped.items():
            incidents = sum(item.incident_count for item in items)
            assigned = sum(item.assigned_incidents for item in items)
            time_pairs = [(item.mean_nominal_care_time_seconds, item.assigned_incidents)
                          for item in items if item.mean_nominal_care_time_seconds is not None]
            time_denominator = sum(count for _, count in time_pairs)
            mean_time = (sum(value * count for value, count in time_pairs) / time_denominator
                         if time_denominator else None)
            results[label] = MappingProxyType({
                "incident_count": incidents,
                "assigned_incidents": assigned,
                "coverage_rate": assigned / incidents if incidents else None,
                "mean_nominal_care_time_seconds": mean_time,
            })
        return results
