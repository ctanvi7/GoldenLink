"""End-to-end synthetic research workflow with an optional solver stage.

The workflow builds Phase 1–2 inputs, then lazily loads Phases 3–11. If the
OR-Tools dependency is missing, it returns a truthful partial report after
matching instead of substituting a heuristic for GoldenLink optimization.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any, Mapping

from .capability_matching import (
    CapabilityMatcher, ConfirmationStatus, ResourceInfo, ResourceStatus,
)
from .models import Coordinate, Incident, Resource, ResourceKind
from .rescue_graph import RescueGraph


@dataclass(frozen=True, slots=True)
class WorkflowConfig:
    """Reproducible settings for the built-in synthetic workflow."""

    scenario_id: str = "goldenlink-demo-v1"
    seed: int = 2027
    include_regional_analysis: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.scenario_id, str) or not self.scenario_id.strip():
            raise ValueError("scenario_id must be a non-empty string")
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise ValueError("seed must be an integer")
        if not isinstance(self.include_regional_analysis, bool):
            raise ValueError("include_regional_analysis must be a boolean")


@dataclass(frozen=True, slots=True)
class SyntheticCase:
    """Inputs constructed for the demonstration, before optimization."""

    incident: Incident
    resources: tuple[Resource, ...]
    graph: RescueGraph
    matching_result: object
    location_nodes: dict[str, str]
    hospital_nodes: dict[str, str]
    incident_node: str


@dataclass(frozen=True, slots=True)
class WorkflowResult:
    """Execution state and structured outputs for one workflow invocation."""

    status: str
    scenario_id: str
    seed: int
    provenance: str
    methods_attempted: tuple[str, ...]
    methods_executed: tuple[str, ...]
    methods_unavailable: tuple[str, ...]
    solver_status: str | None
    dependency_limitations: tuple[str, ...]
    outputs: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Return standard JSON-compatible values."""
        return _plain(self)

    def export_json(self, path: str | Path) -> Path:
        """Write this result as formatted UTF-8 JSON and return the path."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True), encoding="utf-8")
        return target


def build_synthetic_case(config: WorkflowConfig | None = None) -> SyntheticCase:
    """Build and capability-match a fixed, labeled, non-clinical demo case."""
    settings = config or WorkflowConfig()
    incident = Incident("demo-incident", Coordinate(13.08, 80.27), requirements={"demo-service-label"})
    resources = (
        Resource("demo-ambulance", ResourceKind.AMBULANCE, Coordinate(13.09, 80.27), {"demo-service-label"}),
        Resource("demo-responder", ResourceKind.RESPONDER, Coordinate(13.10, 80.28), {"demo-service-label"}),
        Resource("demo-hospital", ResourceKind.HOSPITAL, Coordinate(13.07, 80.29), {"demo-service-label"}),
    )
    incident_node = "incident"
    location_nodes = {resource.resource_id: resource.resource_id for resource in resources}
    graph = RescueGraph()
    graph.add_location(incident_node, incident.location)
    for resource in resources:
        graph.add_location(location_nodes[resource.resource_id], resource.location)
    graph.add_route("demo-ambulance", incident_node, 180.0)
    graph.add_route("demo-responder", incident_node, 240.0)
    graph.add_route(incident_node, "demo-hospital", 360.0)

    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    resource_info = {
        resource.resource_id: ResourceInfo(
            status=ResourceStatus.AVAILABLE,
            confirmation=ConfirmationStatus.SIMULATED,
            observed_at=now,
            hospital_ready=True if resource.kind == ResourceKind.HOSPITAL else None,
        )
        for resource in resources
    }
    matching = CapabilityMatcher(graph).match(
        incident, resources, incident_node_id=incident_node,
        location_nodes=location_nodes, resource_info=resource_info, now=now,
    )
    return SyntheticCase(incident, resources, graph, matching, location_nodes,
                         {"demo-hospital": "demo-hospital"}, incident_node)


def run_research_workflow(config: WorkflowConfig | None = None) -> WorkflowResult:
    """Run core matching and, when possible, Phases 3–11 without fallbacks."""
    settings = config or WorkflowConfig()
    case = build_synthetic_case(settings)
    provenance = "fixed synthetic demonstration; no empirical or clinical data"
    outputs: dict[str, Any] = {
        "capability_matching": _plain(case.matching_result),
        "scenario": {"incident_id": case.incident.incident_id,
                     "resource_ids": [r.resource_id for r in case.resources],
                     "modeled_edge_times_seconds": [180.0, 240.0, 360.0]},
    }
    attempted = ["phase1_graph", "phase2_capability_matching", "phase3_single_incident_optimization",
                 "phase4_allocation", "phase5_uncertainty_optimization", "phase6_failure_recovery",
                 "phase7_regional_analysis", "phase8_desert_mapping", "phase9_explainability",
                 "phase10_benchmark", "phase11_ablation"]
    executed = ["phase1_graph", "phase2_capability_matching"]
    unavailable: list[str] = []
    limitations: list[str] = []
    solver_status = None
    if importlib.util.find_spec("ortools") is None:
        unavailable.extend(("phase3_single_incident_optimization", "phase4_allocation",
                            "phase9_explainability", "phase10_benchmark", "phase11_ablation"))
        limitations.extend(("OR-Tools is unavailable; solver-dependent optimization and allocation stages were not run.",
                            "Phase 5 uncertainty inputs and a Phase 6 failure event were not configured.",
                            "Phase 7 allocation analysis and Phase 8 desert mapping were not run because the workflow produced no solver allocation and no grid evaluation was configured."))
        return WorkflowResult("PARTIAL", settings.scenario_id, settings.seed, provenance,
            tuple(attempted), tuple(executed), tuple(unavailable), None, tuple(limitations), outputs)

    try:
        from .rescue_optimizer import RescuePathOptimizer
        from .multi_incident_optimizer import MultiIncidentOptimizer
        from .explainable_optimization import OptimizationExplainer
        from .research_benchmark import BenchmarkRunner, BenchmarkScenario
        from .ablation_studies import AblationRunner

        optimizer = RescuePathOptimizer(case.graph)
        pathways = optimizer.generate_pathway_candidates(
            case.matching_result, incident_node_id=case.incident_node,
            hospital_nodes=case.hospital_nodes,
        )
        single = optimizer.optimize(case.matching_result,
            incident_node_id=case.incident_node, hospital_nodes=case.hospital_nodes)
        multi_optimizer = MultiIncidentOptimizer(case.graph)
        allocation = multi_optimizer.optimize(
            (case.incident,), {case.incident.incident_id: case.matching_result},
            incident_nodes={case.incident.incident_id: case.incident_node},
            hospital_nodes=case.hospital_nodes,
        )
        solver_status = str(getattr(allocation.solver_status, "value", allocation.solver_status))
        executed.extend(("phase3_single_incident_optimization", "phase4_allocation"))
        outputs["phase3"] = _plain(single)
        outputs["phase4"] = _plain(allocation)
        explanation = OptimizationExplainer().explain(
            allocation, matching_results={case.incident.incident_id: case.matching_result},
            input_provenance=provenance,
        )
        outputs["phase9_explainability"] = explanation.to_dict()
        executed.append("phase9_explainability")
        regions = ()
        incident_regions = {}
        if settings.include_regional_analysis:
            from .rescue_equity import RegionDefinition
            regions = (RegionDefinition("demo-region", demand_weight=1.0),)
            incident_regions = {case.incident.incident_id: "demo-region"}
        scenario = BenchmarkScenario(
            settings.scenario_id, (case.incident,), case.resources,
            {case.incident.incident_id: pathways.pathways},
            {case.incident.incident_id: case.matching_result},
            incident_nodes={case.incident.incident_id: case.incident_node},
            hospital_nodes=case.hospital_nodes, regions=regions,
            incident_regions=incident_regions, seed=settings.seed, provenance=provenance,
        )
        benchmark_runner = BenchmarkRunner(multi_optimizer)
        benchmark = benchmark_runner.run((scenario,))
        ablation = AblationRunner(benchmark_runner).run((scenario,))
        outputs["phase10_benchmark"] = benchmark.to_dict()
        outputs["phase11_ablation"] = ablation.to_dict()
        executed.extend(("phase10_benchmark", "phase11_ablation"))
        if settings.include_regional_analysis:
            executed.append("phase7_regional_analysis")
        limitations.extend(("Phase 5 uncertainty-aware selection was not configured in this fixed nominal-time demonstration.",
                            "Phase 6 failure recovery was not run because no simulated failure event was configured.",
                            "Phase 8 rescue-desert mapping was not run because no service grid was configured."))
        benchmark_solver_failures = [result for result in benchmark.results
                                     if result.strategy == "goldenlink_joint"
                                     and result.solver_status in {"UNAVAILABLE", "ERROR"}]
        if benchmark_solver_failures:
            unavailable.append("phase10_goldenlink_joint")
            limitations.extend(benchmark.warnings)
        return WorkflowResult("PARTIAL" if unavailable else "COMPLETE", settings.scenario_id,
            settings.seed, provenance,
            tuple(attempted), tuple(executed), tuple(unavailable), solver_status,
            tuple(limitations), outputs)
    except ImportError as error:
        unavailable.extend(("phase3_single_incident_optimization", "phase4_allocation",
                            "phase9_explainability", "phase10_benchmark", "phase11_ablation"))
        limitations.extend((f"Optional solver workflow import failed: {error}",
                            "Phase 5 uncertainty and Phase 6 failure inputs were not configured.",
                            "Phase 8 desert mapping was not configured."))
        return WorkflowResult("PARTIAL", settings.scenario_id, settings.seed, provenance,
            tuple(attempted), tuple(executed), tuple(unavailable), solver_status,
            tuple(limitations), outputs)


def main() -> None:
    """Command-line entry for the default synthetic research workflow."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario-id", default="goldenlink-demo-v1")
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--output", type=Path, default=Path("results/goldenlink-workflow.json"))
    parser.add_argument("--no-regional-analysis", action="store_true")
    args = parser.parse_args()
    result = run_research_workflow(WorkflowConfig(args.scenario_id, args.seed,
                                                  not args.no_regional_analysis))
    path = result.export_json(args.output)
    print(f"Workflow status: {result.status}")
    print(f"Executed: {', '.join(result.methods_executed)}")
    if result.methods_unavailable:
        print(f"Unavailable: {', '.join(result.methods_unavailable)}")
    print(f"JSON report: {path}")


def _plain(value: Any) -> Any:
    if hasattr(value, "__dataclass_fields__"):
        return {name: _plain(getattr(value, name)) for name in value.__dataclass_fields__}
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_plain(item) for item in value]
    if hasattr(value, "value"):
        return value.value
    if hasattr(value, "to_dict"):
        return _plain(value.to_dict())
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


if __name__ == "__main__":
    main()
