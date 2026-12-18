"""Synthetic Rescue Desert mapping and resource relocation comparison."""

from goldenlink_intelligence import Coordinate, Resource, ResourceKind, RescueGraph
from goldenlink_intelligence.rescue_equity import RegionDefinition
from goldenlink_intelligence.rescue_desert_mapping import CandidatePlacement, RescueDesertAnalyzer


def main() -> None:
    graph = RescueGraph()
    for node in ("base", "region-a-near", "region-a-far", "region-b", "region-c"):
        graph.add_location(node)
    graph.add_route("base", "region-a-near", 20)
    graph.add_route("base", "region-a-far", 90)
    graph.add_route("base", "region-b", 120)
    graph.add_route("base", "region-c", 60)
    regions = (
        RegionDefinition("a", "Region A", demand_weight=3,
                         graph_node_ids=("region-a-near", "region-a-far")),
        RegionDefinition("b", "Region B", demand_weight=2, graph_node_ids=("region-b",)),
        RegionDefinition("c", "Region C", demand_weight=1, graph_node_ids=("region-c",)),
    )
    resources = (Resource("synthetic-unit", ResourceKind.AMBULANCE, Coordinate(0, 0)),)
    report = RescueDesertAnalyzer().analyze(
        graph, regions,
        resource_nodes={"synthetic-unit": "base"},
        resource_regions={"synthetic-unit": "a"},
        resources=resources,
        candidate_placements=(CandidatePlacement("relocate-to-b", "region-b",
                                                  relocate_resource_id="synthetic-unit"),),
        service_threshold_seconds=60,
        input_provenance="illustrative synthetic graph and demand weights",
    )
    print("Synthetic baseline regional accessibility:")
    for region_id, metric in report.baseline_regional_accessibility.items():
        print(f"  {region_id}: rate={metric.accessibility_rate}, mean_s={metric.mean_nearest_response_seconds}, "
              f"status={metric.status}, severity={metric.severity_score}")
    print(f"Baseline underserved ranking: {report.severity_ranking}")
    placement = report.candidate_evaluations[0]
    print("After simulated relocation to Region B:")
    for region_id in placement.regional_accessibility:
        print(f"  {region_id}: rate change={placement.regional_accessibility_rate_change[region_id]}, "
              f"mean time change_s={placement.regional_mean_time_change_seconds[region_id]}")
    print(f"Improved regions={placement.improved_regions}; deteriorated regions={placement.deteriorated_regions}")
    print(f"Remaining underserved={placement.remaining_underserved_regions}")
    print("These modeled synthetic access comparisons are not deployment recommendations.")


if __name__ == "__main__":
    main()
