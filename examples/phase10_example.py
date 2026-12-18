"""Run the sequential benchmark baselines on a tiny synthetic scenario.

Run from the repository root with ``python examples/phase10_example.py``.
The example supplies pathways as Phase 3 candidates; it does not imply
clinical or real-world performance.
"""

from goldenlink_intelligence.capability_matching import (
    CapabilityMatch, ConfirmationStatus, FeasibleCandidate, MatchingResult,
)
from goldenlink_intelligence.models import Coordinate, Incident, Resource, ResourceKind
from goldenlink_intelligence.research_benchmark import BenchmarkRunner, BenchmarkScenario


def main() -> None:
    resources = (
        Resource("amb-1", ResourceKind.AMBULANCE, Coordinate(0.0, 0.0)),
        Resource("res-1", ResourceKind.RESPONDER, Coordinate(0.0, 0.0)),
        Resource("hosp-1", ResourceKind.HOSPITAL, Coordinate(0.0, 1.0), capacity=2),
    )
    by_id = {resource.resource_id: resource for resource in resources}
    incident = Incident("synthetic-incident-1", Coordinate(0.0, 0.5), priority=2)

    def candidate(resource_id: str, route_seconds: float) -> FeasibleCandidate:
        return FeasibleCandidate(by_id[resource_id], route_seconds, (resource_id,),
            CapabilityMatch(frozenset(), frozenset()), ConfirmationStatus.SIMULATED)

    matching = MatchingResult(incident.incident_id, (candidate("amb-1", 120.0),),
        (candidate("res-1", 60.0),), (candidate("hosp-1", 180.0),), (), ())

    class SyntheticPathway:
        """Small Phase 3-shaped value for this runnable example."""
        plan_id = "synthetic-pathway-1"
        ambulance = matching.ambulances[0]
        responder = matching.responders[0]
        hospital = matching.hospitals[0]
        estimated_time_to_appropriate_care = 420.0

    scenario = BenchmarkScenario(
        scenario_id="small-synthetic-seed-2027",
        incidents=(incident,), resources=resources,
        pathway_candidates={incident.incident_id: (SyntheticPathway(),)},
        matching_results={incident.incident_id: matching}, seed=2027,
        provenance="illustrative synthetic values; not an empirical distribution",
    )
    report = BenchmarkRunner().run((scenario,))
    for result in report.results:
        print(f"{result.strategy}: status={result.solver_status}, "
              f"assigned={len(result.selected_pathways)}, "
              f"mean_modeled_care_seconds={result.mean_care_time_seconds}, "
              f"unassigned={result.unassigned_incidents}")
    print("Joint optimizer is unavailable here unless a Phase 4 optimizer is supplied.")


if __name__ == "__main__":
    main()
