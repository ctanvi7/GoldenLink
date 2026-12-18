# GoldenLink AI — Member 3 Backend

Backend implementation for incident lifecycle management, resources, assignments, hospital readiness, acknowledgements, event history, WebSockets, routing estimates, simulation and analytics.

## Stack
- Python 3.11+
- FastAPI and Pydantic
- SQLAlchemy 2.x
- SQLite by default; PostgreSQL URL supported
- WebSockets for live incident updates

## Run locally (Windows PowerShell)

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs`.

The default database is `goldenlink.db` in the working directory. Set `DATABASE_URL` to use PostgreSQL.

## Demo role header

For local development only, endpoints accept `X-User-Role` with one of:
`witness`, `responder`, `ambulance`, `hospital`, `dispatcher`, `admin`.

Example:
```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/api/incidents `
  -Headers @{"X-User-Role"="witness"} `
  -ContentType "application/json" `
  -Body '{"latitude":12.9716,"longitude":77.5946,"description":"Two-vehicle collision","reported_victims":2}'
```

This header is a development convenience, not production authentication. Replace it with verified JWT authentication and enforce organisation/resource ownership before deployment.

## Important safety boundaries
- This is a hackathon prototype, not a certified emergency dispatch system.
- It does not contact 112/108 or any government dispatch service.
- Resource and hospital readiness data are test data unless explicitly verified.
- The backend records reported observations; it does not diagnose or prescribe treatment.
- Dispatch recommendations require dispatcher review and approval.
- A resource with unknown or stale status must not be treated as confirmed.
- Simulation endpoints are for controlled demonstrations only.

## Main endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/incidents` | Create an incident |
| GET | `/api/incidents` | List incidents |
| GET | `/api/incidents/{id}` | Incident details |
| GET | `/api/incidents/{id}/timeline` | Event history |
| POST | `/api/incidents/{id}/optimise` | Generate a proposed plan |
| POST | `/api/incidents/plans/{id}/approve` | Approve a proposed plan and create assignment requests |
| POST | `/api/plans/{id}/approve` | Approve a proposed plan |
| POST | `/api/resources` | Register a resource |
| GET | `/api/resources` | List resources |
| PATCH | `/api/resources/{id}/status` | Change resource status |
| POST | `/api/resources/{id}/location` | Update GPS location |
| POST | `/api/assignments/{id}/accept` | Accept assignment |
| POST | `/api/assignments/{id}/reject` | Reject assignment |
| POST | `/api/hospitals/{id}/readiness` | Update hospital readiness |
| POST | `/api/incidents/{id}/handover` | Confirm handover |
| POST | `/api/simulation/events` | Inject a simulated failure |
| GET | `/api/analytics/summary` | Summary metrics |
| WS | `/ws/incidents/{id}` | Incident event stream |

## WebSocket
Connect to `ws://127.0.0.1:8000/ws/incidents/{incident_id}`. Events are persisted before broadcast. Clients can request a replay using:
```json
{"action":"replay","after_event_id":0}
```

## Configuration
Copy `.env.example` to `.env` and configure:
- `DATABASE_URL`
- `ACK_TIMEOUT_SECONDS`
- `RESOURCE_STALE_SECONDS`
- `CORS_ORIGINS`

## Tests
```powershell
pip install -r requirements-dev.txt
pytest
```
