"""Unit tests for the outbound calling logic.

No network, no LiveKit, no LLM. These cover the three things that decide
whether ringing a farmer is defensible: that we only call people who asked,
that we only call at a decent hour, and that "stop calling me" actually stops
the calls.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from farm import alerts, callpolicy, subscribers
from farm.logbook import IST


@pytest.fixture(autouse=True)
def isolated_store(tmp_path, monkeypatch):
    """Point the registry and call history at a throwaway directory.

    Without this the tests would read the developer's real call list — and,
    worse, write to it.
    """
    monkeypatch.setenv("FARMIE_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("FARMIE_SUBSCRIBERS_FILE", str(tmp_path / "subscribers.json"))
    monkeypatch.delenv("FARMIE_CALL_WINDOW", raising=False)
    return tmp_path


def at(hour: int, minute: int = 0, day: int = 15) -> datetime:
    return datetime(2026, 8, day, hour, minute, tzinfo=IST)


# --- Consent ----------------------------------------------------------------


class TestSubscribers:
    def test_upsert_then_read_back(self) -> None:
        subscribers.upsert(
            farmer_id="ramesh",
            phone="+919876543210",
            name_hi="रमेश",
            district="Nashik",
            crops=["प्याज", "wheat"],
            price_thresholds={"onion": 2000},
        )
        record = subscribers.get("ramesh")
        assert record is not None
        assert record["phone"] == "+919876543210"
        # Crops are stored canonically so Hindi, romanised and English agree.
        assert set(record["crops"]) == {"onion", "wheat"}

    def test_upsert_is_idempotent(self) -> None:
        subscribers.upsert(farmer_id="a", phone="+911")
        subscribers.upsert(farmer_id="a", phone="+912")
        assert len(subscribers.load_all()) == 1
        assert subscribers.get("a")["phone"] == "+912"

    def test_opt_out_stops_the_calls(self) -> None:
        subscribers.upsert(farmer_id="ramesh", phone="+919876543210")
        assert subscribers.callable_subscribers() != []

        result = subscribers.opt_out("ramesh", reason="कॉल बंद करो")
        assert result["opted_out"] is True
        assert subscribers.callable_subscribers() == []

    def test_opt_out_keeps_a_tombstone(self) -> None:
        """A deleted farmer would be re-added by the next import and start
        getting calls again. The record has to survive, flagged."""
        subscribers.upsert(farmer_id="ramesh", phone="+919876543210")
        subscribers.opt_out("ramesh")
        assert len(subscribers.load_all()) == 1
        assert subscribers.get("ramesh")["opted_out"] is True

    def test_opt_in_reverses_it(self) -> None:
        subscribers.upsert(farmer_id="ramesh", phone="+91987")
        subscribers.opt_out("ramesh")
        subscribers.opt_in("ramesh")
        assert subscribers.get("ramesh")["opted_out"] is False
        assert len(subscribers.callable_subscribers()) == 1

    def test_opt_out_of_unknown_farmer_is_not_an_error(self) -> None:
        assert subscribers.opt_out("nobody")["opted_out"] is False

    def test_no_phone_means_not_callable(self) -> None:
        subscribers.upsert(farmer_id="a", phone="")
        assert subscribers.callable_subscribers() == []

    @pytest.mark.parametrize(
        "lookup",
        ["+91 98765 43210", "+919876543210", "9876543210", "09876543210"],
    )
    def test_find_by_phone_ignores_formatting(self, lookup: str) -> None:
        """The same farmer arrives in several shapes depending on which leg of
        the network wrote the header."""
        subscribers.upsert(farmer_id="ramesh", phone="+91 98765 43210")
        assert subscribers.find_by_phone(lookup)["farmer_id"] == "ramesh"

    def test_find_by_phone_does_not_confuse_two_farmers(self) -> None:
        subscribers.upsert(farmer_id="ramesh", phone="+919876543210")
        subscribers.upsert(farmer_id="suresh", phone="+919812345678")
        assert subscribers.find_by_phone("9812345678")["farmer_id"] == "suresh"

    def test_find_by_phone_matches_a_sip_address(self) -> None:
        subscribers.upsert(farmer_id="ramesh", phone="sip:ramesh@sip.linphone.org")
        assert subscribers.find_by_phone("ramesh@sip.linphone.org") is not None
        assert subscribers.find_by_phone("sip:RAMESH@sip.linphone.org") is not None

    def test_find_by_phone_rejects_an_unknown_number(self) -> None:
        subscribers.upsert(farmer_id="ramesh", phone="+919876543210")
        assert subscribers.find_by_phone("+911111111111") is None
        assert subscribers.find_by_phone("") is None

    def test_district_is_kept_in_both_scripts(self) -> None:
        """English for the weather and mandi APIs, Devanagari for the half of
        the call that gets spoken."""
        subscribers.upsert(
            farmer_id="ramesh",
            phone="+911",
            district="Nashik",
            district_hi="नासिक",
        )
        record = subscribers.get("ramesh")
        assert record["district"] == "Nashik"
        assert record["district_hi"] == "नासिक"

    def test_alert_filter(self) -> None:
        subscribers.upsert(farmer_id="a", phone="+911", alerts=["price"])
        assert subscribers.callable_subscribers("price") != []
        assert subscribers.callable_subscribers("rain") == []


# --- Outcomes ---------------------------------------------------------------


class TestOutcomeClassification:
    @pytest.mark.parametrize(
        ("code", "expected"),
        [
            (486, callpolicy.BUSY),
            (600, callpolicy.BUSY),
            (408, callpolicy.NO_ANSWER),
            (480, callpolicy.NO_ANSWER),
            (487, callpolicy.NO_ANSWER),
            (603, callpolicy.DECLINED),
            (607, callpolicy.DECLINED),
            (404, callpolicy.DECLINED),
            (503, callpolicy.FAILED),
            (500, callpolicy.FAILED),
            (None, callpolicy.FAILED),
        ],
    )
    def test_sip_status_maps_to_outcome(self, code, expected: str) -> None:
        assert callpolicy.classify_sip_status(code) == expected

    def test_farmer_who_speaks_is_answered(self) -> None:
        assert (
            callpolicy.classify_connected_call(45.0, farmer_spoke=True)
            == callpolicy.ANSWERED
        )

    def test_silent_pickup_then_drop_is_a_hangup(self) -> None:
        assert (
            callpolicy.classify_connected_call(3.0, farmer_spoke=False)
            == callpolicy.HANGUP_IMMEDIATE
        )

    def test_long_silence_is_voicemail(self) -> None:
        """Something picked up and held the line, but no human ever took a turn."""
        assert (
            callpolicy.classify_connected_call(40.0, farmer_spoke=False)
            == callpolicy.VOICEMAIL
        )

    def test_a_short_call_the_farmer_spoke_on_still_counts(self) -> None:
        assert (
            callpolicy.classify_connected_call(4.0, farmer_spoke=True)
            == callpolicy.ANSWERED
        )


class TestRetryPolicy:
    def test_answered_is_never_retried(self) -> None:
        assert not callpolicy.decide_retry(callpolicy.ANSWERED, 1).should_retry

    def test_declined_is_never_retried(self) -> None:
        """603 Decline is the farmer actively rejecting the call. No means no."""
        decision = callpolicy.decide_retry(callpolicy.DECLINED, 1)
        assert not decision.should_retry
        assert decision.reason == "farmer_declined"

    def test_busy_retries_soon(self) -> None:
        now = at(10, 0)
        decision = callpolicy.decide_retry(callpolicy.BUSY, 1, now=now)
        assert decision.should_retry
        assert decision.next_attempt_at == now + timedelta(minutes=15)

    def test_no_answer_waits_longer_than_busy(self) -> None:
        now = at(10, 0)
        busy = callpolicy.decide_retry(callpolicy.BUSY, 1, now=now)
        no_answer = callpolicy.decide_retry(callpolicy.NO_ANSWER, 1, now=now)
        assert no_answer.next_attempt_at > busy.next_attempt_at

    def test_attempts_are_capped(self) -> None:
        rule = callpolicy.RETRY_RULES[callpolicy.BUSY]
        decision = callpolicy.decide_retry(callpolicy.BUSY, rule.max_attempts)
        assert not decision.should_retry
        assert "max_attempts" in decision.reason

    def test_retry_never_lands_at_night(self) -> None:
        """A no-answer at 7pm must not schedule a 9pm callback."""
        decision = callpolicy.decide_retry(callpolicy.NO_ANSWER, 1, now=at(19, 0))
        assert decision.should_retry
        start, end = callpolicy.call_window()
        assert start <= decision.next_attempt_at.time() <= end


class TestCallingHours:
    def test_daytime_is_allowed(self) -> None:
        assert callpolicy.may_call_now(at(10, 0))[0] is True

    @pytest.mark.parametrize("hour", [5, 6, 22, 23])
    def test_night_is_refused(self, hour: int) -> None:
        allowed, reason = callpolicy.may_call_now(at(hour))
        assert allowed is False
        assert "outside_window" in reason

    def test_window_is_configurable(self, monkeypatch) -> None:
        monkeypatch.setenv("FARMIE_CALL_WINDOW", "06:00-09:00")
        assert callpolicy.may_call_now(at(7, 0))[0] is True
        assert callpolicy.may_call_now(at(10, 0))[0] is False

    def test_a_broken_window_falls_back_to_the_default(self, monkeypatch) -> None:
        monkeypatch.setenv("FARMIE_CALL_WINDOW", "not-a-window")
        assert callpolicy.call_window() == (
            callpolicy._parse_time("08:00"),
            callpolicy._parse_time("20:00"),
        )

    def test_clamp_pushes_an_early_time_forward(self) -> None:
        assert callpolicy.clamp_to_window(at(5, 0)).hour == 8

    def test_clamp_pushes_a_late_time_to_tomorrow(self) -> None:
        clamped = callpolicy.clamp_to_window(at(23, 0, day=15))
        assert clamped.day == 16
        assert clamped.hour == 8


class TestCallGate:
    def _attempt(self, outcome: str, when: datetime, kind: str = "price") -> None:
        callpolicy.record_attempt(
            callpolicy.CallAttempt(
                farmer_id="ramesh",
                alert_kind=kind,
                crop="onion",
                outcome=outcome,
                attempted_at=when.isoformat(timespec="seconds"),
            )
        )

    def test_allows_a_first_call(self) -> None:
        allowed, reason = callpolicy.may_place_call(
            "ramesh", "price", "onion", now=at(10)
        )
        assert allowed is True
        assert reason == "ok"

    def test_daily_cap(self) -> None:
        now = at(10)
        for _ in range(callpolicy.MAX_CALLS_PER_DAY):
            self._attempt(callpolicy.NO_ANSWER, now)
        allowed, reason = callpolicy.may_place_call("ramesh", "rain", None, now=now)
        assert allowed is False
        assert reason == "daily_cap_reached"

    def test_cooldown_after_a_delivered_alert(self) -> None:
        """Having just told them about onion prices, do not ring again today."""
        now = at(14)
        self._attempt(callpolicy.ANSWERED, at(10))
        allowed, reason = callpolicy.may_place_call("ramesh", "price", "onion", now=now)
        assert allowed is False
        assert reason == "already_told_recently"

    def test_no_cooldown_when_they_never_picked_up(self) -> None:
        self._attempt(callpolicy.NO_ANSWER, at(10))
        allowed, _ = callpolicy.may_place_call("ramesh", "price", "onion", now=at(14))
        assert allowed is True

    def test_night_blocks_the_gate(self) -> None:
        allowed, reason = callpolicy.may_place_call(
            "ramesh", "price", "onion", now=at(23)
        )
        assert allowed is False
        assert "outside_window" in reason


# --- Triggers ---------------------------------------------------------------


def subscriber(**overrides) -> dict:
    base = {
        "farmer_id": "ramesh",
        "name_hi": "रमेश",
        "district": "Nashik",
        "crops": ["onion"],
        "alerts": list(subscribers.ALERT_KINDS),
        "price_thresholds": {"onion": 2000},
    }
    base.update(overrides)
    return base


def days(count: int, **values) -> list[dict]:
    row = {"temp_max_c": 20.0, "humidity_pct": 85.0, "rain_mm": 0.0, "wind_kmh": 5.0}
    row.update(values)
    return [dict(row, date=f"2026-08-{15 + i:02d}") for i in range(count)]


class TestPriceAlert:
    def test_fires_clearly_above_the_threshold(self) -> None:
        alert = alerts.price_alert(subscriber(), "onion", 2400.0, market_hi="नासिक")
        assert alert is not None
        assert alert.kind == "price"
        assert "2400" in alert.headline_hi

    def test_silent_below_the_threshold(self) -> None:
        assert alerts.price_alert(subscriber(), "onion", 1800.0) is None

    def test_silent_on_a_marginal_crossing(self) -> None:
        """A rate that wobbles ten rupees over the target is not a phone call."""
        assert alerts.price_alert(subscriber(), "onion", 2010.0) is None

    def test_silent_without_a_threshold(self) -> None:
        sub = subscriber(price_thresholds={})
        assert alerts.price_alert(sub, "onion", 9999.0) is None

    def test_silent_without_a_price(self) -> None:
        assert alerts.price_alert(subscriber(), "onion", None) is None

    def test_an_estimate_is_declared_as_one(self) -> None:
        alert = alerts.price_alert(subscriber(), "onion", 2400.0, is_estimate=True)
        assert "अंदाज़ा" in alert.detail_hi


class TestPestAlert:
    def test_fires_after_enough_favourable_days(self) -> None:
        sub = subscriber(crops=["wheat"])
        found = alerts.pest_alerts(sub, days(3, temp_max_c=18.0, humidity_pct=88.0))
        assert any(a.context["pest_key"] == "wheat_yellow_rust" for a in found)

    def test_silent_on_a_single_favourable_day(self) -> None:
        sub = subscriber(crops=["wheat"])
        found = alerts.pest_alerts(sub, days(1, temp_max_c=18.0, humidity_pct=88.0))
        assert found == []

    def test_silent_when_the_weather_is_wrong(self) -> None:
        sub = subscriber(crops=["wheat"])
        found = alerts.pest_alerts(sub, days(5, temp_max_c=35.0, humidity_pct=30.0))
        assert found == []

    def test_silent_for_a_crop_they_do_not_grow(self) -> None:
        sub = subscriber(crops=["cotton"])
        found = alerts.pest_alerts(sub, days(5, temp_max_c=18.0, humidity_pct=88.0))
        assert all(a.context["pest_key"] != "wheat_yellow_rust" for a in found)

    def test_missing_humidity_never_fires(self) -> None:
        """Humidity drives every rule, so we cannot justify a call without it."""
        sub = subscriber(crops=["wheat"])
        found = alerts.pest_alerts(sub, days(5, temp_max_c=18.0, humidity_pct=None))
        assert found == []

    def test_urgent_problems_rank_first(self) -> None:
        sub = subscriber(crops=["wheat", "potato", "onion"])
        found = alerts.pest_alerts(sub, days(4, temp_max_c=20.0, humidity_pct=90.0))
        assert len(found) >= 2
        order = {"तुरंत": 0, "जल्दी": 1}
        ranks = [order.get(a.urgency, 2) for a in found]
        assert ranks == sorted(ranks)

    def test_advice_always_carries_the_safety_step(self) -> None:
        sub = subscriber(crops=["wheat"])
        found = alerts.pest_alerts(sub, days(3, temp_max_c=18.0, humidity_pct=88.0))
        assert "मास्क" in found[0].detail_hi


class TestRainAlert:
    def test_fires_on_heavy_rain(self) -> None:
        alert = alerts.rain_alert(subscriber(), days(3, rain_mm=20.0))
        assert alert is not None
        assert alert.kind == "rain"

    def test_silent_on_light_rain(self) -> None:
        assert alerts.rain_alert(subscriber(), days(3, rain_mm=2.0)) is None

    def test_fires_on_storm_wind_alone(self) -> None:
        alert = alerts.rain_alert(subscriber(), days(3, rain_mm=0.0, wind_kmh=55.0))
        assert alert is not None
        assert "हवा" in alert.headline_hi

    def test_very_heavy_rain_is_urgent(self) -> None:
        alert = alerts.rain_alert(subscriber(), days(3, rain_mm=30.0))
        assert alert.urgency == "तुरंत"

    def test_no_forecast_means_no_alert(self) -> None:
        assert alerts.rain_alert(subscriber(), []) is None


# --- The opening ------------------------------------------------------------


class TestCallOpening:
    """Day 6, step 4: who is calling, why, and how to make it stop — up front."""

    def opening(self) -> str:
        alert = alerts.price_alert(subscriber(), "onion", 2400.0, market_hi="नासिक")
        return alert.opening_hi

    def test_says_who_is_calling(self) -> None:
        assert "फार्मी" in self.opening()

    def test_says_why(self) -> None:
        opening = self.opening()
        assert "प्याज" in opening
        assert "2400" in opening

    def test_says_how_to_stop_it(self) -> None:
        assert alerts.OPT_OUT_PHRASE_HI in self.opening()

    def test_is_two_sentences(self) -> None:
        sentences = [s for s in self.opening().split(".") if s.strip()]
        assert len(sentences) <= 3, "the opening must stay short enough to be heard"

    def test_uses_no_danda(self) -> None:
        """The tokenizer splits on full stops; a danda would buffer the whole
        opening into one chunk and delay the first audio."""
        assert "।" not in self.opening()

    def test_every_alert_kind_produces_an_opening(self) -> None:
        made = [
            alerts.price_alert(subscriber(), "onion", 2400.0),
            alerts.rain_alert(subscriber(), days(3, rain_mm=30.0)),
            *alerts.pest_alerts(
                subscriber(crops=["wheat"]), days(3, temp_max_c=18.0, humidity_pct=88.0)
            ),
        ]
        for alert in made:
            assert alert is not None
            assert "फार्मी" in alert.opening_hi
            assert alerts.OPT_OUT_PHRASE_HI in alert.opening_hi

    def test_metadata_round_trips_as_json(self) -> None:
        """The alert crosses into the agent as dispatch metadata, so it has to
        survive a JSON round trip with its Devanagari intact."""
        import json

        alert = alerts.price_alert(subscriber(), "onion", 2400.0)
        restored = json.loads(json.dumps(alert.to_metadata(), ensure_ascii=False))
        assert restored["opening_hi"] == alert.opening_hi
        assert restored["kind"] == "price"


class TestOptOutDetection:
    @pytest.mark.parametrize(
        "said",
        [
            "कॉल बंद करो",
            "मुझे कॉल मत करो",
            "फोन बंद कर दो",
            "मेरा नाम हटा दो",
            "परेशान मत करो",
            "stop calling me",
            "please remove me",
        ],
    )
    def test_recognises_a_request_to_stop(self, said: str) -> None:
        assert alerts.is_opt_out_request(said) is True

    @pytest.mark.parametrize(
        "said",
        [
            "गेहूं का भाव क्या है",
            "हां बताइए",
            "मेरे खेत में पीले धब्बे हैं",
            "",
        ],
    )
    def test_ignores_ordinary_conversation(self, said: str) -> None:
        assert alerts.is_opt_out_request(said) is False


class TestDialTarget:
    """LiveKit rejects a full SIP URI on `sip_call_to` — the domain comes from
    the trunk. The call list still stores the address a person recognises."""

    @pytest.mark.parametrize(
        ("stored", "dialled"),
        [
            ("sip:meghana@sip.linphone.org", "meghana"),
            ("sips:meghana@sip.linphone.org", "meghana"),
            ("SIP:Meghana@sip.linphone.org", "Meghana"),
            ("meghana@sip.linphone.org", "meghana"),
            ("meghana", "meghana"),
            # Phone numbers have no host part and must survive untouched.
            ("+919876543210", "+919876543210"),
            ("sip:+919876543210@my.pstn.twilio.com", "+919876543210"),
            ("  sip:meghana@sip.linphone.org  ", "meghana"),
            ("", ""),
        ],
    )
    def test_strips_scheme_and_host(self, stored: str, dialled: str) -> None:
        from outbound.config import dial_target

        assert dial_target(stored) == dialled


# --- Data integrity ---------------------------------------------------------


class TestAlertRules:
    def test_every_pest_rule_points_at_a_real_pest(self) -> None:
        """A typo here would silently disable a warning rule forever."""
        from farm._data import load

        known = {p["key"] for p in load("pests")["problems"]}
        for rule in alerts.rules()["pest_risk"]:
            assert rule["pest_key"] in known, f"unknown pest {rule['pest_key']}"

    def test_every_pest_rule_names_real_crops(self) -> None:
        from farm.crops import all_crops

        known = {c["key"] for c in all_crops()}
        for rule in alerts.rules()["pest_risk"]:
            for crop in rule["crops"]:
                assert crop in known, f"unknown crop {crop} in {rule['pest_key']}"

    def test_rules_have_a_sane_temperature_band(self) -> None:
        for rule in alerts.rules()["pest_risk"]:
            assert rule["temp_min_c"] < rule["temp_max_c"]
            assert rule["consecutive_days"] >= 1
