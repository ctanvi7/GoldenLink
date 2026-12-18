# GoldenLink

## AI Intelligence Engine

GoldenLink AI is a research prototype for studying modeled emergency dispatch
pathways:

**Incident → Responder → Ambulance → Hospital → Appropriate Care**

It supports synthetic, configurable experiments for the IIT Madras Road Safety
Innovation Challenge, Theme 3. It is not a dispatch service and has no clinical
validation or real-world operational validation. Labels and scenario
requirements must come from a caller-defined synthetic case or authorized
professionals; this project does not infer diagnoses or treatment requirements.

## Requirements and installation

- Python 3.11 or newer
- NetworkX for graph and matching workflows
- OR-Tools CP-SAT for Phases 3–6 solver-backed optimization and recovery
- Pytest for tests

Install the repository's declared dependencies:

```powershell
python -m pip install -r requirements.txt
```

The package core and Phase 1–2 synthetic workflow can run without importing
OR-Tools. Install NetworkX directly for that partial workflow. Phases 3–6
import OR-Tools when their solver modules are used; the integrated workflow
checks availability and reports solver-dependent stages as unavailable. Do
not call a baseline result a GoldenLink solver result.

## Architecture and data flow

| Phase | Module | Role |
| --- | --- | --- |
| 1 | `models.py`, `rescue_graph.py` | Validated incidents/resources and directed modeled travel-time routes. |
| 2 | `capability_matching.py` | Label, status, provenance, capacity, and route-feasibility filtering. |
| 3 | `rescue_optimizer.py` | CP-SAT selection of one modeled complete pathway. |
| 4 | `multi_incident_optimizer.py` | Joint allocation across incidents and shared resources. |
| 5 | `uncertainty.py` | Caller-provided intervals and nominal/conservative/risk-adjusted costs. |
| 6 | `self_healing_dispatch.py` | Simulated state changes, health checks, and recovery replanning. |
| 7 | `rescue_equity.py` | Region-level allocation access and coverage analysis. |
| 8 | `rescue_desert_mapping.py` | Modeled network-access/desert analysis. |
| 9 | `explainable_optimization.py` | Structured explanations from exposed solver and feasibility evidence. |
| 10 | `research_benchmark.py` | Shared-scenario comparison of sequential baselines and joint optimizer. |
| 11 | `ablation_studies.py` | Paired component comparisons, unsupported-variant records, and research findings. |
| 12 | `integration.py` | Lazy optional-solver workflow, dependency status, and JSON export. |

The normal data flow is models and graph → matching results → complete pathway
candidates → single-incident or joint optimization → explanation, benchmark,
and ablation reports. Each phase module remains importable on its own. Package
initialization does not run experiments or import solver modules.

## Methods and interpretation

`RescueGraph` is directed: edge weights are positive modeled seconds and a
reverse edge exists only when explicitly added. Phase 2 tests capability labels
and reachability. Phases 3–4 use CP-SAT to select feasible pathways and avoid
resource conflicts. Phase 5 propagates caller-supplied time intervals; it does
not estimate uncertainty from real traffic data. Phase 6 applies synthetic
failure events. Phases 7–8 measure modeled regional access. Phase 9 explains
only evidence exposed by the result objects.

Phase 10's baselines share Phase 2 feasible matches and Phase 3 pathway
candidates. Nearest ambulance is a sequential rule, not complete-pathway
optimization. FCFS preserves supplied order; priority greedy uses supplied
priorities; shortest feasible greedy may be globally suboptimal. Phase 11
records unsupported uncertainty and recovery counterfactuals instead of
inventing nominal-only or no-recovery outcomes when those controls are not
exposed. Regional analysis is reporting-only in that ablation.

Assignment rate uses required incidents as its denominator. Care-time averages
include assigned incidents only; unassigned incidents are reported separately
and are never counted as zero-time rescues. Durations are modeled pathway
times, not observed response times or clinical outcomes. Benchmark summaries
are descriptive; no significance tests are currently performed.

## Run examples and workflow

From the repository root:

```powershell
python -m examples.phase1_example
python -m examples.phase2_example
python -m examples.phase3_example
python -m examples.phase10_example
python -m examples.phase11_example
```

The integrated synthetic workflow records a scenario identifier and seed,
attempted/executed/unavailable stages, solver status, provenance, and structured
outputs. It writes JSON to `results/goldenlink-workflow.json` by default:

```powershell
python -m examples.final_research_workflow
python -m examples.final_research_workflow --scenario-id demo --seed 2027 --output results/demo.json
python -m examples.final_research_workflow --no-regional-analysis --output results/no-region.json
```

`WorkflowConfig` currently selects the built-in single-incident synthetic case
and regional reporting. The seed is recorded for experiment provenance; this
fixed demonstration contains no random sampling. Larger scenarios and random
scenario generation must be supplied through the Phase 10 `BenchmarkScenario`
interface. Its fields accept incidents, resources, Phase 2 matching results,
Phase 3 pathways, optional uncertainty inputs, regions, and failure report.

The built-in workflow executes Phases 3–11 only when OR-Tools is available. Its
partial JSON report makes unavailable stages explicit. It never substitutes a
baseline for joint optimization. Phase 10 and Phase 11 can also be called from
Python:

```python
from goldenlink_intelligence.research_benchmark import BenchmarkRunner
from goldenlink_intelligence.ablation_studies import AblationRunner

# Given reproducible BenchmarkScenario objects from your experiment:
# benchmark = BenchmarkRunner(optimizer).run(scenarios)
# ablations = AblationRunner(BenchmarkRunner(optimizer)).run(scenarios)
# benchmark.to_dict() and ablations.to_dict() are JSON-compatible.
```

## Tests

```powershell
python -m pytest tests/test_phase12.py -q
python -m pytest tests/test_phase1.py tests/test_phase2.py tests/test_phase7.py tests/test_phase8.py tests/test_phase9.py tests/test_phase10.py tests/test_phase11.py -q
python -m pytest -q
```

Phases 3–6 tests require OR-Tools. A collection error for missing OR-Tools is
not a passing test result; install declared dependencies and rerun to verify
those solver-dependent modules.

## Results and research integrity

Only output generated by the chosen command and its recorded status is a
result. The workflow report labels its inputs synthetic and reports solver
availability. Do not infer real accident patterns, hospital service levels,
fairness, emergency response performance, or clinical benefit from these
examples. A high coverage metric alone is not a fairness claim.

## Limitations and future work

- No real-world operational or clinical validation has been performed.
- Synthetic graph weights and scenario distributions are not empirical data.
- Solver-dependent Phases 3–6 require OR-Tools and must be tested in an
  environment where it is installed.
- Phase 11 cannot fairly evaluate nominal-only uncertainty and no-recovery
  counterfactuals through current Phase 10/6 interfaces; it marks these
  variants unsupported or partial.
- The integrated demo is intentionally small. Larger scenarios are caller
  supplied; the CLI does not generate them from a population model.
- Frontend/backend integration and evaluation on authorized real-world data
  remain future work.

## Public API

The package root exports the stable core models, `RescueGraph`, and the lazy
synthetic workflow interface (`WorkflowConfig`, `WorkflowResult`, and
`run_research_workflow`). Phase-specific APIs remain in their modules to avoid
loading optional solver code during package import.
