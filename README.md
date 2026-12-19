# GoldenLink AI — Integrated training prototype
Use integration/goldenlink. Original member branches preserved.

## Run locally (two terminals)
Python 3.11+, Node 20+.
```
python -m venv .venv
# activate environment
pip install -r requirements.txt
python seed_demo.py
python -m uvicorn app.main:app --port 8000
```
In frontend, create .env.local with VITE_API_URL=http://127.0.0.1:8000, then npm install && npm run dev. Use test map pins near Bengaluru. Refresh seed before demo (resource freshness 180 seconds).
Run python -m pytest tests backend_tests and npm run build.

## Status
Member 2 CP-SAT RescuePath is called for live test incident plans. Route costs are modeled distance and assumed speed, not live road-network ETAs. Frontend route preview separately uses OSRM. Single-incident optimization only in dispatch; advanced research modules remain separate. Header-based roles are not authentication; local/private testing only. No real patients or dispatch. Approval required; confirmed assignments protected from reassignment. Failure injection recomputes a candidate plan; existing committed resources are excluded, so escalation may be necessary. No clinical validation. No public deployment until access control is implemented and tested.

## Integration update
Training-only dispatch preserves viable same-incident assignments on revised plan approval. Handover requires the latest approved plan and ambulance arrival. `/api/analytics/research` and `/api/simulation/run` execute the existing fixed synthetic research workflow; `/api/coverage` returns a modeled synthetic ambulance-access grid, not field coverage. Optional responders still use the original solver's required-responder timing assumption. Run `python -m pytest backend_tests/test_integrated_lifecycle.py` for the new isolated lifecycle test. Local/private testing only.

## Public hospital geography and routing
Command centre: select an active test incident and choose Find real mapped hospitals. Directory uses Overpass/OSM, not an official clinical registry. Explicitly importing a facility creates a fictional training proxy at its mapped coordinates; no real readiness is inferred. To enable standard-driving OSRM table estimates for test incidents set ENABLE_PUBLIC_ROAD_ROUTING=true in the backend environment. This sends test incident/resource coordinates to the public routing service. Failure falls back to modeled estimates with per-resource provenance. No real patient data, no emergency dispatch. Public services are best-effort and unsuitable for production dispatch. OSM attribution required.

## Submission candidate / private training deployment
Optional Gemini report assistant: configure GEMINI_API_KEY and GEMINI_MODEL (choose a model available in AI Studio). Only send fictional observations with explicit consent; output must be reviewed. No diagnosis or treatment. Configure DEMO_ACCESS_TOKEN to a random URL-safe secret on the server, and enter that code in each browser's Private demo access panel; this gates HTTP and WebSocket requests, but is not per-user or role authentication. Dockerfile bundles the frontend and backend on one origin. Use HTTPS and a persistent volume for SQLite, and keep the demo private. Never enter real patient information or dispatch real resources. Handover now requires plan approval, test receiving readiness and the ambulance's explicit arrival at the hospital.

The Research tab includes a read-only multi-incident joint-allocation advisory over the current unassigned exercise queue, independent baseline conflicts, and a synthetic interval stress mode. It uses Member 2's actual shared-resource CP-SAT and uncertainty modules; it does not approve or persist dispatch assignments. Generate mapped plans first if you want their discovered candidate pools included in the advisory.

Run the full local verification from PowerShell with `powershell -ExecutionPolicy Bypass -File scripts/verify_submission.ps1`. It uses an isolated temporary database and writes the synthetic report to results/. See SUBMISSION_DEMO.md for the complete demo sequence. No test claims are made until executed.

## Render deployment (free training demo)
Select the integration/goldenlink branch in Render and create a Docker Web Service or use render.yaml as a Blueprint. Set GEOAPIFY_API_KEY, GEMINI_API_KEY, GEMINI_MODEL and ENABLE_PUBLIC_ROAD_ROUTING=true in Render's Environment tab. Generate a separate random token using python -c "import secrets; print(secrets.token_urlsafe(24))" and set DEMO_ACCESS_TOKEN. The container refuses to start without a URL-safe token of at least 24 characters. Enter it in Private demo access in the app. Do not commit keys. Free Render storage is ephemeral: the synthetic incident database can reset on restart/spin-down; use a paid persistent disk and set DATABASE_URL appropriately if retention is needed. No patient data or real dispatch. The app serves frontend and backend at the same HTTPS URL.

For a fresh private hosted demo with no active incidents, run python -m scripts.smoke_deployment --url https://YOUR-SERVICE.onrender.com --live with DEMO_ACCESS_TOKEN configured locally; it tests both external providers, authenticated WebSocket, CP-SAT, failure recovery and handover. The smoke test creates only its own training incident, ends it on failure and restores its failed training hospital. Do not run concurrently with a demonstration. To run from GitHub Actions, configure the goldenlink-demo environment with variable GOLDENLINK_URL and secret DEMO_ACCESS_TOKEN, then manually dispatch GoldenLink hosted smoke test on the integration branch (workflow dispatch requires workflow on default branch). The normal verification now includes an isolated Docker smoke test without external API calls.

### Password-free judging mode
Set PUBLIC_JUDGING_DEMO=true in Render Environment and redeploy the integration branch. Existing DEMO_ACCESS_TOKEN is ignored in this explicit mode (including WebSocket access); it can be retained to restore private mode by setting PUBLIC_JUDGING_DEMO=false. The public demo shares a synthetic database across visitors. Do not enter real patient or personal information. Global in-memory request budgets per hour (30 voice, 180 compute, 600 other mutations) limit repeated requests but are not persistent provider quotas, user authentication, or tenant isolation; they reset on restart. Do not use for real emergencies.
