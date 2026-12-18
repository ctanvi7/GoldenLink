from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from app.models import Incident
from app.services.routing import haversine_km


def find_possible_duplicates(db: Session, latitude: float, longitude: float, minutes: int = 30, radius_km: float = 0.5):
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    candidates = db.query(Incident).filter(Incident.status != "closed").all()
    matches = []
    for incident in candidates:
        created_at = incident.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if created_at < cutoff:
            continue
        distance = haversine_km(latitude, longitude, incident.latitude, incident.longitude)
        if distance <= radius_km:
            matches.append({"incident_id": incident.id, "distance_km": round(distance, 3)})
    return matches
