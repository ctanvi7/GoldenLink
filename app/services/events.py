from fastapi import WebSocket
from sqlalchemy.orm import Session
from app.models import IncidentEvent
from app.websocket_manager import manager


async def record_event(db: Session, incident_id: str, event_type: str, payload: dict | None = None, source: str = "system"):
    event = IncidentEvent(
        incident_id=incident_id,
        event_type=event_type,
        payload=payload or {},
        source=source,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    message = {
        "event_id": event.id,
        "incident_id": incident_id,
        "event_type": event_type,
        "source": source,
        "payload": event.payload,
        "created_at": event.created_at.isoformat(),
    }
    await manager.broadcast(incident_id, message)
    return event
