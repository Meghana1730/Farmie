"""Day 9 — the specialist, and the line between it and the generalist.

Two things have to hold. The boundary must be real: Farmie physically cannot
diagnose a plant, and the crop doctor physically cannot quote a price, because
neither has the tool. And the transfer must not cost the farmer anything — the
specialist arrives already knowing what was said.

Everything here runs without a microphone or an LLM.
"""

from __future__ import annotations

import asyncio
from typing import ClassVar

import pytest
from livekit.agents import tts

from agent import (
    CONNECTING_TO_DOCTOR,
    MURF_DOCTOR_VOICE,
    MURF_VOICE,
    CropDoctor,
    Farmie,
)
from farm import analytics, cropdoctor


def tool_names(agent) -> set[str]:
    return {tool.info.name for tool in agent.tools}


@pytest.fixture
def farmie() -> Farmie:
    return Farmie(farmer_id="test-farmer")


@pytest.fixture
def doctor() -> CropDoctor:
    return CropDoctor(
        farmer_id="test-farmer",
        crop="गेहूं",
        symptoms="पत्तों पर पीली धारियां",
    )


class TestTheBoundary:
    """Different jobs, enforced by which tools exist — not by asking nicely."""

    def test_farmie_cannot_diagnose_a_plant(self, farmie: Farmie) -> None:
        names = tool_names(farmie)
        assert "diagnose_crop_problem" not in names
        assert "identify_crop_problem" not in names
        assert "connect_to_crop_doctor" in names

    def test_the_doctor_cannot_quote_a_price_or_a_scheme(
        self, doctor: CropDoctor
    ) -> None:
        """A specialist that quietly answers everything is not a specialist."""
        names = tool_names(doctor)
        assert "get_mandi_price" not in names
        assert "find_government_scheme" not in names
        assert "get_fertilizer_plan" not in names
        assert "get_crop_calendar" not in names

    def test_the_doctor_has_only_what_its_job_needs(self, doctor: CropDoctor) -> None:
        assert tool_names(doctor) == {
            "identify_crop_problem",
            "check_spray_window",
            "save_to_farm_diary",
            "request_human_help",
            "return_to_farmie",
        }

    def test_the_doctor_is_the_smaller_agent(
        self, farmie: Farmie, doctor: CropDoctor
    ) -> None:
        assert len(tool_names(doctor)) < len(tool_names(farmie))

    def test_both_can_still_reach_a_human_and_the_diary(
        self, farmie: Farmie, doctor: CropDoctor
    ) -> None:
        """The two shared tools, shared rather than duplicated."""
        for names in (tool_names(farmie), tool_names(doctor)):
            assert "request_human_help" in names
            assert "save_to_farm_diary" in names


class TestTheTransfer:
    def test_handoff_returns_the_specialist(self, farmie: Farmie) -> None:
        handed = asyncio.run(
            farmie.connect_to_crop_doctor(
                None, symptoms="पत्तों पर पीली धारियां", crop="गेहूं"
            )
        )
        assert isinstance(handed, CropDoctor)

    def test_the_specialist_arrives_already_briefed(self, farmie: Farmie) -> None:
        """The whole point of Step 4 — the farmer does not explain twice."""
        handed = asyncio.run(
            farmie.connect_to_crop_doctor(
                None, symptoms="पत्तों पर पीली धारियां", crop="गेहूं"
            )
        )
        assert "पीली धारियां" in handed.instructions
        assert "गेहूं" in handed.instructions

    def test_an_unnamed_crop_is_admitted_not_invented(self, farmie: Farmie) -> None:
        handed = asyncio.run(
            farmie.connect_to_crop_doctor(None, symptoms="पत्ते सूख रहे हैं")
        )
        assert "not stated" in handed.instructions

    def test_the_farmer_is_told_before_the_switch(self, farmie: Farmie) -> None:
        """Step 5, and the model cannot be trusted with it.

        The prompt asks Farmie to say one sentence and then call the tool. Given
        a tool that fits, it calls the tool and skips the sentence — so the
        farmer heard themselves handed to a stranger with no warning. The line
        is spoken by the tool now, where forgetting is not possible.
        """
        spoken: list[str] = []

        class Session:
            def say(self, text: str, **_: object) -> None:
                spoken.append(text)

        class Context:
            session = Session()

        asyncio.run(
            farmie.connect_to_crop_doctor(Context(), symptoms="पीली धारियां", crop="गेहूं")
        )

        assert spoken == [CONNECTING_TO_DOCTOR]
        assert "फसल डॉक्टर" in spoken[0]

    def test_the_farmer_id_travels_with_the_call(self, farmie: Farmie) -> None:
        """Or the specialist would write to a stranger's diary."""
        handed = asyncio.run(
            farmie.connect_to_crop_doctor(None, symptoms="पीली धारियां", crop="गेहूं")
        )
        assert handed._farmer_id == "test-farmer"

    def test_the_specialist_sounds_different(self, doctor: CropDoctor) -> None:
        """Two agents in the same voice are one agent, as far as a caller knows.

        Farmie takes the session's voice — hence NOT_GIVEN here — while the
        specialist carries its own, so the transfer is audible a beat before
        anybody explains it.
        """
        assert doctor.tts._opts.voice == MURF_DOCTOR_VOICE
        assert doctor.tts._opts.voice != MURF_VOICE
        assert not isinstance(Farmie(farmer_id="test-farmer").tts, tts.TTS)

    def test_the_specialist_is_told_it_is_male(self, doctor: CropDoctor) -> None:
        """Hindi conjugates for gender. A male voice using Farmie's feminine
        forms — बोल रही हूं out of a man's mouth — lands as a bug, not a nuance.
        """
        assert "masculine" in doctor.instructions

    def test_the_doctor_hands_back(self, doctor: CropDoctor) -> None:
        back = asyncio.run(doctor.return_to_farmie(None, reason="settled"))
        assert isinstance(back, Farmie)
        assert not isinstance(back, CropDoctor)

    def test_coming_back_is_not_the_same_as_picking_up(
        self, doctor: CropDoctor
    ) -> None:
        """A second full greeting would tell the farmer they were passed around."""
        back = asyncio.run(doctor.return_to_farmie(None))
        assert back._resuming is True
        assert Farmie(farmer_id="test-farmer")._resuming is False


class TestRouting:
    """Ten things a farmer might say, and where each one belongs.

    This checks the signal, not the model — the model routes from the tool
    description. A mismatch here means the vocabulary is wrong, which is the
    part that can be fixed without a live call.
    """

    SPECIALIST: ClassVar[list[str]] = [
        "गेहूं के पत्तों पर पीली धारियां आ रही हैं",
        "कपास में सफेद मक्खी लग गई है",
        "धान में भूरे धब्बे दिख रहे हैं",
        "पौधे मुरझा रहे हैं और सूख रहे हैं",
        "मक्का की गोभ में छेद हैं",
    ]

    GENERALIST: ClassVar[list[str]] = [
        "आज छिड़काव करूं या नहीं",
        "प्याज का मंडी भाव क्या है",
        "दो एकड़ गेहूं में कितनी खाद डालूं",
        "पीएम किसान की किस्त नहीं आई",
        "गेहूं की बुवाई कब करें",
    ]

    @pytest.mark.parametrize("said", SPECIALIST)
    def test_a_sick_plant_reads_as_a_crop_problem(self, said: str) -> None:
        assert cropdoctor.looks_like_crop_problem(said) is True

    @pytest.mark.parametrize("said", GENERALIST)
    def test_everything_else_stays_with_farmie(self, said: str) -> None:
        assert cropdoctor.looks_like_crop_problem(said) is False


class TestTheChemicalGate:
    """The reason a specialist exists rather than one more tool on Farmie."""

    def test_one_keyword_buys_no_chemical(self) -> None:
        result = cropdoctor.consult("पत्तों पर पीली धारियां हैं", crop="गेहूं")

        assert result["confident"] is False
        assert result["matches"][0]["chemical_hi"] is None
        assert result["matches"][0]["why_no_chemical_hi"]

    def test_the_organic_option_is_never_withheld(self) -> None:
        """Neem cannot poison anybody, so caution costs the farmer nothing."""
        result = cropdoctor.consult("पत्तों पर पीली धारियां हैं", crop="गेहूं")

        assert result["matches"][0]["organic_hi"]

    def test_two_keywords_release_the_chemical(self) -> None:
        result = cropdoctor.consult("पत्तों पर पीली धारियां और पीला पाउडर है", crop="गेहूं")

        assert result["confident"] is True
        assert result["matches"][0]["chemical_hi"]
        assert result["matches"][0]["before_harvest_hi"]

    def test_a_weak_match_comes_with_the_question_that_would_settle_it(self) -> None:
        result = cropdoctor.consult("पत्तों पर पीली धारियां हैं", crop="गेहूं")

        assert result["ask_hi"]

    def test_the_question_is_about_something_not_already_said(self) -> None:
        """Asking a farmer to repeat himself is worse than asking nothing."""
        result = cropdoctor.consult("पत्तों पर पीली धारियां हैं", crop="गेहूं")

        assert "धारि" not in result["ask_hi"]

    def test_nothing_recognised_goes_to_a_human(self) -> None:
        result = cropdoctor.consult("कुछ अजीब सा हो रहा है", crop="गेहूं")

        assert result["found"] is False
        assert result["needs_expert"] is True

    def test_a_second_failed_round_gives_up_and_asks_for_a_person(self) -> None:
        """A farmer in a field should not have to play twenty questions."""
        doctor = CropDoctor(farmer_id="test-farmer", crop="गेहूं", symptoms="धारियां")

        first = asyncio.run(
            doctor.identify_crop_problem(None, symptoms="पीली धारियां", crop="गेहूं")
        )
        second = asyncio.run(
            doctor.identify_crop_problem(None, symptoms="पीली धारियां", crop="गेहूं")
        )

        assert first["needs_expert"] is False
        assert second["needs_expert"] is True


class TestHandoffIsNotAnAnswer:
    """A call that only managed to transfer itself has not succeeded."""

    def test_transferring_does_not_count_as_delivering(self) -> None:
        assert analytics.tool_outcome("connect_to_crop_doctor", "") == analytics.CONTROL
        assert analytics.tool_outcome("return_to_farmie", "") == analytics.CONTROL

    def test_a_call_that_only_transferred_is_a_failure(self) -> None:
        tally = analytics.CallTally(
            call_id="c1", channel=analytics.CHANNEL_BROWSER, farmer_id="f"
        )
        tally.answered = True
        tally.note_turn()
        tally.note_tool("connect_to_crop_doctor", output="")

        record = tally.finish(duration_seconds=30.0)

        assert record.outcome == analytics.FAILED

    def test_the_specialist_answering_does_count(self) -> None:
        tally = analytics.CallTally(
            call_id="c2", channel=analytics.CHANNEL_BROWSER, farmer_id="f"
        )
        tally.answered = True
        tally.note_turn()
        tally.note_tool("connect_to_crop_doctor", output="")
        tally.note_tool("identify_crop_problem", output="{'found': True}")

        record = tally.finish(duration_seconds=45.0)

        assert record.outcome == analytics.SUCCESS
        assert "diagnosis" in record.topics
