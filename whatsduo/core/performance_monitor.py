"""Lightweight performance sampling (thin facade)."""

from .performance import discover_renderers
from .phase6 import (
    PerformanceCollector, PerformanceHistoryStore, PerformanceSample,
    performance_recommendations,
)

__all__ = [
    "PerformanceCollector", "PerformanceHistoryStore", "PerformanceSample",
    "performance_recommendations", "discover_renderers",
]
