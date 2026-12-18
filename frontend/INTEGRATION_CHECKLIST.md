# Member 1 handoff
- Configure VITE_API_URL in frontend/.env.local; restart Vite.
- Verify API types in src/api.ts and README; no backend implementation assumed.
- Backend must provide GET /api/resources, enforce authentication and test-only access; role picker does not authenticate.
- Confirm PATCH /api/assignments/{id}/status, hospital decline and handover payloads; use explicit server acknowledgements.
- Confirm idempotency header support and CORS with credentials.
- Verify reconnect, missed event recovery, multi-device GPS, failure injection and actual solver results.
- Run npm install && npm run build. Test HTTPS on Android/iOS; speech support varies.
- Production deployment: Vercel root frontend; set test backend origin. No government integration claimed.
- Demo with synthetic incidents only; no real medical data or emergency requests.
