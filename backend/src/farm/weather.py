"""Live weather, spray windows and irrigation calls.

Backed by Open-Meteo, which needs no API key — so this keeps working on a fresh
clone with nothing but the LiveKit/Murf/Deepgram/Groq credentials set.
"""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

from .crops import find_crop

logger = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
COUNTRY_CODE = "IN"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Above this, spray drift wastes the chemical and burns the neighbour's field.
MAX_SPRAY_WIND_KMH = 15.0
# Rain within a day of spraying washes it off before it acts.
MAX_SPRAY_RAIN_PROB = 50.0
# Enough rain that irrigating on top of it would waterlog the field.
SUFFICIENT_RAIN_MM = 20.0

_TIMEOUT = aiohttp.ClientTimeout(total=12)


async def geocode(
    place: str, session: aiohttp.ClientSession | None = None
) -> dict[str, Any] | None:
    """Resolve a place name to coordinates. Returns None when nothing matches."""
    # Ask for several and prefer India. Indian place names collide with towns
    # abroad — "Palwal" also matches South Sudan — and taking result[0] blind
    # would quietly forecast the wrong continent's weather.
    params = {"name": place, "count": 10, "language": "en", "format": "json"}
    owns_session = session is None
    session = session or aiohttp.ClientSession(timeout=_TIMEOUT)
    try:
        async with session.get(GEOCODE_URL, params=params) as resp:
            resp.raise_for_status()
            data = await resp.json()
    finally:
        if owns_session:
            await session.close()

    results = data.get("results") or []
    if not results:
        return None
    indian = [r for r in results if r.get("country_code") == COUNTRY_CODE]
    top = (indian or results)[0]
    return {
        "name": top.get("name"),
        "state": top.get("admin1"),
        "country": top.get("country"),
        "latitude": top["latitude"],
        "longitude": top["longitude"],
    }


async def forecast(
    latitude: float,
    longitude: float,
    days: int = 5,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any]:
    """Daily forecast plus current conditions for a point."""
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "daily": ",".join(
            [
                "temperature_2m_max",
                "temperature_2m_min",
                "precipitation_sum",
                "precipitation_probability_max",
                "wind_speed_10m_max",
                "relative_humidity_2m_max",
            ]
        ),
        "current": ",".join(
            [
                "temperature_2m",
                "relative_humidity_2m",
                "wind_speed_10m",
                "precipitation",
            ]
        ),
        "forecast_days": max(1, min(days, 7)),
        "timezone": "auto",
    }
    owns_session = session is None
    session = session or aiohttp.ClientSession(timeout=_TIMEOUT)
    try:
        async with session.get(FORECAST_URL, params=params) as resp:
            resp.raise_for_status()
            return await resp.json()
    finally:
        if owns_session:
            await session.close()


def _daily_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    daily = data.get("daily", {})
    dates = daily.get("time", [])
    rows = []
    for i, date in enumerate(dates):
        rows.append(
            {
                "date": date,
                "temp_max_c": _at(daily, "temperature_2m_max", i),
                "temp_min_c": _at(daily, "temperature_2m_min", i),
                "rain_mm": _at(daily, "precipitation_sum", i) or 0.0,
                "rain_chance_pct": _at(daily, "precipitation_probability_max", i)
                or 0.0,
                "wind_kmh": _at(daily, "wind_speed_10m_max", i) or 0.0,
                "humidity_pct": _at(daily, "relative_humidity_2m_max", i),
            }
        )
    return rows


def _at(daily: dict[str, Any], key: str, index: int) -> float | None:
    values = daily.get(key) or []
    if index < len(values) and values[index] is not None:
        return float(values[index])
    return None


async def weather_report(place: str, days: int = 3) -> dict[str, Any]:
    """Forecast for a named place, with spray advice derived from it."""
    try:
        async with aiohttp.ClientSession(timeout=_TIMEOUT) as session:
            location = await geocode(place, session=session)
            if location is None:
                return {"found": False, "place": place}
            data = await forecast(
                location["latitude"], location["longitude"], days=days, session=session
            )
    except Exception as err:
        # Open-Meteo being unreachable is a normal outcome on a rural line, not
        # an exception worth crashing a call over — but swallowing it without a
        # trace makes "the weather never works" impossible to diagnose later.
        logger.warning(f"weather lookup failed for {place!r}: {err}")
        return {
            "found": False,
            "place": place,
            "error_hi": "मौसम सेवा से अभी संपर्क नहीं हो पा रहा है। कृपया कुछ समय बाद पुनः प्रयास करें।",
        }

    rows = _daily_rows(data)
    current = data.get("current", {})
    return {
        "found": True,
        "location": location,
        "current": {
            "temp_c": current.get("temperature_2m"),
            "humidity_pct": current.get("relative_humidity_2m"),
            "wind_kmh": current.get("wind_speed_10m"),
            "rain_now_mm": current.get("precipitation"),
        },
        "daily": rows,
        "spray_advice": spray_advice(rows),
    }


def spray_advice(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Is today safe for spraying, and if not, when is the next safe day?"""
    if not rows:
        return {"safe_today": False, "reason_hi": "मौसम की जानकारी नहीं मिल पाई।"}

    today = rows[0]
    reasons: list[str] = []
    if today["rain_chance_pct"] >= MAX_SPRAY_RAIN_PROB:
        reasons.append(
            f"आज बारिश की संभावना {int(today['rain_chance_pct'])} प्रतिशत है, दवा धुल जाएगी"
        )
    if today["wind_kmh"] >= MAX_SPRAY_WIND_KMH:
        reasons.append(
            f"आज हवा {int(today['wind_kmh'])} किलोमीटर प्रति घंटे चल रही है, दवा उड़ जाएगी"
        )

    safe_today = not reasons
    next_safe = None
    if not safe_today:
        for row in rows[1:]:
            if (
                row["rain_chance_pct"] < MAX_SPRAY_RAIN_PROB
                and row["wind_kmh"] < MAX_SPRAY_WIND_KMH
            ):
                next_safe = row["date"]
                break

    return {
        "safe_today": safe_today,
        "reasons_hi": reasons,
        "next_safe_date": next_safe,
        "best_time_hi": "छिड़काव के लिए सुबह 7 से 10 बजे या शाम 4 बजे के बाद का समय सबसे अच्छा है।",
    }


async def irrigation_advice(
    crop: str, place: str, days_since_last_irrigation: int | None = None
) -> dict[str, Any]:
    """Should the farmer irrigate now? Combines the forecast with crop water need."""
    report = await weather_report(place, days=5)
    if not report["found"]:
        return {"found": False, "place": place}

    rows = report["daily"]
    rain_next_3_days = sum(r["rain_mm"] for r in rows[:3])
    crop_record = find_crop(crop)

    if rain_next_3_days >= SUFFICIENT_RAIN_MM:
        decision = "रुकें"
        reason = (
            f"अगले तीन दिन में लगभग {int(rain_next_3_days)} मिलीमीटर बारिश का अनुमान है, "
            "अभी सिंचाई की ज़रूरत नहीं।"
        )
    elif days_since_last_irrigation is not None and days_since_last_irrigation < 7:
        decision = "रुकें"
        reason = (
            f"पिछली सिंचाई को सिर्फ {days_since_last_irrigation} दिन हुए हैं, "
            "अभी खेत में नमी बची होगी।"
        )
    else:
        decision = "सिंचाई करें"
        reason = (
            f"अगले तीन दिन में सिर्फ {int(rain_next_3_days)} मिलीमीटर बारिश का अनुमान है, "
            "इसलिए सिंचाई कर दें।"
        )

    return {
        "found": True,
        "location": report["location"],
        "decision_hi": decision,
        "reason_hi": reason,
        "rain_next_3_days_mm": round(rain_next_3_days, 1),
        "crop_hi": crop_record["name_hi"] if crop_record else crop,
        "irrigation_stages": crop_record["irrigation_stages"] if crop_record else [],
        "season_water_need_mm": crop_record["water_need_mm"] if crop_record else None,
    }
