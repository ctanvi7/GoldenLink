# GoldenLink frontend — Member 1

Run Node 20+:
```sh
npm install
npm run dev
npm run build
```
Deploy with Vercel root directory frontend, Vite preset. Copy .env.example to .env.local and set VITE_API_URL to the approved test FastAPI origin. No emergency dispatch is supported. All created incidents are simulation=true. Local sandbox is browser-memory only, and never generates a fake optimiser response. Map tiles need internet. Browser speech recognition support varies and may use a browser vendor service; use test observations only. GPS requires consent and HTTPS or localhost. GPS is shared only while tracking is enabled; stop before leaving a test session.

## Integration contract (provisional; confirm with Member 3)
GET /api/incidents -> Incident[]
GET /api/resources -> Resource[]
GET /api/incidents/{id}/plans -> Plan[] (newest first)
GET /api/incidents/{id}/timeline -> Event[]
POST /api/incidents -> Incident
POST /api/incidents/{id}/optimise -> Plan
POST /api/plans/{id}/approve
POST /api/assignments/{id}/accept or reject
POST /api/resources/location
PATCH /api/resources/{id}/status
POST /api/hospitals/{id}/confirm
POST /api/simulation/events
POST /api/simulation/run
GET /api/analytics/summary
GET /api/coverage
WS /ws/incidents/{id} -> Event
See src/api.ts for proposed types. Backend must enforce authentication, authorisation, simulation isolation, CORS for frontend origin and clinical constraints. Cookie credentials are included; WebSocket server must authenticate separately. UI role selection is not authentication.

## Status
Implemented: responsive routes, test SOS, manual pin, consent-based browser GPS, browser speech transcription, map, test resource selection, API request controls, WebSocket reconnect, incident timeline, failure injection controls, raw analytics and coverage output.
Pending: backend contract verification, actual auth flow, server-side multi-device dispatch and notifications, handover and arrival controls, offline queue/service worker, chart and coverage overlays, browser and device QA. No clinical or government integration. No measured results claimed.

## Phase 2 additions
Offline IndexedDB drafts require manual review and submission; Idempotency-Key sent on submission (backend must implement deduplication). Service worker caches app shell only, never API data. Install support varies by browser. Route preview requests public OSRM only on explicit user action, using standard vehicle profile. Coverage expects zones with lat/lon and response_minutes (or time_minutes/estimated_minutes); analytics expects array or results/models/benchmarks containing numeric metrics. Raw data always available for incompatible schemas.
New provisional endpoint: PATCH /api/assignments/{id}/status with {status: en_route|arrived}. Existing handover and hospital confirm endpoints are now exposed. Backend must reject invalid transitions and enforce test isolation and role permissions. No new backend files changed. No automatic real emergency notifications. Build and physical-device testing still required.
