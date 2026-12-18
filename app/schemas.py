from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field


class IncidentCreate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    location_accuracy_m: float | None = Field(default=None, ge=0)
    description: str = Field(default="", max_length=3000)
    reported_victims: int = Field(default=1, ge=1, le=500)
    simulation: bool = True


class ResourceCreate(BaseModel):
    id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["responder", "ambulance", "hospital"]
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    capabilities: list[str] = []
    status: Literal["available", "busy", "unavailable", "unknown"] = "available"
    verified: bool = False
    simulation: bool = True
    metadata: dict[str, Any] = {}


class LocationUpdate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0)


class StatusUpdate(BaseModel):
    status: Literal["available", "busy", "unavailable", "unknown"]


class RejectRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ReadinessUpdate(BaseModel):
    ready: bool
    confirmed_capabilities: list[str] = []
    note: str = Field(default="", max_length=500)


class HandoverRequest(BaseModel):
    receiving_hospital_id: str
    confirmed_by: str = Field(min_length=1, max_length=120)
    notes: str = Field(default="", max_length=1000)


class SimulationEvent(BaseModel):
    incident_id: str
    event: Literal["ambulance_unavailable", "hospital_unavailable", "responder_unavailable", "new_incident"]
    resource_id: str | None = None
    note: str = ""


class EventOut(BaseModel):
    id: int
    incident_id: str
    event_type: str
    source: str
    payload: dict
    created_at: datetime

    class Config:
        from_attributes = True
