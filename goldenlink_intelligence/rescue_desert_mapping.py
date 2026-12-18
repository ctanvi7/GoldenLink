"""Synthetic regional service-access analysis and candidate placement evaluation.

This read-only module compares modeled network accessibility. It does not
recommend real deployments, change dispatch assignments, or encode clinical
thresholds. Demand weights, graph nodes, thresholds, and provenance are supplied
by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from types import MappingProxyType
from typing import Mapping, Sequence

import networkx as nx

from .models import Resource, ResourceKind
from .rescue_equity import RegionDefinition, RescueEquityReport
from .rescue_graph import RescueGraph


@dataclass(frozen=True, slots=True)
class CandidatePlacement:
    """A hypothetical resource and graph node used only for simulation."""

    placement_id: str
    node_id: str
    kind: ResourceKind = ResourceKind.AMBULANCE
    relocate_resource_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("placement_id", "node_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(self.kind, ResourceKind):
            raise ValueError("kind must be a ResourceKind")
        if self.relocate_resource_id is not None and (
            not isinstance(self.relocate_resource_id, str) or not self.relocate_resource_id.strip()
        ):
            raise ValueError("relocate_resource_id must be a non-empty resource ID or None")


@dataclass(frozen=True, slots=True)
class RegionalAccessibility:
    """Baseline or simulated modeled access summary for one region."""

    region_id: str
    demand_node_count: int
    demand_weight: float
    accessible_node_count: int
    accessibility_rate: float | None
    mean_nearest_response_seconds: float | None
    worst_nearest_response_seconds: float | None
    available_resource_count: int
    underserved: bool | None
    deficit_seconds: float | None
    severity_score: float | None
    status: str


@dataclass(frozen=True, slots=True)
class PlacementEvaluation:
    """Change in regional access caused by one hypothetical placement."""

    placement: CandidatePlacement
    regional_accessibility: Mapping[str, RegionalAccessibility]
    regional_accessibility_rate_change: Mapping[str, float | None]
    regional_mean_time_change_seconds: Mapping[str, float | None]
    overall_demand_weighted_accessibility_before: float | None
    overall_demand_weighted_accessibility_after: float | None
    overall_demand_weighted_accessibility_change: float | None
    improved_regions: tuple[str, ...]
    deteriorated_regions: tuple[str, ...]
    remaining_underserved_regions: tuple[str, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RescueDesertReport:
    """Baseline underserved regions and candidate placement comparisons."""

    baseline_regional_accessibility: Mapping[str, RegionalAccessibility]
    underserved_region_ids: tuple[str, ...]
    severity_ranking: tuple[str, ...]
    candidate_evaluations: tuple[PlacementEvaluation, ...]
    warnings: tuple[str, ...]
    input_provenance: str
    assumptions: tuple[str, ...]
    equity_analysis: RescueEquityReport | None = None


class RescueDesertAnalyzer:
    """Measure network access from caller-specified service/resource nodes."""

    def analyze(
        self,
        graph: RescueGraph,
        regions: Sequence[RegionDefinition],
        *,
        resource_nodes: Mapping[str, str],
        resources: Sequence[Resource],
        resource_regions: Mapping[str, str] | None = None,
        candidate_placements: Sequence[CandidatePlacement] = (),
        service_threshold_seconds: float | Mapping[str, float] | None = None,
        accessibility_threshold: float = 1.0,
        input_provenance: str = "caller-supplied synthetic scenario",
        equity_analysis: RescueEquityReport | None = None,
    ) -> RescueDesertReport:
        """Analyze baseline and hypothetical placement effects.

        For each region graph node, modeled response time is the minimum
        directed travel time from an available ambulance/responder. Ambulances
        and responders travel resource-node -> demand-node; hospitals are not
        counted as incident response resources. A node is accessible when its
        modeled time is at most that region's caller-supplied threshold.
        Regional accessibility rate is accessible nodes / demand nodes.

        A region is classified underserved only when it has demand nodes, a
        configured threshold, and accessibility rate below
        ``accessibility_threshold``. Severity score is
        ``demand_weight * (1 - accessibility_rate) * deficit_seconds`` where
        deficit is max(0, worst response - threshold). Missing threshold or
        unreachable data produces an unknown status, not an underserved label.
        """
        if not isinstance(graph, RescueGraph):
            raise ValueError("graph must be a RescueGraph")
        region_list = self._regions(regions)
        resource_list = self._resources(resources)
        resource_map = self._mapping(resource_nodes, "resource_nodes")
        resource_by_id = {item.resource_id: item for item in resource_list}
        if set(resource_map) - set(resource_by_id):
            raise ValueError("resource_nodes contains unknown resource IDs")
        region_by_id = {item.region_id: item for item in region_list}
        resource_region_map = {} if resource_regions is None else self._mapping(resource_regions, "resource_regions")
        if set(resource_region_map) - set(resource_by_id) or any(value not in region_by_id for value in resource_region_map.values()):
            raise ValueError("resource_regions must reference known resources and regions")
        placements = self._placements(candidate_placements, graph, resource_by_id)
        threshold_map = self._thresholds(service_threshold_seconds, region_by_id)
        for region_id, region in region_by_id.items():
            if region_id not in threshold_map and region.service_target_seconds is not None:
                threshold_map[region_id] = float(region.service_target_seconds)
        if isinstance(accessibility_threshold, bool) or not isinstance(accessibility_threshold, (int, float)) or not math.isfinite(accessibility_threshold) or not 0 <= accessibility_threshold <= 1:
            raise ValueError("accessibility_threshold must be between 0 and 1")
        if not isinstance(input_provenance, str) or not input_provenance.strip():
            raise ValueError("input_provenance must be a non-empty string")
        if equity_analysis is not None and not isinstance(equity_analysis, RescueEquityReport):
            raise ValueError("equity_analysis must be a RescueEquityReport or None")

        warnings: list[str] = []
        for region in region_list:
            if not region.graph_node_ids:
                warnings.append(f"region_has_no_graph_demand_nodes:{region.region_id}")
            for node in region.graph_node_ids:
                if node not in graph.location_ids:
                    warnings.append(f"region_graph_node_missing:{region.region_id}:{node}")
        for resource_id, node in resource_map.items():
            if node not in graph.location_ids:
                warnings.append(f"resource_graph_node_missing:{resource_id}:{node}")
        for resource in resource_list:
            if resource.resource_id not in resource_map:
                warnings.append(f"resource_node_mapping_missing:{resource.resource_id}")

        baseline = self._evaluate_all(
            graph, region_list, resource_list, resource_map, resource_region_map,
            (), threshold_map, float(accessibility_threshold), warnings,
        )
        evaluations: list[PlacementEvaluation] = []
        for placement in placements:
            placement_warnings: list[str] = []
            after = self._evaluate_all(
                graph, region_list, resource_list, resource_map, resource_region_map,
                (placement,), threshold_map, float(accessibility_threshold), placement_warnings,
            )
            rate_changes: dict[str, float | None] = {}
            time_changes: dict[str, float | None] = {}
            improved: list[str] = []
            deteriorated: list[str] = []
            for region in region_list:
                before_metric, after_metric = baseline[region.region_id], after[region.region_id]
                if before_metric.accessibility_rate is None or after_metric.accessibility_rate is None:
                    rate_changes[region.region_id] = None
                else:
                    delta = after_metric.accessibility_rate - before_metric.accessibility_rate
                    rate_changes[region.region_id] = delta
                    if delta > 0:
                        improved.append(region.region_id)
                    elif delta < 0:
                        deteriorated.append(region.region_id)
                if before_metric.mean_nearest_response_seconds is None or after_metric.mean_nearest_response_seconds is None:
                    time_changes[region.region_id] = None
                else:
                    delta_time = after_metric.mean_nearest_response_seconds - before_metric.mean_nearest_response_seconds
                    time_changes[region.region_id] = delta_time
                    if delta_time < 0 and region.region_id not in improved:
                        improved.append(region.region_id)
                    elif delta_time > 0 and region.region_id not in deteriorated:
                        deteriorated.append(region.region_id)
            weighted_before = self._weighted_accessibility(baseline, region_by_id)
            weighted_after = self._weighted_accessibility(after, region_by_id)
            evaluations.append(PlacementEvaluation(
                placement, MappingProxyType(after), MappingProxyType(rate_changes),
                MappingProxyType(time_changes), weighted_before, weighted_after,
                (weighted_after - weighted_before) if weighted_before is not None and weighted_after is not None else None,
                tuple(sorted(improved)), tuple(sorted(deteriorated)),
                tuple(sorted(key for key, metric in after.items() if metric.underserved is True)),
                tuple(placement_warnings),
            ))

        underserved = tuple(sorted(key for key, metric in baseline.items() if metric.underserved is True))
        ranking = tuple(sorted(
            underserved,
            key=lambda key: (-(baseline[key].severity_score or 0.0), key),
        ))
        return RescueDesertReport(
            MappingProxyType(baseline), underserved, ranking, tuple(evaluations),
            tuple(dict.fromkeys(warnings)), input_provenance,
            (
                "Access uses shortest directed graph travel time from available ambulance or responder nodes to each region demand node.",
                "No incident demand is inferred from population; demand weights and graph nodes are caller supplied.",
                "Candidate placement adds one hypothetical resource for analysis only and does not mutate resources, graph, allocation, or dispatch state.",
                "A relocation scenario removes the named resource from its baseline node before evaluating its candidate node.",
                "Unreachable nodes are excluded from time means and count as inaccessible when a threshold is supplied.",
                "Severity is a configurable modeled deficit score, not a clinical or deployment recommendation.",
            ),
            equity_analysis,
        )

    @staticmethod
    def _evaluate_all(graph, regions, resources, resource_nodes, resource_regions,
                      placements, thresholds, access_threshold, warnings):
        result: dict[str, RegionalAccessibility] = {}
        for region in regions:
            nodes = [node for node in region.graph_node_ids if node in graph.location_ids]
            times: list[float] = []
            accessible = 0
            for demand_node in nodes:
                candidates: list[float] = []
                for resource in resources:
                    if not resource.available or resource.kind not in (ResourceKind.AMBULANCE, ResourceKind.RESPONDER):
                        continue
                    if any(placement.relocate_resource_id == resource.resource_id for placement in placements):
                        continue
                    node = resource_nodes.get(resource.resource_id)
                    if node is None or node not in graph.location_ids:
                        continue
                    try:
                        candidates.append(graph.shortest_route(node, demand_node).travel_time_seconds)
                    except (nx.NetworkXNoPath, nx.NodeNotFound):
                        continue
                for placement in placements:
                    if placement.kind not in (ResourceKind.AMBULANCE, ResourceKind.RESPONDER):
                        continue
                    if placement.node_id not in graph.location_ids:
                        continue
                    try:
                        candidates.append(graph.shortest_route(placement.node_id, demand_node).travel_time_seconds)
                    except (nx.NetworkXNoPath, nx.NodeNotFound):
                        continue
                if not candidates:
                    warnings.append(f"no_reachable_response_resource:{region.region_id}:{demand_node}")
                    continue
                nearest = min(candidates)
                times.append(nearest)
                threshold = thresholds.get(region.region_id)
                if threshold is not None and nearest <= threshold:
                    accessible += 1
            demand_count = len(region.graph_node_ids)
            threshold = thresholds.get(region.region_id)
            rate = accessible / demand_count if demand_count and threshold is not None else None
            worst = max(times) if times else None
            if demand_count == 0:
                status, underserved, deficit, severity = "no_demand_nodes", None, None, None
            elif len(nodes) < demand_count:
                status, underserved, deficit, severity = "missing_graph_nodes", None, None, None
            elif threshold is None:
                status, underserved, deficit, severity = "threshold_missing", None, None, None
            elif not times:
                status, underserved, deficit, severity = "no_reachable_resource", True, threshold, region.demand_weight or 1.0
            else:
                underserved = bool(rate is not None and rate < access_threshold)
                deficit = max(0.0, worst - threshold) if worst is not None else None
                demand_weight = region.demand_weight if region.demand_weight is not None else 1.0
                severity = demand_weight * (1 - (rate or 0.0)) * (deficit or 0.0) if underserved else 0.0
                status = "underserved" if underserved else "meets_threshold"
            regional_resource_count = sum(
                1 for resource in resources
                if resource.available and resource.kind in (ResourceKind.AMBULANCE, ResourceKind.RESPONDER)
                and not any(placement.relocate_resource_id == resource.resource_id for placement in placements)
                and resource_regions.get(resource.resource_id) == region.region_id
            )
            regional_resource_count += sum(
                1 for placement in placements
                if placement.kind in (ResourceKind.AMBULANCE, ResourceKind.RESPONDER)
                and placement.node_id in region.graph_node_ids
            )
            result[region.region_id] = RegionalAccessibility(
                region.region_id, demand_count, region.demand_weight or 0.0,
                accessible, rate, sum(times) / len(times) if times else None,
                worst, regional_resource_count, underserved, deficit, severity, status,
            )
        return result

    @staticmethod
    def _weighted_accessibility(metrics, regions):
        pairs = [(regions[key].demand_weight, item.accessibility_rate)
                 for key, item in metrics.items()
                 if regions[key].demand_weight is not None and item.accessibility_rate is not None]
        denominator = sum(weight for weight, _ in pairs)
        if denominator <= 0:
            return None
        return sum(weight * rate for weight, rate in pairs) / denominator

    @staticmethod
    def _regions(regions):
        if not isinstance(regions, Sequence) or not regions or any(not isinstance(x, RegionDefinition) for x in regions):
            raise ValueError("regions must be a non-empty sequence of RegionDefinition values")
        if len({x.region_id for x in regions}) != len(regions):
            raise ValueError("region IDs must be unique")
        return tuple(regions)

    @staticmethod
    def _resources(resources):
        if not isinstance(resources, Sequence) or any(not isinstance(x, Resource) for x in resources):
            raise ValueError("resources must be a sequence of Resource values")
        if len({x.resource_id for x in resources}) != len(resources):
            raise ValueError("resource IDs must be unique")
        return tuple(resources)

    @staticmethod
    def _mapping(value, name):
        if not isinstance(value, Mapping) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in value.items()):
            raise ValueError(f"{name} must map string IDs to string node/region IDs")
        return dict(value)

    @classmethod
    def _placements(cls, placements, graph, resource_by_id):
        if not isinstance(placements, Sequence) or any(not isinstance(x, CandidatePlacement) for x in placements):
            raise ValueError("candidate_placements must contain CandidatePlacement values")
        if len({x.placement_id for x in placements}) != len(placements):
            raise ValueError("placement IDs must be unique")
        for placement in placements:
            if placement.node_id not in graph.location_ids:
                raise ValueError(f"candidate location is not in graph: {placement.node_id}")
            if placement.relocate_resource_id is not None:
                resource = resource_by_id.get(placement.relocate_resource_id)
                if resource is None:
                    raise ValueError(f"relocated resource is unknown: {placement.relocate_resource_id}")
                if resource.kind != placement.kind:
                    raise ValueError("relocation placement kind must match the existing resource kind")
        return tuple(placements)

    @staticmethod
    def _thresholds(value, regions):
        if value is None:
            result = {}
        elif isinstance(value, Mapping):
            if not set(value) <= set(regions):
                raise ValueError("service thresholds reference unknown regions")
            result = dict(value)
        else:
            result = {region_id: value for region_id in regions}
        for region_id, threshold in result.items():
            if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold) or threshold < 0:
                raise ValueError(f"service threshold for {region_id} must be finite and non-negative")
            result[region_id] = float(threshold)
        return result
