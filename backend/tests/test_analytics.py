"""Unit tests for the Day 8 call analytics.

No network, no LiveKit, no LLM. These cover the three things a dashboard can
get wrong and never notice: counting a call that failed as a success, letting
something private into a table that is meant to be readable by anyone, and
reporting a total that does not match the rows underneath it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from farm import analytics


@pytest.fixture(autouse=True)
def isolated_store(tmp_path, monkeypatch):
    """Point the database and the dashboard snapshot at a throwaway directory."""
    monkeypatch.setenv("FARMIE_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("FARMIE_DB", str(tmp_path / "farmie.db"))
    return tmp_path


def tally(**overrides) -> analytics.CallTally:
    defaults = {"call_id": "call-1", "farmer_id": "ramesh"}
    return analytics.CallTally(**{**defaults, **overrides})


# --- Reading a tool result --------------------------------------------------


class TestToolOutcome:
    def test_reads_a_python_repr(self) -> None:
        """LiveKit stringifies a tool's dict, so results arrive as reprs."""
        result = str({"found": True, "price": 2400, "crop": "onion"})
        assert analytics.tool_outcome("get_mandi_price", result) == analytics.DELIVERED

    def test_reads_json_too(self) -> None:
        result = json.dumps({"found": False, "ask_hi": "कौन सी फसल?"})
        assert analytics.tool_outcome("get_mandi_price", result) == analytics.EMPTY

    def test_not_found_is_not_a_delivered_answer(self) -> None:
        result = str({"found": False, "ask_hi": "खेत कितने एकड़ का है?"})
        assert analytics.tool_outcome("get_fertilizer_plan", result) == analytics.EMPTY

    def test_a_raising_tool_is_an_error(self) -> None:
        assert (
            analytics.tool_outcome("get_weather_and_spray_advice", "boom", True)
            == analytics.ERROR
        )

    def test_escalation_raised_is_an_answer(self) -> None:
        result = str({"success": True, "reference_id": "FRM-7842"})
        assert (
            analytics.tool_outcome("request_human_help", result) == analytics.DELIVERED
        )

    def test_refused_escalation_is_a_decline_not_a_failure(self) -> None:
        """The farmer was asked and said no. That is not the agent breaking."""
        result = str({"success": False, "error": "consent_denied"})
        assert (
            analytics.tool_outcome("request_human_help", result) == analytics.DECLINED
        )

    def test_opt_out_is_housekeeping_not_an_answer(self) -> None:
        result = str({"opted_out": True})
        assert analytics.tool_outcome("stop_alert_calls", result) == analytics.CONTROL

    def test_no_flags_at_all_counts_as_delivered(self) -> None:
        """Most tools return data with no `found` key — weather, for one."""
        result = str({"location": "Nashik", "spray_ok": True, "days": []})
        assert (
            analytics.tool_outcome("get_weather_and_spray_advice", result)
            == analytics.DELIVERED
        )


# --- What success means -----------------------------------------------------


class TestClassify:
    def test_an_answered_question_is_a_success(self) -> None:
        outcome, failure = analytics.classify(
            farmer_spoke=True, delivered=1, duration_seconds=48
        )
        assert (outcome, failure) == (analytics.SUCCESS, None)

    def test_an_unanswered_phone_is_a_failure(self) -> None:
        outcome, failure = analytics.classify(answered=False)
        assert (outcome, failure) == (analytics.FAILED, analytics.FAIL_NO_ANSWER)

    def test_silence_on_a_connected_call_is_a_failure(self) -> None:
        outcome, failure = analytics.classify(farmer_spoke=False, duration_seconds=35)
        assert (outcome, failure) == (analytics.FAILED, analytics.FAIL_NO_SPEECH)

    def test_hanging_up_before_asking_is_its_own_category(self) -> None:
        outcome, failure = analytics.classify(farmer_spoke=True, duration_seconds=4)
        assert (outcome, failure) == (analytics.FAILED, analytics.FAIL_HANGUP_EARLY)

    def test_a_long_chat_with_no_question_is_not_a_hangup(self) -> None:
        outcome, failure = analytics.classify(farmer_spoke=True, duration_seconds=90)
        assert (outcome, failure) == (analytics.FAILED, analytics.FAIL_NO_REQUEST)

    def test_a_tool_with_nothing_to_give_is_a_data_failure(self) -> None:
        outcome, failure = analytics.classify(
            farmer_spoke=True, empty_results=1, duration_seconds=40
        )
        assert (outcome, failure) == (analytics.FAILED, analytics.FAIL_TOOL_FAILURE)

    def test_a_rate_limited_turn_is_an_api_failure(self) -> None:
        outcome, failure = analytics.classify(
            farmer_spoke=True, pipeline_errors=2, duration_seconds=25
        )
        assert (outcome, failure) == (analytics.FAILED, analytics.FAIL_API_ERROR)

    def test_opting_out_is_a_decline(self) -> None:
        outcome, failure = analytics.classify(
            farmer_spoke=True, opted_out=True, duration_seconds=20
        )
        assert (outcome, failure) == (analytics.FAILED, analytics.FAIL_USER_DECLINED)

    def test_an_answer_then_an_opt_out_still_counts_as_a_success(self) -> None:
        """They got their price. Asking not to be rung again does not undo it."""
        outcome, failure = analytics.classify(
            farmer_spoke=True, delivered=1, opted_out=True, duration_seconds=70
        )
        assert (outcome, failure) == (analytics.SUCCESS, None)

    def test_every_failure_type_has_a_dashboard_label(self) -> None:
        assert set(analytics.FAILURE_TYPES) == set(analytics.FAILURE_LABELS)


# --- The running tally ------------------------------------------------------


class TestCallTally:
    def test_a_delivered_answer_makes_the_call_a_success(self) -> None:
        live = tally()
        live.note_turn(language="hi")
        live.note_tool("get_mandi_price", str({"found": True, "price": 2400}))
        record = live.finish(duration_seconds=52.0)

        assert record.outcome == analytics.SUCCESS
        assert record.failure_type is None
        assert record.topics == ["mandi price"]
        assert record.language == "hi"

    def test_a_caller_who_never_speaks_fails(self) -> None:
        record = tally().finish(duration_seconds=30.0)
        assert record.outcome == analytics.FAILED
        assert record.failure_type == analytics.FAIL_NO_SPEECH

    def test_escalation_is_flagged_and_counts_as_delivered(self) -> None:
        live = tally()
        live.note_turn()
        live.note_tool(
            "request_human_help", str({"success": True, "reference_id": "X"})
        )
        record = live.finish(duration_seconds=61.0)

        assert record.escalated is True
        assert record.outcome == analytics.SUCCESS

    def test_opt_out_tool_sets_the_flag(self) -> None:
        live = tally()
        live.note_turn()
        live.note_tool("stop_alert_calls", str({"opted_out": True}))
        record = live.finish(duration_seconds=18.0)

        assert record.opted_out is True
        assert record.failure_type == analytics.FAIL_USER_DECLINED

    def test_latency_is_the_median_not_the_mean(self) -> None:
        """One cold start should not become the number on the dashboard."""
        live = tally()
        live.note_turn()
        for sample in (700, 800, 900, 9000):
            live.note_response_ms(sample)
        record = live.finish(duration_seconds=60.0)
        assert record.response_ms == 850

    def test_repeated_topics_are_counted_once(self) -> None:
        live = tally()
        live.note_turn()
        for _ in range(3):
            live.note_tool("get_weather_and_spray_advice", str({"spray_ok": True}))
        record = analytics.record_call(live.finish(duration_seconds=44.0))
        assert json.loads(record["topics"]) == ["weather"]
        assert record["tool_calls"] == 3


# --- Privacy ----------------------------------------------------------------


class TestPrivacy:
    def test_the_caller_id_never_reaches_the_database(self) -> None:
        row = analytics.record_call(tally(farmer_id="ramesh").finish(30.0))
        assert "ramesh" not in json.dumps(row)
        assert row["caller_ref"].startswith("F-")

    def test_the_same_farmer_gets_the_same_reference(self) -> None:
        assert analytics.caller_ref("ramesh") == analytics.caller_ref("ramesh")
        assert analytics.caller_ref("ramesh") != analytics.caller_ref("meghana")

    def test_the_snapshot_holds_no_free_text(self, isolated_store) -> None:
        """Whatever else changes, nothing a farmer said may reach the dashboard."""
        live = tally(farmer_id="Krishna")
        live.note_turn(language="hi")
        live.note_tool("diagnose_crop_problem", str({"found": True, "pest": "rust"}))
        analytics.record_call(live.finish(duration_seconds=55.0))

        written = json.loads(
            (isolated_store / "call_analytics.json").read_text("utf-8")
        )
        call = written["calls"][0]

        assert "Krishna" not in json.dumps(written, ensure_ascii=False)
        # A closed set of keys: anything new has to be added here deliberately.
        assert set(call) == {
            "call_id",
            "caller_ref",
            "channel",
            "direction",
            "started_at",
            "ended_at",
            "duration_seconds",
            "outcome",
            "failure_type",
            "topics",
            "tool_calls",
            "delivered",
            "turns",
            "escalated",
            "opted_out",
            "language",
            "response_ms",
            "alert_kind",
        }
        assert set(call["topics"]) <= set(analytics.TOPICS.values())

    def test_an_unlisted_tool_shows_as_other_not_as_its_arguments(self) -> None:
        live = tally()
        live.note_turn()
        live.note_tool("some_new_tool", str({"found": True}))
        assert live.finish(duration_seconds=30.0).topics == ["other"]


# --- Aggregates -------------------------------------------------------------


def record(call_id: str, *, success: bool, channel: str = "browser") -> None:
    live = tally(call_id=call_id, channel=channel)
    live.note_turn()
    if success:
        live.note_tool("get_mandi_price", str({"found": True, "price": 2400}))
    analytics.record_call(live.finish(duration_seconds=40.0))


class TestAggregates:
    def test_the_three_required_numbers(self) -> None:
        record("a", success=True)
        record("b", success=True)
        record("c", success=False)

        figures = analytics.totals()
        assert figures["total_calls"] == 3
        assert figures["successful_calls"] == 2
        assert figures["failed_calls"] == 1
        assert figures["success_rate"] == 66.7

    def test_an_empty_database_reports_zeroes_not_an_error(self) -> None:
        figures = analytics.totals()
        assert figures["total_calls"] == 0
        assert figures["successful_calls"] == 0
        assert figures["failed_calls"] == 0
        assert figures["success_rate"] == 0.0

    def test_a_call_is_counted_once_however_often_it_is_written(self) -> None:
        """A job can be shut down twice in development. A call still happened once."""
        record("a", success=True)
        record("a", success=True)
        assert analytics.totals()["total_calls"] == 1

    def test_browser_and_phone_are_counted_separately(self) -> None:
        record("a", success=True, channel=analytics.CHANNEL_BROWSER)
        record("b", success=False, channel=analytics.CHANNEL_SIP)

        figures = analytics.totals()
        assert figures["browser_calls"] == 1
        assert figures["sip_calls"] == 1
        assert figures["total_calls"] == 2

    def test_failures_are_grouped_by_cause(self) -> None:
        record("a", success=False)  # no_request
        analytics.record_dial_failure(
            call_id="b", farmer_id="meghana", failure_type=analytics.FAIL_NO_ANSWER
        )

        causes = {
            item["failure_type"]: item["count"]
            for item in analytics.failure_breakdown()
        }
        assert causes == {analytics.FAIL_NO_REQUEST: 1, analytics.FAIL_NO_ANSWER: 1}
        assert all(item["label"] for item in analytics.failure_breakdown())

    def test_a_dial_failure_is_replaced_by_the_agents_verdict(self) -> None:
        """Same room, one call. The dialler's guess must not become a second row."""
        analytics.record_dial_failure(
            call_id="farmie-out-ramesh-abc",
            farmer_id="ramesh",
            failure_type=analytics.FAIL_NO_ANSWER,
        )
        record("farmie-out-ramesh-abc", success=True, channel=analytics.CHANNEL_SIP)

        figures = analytics.totals()
        assert figures["total_calls"] == 1
        assert figures["successful_calls"] == 1

    def test_the_daily_series_keeps_empty_days(self) -> None:
        record("a", success=True)
        series = analytics.daily_series(days=7)
        assert len(series) == 7
        assert series[-1]["total"] == 1
        assert [point["total"] for point in series[:-1]] == [0] * 6

    def test_the_dashboard_states_the_same_definition_we_measure(self) -> None:
        """The API route restates the definition for the pre-first-call case.

        Two copies of a sentence drift, and the one that drifts is always the
        one on screen. This is the only place the frontend repeats the backend,
        so it is worth a test rather than a comment.
        """
        route = (
            Path(__file__).resolve().parents[2]
            / "frontend"
            / "app"
            / "api"
            / "analytics"
            / "route.ts"
        )
        if not route.exists():  # pragma: no cover - backend checked out alone
            pytest.skip("frontend is not present")

        source = route.read_text(encoding="utf-8")
        declaration = source.split("const SUCCESS_DEFINITION =", 1)[1].split(";", 1)[0]
        stated = "".join(re.findall(r"'([^']*)'", declaration))
        assert stated == analytics.SUCCESS_DEFINITION

    def test_the_snapshot_totals_match_the_rows(self) -> None:
        for index in range(4):
            record(f"call-{index}", success=index % 2 == 0)

        written = analytics.snapshot()
        assert written["totals"]["total_calls"] == len(written["calls"])
        assert written["totals"]["successful_calls"] == sum(
            1 for call in written["calls"] if call["outcome"] == analytics.SUCCESS
        )
        assert written["success_definition"]
