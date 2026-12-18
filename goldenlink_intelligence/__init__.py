"""Core models and optional synthetic workflow for GoldenLink AI research."""

from .models import Coordinate, Incident, Resource, ResourceKind
from .rescue_graph import RescueGraph, Route
from .integration import WorkflowConfig, WorkflowResult, run_research_workflow

__all__ = [
    "Coordinate", "Incident", "Resource", "ResourceKind", "RescueGraph", "Route",
    "WorkflowConfig", "WorkflowResult", "run_research_workflow",
]
