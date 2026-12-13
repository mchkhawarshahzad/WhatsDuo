"""Timer-driven scheduler for local account reminders."""

from __future__ import annotations

import logging
import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ..core.config import ConfigStore
from ..core.reminders import Reminder, ReminderStore

log = logging.getLogger(__name__)


class ReminderScheduler(QObject):
    """Checks due reminders and emits ``reminderDue`` exactly once per due time."""

    reminderDue = pyqtSignal(object)

    def __init__(
        self,
        store: ConfigStore,
        reminders: ReminderStore,
        parent: QObject | None = None,
        interval_ms: int = 30_000,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.reminders = reminders
        self.timer = QTimer(self)
        self.timer.setInterval(max(1000, int(interval_ms)))
        # The timer is a child of this QObject; a bound slot keeps the
        # connection tied to the scheduler's lifetime.
        self.timer.timeout.connect(self.check)

    def start(self) -> None:
        self.timer.start()

    def stop(self) -> None:
        self.timer.stop()

    def check(self, now: float | None = None) -> list[Reminder]:
        """Emit due reminders and persist their new state. Testable without a timer."""
        current = time.time() if now is None else now
        fired: list[Reminder] = []
        for reminder in self.reminders.due(current):
            self.reminderDue.emit(reminder)
            self.reminders.mark_fired(reminder, now=current)
            fired.append(reminder)
        if fired:
            try:
                self.store.save()
            except Exception as exc:
                log.warning("Could not persist fired reminders: %s", exc)
        return fired
