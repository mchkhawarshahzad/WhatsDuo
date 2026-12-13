"""Phase 4 — contextual account sidebar: pure policy and privacy tests."""

from __future__ import annotations

from pathlib import Path

from whatsduo.core.account_sidebar import (
    MIN_CONTENT_WIDTH, RESPONSIVE_BREAKPOINT, SIDEBAR_DEFAULT_WIDTH,
    SIDEBAR_MAX_WIDTH, SIDEBAR_MIN_WIDTH, AccountSidebarSnapshot,
    format_bytes, mask_identifier, permission_summary, profile_health_from_state,
)
from whatsduo.core.models import SCHEMA_VERSION, AppSettings, AppConfig


# -- privacy-safe identifier masking --------------------------------------


def test_mask_identifier_never_returns_a_full_long_id():
    raw = "acc-0123456789abcdef"
    masked = mask_identifier(raw)
    assert masked != raw
    assert "…" in masked
    assert masked.startswith(raw[:3])
    assert masked.endswith(raw[-2:])
    # Full id must not appear anywhere in the masked form.
    assert raw not in masked


def test_mask_identifier_handles_short_and_empty_values():
    assert mask_identifier("") == "—"
    assert mask_identifier(None) == "—"
    assert mask_identifier("   ") == "—"
    short = mask_identifier("ab")
    assert "…" in short and len(short) <= 3
    single = mask_identifier("z")
    assert single.startswith("z")


def test_mask_identifier_is_deterministic():
    assert mask_identifier("account-42") == mask_identifier("account-42")


# -- bounded formatting helpers -------------------------------------------


def test_format_bytes_is_bounded_and_human_readable():
    assert format_bytes(0) == "0 B"
    assert format_bytes(1023) == "1023 B"
    assert format_bytes(2048).endswith("KB")
    assert format_bytes(5 * 1024 * 1024).endswith("MB")
    assert format_bytes(None) == "—"
    assert format_bytes("not-a-number") == "—"
    assert format_bytes(-5) == "0 B"


# -- profile health from observable state only -----------------------------


def test_profile_health_ready_is_ok():
    text, kind = profile_health_from_state({"status": "ready"})
    assert kind == "ok"
    assert text == "Healthy"


def test_profile_health_failed_is_error():
    text, kind = profile_health_from_state({"status": "failed"})
    assert kind == "error"
    assert "failed" in text.lower()


def test_profile_health_reports_crashes_and_recovery_attempts():
    text, kind = profile_health_from_state({"status": "ready", "renderer_crashes": 2})
    assert kind == "error"
    assert "2" in text and "crash" in text.lower()

    text, kind = profile_health_from_state({"status": "ready", "recovery_attempts": 3})
    assert kind == "warn"
    assert "3" in text and "recovery" in text.lower()


def test_profile_health_ignores_non_numeric_garbage():
    text, kind = profile_health_from_state(
        {"status": "ready", "renderer_crashes": "many", "recovery_attempts": None}
    )
    assert kind == "ok"
    assert text == "Healthy"


def test_profile_health_unknown_status_is_neutral():
    _text, kind = profile_health_from_state({})
    assert kind in ("ok", "warn", "error")


# -- permission summary ----------------------------------------------------


def test_permission_summary_counts_without_feature_names():
    summary = permission_summary({"Notifications": "allow", "Geolocation": "deny"})
    assert "1 allowed" in summary
    assert "1 denied" in summary
    # Must not leak individual feature names.
    assert "Notifications" not in summary
    assert "Geolocation" not in summary


def test_permission_summary_empty_policy():
    assert permission_summary({}) == "All features ask"
    assert permission_summary(None) == "All features ask"
    assert permission_summary({"X": "maybe"}) == "All features ask"


# -- snapshot validation ---------------------------------------------------


def test_snapshot_defaults_to_empty_and_masks_identifier():
    snap = AccountSidebarSnapshot()
    assert snap.empty is True
    assert snap.identifier == "—"


def test_snapshot_identifier_property_masks_account_id():
    snap = AccountSidebarSnapshot(account_id="acc-0123456789", display_name="Work", empty=False)
    assert snap.identifier != "acc-0123456789"
    assert "…" in snap.identifier
    assert "acc-0123456789" not in repr(snap)


def test_snapshot_rejects_invalid_kinds_and_clamps_counts():
    snap = AccountSidebarSnapshot(
        page_state_kind="explosive", profile_health_kind="??",
        notification_count=-5, recovery_events=-1,
    )
    assert snap.page_state_kind == "unknown"
    assert snap.profile_health_kind == "ok"
    assert snap.notification_count == 0
    assert snap.recovery_events == 0


def test_snapshot_repr_never_contains_the_raw_account_id():
    raw = "secret-account-id-123"
    snap = AccountSidebarSnapshot(account_id=raw, display_name="Work", empty=False)
    # repr=False on account_id: accidental logging cannot leak the id.
    assert raw not in repr(snap)
    assert "Work" in repr(snap)
    # The masked form is what the panel displays.
    assert snap.identifier != raw and raw not in snap.identifier


# -- layout bounds ---------------------------------------------------------


def test_sidebar_bounds_are_sane_and_responsive():
    assert SIDEBAR_MIN_WIDTH <= SIDEBAR_DEFAULT_WIDTH <= SIDEBAR_MAX_WIDTH
    assert MIN_CONTENT_WIDTH > SIDEBAR_MAX_WIDTH
    assert RESPONSIVE_BREAKPOINT > MIN_CONTENT_WIDTH + SIDEBAR_MIN_WIDTH


# -- additive settings (existing v2 configs keep working) -----------------


def test_sidebar_settings_are_additive_with_defaults():
    settings = AppSettings()
    assert settings.account_sidebar_visible is True
    assert settings.account_sidebar_width == SIDEBAR_DEFAULT_WIDTH


def test_sidebar_settings_round_trip_and_clamp():
    settings = AppSettings.from_dict(
        {"account_sidebar_visible": False, "account_sidebar_width": 9999}
    )
    assert settings.account_sidebar_visible is False
    # Width is clamped to the supported range, not stored raw.
    assert settings.account_sidebar_width == SIDEBAR_MAX_WIDTH

    too_small = AppSettings.from_dict({"account_sidebar_width": 10})
    assert too_small.account_sidebar_width == SIDEBAR_MIN_WIDTH

    data = settings.to_dict()
    assert data["account_sidebar_visible"] is False
    assert data["account_sidebar_width"] == SIDEBAR_MAX_WIDTH


def test_existing_v2_config_without_sidebar_keys_gets_defaults():
    # A config written before Phase 4 must load unchanged with defaults.
    cfg = AppConfig.from_dict({"schema_version": 2, "settings": {"theme": "dark"}})
    assert cfg.schema_version == SCHEMA_VERSION == 2
    assert cfg.settings.account_sidebar_visible is True
    assert cfg.settings.account_sidebar_width == SIDEBAR_DEFAULT_WIDTH
    assert cfg.settings.theme == "dark"
    # And the new keys are written back on save.
    written = cfg.to_dict()
    assert written["settings"]["account_sidebar_visible"] is True
    assert written["settings"]["account_sidebar_width"] == SIDEBAR_DEFAULT_WIDTH


def test_sidebar_source_never_touches_webengine_or_profiles():
    """The panel must not create, release or inspect Chromium profiles."""
    source = Path("whatsduo/ui/account_sidebar.py").read_text(encoding="utf-8")
    for forbidden in (
        "QWebEngineProfile", "QWebEngineView", "QWebEnginePage",
        "QWebEngineCookieStore", "setNotificationPresenter",
        "localStorage", "sessionStorage", "getPassword",
        "clearHttpCache", "purge_session_dir", "prepare_for_removal",
    ):
        assert forbidden not in source, forbidden
    # And it must not import the session manager or session adapter at all.
    assert "from ..desktop.session" not in source
    assert "desktop.sessions" not in source
    assert "SessionManager" not in source
