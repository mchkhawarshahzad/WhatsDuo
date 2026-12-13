"""Qt panel for local configuration and state conformance audits."""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTableWidget,
    QVBoxLayout, QWidget,
)

from ..core.config_conformance import (
    report_to_markdown,
    validate_config_conformance_markdown,
    validate_config_conformance_report,
)
from .phase6_widgets import (
    Card, Heading, MutedLabel, StatusPill, button_row, fill_table,
)

_MISSING = object()


class ConfigConformancePanel(QWidget):
    """Preview, normalise, export and verify local configuration audits."""

    def __init__(
        self,
        callbacks: dict[str, Callable[..., Any]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ConfigConformancePanel")
        self.callbacks = dict(callbacks or {})
        self.report: dict[str, Any] | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        title_row = QHBoxLayout()
        title_row.addWidget(Heading("Local configuration conformance"))
        title_row.addStretch(1)
        self.status_pill = StatusPill("Not generated")
        title_row.addWidget(self.status_pill)
        layout.addLayout(title_row)
        layout.addWidget(MutedLabel(
            "Audit local configuration shape, shortcuts, known state-file "
            "schemas, file modes, quarantine files and encrypted backup "
            "metadata only. Chromium profile contents, cookies, caches, chat "
            "content and credentials are never read; encrypted backups are "
            "never decrypted. Dry-run is the default; explicit apply only "
            "normalises known local file modes to 0600. Quarantine and backup "
            "files are preserved."
        ))
        self.summary_label = QLabel("No conformance audit generated yet.")
        self.summary_label.setObjectName("ConfigConformanceSummary")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)
        self.policy_label = QLabel("")
        self.policy_label.setObjectName("ConfigConformancePolicy")
        self.policy_label.setWordWrap(True)
        layout.addWidget(self.policy_label)

        actions = Card("User-initiated actions")
        self.preview_button = QPushButton("Preview conformance")
        self.preview_button.setObjectName("ConfigConformancePreview")
        self.preview_button.clicked.connect(self.generate)
        self.apply_button = QPushButton("Normalize file modes")
        self.apply_button.setObjectName("ConfigConformanceApply")
        self.apply_button.clicked.connect(self.apply_file_modes)
        self.json_button = QPushButton("Export JSON")
        self.json_button.setObjectName("ConfigConformanceExportJson")
        self.json_button.clicked.connect(self.export_json)
        self.markdown_button = QPushButton("Export Markdown")
        self.markdown_button.setObjectName("ConfigConformanceExportMarkdown")
        self.markdown_button.clicked.connect(self.export_markdown)
        self.verify_button = QPushButton("Verify an existing report")
        self.verify_button.setObjectName("ConfigConformanceVerify")
        self.verify_button.clicked.connect(self.verify_existing)
        actions.add(button_row(
            self.preview_button, self.apply_button, self.json_button,
            self.markdown_button, self.verify_button,
        ))
        layout.addWidget(actions)

        tables = QVBoxLayout()
        files_card = Card("Local files")
        self.files_table = QTableWidget(0, 7)
        self.files_table.setObjectName("ConfigConformanceFiles")
        files_card.add(self.files_table)
        findings_card = Card("Findings")
        self.findings_table = QTableWidget(0, 4)
        self.findings_table.setObjectName("ConfigConformanceFindings")
        findings_card.add(self.findings_table)
        state_card = Card("State schemas")
        self.state_table = QTableWidget(0, 5)
        self.state_table.setObjectName("ConfigConformanceStateSchemas")
        state_card.add(self.state_table)
        backup_card = Card("Backup & quarantine (preserved)")
        self.backup_table = QTableWidget(0, 5)
        self.backup_table.setObjectName("ConfigConformanceBackup")
        backup_card.add(self.backup_table)
        action_card = Card("File-mode actions")
        self.actions_table = QTableWidget(0, 6)
        self.actions_table.setObjectName("ConfigConformanceActions")
        action_card.add(self.actions_table)
        tables.addWidget(files_card, 2)
        tables.addWidget(findings_card, 1)
        tables.addWidget(state_card, 1)
        tables.addWidget(backup_card, 1)
        tables.addWidget(action_card, 1)
        layout.addLayout(tables, 4)

        preview_card = Card("Markdown preview")
        self.preview = QPlainTextEdit()
        self.preview.setObjectName("ConfigConformancePreviewText")
        self.preview.setReadOnly(True)
        self.preview.setPlainText("Generate a conformance audit to see a redacted Markdown preview.")
        preview_card.add(self.preview)
        layout.addWidget(preview_card, 1)

        self.status_label = QLabel("No conformance audit generated yet.")
        self.status_label.setObjectName("ConfigConformanceStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

    def _call(self, name: str, *args: Any) -> Any:
        callback = self.callbacks.get(name)
        return callback(*args) if callable(callback) else _MISSING

    def generate(self) -> dict[str, Any] | None:
        document = self._call("build")
        if document is _MISSING or not isinstance(document, dict):
            self.status_label.setText("No configuration conformance builder is available.")
            return None
        self._render(document)
        return document

    def apply_file_modes(self) -> dict[str, Any] | None:
        document = self._call("apply")
        if document is _MISSING:
            self.status_label.setText("No file-mode normalisation handler is available.")
            return None
        if isinstance(document, dict):
            self._render(document)
            return document
        self.status_label.setText("File modes were not normalised or no audit was returned.")
        return None

    def refresh(self, *_args: Any) -> None:
        if isinstance(self.report, dict):
            self._render(self.report)
        else:
            self.status_label.setText("No conformance audit generated yet.")

    def _render(self, document: dict[str, Any]) -> None:
        self.report = dict(document)
        issues = validate_config_conformance_report(self.report)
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
            fill_table(self.files_table, ("Status", "ID", "Kind", "Mode", "Private", "Bytes", "Detail"), ())
            fill_table(self.findings_table, ("Status", "Title", "Count", "Detail"), ())
            fill_table(self.state_table, ("ID", "Schema", "Expected", "Valid JSON", "Note"), ())
            fill_table(self.backup_table, ("ID", "Kind", "Mode", "Private", "Bytes"), ())
            fill_table(self.actions_table, ("Status", "ID", "Before", "After", "Dry run", "Detail"), ())
            self.preview.setPlainText("Report is invalid and was not previewed.")
            return
        dry_run = bool(summary.get("dry_run", True))
        self.summary_label.setText(
            f"Overall: {overall.upper()} · "
            f"{int(summary.get('file_count', 0) or 0)} file(s) · "
            f"{int(summary.get('finding_count', 0) or 0)} finding(s) · "
            f"{int(summary.get('proposed_normalization_count', 0) or 0)} proposed normalisation(s) · "
            f"{int(summary.get('applied_normalization_count', 0) or 0)} applied · "
            f"{'Dry run' if dry_run else 'Apply mode'}"
        )
        self.policy_label.setText(
            "Policy: "
            + ", ".join(
                f"{key}={policy.get(key, '—')}"
                for key in ("enabled", "strict", "dry_run", "normalize_file_modes")
            )
        )
        files = self.report.get("files", []) if isinstance(self.report.get("files"), list) else []
        fill_table(
            self.files_table,
            ("Status", "ID", "Kind", "Mode", "Private", "Bytes", "Detail"),
            (
                (
                    str(item.get("status", "info")) if isinstance(item, dict) else "info",
                    str(item.get("id", "")) if isinstance(item, dict) else "",
                    str(item.get("kind", "")) if isinstance(item, dict) else "",
                    str(item.get("mode", "")) if isinstance(item, dict) else "",
                    str(bool(item.get("private", False))) if isinstance(item, dict) else "False",
                    str(item.get("bytes", 0)) if isinstance(item, dict) else "0",
                    str(item.get("detail", "")) if isinstance(item, dict) else "",
                )
                for item in files[:200]
            ),
            stretch_column=6,
        )
        findings = self.report.get("findings", []) if isinstance(self.report.get("findings"), list) else []
        fill_table(
            self.findings_table,
            ("Status", "Title", "Count", "Detail"),
            (
                (
                    str(item.get("status", "info")) if isinstance(item, dict) else "info",
                    str(item.get("title", "")) if isinstance(item, dict) else "",
                    str(item.get("count", 1)) if isinstance(item, dict) else "1",
                    str(item.get("detail", "")) if isinstance(item, dict) else "",
                )
                for item in findings[:200]
            ),
            stretch_column=3,
        )
        fill_table(
            self.state_table,
            ("ID", "Schema", "Expected", "Valid JSON", "Note"),
            (
                (
                    str(item.get("id", "")) if isinstance(item, dict) else "",
                    str(item.get("schema_version", "—") if isinstance(item, dict) and item.get("schema_version") is not None else "—"),
                    str(item.get("expected_schema_version", "—") if isinstance(item, dict) and item.get("expected_schema_version") is not None else "—"),
                    str(bool(item.get("valid_json", False))) if isinstance(item, dict) else "False",
                    str(item.get("note", "")) if isinstance(item, dict) else "",
                )
                for item in files[:200] if isinstance(item, dict) and item.get("kind") == "state"
            ),
            stretch_column=4,
        )
        fill_table(
            self.backup_table,
            ("ID", "Kind", "Mode", "Private", "Bytes"),
            (
                (
                    str(item.get("id", "")) if isinstance(item, dict) else "",
                    str(item.get("kind", "")) if isinstance(item, dict) else "",
                    str(item.get("mode", "")) if isinstance(item, dict) else "",
                    str(bool(item.get("private", False))) if isinstance(item, dict) else "False",
                    str(item.get("bytes", 0)) if isinstance(item, dict) else "0",
                )
                for item in files[:200] if isinstance(item, dict) and item.get("kind") in {"backup", "quarantine"}
            ),
            stretch_column=1,
        )
        actions = self.report.get("actions", []) if isinstance(self.report.get("actions"), list) else []
        fill_table(
            self.actions_table,
            ("Status", "ID", "Before", "After", "Dry run", "Detail"),
            (
                (
                    str(item.get("status", "skipped")) if isinstance(item, dict) else "skipped",
                    str(item.get("id", "")) if isinstance(item, dict) else "",
                    str(item.get("before", 0)) if isinstance(item, dict) else "0",
                    str(item.get("after", 0)) if isinstance(item, dict) else "0",
                    str(bool(item.get("dry_run", False))) if isinstance(item, dict) else "False",
                    str(item.get("detail", "")) if isinstance(item, dict) else "",
                )
                for item in actions[:200]
            ),
            stretch_column=5,
        )
        markdown = report_to_markdown(self.report)
        markdown_issues = validate_config_conformance_markdown(markdown)
        self.preview.setPlainText(markdown if not markdown_issues else "Markdown preview failed privacy validation.")
        self.status_label.setText(
            f"Generated locally at {self.report.get('generated_at', 'unknown')}; "
            f"{int(summary.get('quarantine_file_count', 0) or 0)} quarantine file(s) and "
            f"{int(summary.get('backup_file_count', 0) or 0)} backup file(s) preserved; "
            "no file contents modified."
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
