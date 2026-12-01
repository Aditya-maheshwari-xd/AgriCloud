"""Fungal disease risk from hourly weather readings.

Two widely used field rules are combined:
  * Leaf wetness hours: most fungal spores need several hours of wet leaves
    (relative humidity >= 90% is used as a proxy for wetness) at a suitable
    temperature to infect.
  * Smith Period (potato/tomato late blight): two consecutive days where the
    minimum temperature is >= 10 C and humidity is >= 90% for at least 11 hours.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

WET_RH = 90.0
FAVOURABLE_TEMP = (15.0, 28.0)  # C, range in which most leaf fungi grow fastest


@dataclass
class HourlyReading:
    temp_c: float
    humidity_pct: float


@dataclass
class FungalRisk:
    level: str  # LOW | MODERATE | HIGH
    score: int  # 0-100
    wet_hours: int
    favourable_wet_hours: int
    smith_period: bool
    advice: str

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _check(readings: Sequence[HourlyReading]) -> None:
    if not readings:
        raise ValueError("at least one hourly reading is required")
    for r in readings:
        if not 0 <= r.humidity_pct <= 100:
            raise ValueError("humidity_pct must be between 0 and 100")


def is_smith_day(day: Sequence[HourlyReading]) -> bool:
    return min(r.temp_c for r in day) >= 10 and sum(r.humidity_pct >= WET_RH for r in day) >= 11


def smith_period(readings: Sequence[HourlyReading]) -> bool:
    """True if the last 48 hours form a Smith Period."""
    if len(readings) < 48:
        return False
    last = readings[-48:]
    return is_smith_day(last[:24]) and is_smith_day(last[24:])


def assess(readings: Iterable[HourlyReading], crop: str = "generic") -> FungalRisk:
    readings = list(readings)
    _check(readings)
    window = readings[-24:]

    wet = [r for r in window if r.humidity_pct >= WET_RH]
    lo, hi = FAVOURABLE_TEMP
    favourable = [r for r in wet if lo <= r.temp_c <= hi]
    smith = crop.lower() in {"potato", "tomato"} and smith_period(readings)

    # Score: favourable wet hours count most, plain wet hours a little.
    score = min(100, len(favourable) * 8 + (len(wet) - len(favourable)) * 2)
    if smith:
        score = max(score, 85)

    if score >= 60:
        level = "HIGH"
        advice = "Conditions favour infection. Apply a protective fungicide within 24 hours and avoid overhead irrigation."
    elif score >= 30:
        level = "MODERATE"
        advice = "Scout the field for leaf spots in the next 2 days. Irrigate in the morning so leaves dry by evening."
    else:
        level = "LOW"
        advice = "No action needed. Keep monitoring."

    return FungalRisk(level, score, len(wet), len(favourable), smith, advice)
