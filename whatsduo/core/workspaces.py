"""Versioned workspace profiles (thin facade over :mod:`whatsduo.core.phase6`)."""

from .phase6 import WorkspaceManager, WorkspaceProfile, WorkspaceStore, WorkspaceView

__all__ = ["WorkspaceManager", "WorkspaceProfile", "WorkspaceStore", "WorkspaceView"]
