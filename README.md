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
