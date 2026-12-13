"""Qt panel for user-initiated local data lifecycle and retention controls."""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTableWidget,
    QVBoxLayout, QWidget,
)

from ..core.data_lifecycle import (
    report_to_markdown,
    validate_data_lifecycle_markdown,
    validate_data_lifecycle_report,
)
from .phase6_widgets import (
    Card, Heading, MutedLabel, StatusPill, button_row, fill_table,
)

_MISSING = object()


class DataLifecyclePanel(QWidget):
    """Preview, apply, export and verify bounded local retention plans."""

    def __init__(
        self,
        callbacks: dict[str, Callable[..., Any]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("DataLifecyclePanel")
        self.callbacks = dict(callbacks or {})
        self.report: dict[str, Any] | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        title_row = QHBoxLayout()
        title_row.addWidget(Heading("Local data lifecycle"))
        title_row.addStretch(1)
        self.status_pill = StatusPill("Not generated")
        title_row.addWidget(self.status_pill)
        layout.addLayout(title_row)
        layout.addWidget(MutedLabel(
            "Audit and trim bounded local histories only. Accounts, QR logins, "
            "Chromium profiles, cookies, caches, downloads, chat content and "
            "credentials are out of scope. Quarantine files are listed but "
            "never deleted. Dry-run is the default; no network request is made."
        ))
        self.summary_label = QLabel("No retention plan generated yet.")
        self.summary_label.setObjectName("DataLifecycleSummary")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)
        self.policy_label = QLabel("")
        self.policy_label.setObjectName("DataLifecyclePolicy")
        self.policy_label.setWordWrap(True)
        layout.addWidget(self.policy_label)

        actions = Card("User-initiated actions")
        self.preview_button = QPushButton("Preview retention")
        self.preview_button.setObjectName("DataLifecyclePreview")
        self.preview_button.clicked.connect(self.generate)
        self.apply_button = QPushButton("Apply retention")
        self.apply_button.setObjectName("DataLifecycleApply")
        self.apply_button.clicked.connect(self.apply_retention)
        self.json_button = QPushButton("Export JSON")
        self.json_button.setObjectName("DataLifecycleExportJson")
        self.json_button.clicked.connect(self.export_json)
        self.markdown_button = QPushButton("Export Markdown")
        self.markdown_button.setObjectName("DataLifecycleExportMarkdown")
        self.markdown_button.clicked.connect(self.export_markdown)
        self.verify_button = QPushButton("Verify an existing report")
        self.verify_button.setObjectName("DataLifecycleVerify")
        self.verify_button.clicked.connect(self.verify_existing)
        actions.add(button_row(
            self.preview_button, self.apply_button, self.json_button,
            self.markdown_button, self.verify_button,
        ))
        layout.addWidget(actions)

        tables = QVBoxLayout()
        action_card = Card("Retention actions")
        self.actions_table = QTableWidget(0, 7)
        self.actions_table.setObjectName("DataLifecycleActions")
        action_card.add(self.actions_table)
        state_card = Card("Local state files")
        self.state_table = QTableWidget(0, 5)
        self.state_table.setObjectName("DataLifecycleStateFiles")
        state_card.add(self.state_table)
        quarantine_card = Card("Quarantine files (preserved)")
        self.quarantine_table = QTableWidget(0, 3)
        self.quarantine_table.setObjectName("DataLifecycleQuarantine")
        quarantine_card.add(self.quarantine_table)
        tables.addWidget(action_card, 2)
        tables.addWidget(state_card, 1)
        tables.addWidget(quarantine_card, 1)
        layout.addLayout(tables, 3)

        preview_card = Card("Markdown preview")
        self.preview = QPlainTextEdit()
        self.preview.setObjectName("DataLifecyclePreviewText")
        self.preview.setReadOnly(True)
        self.preview.setPlainText("Generate a retention plan to see a redacted Markdown preview.")
        preview_card.add(self.preview)
        layout.addWidget(preview_card, 1)

        self.status_label = QLabel("No retention plan generated yet.")
        self.status_label.setObjectName("DataLifecycleStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

    def _call(self, name: str, *args: Any) -> Any:
        callback = self.callbacks.get(name)
        return callback(*args) if callable(callback) else _MISSING

    def generate(self) -> dict[str, Any] | None:
        document = self._call("build")
        if document is _MISSING or not isinstance(document, dict):
            self.status_label.setText("No data lifecycle builder is available.")
            return None
        self._render(document)
        return document

    def apply_retention(self) -> dict[str, Any] | None:
        document = self._call("apply")
        if document is _MISSING:
            self.status_label.setText("No retention handler is available.")
            return None
        if isinstance(document, dict):
            self._render(document)
            return document
        self.status_label.setText("Retention was not applied or no audit was returned.")
        return None

    def refresh(self, *_args: Any) -> None:
        if isinstance(self.report, dict):
            self._render(self.report)
        else:
            self.status_label.setText("No retention plan generated yet.")

    def _render(self, document: dict[str, Any]) -> None:
        self.report = dict(document)
        issues = validate_data_lifecycle_report(self.report)
        summary = self.report.get("summary", {}) if isinstance(self.report.get("summary"), dict) else {}
        policy = self.report.get("policy", {}) if isinstance(self.report.get("policy"), dict) else {}
        overall = str(summary.get("overall_status", "unknown"))
        state = overall if overall in {"ok", "warn", "error", "info"} else "info"
        self.status_pill.set_state(state, overall.upper())
        if issues:
            self.status_pill.set_state("error", "INVALID")
            self.summary_label.setText("Generated report failed privacy or schema validation.")
            self.policy_label.setText("")
            self.status_label.setText("; ".join(issues[:3]))
            fill_table(self.actions_table, ("Status", "Target", "Field", "Before", "After", "Removed", "Detail"), ())
            fill_table(self.state_table, ("Name", "Bytes", "Mode", "Schema", "Valid"), ())
            fill_table(self.quarantine_table, ("Name", "Bytes", "Mode"), ())
            self.preview.setPlainText("Report is invalid and was not previewed.")
            return
        dry_run = bool(summary.get("dry_run", True))
        self.summary_label.setText(
            f"Overall: {overall.upper()} · "
            f"{int(summary.get('action_count', 0) or 0)} action(s) · "
            f"{int(summary.get('proposed_trim_count', 0) or 0)} proposed trim(s) · "
            f"{int(summary.get('applied_trim_count', 0) or 0)} applied trim(s) · "
            f"{'Dry run' if dry_run else 'Apply mode'}"
        )
        self.policy_label.setText(
            "Policy: "
            + ", ".join(
                f"{key}={policy.get(key, '—')}"
                for key in (
                    "enabled", "dry_run", "notification_history_limit",
                    "command_usage_limit", "recovery_history_limit",
                    "performance_history_limit",
                )
            )
        )
        actions = self.report.get("actions", []) if isinstance(self.report.get("actions"), list) else []
        fill_table(
            self.actions_table,
            ("Status", "Target", "Field", "Before", "After", "Removed", "Detail"),
            (
                (
                    str(item.get("status", "info")) if isinstance(item, dict) else "info",
                    str(item.get("target", "")) if isinstance(item, dict) else "",
                    str(item.get("field", "")) if isinstance(item, dict) else "",
                    str(item.get("before", 0)) if isinstance(item, dict) else "0",
                    str(item.get("after", 0)) if isinstance(item, dict) else "0",
                    str(item.get("remove_count", 0)) if isinstance(item, dict) else "0",
                    str(item.get("detail", "")) if isinstance(item, dict) else "",
                )
                for item in actions[:200]
            ),
            stretch_column=6,
        )
        state_files = self.report.get("state_files", []) if isinstance(self.report.get("state_files"), list) else []
        fill_table(
            self.state_table,
            ("Name", "Bytes", "Mode", "Schema", "Valid"),
            (
                (
                    str(item.get("name", "")) if isinstance(item, dict) else "",
                    str(item.get("bytes", 0)) if isinstance(item, dict) else "0",
                    str(item.get("mode", "")) if isinstance(item, dict) else "",
                    str(item.get("schema_version", "—") if isinstance(item, dict) and item.get("schema_version") is not None else "—"),
                    str(bool(item.get("valid_document", False))) if isinstance(item, dict) else "False",
                )
                for item in state_files[:200]
            ),
            stretch_column=0,
        )
        quarantine = self.report.get("quarantine_files", []) if isinstance(self.report.get("quarantine_files"), list) else []
        fill_table(
            self.quarantine_table,
            ("Name", "Bytes", "Mode"),
            (
                (
                    str(item.get("name", "")) if isinstance(item, dict) else "",
                    str(item.get("bytes", 0)) if isinstance(item, dict) else "0",
                    str(item.get("mode", "")) if isinstance(item, dict) else "",
                )
                for item in quarantine[:200]
            ),
            stretch_column=0,
        )
        markdown = report_to_markdown(self.report)
        markdown_issues = validate_data_lifecycle_markdown(markdown)
        self.preview.setPlainText(markdown if not markdown_issues else "Markdown preview failed privacy validation.")
        self.status_label.setText(
            f"Generated locally at {self.report.get('generated_at', 'unknown')}; "
            f"{int(summary.get('quarantine_file_count', 0) or 0)} quarantine file(s) preserved; "
            "no session data modified."
        )

    def export_json(self) -> Any:
        result = self._call("export_json")
        if result is _MISSING:
            self.status_label.setText("No JSON export handler is available.")
            return None
        self.status_label.setText("JSON export completed locally." if not isinstance(result, str) else result)
        return result

    def export_markdown(self) -> Any:
        result = self._call("export_markdown")
        if result is _MISSING:
            self.status_label.setText("No Markdown export handler is available.")
            return None
        self.status_label.setText("Markdown export completed locally." if not isinstance(result, str) else result)
        return result

    def verify_existing(self) -> Any:
        result = self._call("verify")
        if result is _MISSING:
            self.status_label.setText("No verifier is available.")
            return None
        if isinstance(result, (list, tuple)):
            issues = [str(item) for item in result]
            self.status_label.setText("Report is valid." if not issues else "Report is invalid: " + "; ".join(issues[:3]))
        else:
            self.status_label.setText(str(result))
        return result
