"""Observable network diagnostics domain API (thin facade)."""

from .phase6 import DiagnosticResult, DiagnosticsHistoryStore, NetworkDiagnostics

__all__ = ["DiagnosticResult", "DiagnosticsHistoryStore", "NetworkDiagnostics"]
