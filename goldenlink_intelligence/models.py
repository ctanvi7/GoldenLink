"""Validated, technology-independent models used by the intelligence engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math


@dataclass(frozen=True, slots=True)
class Coordinate:
    """A geographic coordinate in decimal degrees."""

    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.latitude) or not -90 <= self.latitude <= 90:
            raise ValueError("latitude must be finite and between -90 and 90")
        if not math.isfinite(self.longitude) or not -180 <= self.longitude <= 180:
            raise ValueError("longitude must be finite and between -180 and 180")


@dataclass(frozen=True, slots=True)
class Incident:
    """An incident and configurable, scenario-supplied requirements.

    ``requirements`` are labels only; this model makes no clinical claims.
    """

    incident_id: str
    location: Coordinate
    requirements: frozenset[str] = field(default_factory=frozenset)
    priority: int = 1

    def __post_init__(self) -> None:
        if not self.incident_id.strip():
            raise ValueError("incident_id must not be empty")
        object.__setattr__(self, "requirements", frozenset(self.requirements))
        if any(not isinstance(item, str) or not item.strip() for item in self.requirements):
            raise ValueError("requirements must contain non-empty strings")
        if isinstance(self.priority, bool) or not isinstance(self.priority, int) or self.priority < 1:
            raise ValueError("priority must be a positive integer")


class ResourceKind(str, Enum):
    """Resource categories used by later matching and allocation phases."""

    RESPONDER = "responder"
    AMBULANCE = "ambulance"
    HOSPITAL = "hospital"


@dataclass(frozen=True, slots=True)
class Resource:
    """An available or unavailable responder, ambulance, or hospital."""

    resource_id: str
    kind: ResourceKind
    location: Coordinate
    capabilities: frozenset[str] = field(default_factory=frozenset)
    available: bool = True
    capacity: int = 1

    def __post_init__(self) -> None:
        if not self.resource_id.strip():
            raise ValueError("resource_id must not be empty")
        if not isinstance(self.kind, ResourceKind):
            raise ValueError("kind must be a ResourceKind")
        object.__setattr__(self, "capabilities", frozenset(self.capabilities))
        if any(not isinstance(item, str) or not item.strip() for item in self.capabilities):
            raise ValueError("capabilities must contain non-empty strings")
        if not isinstance(self.available, bool):
            raise ValueError("available must be a boolean")
        if isinstance(self.capacity, bool) or not isinstance(self.capacity, int) or self.capacity < 1:
            raise ValueError("capacity must be a positive integer")
