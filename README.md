# GoldenLink AI

**Every minute. Every life.**

A self-healing emergency response coordination network for India's golden hour.

**Road Safety Innovation Challenge & Hackathon 2027 — Theme 03: Emergency Care that Saves Crash Victims**

[Live training prototype](https://goldenlink.onrender.com/) · [Demo video](https://drive.google.com/file/d/1POze9XEj1VTMB7ZANh-UI498eNQjolxB/view?usp=sharing) · [Idea submission (PDF)](docs/submission/GoldenLink_AI_Idea_Submission_Final.pdf) · [Editable idea (DOCX)](docs/submission/GoldenLink_AI_Idea_Submission_Final.docx) · [Pitch deck (PDF)](docs/submission/GoldenLink_AI_Final_Pitch.pdf) · [Editable pitch deck (PPTX)](docs/submission/GoldenLink_AI_Final_Pitch.pptx) · [Test evidence](docs/RESULTS.md) · **[50-scenario validation report](docs/VALIDATION_REPORT.md)**

> **Training prototype only.** Use fictional incidents. No real emergency service is contacted, and no clinical advice or real dispatch is provided. The public demo shares synthetic data across visitors; never enter personal information. In a real emergency, use the official emergency services.

## 1. Theme and problem

An ambulance arriving at a crash scene is not enough if witnesses, first responders, ambulance crews and receiving hospitals have incomplete or outdated information. An incident can lose valuable time when a crew is committed elsewhere, a receiving hospital lacks the necessary capability, or a previously available resource becomes unavailable. GoldenLink addresses fragmentation across the entire rescue pathway, from first report to confirmed hospital handover.

The primary beneficiaries are injured road users, especially two-wheeler occupants and pedestrians on rural roads and highways. CoERS's challenge statistics report 36.3 deaths per 100 crashes in India in 2024; 70.8% of fatalities occurred in rural areas and 66.8% were two-wheeler occupants or pedestrians. A 2024 Kerala study of 920 crash victims found that 3% received prehospital care and 2% of first responders had trauma-care training. An Indian highway survey of 225 participants found that access to emergency care could take around 60 minutes or longer. See [evidence and sources](#evidence-and-credits).

### Latest reproducible validation (20 December 2026)

50 synthetic scenarios, 159 incidents, and 250 policy runs: joint CP-SAT returned OPTIMAL in every scenario and reduced modeled aggregate time to appropriate care by 4.49% vs priority greedy and 4.81% vs the other tested baselines. All policies made conflict-free assignments. The research recovery engine met 35/35 injected-failure expectations, and the local Python suite passed 159 tests. These are synthetic research results, not measured ambulance response or survival outcomes. [Method, charts, raw data and reproduction steps](docs/VALIDATION_REPORT.md).

## 2. Solution overview

One shared incident and rescue plan connects:

| User | What they do |
| --- | --- |
| Witness | Reports a fictional crash by voice or text and shares/selects its location. |
| Dispatcher | Reviews the structured report, compares plans, approves assignments and handles failures. |
| First responder | Acknowledges the training request and updates progress. |
| Ambulance crew | Acknowledges assignment, reports arrival, transport and hospital arrival. |
| Receiving hospital | Confirms test readiness and final handover. |

**Novelty:** Rather than optimise only ambulance proximity, GoldenLink models a coordinated rescue pathway and tracks its execution. If a receiving resource becomes unavailable, it proposes a new feasible pathway while retaining viable committed resources where possible. If none exists, it escalates explicitly. A separate read-only research advisory compares independent and joint allocation for simultaneous incidents, respecting shared capacity.

**Current stage:** Deployed working software proof of concept. The live demo requires no login or access code.

## 3. How it works

```mermaid
flowchart LR
    U["Witness / dispatcher / responder / ambulance / hospital"] <--> P["React + TypeScript PWA<br/>Leaflet maps and voice reporting"]
    P <-->|REST and WebSocket| A["FastAPI coordination API<br/>Incident and assignment lifecycle"]
    A <--> D[("SQLite + SQLAlchemy<br/>Incidents, plans, events")]
    A --> O["RescueGraph + RescuePath<br/>NetworkX + OR-Tools CP-SAT"]
    O --> A
    A <-->|Optional map / route / report extraction| X["Geoapify / OSM / OSRM / Gemini"]
    A --> R["Research advisory<br/>Joint allocation, stress and coverage"]
    A --> H["RescueHandshake<br/>Acknowledgements and handover"]
    H --> A
```

**RescueGraph** models incident, resource and hospital candidates. **RescuePath** evaluates feasible combinations with route estimates, capabilities and available resources; the CP-SAT solver optimises the modeled care-time objective under constraints. **RescueHandshake** coordinates acknowledged assignments, readiness, arrivals and handover. **Self-Healing Dispatch** proposes a revised pathway when a resource fails; the dispatcher must approve it.

The automated dispatch pathway plans one incident at a time. Multi-incident joint allocation and interval stress analysis are research advisories, not automatically committed dispatch. RescueEquity models 49 synthetic coverage zones.

[Detailed architecture and lifecycle diagrams](docs/ARCHITECTURE.md)

### Actual prototype screenshots

**Mapped hospital discovery** (earlier fictional local exercise; mapped locations do not establish trauma capability or readiness):

![Mapped hospital directory and locations](docs/images/hospital-discovery.png)

**Optimised rescue plan** (separate fictional local exercise; times are modeled estimates, not actual clinical response times):

![Optimised training pathway with candidate resources and estimates](docs/images/rescue-plan.png)

## 4. Setup and run

### Quickest local reproduction: Docker

Prerequisites: Docker (and Git if cloning from GitHub). The container builds the frontend and backend, seeds synthetic data and runs the same-origin service.

If you downloaded the submission ZIP, extract it, open the extracted project directory containing `Dockerfile`, and run the last two commands below. Otherwise, clone the `main` branch:

```bash
git clone --branch main https://github.com/ctanvi7/GoldenLink.git
cd GoldenLink
docker build -t goldenlink .
docker run --rm -p 8000:8000 goldenlink
```

Open <http://localhost:8000>. No provider keys are needed for the core synthetic training flow. The API health endpoint is <http://localhost:8000/health>; interactive API documentation is <http://localhost:8000/docs>.

### Development setup: two terminals

Prerequisites: Python 3.11+ (CI uses 3.12), Node.js 20+ (container uses 22).

From the cloned repository root:

```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell, instead:
# .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python seed_demo.py
python -m uvicorn app.main:app --port 8000
```

In a second terminal, open the cloned repository and enter `frontend/`. Create `.env.local` containing:

```dotenv
VITE_API_URL=http://127.0.0.1:8000
```

```bash
cd frontend
npm install
npm run dev
```

Open the URL printed by Vite, normally <http://localhost:5173>. Use fictional map pins near Bengaluru. Re-run `python seed_demo.py` from the root if available test resources have gone stale (default freshness 180 seconds).

### Optional integrations and deployment

Copy [`.env.example`](.env.example) to `.env` at the repository root when custom configuration is needed.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLite by default; optionally configure persistent storage. |
| `GEOAPIFY_API_KEY` | Optional mapped hospital search provider. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Optional structured report extraction; select a model available to your account. |
| `ENABLE_PUBLIC_ROAD_ROUTING` | Set to `true` to request OSRM standard-driving estimates for fictional coordinates; otherwise use modeled route costs. |
| `ACK_TIMEOUT_SECONDS`, `RESOURCE_STALE_SECONDS` | Training acknowledgment and resource freshness settings. |

Manual input and the synthetic workflow work without Gemini. AI extraction requires human review and is not diagnosis. Public routing and directory services are best-effort; route fallback provenance is labeled. Only fictional coordinates and observations may be sent to optional external providers. Keep keys in server-side environment variables; never commit them.

For Render, select the `main` branch, use the [Dockerfile](Dockerfile) or [render.yaml](render.yaml), and configure the optional provider variables in Render. The frontend and backend share the HTTPS origin. No access code or demo mode configuration is required. Free-tier storage may reset on restart/spin-down; use a persistent disk and appropriate database configuration if retention is needed.

## 5. Data and components

No custom hardware or separately trained model weights are required for the core PoC.

| Component | Included source / description |
| --- | --- |
| Frontend | `frontend/` — React, TypeScript, Vite and Leaflet |
| Backend and data | `app/` — FastAPI, SQLAlchemy, SQLite and WebSockets |
| Optimisation and research | `goldenlink_intelligence/` — NetworkX, OR-Tools CP-SAT and synthetic scenarios |
| Example data | [seed_demo.py](seed_demo.py) — six fictional resources (two responders, two ambulances, two hospitals); fictional incidents entered in the demo |
| Configuration | [requirements.txt](requirements.txt), [frontend/package.json](frontend/package.json), [`.env.example`](.env.example), [Dockerfile](Dockerfile), [render.yaml](render.yaml) |
| Verification and examples | `tests/`, `backend_tests/`, `scripts/`, `examples/` |

Directory search uses mapped hospital geography, not an official clinical facility registry. Imported or discovered candidate readiness and trauma capability are simulated for training. Research and coverage inputs are synthetic and intentionally reproducible.

## 6. Results and road safety impact

The [19 December 2026 CI run](https://github.com/ctanvi7/GoldenLink/actions/runs/50501750690) on application commit `29f550bc0790dcf6130629efcdc93d70a36197dd` completed all three verification jobs successfully.

| Verification | Observed outcome |
| --- | --- |
| Automated Python tests | **156 passed**, 2 warnings |
| Frontend production build | Passed |
| Isolated Docker smoke test | Passed: HTTP/WebSocket, plan, failure recovery, crew preservation, training handover and release |
| Synthetic research workflow | COMPLETE; structured JSON artifact produced |
| Two-incident allocation fixture | Joint CP-SAT eliminates double-booking; 27 s feasible objective vs 22 s conflicting independent objective |
| Three incidents, two ambulances | INFEASIBLE; explicit escalation |
| Separate fictional mapped-rescue example | 3.7 min estimated first assistance; 32.2 min estimated appropriate care |

The 22 s / 27 s values are modeled objective values in a small fixed fixture, not actual emergency journey durations. The 3.7 / 32.2 min estimates are not a measured reduction against a baseline. No clinical or field-effectiveness claims are made.

### Reproduce the evidence

From the repository root (with Python dependencies installed):

```bash
python -m pytest backend_tests tests -q
python -m pytest tests/test_phase4.py -q
python -m examples.final_research_workflow --output results/goldenlink-workflow.json
```

Frontend:

```bash
cd frontend
npm install
npm run build
```

For a fresh, isolated running Docker training container, the smoke test verifies the core lifecycle without live external API calls:

```bash
docker run -d --name goldenlink-check -p 8000:8000 goldenlink
# Wait for http://localhost:8000/health before running the next command.
docker exec goldenlink-check python -m scripts.smoke_deployment
docker stop goldenlink-check
docker rm goldenlink-check
```

Alternatively see the [existing PowerShell verification script](scripts/verify_submission.ps1); it expects a Python 3.12 environment at `.venv312` and uses a separate temporary database. The hosted smoke test supports optional live provider checks; do not run it concurrently with a judge demonstration. See [extended demo and verification sequence](SUBMISSION_DEMO.md).

[Detailed experimental results, test conditions, limitations and reproduction guide](docs/RESULTS.md)

### Pilot and safety metrics

We propose a six-week supervised pilot on one highway-to-urban hospital corridor: establish verified partner capabilities and baseline timings (weeks 1–2), conduct matched drills including hospital failure, concurrent incidents, night, rain and low connectivity (weeks 3–4), and evaluate median/P90 times, conflicts, acknowledgments, completed handovers and recovery (weeks 5–6).

Pilot targets, not achieved results: at least 15% lower median report-to-first-assistance and confirmed-handover times versus matched existing practice, zero conflicting assignments and explicit escalation of every infeasible plan. Proposed deployment partners are district EMS, highway operators, participating hospitals and trained first-responder organisations. Estimated pilot software infrastructure: ₹2,000–7,000/month excluding staffing, integration, taxes and responder payments. Partner-funded payment for verified assistance by approved responders is planned, not implemented.

Production would require clinical oversight, verification of facility capacity/capabilities, authentication, isolated records, privacy/consent controls, approved emergency-service interfaces and resilient communication. Public training role labels are not authentication. Global in-memory request budgets reset on restart; they are not persistent provider quotas or tenant isolation. Acknowledgment timeouts, stale resources, absent feasible routes, provider outages and insufficient capacity can result in escalation. Field reliability in difficult conditions has not been established.

## 7. Demo and pitch links

- [Open the deployed training prototype](https://goldenlink.onrender.com/) — no access code.
- [Idea submission PDF](docs/submission/GoldenLink_AI_Idea_Submission_Final.pdf)
- [Pitch deck PDF](docs/submission/GoldenLink_AI_Final_Pitch.pdf) and [editable PowerPoint](docs/submission/GoldenLink_AI_Final_Pitch.pptx)
- [Complete demo sequence](SUBMISSION_DEMO.md)
- [Watch the recorded demo video (Google Drive)](https://drive.google.com/file/d/1POze9XEj1VTMB7ZANh-UI498eNQjolxB/view?usp=sharing)

## 8. Team

| Member | Contribution |
| --- | --- |
| **Tanvi** | UI/UX design, application integration, geospatial API integration and Git version control |
| **Avanija** | AI development, optimisation, research and mathematical modelling |
| **Nandhika** | Backend development, database management and real-time coordination |

## Evidence and credits

- [IIT Madras CoERS — Road Safety Hackathon 2027](https://coers.iitm.ac.in/road-safety-hackathon-2027/): challenge theme and road-safety statistics.
- [Mathew et al., Prehospital Care for Road Traffic Injury Victims (2024)](https://pubmed.ncbi.nlm.nih.gov/39552832/): Kerala prospective study.
- [Giribabu et al., Road accidents on Indian National highways (2024)](https://pubmed.ncbi.nlm.nih.gov/38605810/): highway survey.
- [GitHub Actions verification](https://github.com/ctanvi7/GoldenLink/actions/runs/50501750690), [allocation tests](tests/test_phase4.py) and [research workflow](examples/final_research_workflow.py).
- Software and services: React, TypeScript, Vite, Leaflet, FastAPI, Uvicorn, SQLite, SQLAlchemy, Pydantic, NetworkX, Google OR-Tools, Google Gemini, Geoapify, OpenStreetMap contributors, OSRM, Docker, Render and GitHub Actions. Dependencies are listed in the source manifests. Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright); mapped search may use Geoapify. No additional private patient dataset is used.
