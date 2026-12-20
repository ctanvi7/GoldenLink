# GoldenLink AI — Experimental results and reproducibility

[Return to README](../README.md)

## Latest reproducible research validation

See the [20 December 2026 comparative and resilience validation report](VALIDATION_REPORT.md): 50 seeded synthetic scenarios, 250 policy runs, 35/35 failure expectations met, and 159 passing local Python tests. The older CI verification and controlled conflict example below remain separate historical evidence. No field-response claims are made.

## Verified run

- Application commit: [`29f550bc0790dcf6130629efcdc93d70a36197dd`](https://github.com/ctanvi7/GoldenLink/commit/29f550bc0790dcf6130629efcdc93d70a36197dd)
- Branch: `integration/goldenlink`
- [GitHub Actions run 50501750690](https://github.com/ctanvi7/GoldenLink/actions/runs/50501750690), 19 December 2026.
- Backend, frontend and container-smoke jobs all concluded successfully. This is evidence for the application commit above, not newly executed tests after the documentation-only update.

| Test | Condition | Result |
| --- | --- | --- |
| Python suite | CI, Python 3.12, synthetic fixtures and isolated data | 156 passed, 2 warnings in 1.62 s |
| Frontend | CI, production TypeScript/Vite build | Passed |
| Docker smoke | Fresh container, fictional resources, no external API calls | Passed |
| Research workflow | Fixed synthetic scenarios | COMPLETE; results JSON produced |

The warnings included use of a deprecated Pydantic configuration style. The GitHub run contains the **synthetic-research-report** artifact (generated `results/goldenlink-workflow.json`, downloadable subject to GitHub artifact retention) and full logs.

The isolated container smoke test included successful HTTP and WebSocket communication, plan generation, failure recovery preserving the ambulance, training handover and resource release. The startup health probe initially retried while the server was starting; the smoke test then completed successfully.

## Controlled two-incident allocation experiment

Source: [tests/test_phase4.py](../tests/test_phase4.py). Two fictional incidents compete for a preferred ambulance (travel cost 10 s to either incident) and a backup (20 s to the first incident, 15 s to the second); each has a modeled 1 s onward cost to a hospital with two capacity slots. The test includes no required responder for this particular comparison.

| Method | Ambulance assignments | Conflicts | Modeled objective |
| --- | --- | --- | ---: |
| Independent selection | Both incidents choose the same preferred ambulance | Double-booking | 22 s (infeasible) |
| Joint CP-SAT | Preferred ambulance for first incident; backup for second | None | 27 s (OPTIMAL feasible assignment) |

The joint solution accepts a five-second increase in this synthetic objective to respect resource exclusivity. It does **not** demonstrate a five-second real-world improvement. Other tests check hospital capacity, responder conflict, committed assignment preservation and the three-incident/two-ambulance infeasible scenario with escalation.

## Prototype evidence

The screenshots were captured during separate local fictional exercises and used in the final pitch. They are not evidence of a real crash or measured clinical response.

- [Mapped hospital discovery](images/hospital-discovery.png): mapped locations only, not verified trauma services.
- [Optimised training rescue plan](images/rescue-plan.png): 3.7 minutes estimated first assistance and 32.2 minutes estimated appropriate care; no measured baseline comparison. Actual mapped hospital readiness is explicitly unknown.
- RescueEquity's 49 zones are synthetic coverage estimates rather than field-validated ambulance coverage.

## Reproduce

Clone the working branch and follow [README setup](../README.md#4-setup-and-run). In the activated Python environment, from the repository root:

```bash
python -m pytest backend_tests tests -q
python -m pytest tests/test_phase4.py -q
python -m examples.final_research_workflow --output results/goldenlink-workflow.json
```

Inspect `results/goldenlink-workflow.json` for the fixed synthetic workflow's method outputs and assumptions. The result directory is intentionally ignored by Git; the historical run artifact above preserves the CI-generated report until retention expires. To see the exact allocation assertions, inspect `test_independent_baseline_can_conflict_while_global_plan_does_not` and `test_two_incidents_share_one_ambulance_without_conflict` in `tests/test_phase4.py`.

For frontend and Docker verification:

```bash
cd frontend
npm install
npm run build
cd ..
docker build -t goldenlink .
docker run -d --name goldenlink-check -p 8000:8000 goldenlink
# Wait until http://localhost:8000/health is ready.
docker exec goldenlink-check python -m scripts.smoke_deployment
docker stop goldenlink-check
docker rm goldenlink-check
```

Use an isolated container or local training database to avoid disrupting someone else's demonstration. The optional hosted smoke test is described in the [README](../README.md) and [submission demo guide](../SUBMISSION_DEMO.md).

## Limits and next evaluation

- Synthetic fixtures, simulated readiness and modeled travel estimates support software correctness checks, not clinical accuracy or survival claims.
- External services may be unavailable; standard-driving road-network estimates and modeled fallback routes are not ambulance ETAs.
- Acknowledgements and resource availability can become stale; the system must escalate where no valid plan exists.
- Live joint allocation is an advisory, not automatic cross-incident dispatch.
- Role portals and shared demo state are not production authentication or isolated patient records.
- Reliability in night, rain, rural connectivity loss and live emergency-service operations has not been established.

A supervised pilot should compare matched scenarios with the current dispatch practice, tracking median/P90 report-to-assistance and report-to-confirmed-handover times, conflict counts, completed handovers and replan success. The proposed 15% median-time improvement, zero conflicting assignments and explicit escalation targets are not achieved results. Clinical oversight and verified partner participation are prerequisites to any real-world trial.
