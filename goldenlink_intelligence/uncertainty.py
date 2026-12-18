"""Validated interval estimates and transparent rescue-pathway cost policies.

Intervals are synthetic/model inputs, not empirical emergency-response
statistics. Totals use interval arithmetic with a monotone maximum for the
parallel ambulance/responder arrival component; no independence assumption is
made. Missing components fall back to deterministic Phase 3 values and are
reported explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from types import MappingProxyType
from typing import Mapping

from .rescue_optimizer import PathwayPlan


class ObjectivePolicy(str, Enum):
    """Optimization objective applied to a pathway interval."""

    NOMINAL = "nominal"
    CONSERVATIVE = "conservative"
    RISK_ADJUSTED = "risk_adjusted"


@dataclass(frozen=True, slots=True)
class TimeInterval:
    """Non-negative nominal time with consistent lower and upper bounds."""

    nominal: float
    lower: float
    upper: float
    source: str | None = None

    def __post_init__(self) -> None:
        for name in ("nominal", "lower", "upper"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if self.lower > self.nominal or self.nominal > self.upper:
            raise ValueError("bounds must satisfy lower <= nominal <= upper")
        if self.source is not None and (not isinstance(self.source, str) or not self.source.strip()):
            raise ValueError("source must be a non-empty string or None")


@dataclass(frozen=True, slots=True)
class PathwayTimeEstimate:
    """Nominal, interval, uncertainty, and objective costs for one pathway."""

    nominal: float
    lower: float
    upper: float
    uncertainty_magnitude: float
    objective_cost: float
    policy: ObjectivePolicy
    risk_weight: float
    components: Mapping[str, TimeInterval]
    fallback_components: tuple[str, ...]
    uncertainty_sources: tuple[str, ...]
    synthetic_uncertainty: bool


def estimate_pathway_time(
    pathway: PathwayPlan,
    *,
    component_intervals: Mapping[str, TimeInterval] | None = None,
    policy: ObjectivePolicy = ObjectivePolicy.NOMINAL,
    risk_weight: float = 0.0,
) -> PathwayTimeEstimate:
    """Aggregate component intervals and compute a configured pathway cost.

    Component keys: ``dispatch``, ``ambulance_travel``, ``responder_travel``,
    ``scene``, ``transport``, ``hospital_handover``, ``additional_transfer``.
    Components omitted from input use their corresponding Phase 3 nominal
    value as a point interval and are listed in ``fallback_components``.
    """
    if not isinstance(pathway, PathwayPlan):
        raise ValueError("pathway must be a Phase 3 PathwayPlan")
    if not isinstance(policy, ObjectivePolicy):
        raise ValueError("policy must be an ObjectivePolicy")
    if isinstance(risk_weight, bool) or not isinstance(risk_weight, (int, float)) or not math.isfinite(risk_weight) or risk_weight < 0:
        raise ValueError("risk_weight must be finite and non-negative")
    supplied = {} if component_intervals is None else component_intervals
    if not isinstance(supplied, Mapping) or any(
        not isinstance(key, str) or not isinstance(value, TimeInterval)
        for key, value in supplied.items()
    ):
        raise ValueError("component_intervals must map component names to TimeInterval values")
    base: dict[str, float] = {
        "dispatch": pathway.estimated_dispatch_time,
        "ambulance_travel": pathway.ambulance_route_time,
        "responder_travel": pathway.responder_route_time or 0.0,
        "scene": pathway.scene_completion_time - pathway.estimated_dispatch_time - max(
            pathway.ambulance_route_time,
            pathway.responder_route_time or 0.0,
        ),
        "transport": pathway.transport_route_time,
        "hospital_handover": pathway.hospital_handover_time,
        "additional_transfer": pathway.additional_transfer_time,
    }
    unknown = set(supplied) - set(base)
    if unknown:
        raise ValueError(f"unknown pathway uncertainty components: {sorted(unknown)}")
    components: dict[str, TimeInterval] = {}
    fallbacks: list[str] = []
    sources: set[str] = set()
    for name, nominal in base.items():
        interval = supplied.get(name)
        if interval is None:
            interval = TimeInterval(float(nominal), float(nominal), float(nominal))
            fallbacks.append(name)
        elif interval.source:
            sources.add(interval.source)
        components[name] = interval

    def total(field: str) -> float:
        arrival = max(
            getattr(components["ambulance_travel"], field),
            getattr(components["responder_travel"], field),
        )
        return float(
            getattr(components["dispatch"], field)
            + arrival
            + getattr(components["scene"], field)
            + getattr(components["transport"], field)
            + getattr(components["hospital_handover"], field)
            + getattr(components["additional_transfer"], field)
        )

    nominal, lower, upper = total("nominal"), total("lower"), total("upper")
    if policy == ObjectivePolicy.NOMINAL:
        cost = nominal
    elif policy == ObjectivePolicy.CONSERVATIVE:
        cost = upper
    else:
        cost = nominal + float(risk_weight) * (upper - nominal)
    return PathwayTimeEstimate(
        nominal, lower, upper, upper - nominal, cost, policy, float(risk_weight),
        MappingProxyType(dict(components)), tuple(fallbacks), tuple(sorted(sources)), bool(supplied),
    )
