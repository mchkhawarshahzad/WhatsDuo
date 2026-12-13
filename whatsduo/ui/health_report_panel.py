"""Qt panel for user-initiated, local-only health reports.

The panel owns no report-building or file-writing logic: it calls explicit
callbacks supplied by MainWindow and renders only the bounded, privacy-checked
document returned by the pure domain layer. This keeps offscreen tests small
and ensures no chat, credential, network or session data reaches the UI.
"""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTableWidget,
    QVBoxLayout, QWidget,
)

from ..core.health_report import (
    report_to_markdown,
    validate_health_report,
    validate_health_report_markdown,
)
from .phase6_widgets import (
    Card, Heading, MutedLabel, StatusPill, button_row, fill_table,
)


class HealthReportPanel(QWidget):
    """Generate, inspect, export and verify bounded local health reports."""

    def __init__(
        self,
        callbacks: dict[str, Callable[..., Any]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("HealthReportPanel")
        self.callbacks = dict(callbacks or {})
        self.report: dict[str, Any] | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        title_row = QHBoxLayout()
        title_row.addWidget(Heading("Local health report"))
        title_row.addStretch(1)
        self.status_pill = StatusPill("Not generated")
        title_row.addWidget(self.status_pill)
        layout.addLayout(title_row)
        layout.addWidget(MutedLabel(
            "A point-in-time, local-only summary of observable app state. "
            "Generate a report before exporting it. Reports omit account "
            "identifiers, notification bodies, chat content, credentials, "
            "cookies, tokens and absolute home paths. No network request is made."
        ))
        self.summary_label = QLabel("No report generated yet.")
        self.summary_label.setObjectName("HealthReportSummary")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        actions = Card("User-initiated actions")
        self.generate_button = QPushButton("Generate report")
        self.generate_button.setObjectName("HealthReportGenerate")
        self.generate_button.clicked.connect(self.generate)
        self.json_button = QPushButton("Export JSON")
        self.json_button.setObjectName("HealthReportExportJson")
        self.json_button.clicked.connect(self.export_json)
        self.markdown_button = QPushButton("Export Markdown")
        self.markdown_button.setObjectName("HealthReportExportMarkdown")
        self.markdown_button.clicked.connect(self.export_markdown)
        self.verify_button = QPushButton("Verify an existing report")
        self.verify_button.setObjectName("HealthReportVerify")
        self.verify_button.clicked.connect(self.verify_existing)
        actions.add(button_row(
            self.generate_button, self.json_button, self.markdown_button,
            self.verify_button,
        ))
        layout.addWidget(actions)

        tables = QVBoxLayout()
        checks_card = Card("Checks")
        self.checks_table = QTableWidget(0, 3)
        self.checks_table.setObjectName("HealthReportChecks")
        checks_card.add(self.checks_table)
        state_card = Card("Local state files")
        self.state_table = QTableWidget(0, 5)
        self.state_table.setObjectName("HealthReportStateFiles")
        state_card.add(self.state_table)
        tables.addWidget(checks_card, 1)
        tables.addWidget(state_card, 1)
        layout.addLayout(tables, 2)

        preview_card = Card("Markdown preview")
        self.preview = QPlainTextEdit()
        self.preview.setObjectName("HealthReportPreview")
        self.preview.setReadOnly(True)
        self.preview.setPlainText("Generate a report to see a redacted Markdown preview.")
        preview_card.add(self.preview)
        layout.addWidget(preview_card, 1)

        self.status_label = QLabel("No report generated yet.")
        self.status_label.setObjectName("HealthReportStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

    def _call(self, name: str, *args: Any) -> Any:
        callback = self.callbacks.get(name)
        return callback(*args) if callable(callback) else None

    def generate(self) -> dict[str, Any] | None:
        """Build a report through the explicit callback and render it."""
        document = self._call("build")
        if not isinstance(document, dict):
            self.status_label.setText("No health report builder is available.")
            return None
        self._render(document)
        return document

    def refresh(self, *_args: Any) -> None:
        """Re-render the current report without rebuilding it."""
        if isinstance(self.report, dict):
            self._render(self.report)
        else:
            self.status_label.setText("No report generated yet.")

    def _render(self, document: dict[str, Any]) -> None:
        self.report = dict(document)
        issues = validate_health_report(self.report)
        summary = self.report.get("summary", {}) if isinstance(self.report.get("summary"), dict) else {}
        app = self.report.get("app", {}) if isinstance(self.report.get("app"), dict) else {}
        overall = str(summary.get("overall_status", "unknown"))
        state = overall if overall in {"ok", "warn", "error", "info"} else "info"
        self.status_pill.set_state(state, overall.upper())
        if issues:
            self.status_pill.set_state("error", "INVALID")
            self.summary_label.setText("Generated report failed privacy or schema validation.")
            self.status_label.setText("; ".join(issues[:3]))
            fill_table(self.checks_table, ("Status", "Check", "Detail"), ())
            fill_table(self.state_table, ("Name", "Bytes", "Mode", "Schema", "Valid"), ())
            self.preview.setPlainText("Report is invalid and was not previewed.")
            return
        counts = summary.get("check_counts", {}) if isinstance(summary.get("check_counts"), dict) else {}
        self.summary_label.setText(
            f"Overall: {overall.upper()} · "
            f"{int(summary.get('account_count', 0) or 0)} account(s) · "
            f"{int(summary.get('state_file_count', 0) or 0)} state file(s) · "
            f"{int(summary.get('quarantine_file_count', 0) or 0)} quarantine file(s) · "
            f"Version {app.get('version', 'unknown')}"
        )
        checks = self.report.get("checks", []) if isinstance(self.report.get("checks"), list) else []
        fill_table(
            self.checks_table,
            ("Status", "Check", "Detail"),
            (
                (
                    str(item.get("status", "info")) if isinstance(item, dict) else "info",
                    str(item.get("title", "")) if isinstance(item, dict) else "",
                    str(item.get("detail", "")) if isinstance(item, dict) else "",
                )
                for item in checks[:100]
            ),
            stretch_column=2,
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
        markdown = report_to_markdown(self.report)
        markdown_issues = validate_health_report_markdown(markdown)
        self.preview.setPlainText(markdown if not markdown_issues else "Markdown preview failed privacy validation.")
        self.status_label.setText(
            f"Generated locally at {self.report.get('generated_at', 'unknown')}; "
            f"{len(checks)} check(s), "
            f"{int(counts.get('warn', 0) or 0)} warning(s), "
            f"{int(counts.get('error', 0) or 0)} error(s)."
        )

    def export_json(self) -> Any:
        result = self._call("export_json")
        if result is None:
            self.status_label.setText("No JSON export handler is available.")
        else:
            self.status_label.setText("JSON export completed locally." if not isinstance(result, str) else result)
        return result

    def export_markdown(self) -> Any:
        result = self._call("export_markdown")
        if result is None:
            self.status_label.setText("No Markdown export handler is available.")
        else:
            self.status_label.setText("Markdown export completed locally." if not isinstance(result, str) else result)
        return result

    def verify_existing(self) -> Any:
        result = self._call("verify")
        if result is None:
            self.status_label.setText("No verifier is available.")
        elif isinstance(result, (list, tuple)):
            issues = [str(item) for item in result]
            self.status_label.setText("Report is valid." if not issues else "Report is invalid: " + "; ".join(issues[:3]))
        else:
            self.status_label.setText(str(result))
        return result
