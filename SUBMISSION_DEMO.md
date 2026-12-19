# GoldenLink — submission verification
Training prototype only. No real emergency services are contacted. Never use real patient data.

## Launch
1. Install Python 3.12 dependencies and frontend dependencies. Set GEOAPIFY_API_KEY and ENABLE_PUBLIC_ROAD_ROUTING=true in backend environment.
2. Optionally set GEMINI_API_KEY and GEMINI_MODEL to an available model; manual input remains usable without it.
3. Run seed_demo.py and uvicorn app.main:app --port 8000. Start frontend with VITE_API_URL=http://127.0.0.1:8000.
4. Use a new synthetic incident. Select mapped hospital mode; find rescue plan. Confirm names and source labels. Check routing provenance.
5. Approve. Open responder and ambulance portals and accept the assigned request. Confirm test hospital readiness in hospital portal. Ambulance: en route, arrived at incident.
6. Before transport, inject the selected hospital's failure in Test failures. Return to command, review revised destination and preserved crew, approve the new plan.
7. Confirm revised hospital readiness. Ambulance: start transport, arrived at hospital. Hospital: confirm handover. Verify crew released and incident closed.
8. Research: run synthetic benchmark and inspect actual method results. Create two pending training incidents for joint advisory; compare nominal and stress modes. If capacity is insufficient, report infeasibility, not a successful allocation.
9. Check coverage: modeled ambulance access, not verified regional service performance.

## Private deployment
Dockerfile builds one same-origin service. Set DEMO_ACCESS_TOKEN to a long random URL-safe secret, use HTTPS and persistent SQLite storage, and share the access code privately. This is an exercise gate, not per-user authorization. Never expose the ungated backend. Verify each participant can open and coordinate the same test incident. Use browser GPS only after consent; HTTPS is required on phones.

## Evidence to capture
- Successful solver status and runtime; estimated, not measured clinical care time.
- Actual directory listing with unknown real readiness.
- OSRM or explicit fallback provenance.
- Before/after failure plans, crew assignment IDs, closed timeline.
- Benchmark result and exact synthetic assumptions.
- Automated test output and production build output.
