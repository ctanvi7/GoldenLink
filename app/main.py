from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.database import Base, engine, SessionLocal
from app.models import IncidentEvent, Incident
from app.websocket_manager import manager
from app.api import incidents, resources, assignments, hospitals, simulation, analytics, coverage, directory

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="GoldenLink AI Backend",
    version="1.0.0",
    description="Emergency response coordination prototype API. Not a certified dispatch service.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(incidents.router)
app.include_router(resources.router)
app.include_router(assignments.router)
app.include_router(hospitals.router)
app.include_router(simulation.router)
app.include_router(analytics.router)
app.include_router(coverage.router)
app.include_router(directory.router)


@app.get("/")
def root():
    return {"name": "GoldenLink AI", "status": "running", "mode": "prototype"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.websocket("/ws/incidents/{incident_id}")
async def incident_socket(websocket: WebSocket, incident_id: str, after_event_id: int = Query(default=0, ge=0)):
    await manager.connect(incident_id, websocket)
    try:
        with SessionLocal() as db:
            incident = db.get(Incident, incident_id)
            if incident:
                events = db.query(IncidentEvent).filter(
                    IncidentEvent.incident_id == incident_id,
                    IncidentEvent.id > after_event_id,
                ).order_by(IncidentEvent.id).all()
                for event in events:
                    await websocket.send_json({
                        "event_id": event.id,
                        "incident_id": event.incident_id,
                        "event_type": event.event_type,
                        "source": event.source,
                        "payload": event.payload,
                        "created_at": event.created_at.isoformat(),
                    })
        while True:
            message = await websocket.receive_json()
            if message.get("action") == "ping":
                await websocket.send_json({"action": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(incident_id, websocket)
    except Exception:
        manager.disconnect(incident_id, websocket)
        await websocket.close()
