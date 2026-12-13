"""Pure regressions for the Phase 1–10 gap audit.

These checks need no Qt runtime: they cover weak signal callbacks, source-level
guards against long-lived ``self``-capturing lambdas, QWidget API shadowing and
stale architecture/documentation references.
"""

from __future__ import annotations

import gc
import re
import weakref
from pathlib import Path

from whatsduo.desktop.signal_lifetime import weak_slot

ROOT = Path(__file__).resolve().parents[1]


def _source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


class _Owner:
    def __init__(self) -> None:
        self.calls: list[object] = []

    def record(self, value: object) -> None:
        self.calls.append(value)

    def record_two(self, first: object, second: object) -> None:
        self.calls.append((first, second))


class _WeakArg:
    pass


def test_weak_slot_calls_owner_method_with_bound_arguments():
    owner = _Owner()
    arg = _WeakArg()
    callback = weak_slot(owner, "record", arg)

    callback("ignored signal payload", 42)

    assert owner.calls == [arg]


def test_weak_slot_forwards_signal_arguments_before_bound_arguments():
    owner = _Owner()
    callback = weak_slot(owner, "record_two", "source", forward_signal_args=True)

    callback("payload")

    assert owner.calls == [("payload", "source")]


def test_weak_slot_supports_immutable_arguments():
    owner = _Owner()
    callback = weak_slot(owner, "record", 42)

    callback()

    assert owner.calls == [42]


def test_weak_slot_does_not_retain_owner():
    owner = _Owner()
    arg = _WeakArg()
    owner_ref = weakref.ref(owner)
    callback = weak_slot(owner, "record", arg)

    del owner
    gc.collect()

    assert owner_ref() is None
    callback()  # must be a no-op rather than calling a deleted QObject


def test_weak_slot_noops_when_weak_argument_is_gone():
    owner = _Owner()
    arg = _WeakArg()
    callback = weak_slot(owner, "record", arg)

    del arg
    gc.collect()
    callback()

    assert owner.calls == []


def test_long_lived_signal_connections_are_context_safe():
    forbidden = {
        "whatsduo/desktop/theme.py": (
            "hints.colorSchemeChanged.connect(lambda",
        ),
        "whatsduo/desktop/downloads.py": (
            "signal.connect(lambda",
        ),
        "whatsduo/desktop/notifications.py": (
            "closed.connect(lambda",
        ),
        "whatsduo/desktop/phase6.py": (
            "signals.results.connect(lambda",
            "signals.failed.connect(lambda",
        ),
        "whatsduo/desktop/reminders.py": (
            "self.timer.timeout.connect(lambda",
        ),
        "whatsduo/worker.py": (
            "retry_timer.timeout.connect(lambda",
        ),
        "whatsduo/ui/phase6_panels.py": (
            "signal.connect(lambda",
            "failure.connect(lambda",
        ),
    }
    for relative_path, needles in forbidden.items():
        source = _source(relative_path)
        for needle in needles:
            assert needle not in source, (relative_path, needle)

    main_window = _source("whatsduo/ui/main_window.py")
    assert "theme.changed.connect(self._on_theme_changed)" in main_window
    assert "workspaceRequested.connect(self._on_tray_workspace_requested)" in main_window


def test_qwidget_api_is_not_shadowed_by_control_attributes():
    dialogs = _source("whatsduo/ui/dialogs.py")
    assert "self.size = QLabel" not in dialogs
    assert "self.size_label = QLabel" in dialogs

    update_dialog = _source("whatsduo/ui/update_dialog.py")
    assert "self.result = QPlainTextEdit" not in update_dialog
    assert "self.result_view = QPlainTextEdit" in update_dialog


def test_architecture_adr_range_is_current():
    architecture = _source("docs/ARCHITECTURE.md")
    adr_numbers = [int(value) for value in re.findall(r"^## ADR-(\d+)", architecture, re.MULTILINE)]
    assert adr_numbers
    assert max(adr_numbers) == 31
    assert "ADR-28/29/30" in architecture

    readme = _source("README.md")
    assert "ADR-1 … ADR-31" in readme
    assert "docs/PHASE1_10_GAP_AUDIT.md" in readme
