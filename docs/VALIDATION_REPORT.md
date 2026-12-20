# GoldenLink AI — comparative and resilience validation

**20 December 2026 | Working research proof of concept | Synthetic evaluation**

[README](../README.md) · [Earlier CI and controlled experiment](RESULTS.md) · [Benchmark source](../examples/submission_validation.py) · [Machine-readable summary](validation/summary.json)

## Executive finding

On 50 seeded synthetic scenarios (159 incidents, 250 policy runs), GoldenLink's joint CP-SAT research advisory reduced modeled aggregate time to appropriate care by **4.49% against the strongest tested baseline by mean care time (priority greedy)** and **4.81% against nearest available, FCFS and shortest feasible greedy**. All five policies completed all incidents with zero resource conflicts. The joint solver returned OPTIMAL in all 50 cases. Separately, 35/35 research-engine stress cases met their predeclared recovery or infeasibility expectations. The Python suite passed 159 tests locally (three deprecation warnings). These are software and modeled timing results, not clinical outcomes or field-observed response times.

## 1. Design and fair comparison

Five groups of ten scenarios: urban, rural-distance, night-delay proxy, rain-delay proxy, simultaneous incidents with constrained capacity. Each instance has 2–5 incidents, response resources, hospital capacities, modeled directed route costs and handover costs; the exact seeded inputs are exported. Delay ranges are design assumptions, not estimated weather or traffic distributions. All five policies receive the same generated feasible pathways, incidents, resource and hospital constraints. Every incident requires a first responder in this comparison. CP-SAT jointly minimizes the sum of modeled care times; all baselines choose sequentially while respecting available capacity. FCFS consumes care-time-sorted feasible pathways in incident order and therefore equals shortest feasible greedy here; nearest available also happened to produce the same aggregate timings on this seeded set. Do not interpret the identical values as three independent confirmations.

- Fixed seed: `20271220`; Python 3.12.16, OR-Tools 9.15.6755, NetworkX 3.7.
- Metrics: incident-level arithmetic mean, median, P90 (linear interpolation); paired total-care sums per scenario; assignment and conflict counts; per-policy runtime.
- Timing metrics use the same complete cases (50/50, 159 matched incidents); no cherry-picking or exclusion occurred.
- Objective is modeled time to appropriate care, including configured dispatch, scene assessment, travel and handover. First assistance is a separate modeled time. Runtime is local computation, not web/API latency.

## 2. Results

| Policy | Assigned | Conflicts | Mean care (min) | Median care (min) | P90 care (min) | Median first assistance (min) | Median runtime (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Nearest available ambulance | 159/159 | 0 | 29.57 | 28.40 | 43.53 | 5.03 | 0.40 |
| FCFS | 159/159 | 0 | 29.57 | 28.40 | 43.53 | 5.03 | 0.35 |
| Shortest feasible greedy | 159/159 | 0 | 29.57 | 28.40 | 43.53 | 5.03 | 0.36 |
| Priority greedy | 159/159 | 0 | 29.48 | 27.97 | 44.13 | 5.10 | 0.34 |
| **GoldenLink joint CP-SAT** | **159/159** | **0** | **28.15** | **27.12** | **40.90** | **4.73** | **8.17** |

![Median and P90 modeled care time](validation/care_time_comparison.png)

Against priority greedy, joint allocation reduced total modeled care time in 39 cases, tied in 11 and was worse in none. Against each other baseline, it improved 33 cases and tied 17. Mean care time fell by 1.32 minutes vs priority greedy; joint computation was slower than heuristics (P90 18.90 ms locally). No policy double-booked resources on these inputs; the separate controlled independent-selection conflict example remains in [RESULTS.md](RESULTS.md). The proposed 15% pilot improvement is not achieved by this experiment.

## 3. Failure injection

Each failure type is applied to five seeded research-engine instances. A recovery is a feasible, conflict-free recovered plan; an escalation passes if expected infeasibility is explicitly returned with unrecovered incidents and no resource conflicts.

| Failure | Expected behavior | Passed |
| --- | --- | ---: |
| Ambulance unavailable, backup exists | Replan | 5/5 |
| First responder unavailable, backup exists | Replan | 5/5 |
| Hospital unavailable, backup exists | Replan | 5/5 |
| Single route blocked, alternate exists | Replan | 5/5 |
| Insufficient ambulances | Explicit infeasibility | 5/5 |
| All hospital routes unavailable | Explicit infeasibility | 5/5 |
| Required capability unavailable | Explicit infeasibility | 5/5 |
| **Total** | **20 recoveries + 15 expected infeasibilities** | **35/35** |

![Stress-case pass counts](validation/stress_validation.png)

These tests exercise the research recovery engine, not actual dispatch, external network outage resilience or real emergency operations.

## 4. Reproduce and audit

From the repository root, after [setup](../README.md#4-setup-and-run):

```bash
python -m examples.submission_validation --output docs/validation
python -m pytest backend_tests tests -q
# Optional chart regeneration:
python -m pip install matplotlib
python -m examples.plot_submission_validation
```

| Artifact | Purpose |
| --- | --- |
| [scenario_inputs.json](validation/scenario_inputs.json) | Exact generated incidents, capacities, costs and seeds |
| [scenario_results.csv](validation/scenario_results.csv) | One record per scenario-policy run |
| [incident_assignments.csv](validation/incident_assignments.csv) | Per-incident policy assignment and estimated times |
| [stress_results.csv](validation/stress_results.csv) | Expected vs actual recovery/failure outcomes |
| [summary.json](validation/summary.json) | Aggregate statistics and paired comparisons |
| [test_submission_validation.py](../tests/test_submission_validation.py) | Automated suite checks |

A local run on 20 December 2026 completed **159 passed, 3 warnings in 1.76 s** for the Python test suite. This extends the earlier application CI evidence; it is not a new frontend or deployed API test. Seeded inputs and modeled objectives are reproducible; runtime measurements vary with machine and dependency versions.

## 5. Remaining validation

- The current live dispatch pathway remains a single-incident training prototype. Joint allocation is a research advisory, not automatically committed dispatch.
- No patient data, real ambulance ETA data or verified live hospital availability was used.
- Field performance, usability under pressure, and clinical impact are unproven.
- Next: supervised, consent-based tabletop drills with dispatchers and trained responders; independent review of feasibility, route assumptions and workflow; then a partner-led controlled pilot with actual timestamped handovers and an agreed comparator. Track time to first assistance and confirmed handover (median and P90), completion, replan rate, safety exceptions, and resource availability. Use only appropriately authorized and de-identified records.
