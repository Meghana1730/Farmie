"""Unit tests for human escalation logic (Day 7).

Tests consent enforcement, privacy sanitization, reference ID generation,
deduplication, and status transitions without external network calls.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from farm import escalation


@pytest.fixture(autouse=True)
def temp_log_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate log directory for tests so production logs are untouched."""
    monkeypatch.setenv("FARMIE_LOG_DIR", str(tmp_path))
    return tmp_path


class TestEscalationConsent:
    def test_denied_consent_prevents_creation(self) -> None:
        res = escalation.create_escalation(
            farmer_id="farmer_123",
            reason_type="severe_crop_issue",
            summary="Wheat yellow rust spreading rapidly",
            consent_given=False,
        )
        assert not res["success"]
        assert res["error"] == "consent_denied"
        assert len(escalation.get_escalations(farmer_id="farmer_123")) == 0

    def test_denied_consent_string_false(self) -> None:
        res = escalation.create_escalation(
            farmer_id="farmer_123",
            reason_type="severe_crop_issue",
            summary="Crop pest damage",
            consent_given="false",
        )
        assert not res["success"]
        assert res["error"] == "consent_denied"

    def test_granted_consent_creates_request(self) -> None:
        res = escalation.create_escalation(
            farmer_id="farmer_456",
            reason_type="severe_crop_issue",
            summary="Wheat unknown fungal disease",
            urgency="high",
            consent_given="true",
        )
        assert res["success"]
        assert res["reference_id"].startswith("FRM-")
        assert res["status"] == "open"
        assert res["urgency"] == "high"

        items = escalation.get_escalations(farmer_id="farmer_456")
        assert len(items) == 1
        assert items[0]["reference_id"] == res["reference_id"]


class TestPrivacySanitization:
    def test_redacts_sensitive_info(self) -> None:
        raw_summary = "Farmer phone 9876543210 pin: 4321 OTP 8976 account 1234567890123 Aadhaar 1234-5678-9012"
        clean = escalation.sanitize_summary(raw_summary)

        assert "pin: 4321" not in clean
        assert "OTP 8976" not in clean
        assert "1234567890123" not in clean
        assert "1234-5678-9012" not in clean
        assert "[REDACTED" in clean

    def test_sanitizes_during_creation(self) -> None:
        res = escalation.create_escalation(
            farmer_id="farmer_privacy",
            reason_type="missing_mandi_data",
            summary="Discrepancy in MSP payment account 998877665544 pin 1234",
            consent_given=True,
        )
        assert res["success"]
        assert "998877665544" not in res["summary"]
        assert "pin 1234" not in res["summary"]


class TestDeduplicationAndStatus:
    def test_deduplicates_open_requests(self) -> None:
        res1 = escalation.create_escalation(
            farmer_id="farmer_dedup",
            reason_type="missing_mandi_data",
            summary="No mandi price data for mustard in Bharatpur",
            consent_given=True,
        )
        ref_id_1 = res1["reference_id"]
        assert not res1["is_duplicate_updated"]

        res2 = escalation.create_escalation(
            farmer_id="farmer_dedup",
            reason_type="missing_mandi_data",
            summary="Updated info: still no mustard price data in Bharatpur",
            consent_given=True,
        )
        assert res2["is_duplicate_updated"]
        assert res2["reference_id"] == ref_id_1

        items = escalation.get_escalations(farmer_id="farmer_dedup")
        assert len(items) == 1

    def test_status_updates(self) -> None:
        res = escalation.create_escalation(
            farmer_id="farmer_status",
            reason_type="severe_crop_issue",
            summary="Cotton pink bollworm resistance",
            consent_given=True,
        )
        ref_id = res["reference_id"]

        up1 = escalation.update_escalation_status(
            ref_id, "in_progress", notes="Assigned to Officer Sharma"
        )
        assert up1["success"]
        assert up1["escalation"]["status"] == "in_progress"

        up2 = escalation.update_escalation_status(
            ref_id, "resolved", notes="Advisory issued, field visit scheduled"
        )
        assert up2["success"]
        assert up2["escalation"]["status"] == "resolved"

        open_items = escalation.get_escalations(status="open")
        resolved_items = escalation.get_escalations(status="resolved")
        assert not any(x["reference_id"] == ref_id for x in open_items)
        assert any(x["reference_id"] == ref_id for x in resolved_items)
