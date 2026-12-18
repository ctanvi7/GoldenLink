"""Integration tests that remain runnable without optional OR-Tools."""

import json
from types import SimpleNamespace

import goldenlink_intelligence as goldenlink
import goldenlink_intelligence.integration as integration
from goldenlink_intelligence.ablation_studies import AblationRunner
from goldenlink_intelligence.explainable_optimization import OptimizationExplainer
from goldenlink_intelligence.research_benchmark import (
    BenchmarkRunner, BenchmarkScenario, BenchmarkStrategy,
)


def test_package_and_public_api_import_without_loading_solver():
    assert goldenlink.Coordinate is not None
    assert goldenlink.RescueGraph is not None
    assert goldenlink.WorkflowConfig is not None
    assert callable(goldenlink.run_research_workflow)


def test_synthetic_case_graph_and_matching_workflow():
    case = integration.build_synthetic_case()
    assert case.graph.shortest_route("demo-ambulance", case.incident_node).travel_time_seconds == 180
    assert case.graph.shortest_route(case.incident_node, "demo-hospital").travel_time_seconds == 360
    assert len(case.matching_result.ambulances) == 1
    assert len(case.matching_result.responders) == 1
    assert len(case.matching_result.hospitals) == 1


def test_missing_solver_yields_truthful_partial_report(monkeypatch, tmp_path):
    monkeypatch.setattr(integration.importlib.util, "find_spec", lambda name: None)
    report = goldenlink.run_research_workflow(goldenlink.WorkflowConfig(seed=17))
    assert report.status == "PARTIAL"
    assert "phase2_capability_matching" in report.methods_executed
    assert "phase4_allocation" in report.methods_unavailable
    assert report.solver_status is None
    output_path = report.export_json(tmp_path / "reports" / "workflow.json")
    loaded = json.loads(output_path.read_text(encoding="utf-8"))
    assert loaded["seed"] == 17
    assert loaded["status"] == "PARTIAL"
    assert "synthetic" in loaded["provenance"]


def test_phase10_benchmark_and_phase11_ablation_json_interfaces():
    case = integration.build_synthetic_case()
    path = SimpleNamespace(plan_id="integration-plan",
        ambulance=case.matching_result.ambulances[0],
        responder=case.matching_result.responders[0],
        hospital=case.matching_result.hospitals[0],
        estimated_time_to_appropriate_care=800.0)
    scenario = BenchmarkScenario("integration-test", (case.incident,), case.resources,
        {case.incident.incident_id: (path,)}, {case.incident.incident_id: case.matching_result},
        seed=42, provenance="synthetic integration test")
    benchmark = BenchmarkRunner().run((scenario,), strategies=(BenchmarkStrategy.FCFS,))
    ablation = AblationRunner().run((scenario,))
    assert json.loads(json.dumps(benchmark.to_dict()))["results"][0]["scenario_id"] == "integration-test"
    ablation_data = json.loads(json.dumps(ablation.to_dict()))
    assert ablation_data["seeds"] == [42]
    assert any(row["variant"] == "joint_optimization_disabled" for row in ablation_data["outcomes"])
    assert path.estimated_time_to_appropriate_care == 800.0  # source input was not mutated


def test_explainability_report_serializes_structured_evidence():
    case = integration.build_synthetic_case()
    path = SimpleNamespace(plan_id="plan-demo", ambulance=case.matching_result.ambulances[0],
        responder=case.matching_result.responders[0], hospital=case.matching_result.hospitals[0],
        estimated_time_to_appropriate_care=600.0, objective_value=600.0,
        ambulance_route_time=180.0, responder_route_time=240.0, transport_route_time=360.0,
        estimated_dispatch_time=0.0, estimated_first_assistance_time=240.0,
        scene_completion_time=240.0, hospital_handover_time=0.0, additional_transfer_time=0.0,
        selected_pathway=("demo-ambulance", "demo-incident", "demo-hospital"))
    allocation = SimpleNamespace(selected_pathways={case.incident.incident_id: path},
        unassigned_incidents=(), infeasibility_reasons={}, solver_status="FEASIBLE",
        objective_value=600.0)
    result = OptimizationExplainer().explain(allocation,
        matching_results={case.incident.incident_id: case.matching_result},
        input_provenance="synthetic test")
    value = json.loads(json.dumps(result.to_dict()))
    assert value["pathways"][0]["plan_id"] == "plan-demo"
    assert value["input_provenance"] == ["synthetic test"]


def test_invalid_configuration_is_rejected():
    try:
        integration.WorkflowConfig(seed=True)
    except ValueError:
        pass
    else:
        raise AssertionError("boolean seed must not be accepted as an integer")
