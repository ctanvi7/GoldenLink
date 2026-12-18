"""Run a compact Phase 11 ablation report on fixed synthetic inputs.

Run with ``python -m examples.phase11_example`` from the repository root.
"""

from goldenlink_intelligence.ablation_studies import AblationRunner
from goldenlink_intelligence.capability_matching import (
    CapabilityMatch, ConfirmationStatus, FeasibleCandidate, MatchingResult,
)
from goldenlink_intelligence.models import Coordinate, Incident, Resource, ResourceKind
from goldenlink_intelligence.research_benchmark import BenchmarkScenario


def main() -> None:
    incident = Incident("demo-incident", Coordinate(0.0, 0.0), priority=1)
    resources = (
        Resource("demo-ambulance", ResourceKind.AMBULANCE, Coordinate(0.0, 0.1)),
        Resource("demo-responder", ResourceKind.RESPONDER, Coordinate(0.0, 0.1)),
        Resource("demo-hospital", ResourceKind.HOSPITAL, Coordinate(0.0, 0.2), capacity=1),
    )
    registry = {resource.resource_id: resource for resource in resources}

    def candidate(resource_id: str, seconds: float) -> FeasibleCandidate:
        return FeasibleCandidate(registry[resource_id], seconds, (resource_id,),
            CapabilityMatch(frozenset(), frozenset()), ConfirmationStatus.SIMULATED)

    matching = MatchingResult(incident.incident_id,
        (candidate("demo-ambulance", 80.0),),
        (candidate("demo-responder", 50.0),),
        (candidate("demo-hospital", 100.0),), (), ())

    class DemoPathway:
        plan_id = "demo-complete-path"
        ambulance = matching.ambulances[0]
        responder = matching.responders[0]
        hospital = matching.hospitals[0]
        estimated_time_to_appropriate_care = 300.0

    scenario = BenchmarkScenario("phase11-small-synthetic", (incident,), resources,
        {incident.incident_id: (DemoPathway(),)}, {incident.incident_id: matching},
        seed=2027, provenance="fixed illustrative synthetic scenario")
    report = AblationRunner().run((scenario,))
    for outcome in report.outcomes:
        print(f"{outcome.variant}: {outcome.status}")
        for warning in outcome.warnings:
            print(f"  note: {warning}")
    print("Findings:")
    for finding in report.findings:
        print(f"  {finding}")


if __name__ == "__main__":
    main()
