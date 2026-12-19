# GoldenLink AI — Architecture

[Return to README](../README.md)

GoldenLink is a web-based **training prototype** with a React/TypeScript interface and one FastAPI backend. It operates on a shared synthetic incident and event log. Public map locations can be real geography, but clinical capacity, hospital readiness, crews and patient incidents are simulated.

## System architecture

```mermaid
flowchart TB
    subgraph Users["Roles in a training exercise"]
        W["Witness"]
        C["Dispatcher"]
        F["First responder"]
        AM["Ambulance crew"]
        H["Receiving hospital"]
    end
    W & C & F & AM & H <--> UI["React / TypeScript / Leaflet"]
    UI <-->|REST: reports, plans and status<br/>WebSocket: event updates| API["FastAPI"]
    API <-->|SQLAlchemy| DB[("SQLite: incidents, resources,<br/>plans, acknowledgements and events")]
    API --> RG["RescueGraph<br/>Candidate resources + travel estimates"]
    RG --> RP["RescuePath<br/>OR-Tools CP-SAT"]
    RP --> API
    API <--> RH["RescueHandshake<br/>Plan versions + acknowledgements + readiness"]
    API <--> P["Optional external services<br/>Geoapify / OSM / OSRM / Gemini"]
    API --> R["Read-only research advisory<br/>Multi-incident allocation + stress + coverage"]
```

The API proposes a rescue plan for one training incident, subject to dispatcher approval; the multi-incident research feature separately computes an advisory and does not persist dispatch assignments. Availability, capacity, estimated travel, scene completion, transport and handover influence the modeled objective. Where responder assistance is required, scene completion accounts for both necessary arrivals. Travel estimates are standard-driving or modeled fallback values, not emergency-vehicle ETAs.

## Rescue workflow and failure recovery

```mermaid
flowchart TD
    A["Witness reports a fictional crash"] --> B["Human review of incident information"]
    B --> C["Find feasible responder, ambulance and hospital pathway"]
    C --> D{"Feasible plan?"}
    D -- No --> E["Escalate for dispatcher action"]
    D -- Yes --> F["Dispatcher approves plan"]
    F --> G["Crew acknowledgements and hospital test readiness"]
    G --> H["Ambulance arrival and transport"]
    H --> I{"Required resource fails?"}
    I -- Yes --> J["Recompute candidates; retain viable commitments"]
    J --> D
    I -- No --> K["Ambulance arrives at approved hospital"]
    K --> L["Hospital confirms handover"]
    L --> M["Close exercise and release resources"]
```

The reevaluation loop is shown at one point for readability; failures can occur at different lifecycle stages. Confirmed plan version, receiving readiness and ambulance arrival are required before final handover. A revised plan requires dispatcher approval; a failed or infeasible plan must never be presented as a successful dispatch.

## Deployment

- `Dockerfile`: Node builds the frontend, Python serves the API and static frontend together.
- `scripts/start_demo.py`: seeds synthetic resources and starts the server.
- `render.yaml`: hosted Docker web service and environment configuration.
- `app/`: coordination API, data models, WebSocket manager, optional providers and public demo limits.
- `goldenlink_intelligence/`: optimisation, allocation and research implementation.
- `frontend/`: role-specific views and map interface.

For local execution and optional provider settings, see the [setup instructions](../README.md#4-setup-and-run). For test evidence, see [RESULTS.md](RESULTS.md).
