"""Small regression tests for the judge-facing reproducible study."""
from examples.submission_validation import (
    REGIMES, STRATEGIES, benchmark_scenarios, generate_case, stress_scenarios, summarize,
)

def test_same_seed_recreates_input_and_directed_graph():
    first, _, a = generate_case("urban", 1)
    second, _, b = generate_case("urban", 1)
    assert a == b
    assert a != generate_case("urban", 2)[2]
    assert first.pathway_candidates.keys() == second.pathway_candidates.keys()


def test_every_strategy_completes_common_synthetic_cases():
    cases, rows, assignments = benchmark_scenarios(cases_per_regime=1)
    s = summarize(rows, assignments)
    assert len(cases) == len(REGIMES)
    assert len(rows) == len(REGIMES) * len(STRATEGIES)
    assert s["common_complete_scenarios"] == len(cases)
    assert s["strategies"]["goldenlink_joint"]["solver_status_counts"] == {"OPTIMAL": len(cases)}
    assert all(v["conflicts"] == 0 for v in s["strategies"].values())
    # The joint objective on identical complete cases should not exceed a feasible baseline.
    assert all(v["joint_worse"] == 0 for v in s["paired_vs_joint"].values())


def test_event_recovery_and_explicit_infeasibility():
    results = stress_scenarios(repeats=1)
    assert {r["expected"] for r in results} == {"recovery", "escalation"}
    assert all(r["passed"] for r in results)
