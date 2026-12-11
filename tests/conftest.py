"""Test bootstrap: headless Qt platform, no display required."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "minimal")
os.environ.setdefault("QT_LOGGING_RULES", "*.debug=false")


@pytest.fixture(scope="session")
def qapp():
    """A single QApplication for all Qt tests; skipped when Qt is unavailable."""
    try:
        widgets = pytest.importorskip("PyQt6.QtWidgets")
    except ImportError as exc:  # missing system Qt libraries, not just the wheel
        pytest.skip(f"Qt runtime unavailable: {exc}")
    app = widgets.QApplication.instance()
    if app is None:
        app = widgets.QApplication([])
    return app
