"""Synthetic example of an evidence-grounded pathway explanation."""

from types import SimpleNamespace

from goldenlink_intelligence.capability_matching import ConfirmationStatus, ResourceKind
from goldenlink_intelligence.explainable_optimization import OptimizationExplainer


def candidate(resource_id, kind, travel_seconds):
    resource = SimpleNamespace(resource_id=resource_id, kind=kind, available=True)
    return SimpleNamespace(
        resource=resource,
        travel_time_seconds=travel_seconds,
        capability_match=SimpleNamespace(matched=frozenset({"synthetic-label"}), missing=frozenset()),
        information_status=ConfirmationStatus.SIMULATED,
    )


def pathway(plan_id, ambulance_id, hospital_id, objective):
    return SimpleNamespace(
        plan_id=plan_id,
        ambulance=candidate(ambulance_id, ResourceKind.AMBULANCE, 12),
        responder=candidate("responder-sim", ResourceKind.RESPONDER, 5),
        hospital=candidate(hospital_id, ResourceKind.HOSPITAL, 30),
        estimated_dispatch_time=4,
        estimated_first_assistance_time=9,
        ambulance_route_time=12,
        responder_route_time=5,
        scene_completion_time=29,
        transport_route_time=30,
        hospital_handover_time=6,
        additional_transfer_time=0,
        estimated_time_to_appropriate_care=65,
        objective_value=objective,
    )


def main() -> None:
    selected = pathway("plan-sim-1", "ambulance-sim-1", "hospital-sim-1", 65)
    alternative = pathway("plan-sim-2", "ambulance-sim-2", "hospital-sim-2", 78)
    result = SimpleNamespace(
        incident_id="incident-sim-1",
        solver_status="OPTIMAL",
        selected_pathway=selected,
        alternative_pathways=(alternative,),
        objective_value=65,
        feasible=True,
        warnings=(),
    )
    explanation = OptimizationExplainer().explain(
        result,
        input_provenance="illustrative synthetic scenario; solver result represented for interface demonstration",
    )
    print("Synthetic explanation demonstration:")
    for item in explanation.pathways:
        print(f"  incident={item.incident_id}; ambulance={item.ambulance_id}; "
              f"hospital={item.hospital_id}; status={item.solver_status}; "
              f"modeled care time={item.nominal_care_time_seconds:g}s")
        print(f"  selection basis: {item.selection_basis}")
        for alternative_item in item.alternatives:
            print(f"  alternative={alternative_item.alternative_id}; "
                  f"objective difference={alternative_item.objective_value - item.objective_value if item.objective_value is not None else 'unavailable'}s")
    print("The example uses synthetic interface data and does not claim a solver was run.")


if __name__ == "__main__":
    main()
