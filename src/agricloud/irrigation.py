"""Irrigation scheduling logic.

Uses a simplified FAO-56 approach:
  * Reference evapotranspiration (ET0) from the Hargreaves equation, which only
    needs min/max temperature, so it works with cheap field sensors.
  * Crop evapotranspiration ETc = Kc * ET0, with Kc picked by crop and growth stage.
  * A soil water balance decides whether to irrigate today and how much.
  * Optional forecast rainfall for the next 24 h lets us skip or reduce
    irrigation when rain is expected anyway.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Crop coefficients (Kc) by growth stage, rounded from FAO-56 Table 12.
CROP_KC = {
    "rice": {"initial": 1.05, "mid": 1.20, "late": 0.90},
    "wheat": {"initial": 0.70, "mid": 1.15, "late": 0.40},
    "tomato": {"initial": 0.60, "mid": 1.15, "late": 0.80},
    "maize": {"initial": 0.30, "mid": 1.20, "late": 0.60},
    "potato": {"initial": 0.50, "mid": 1.15, "late": 0.75},
    "cotton": {"initial": 0.35, "mid": 1.18, "late": 0.70},
}

# Usable water held per metre of root zone (mm/m), by soil type.
SOIL_AVAILABLE_WATER = {"sandy": 70, "loam": 140, "clay": 180}

# Fraction of available water a crop can use before it gets stressed.
DEPLETION_FRACTION = 0.5

# Share of rainfall that actually reaches the root zone (rest is runoff/evaporation).
EFFECTIVE_RAIN_FRACTION = 0.8


@dataclass
class IrrigationAdvice:
    et0_mm: float
    etc_mm: float
    soil_deficit_mm: float
    irrigate: bool
    water_mm: float
    message: str
    forecast_rain_mm: float = 0.0

    def to_dict(self) -> dict:
        return {
            "et0_mm": round(self.et0_mm, 2),
            "etc_mm": round(self.etc_mm, 2),
            "soil_deficit_mm": round(self.soil_deficit_mm, 2),
            "irrigate": self.irrigate,
            "water_mm": round(self.water_mm, 1),
            "forecast_rain_mm": round(self.forecast_rain_mm, 1),
            "message": self.message,
        }


def extraterrestrial_radiation(latitude_deg: float, day_of_year: int) -> float:
    """Ra in mm/day equivalent (FAO-56 eq. 21, divided by 2.45 MJ/kg)."""
    if not -90 <= latitude_deg <= 90:
        raise ValueError("latitude must be between -90 and 90")
    if not 1 <= day_of_year <= 366:
        raise ValueError("day_of_year must be between 1 and 366")
    phi = math.radians(latitude_deg)
    dr = 1 + 0.033 * math.cos(2 * math.pi * day_of_year / 365)
    delta = 0.409 * math.sin(2 * math.pi * day_of_year / 365 - 1.39)
    ws = math.acos(max(-1.0, min(1.0, -math.tan(phi) * math.tan(delta))))
    ra_mj = (24 * 60 / math.pi) * 0.0820 * dr * (
        ws * math.sin(phi) * math.sin(delta)
        + math.cos(phi) * math.cos(delta) * math.sin(ws)
    )
    return ra_mj / 2.45


def hargreaves_et0(t_min: float, t_max: float, latitude_deg: float, day_of_year: int) -> float:
    if t_max < t_min:
        raise ValueError("t_max must be >= t_min")
    t_mean = (t_max + t_min) / 2
    ra = extraterrestrial_radiation(latitude_deg, day_of_year)
    return max(0.0, 0.0023 * (t_mean + 17.8) * math.sqrt(t_max - t_min) * ra)


def crop_coefficient(crop: str, stage: str) -> float:
    crop, stage = crop.lower(), stage.lower()
    if crop not in CROP_KC:
        raise ValueError(f"unknown crop '{crop}'. Supported: {sorted(CROP_KC)}")
    if stage not in CROP_KC[crop]:
        raise ValueError("stage must be one of initial, mid, late")
    return CROP_KC[crop][stage]


def advise(
    *,
    crop: str,
    stage: str,
    soil: str,
    root_depth_m: float,
    t_min: float,
    t_max: float,
    rainfall_mm: float,
    soil_moisture_pct: float,
    latitude: float,
    day_of_year: int,
    forecast_rain_mm: float = 0.0,
) -> IrrigationAdvice:
    """Return today's irrigation advice for one field.

    soil_moisture_pct is the share of available water still in the root zone
    (100 = field capacity, 0 = wilting point), as reported by the sensor.

    forecast_rain_mm is the rain expected over the next 24 h (e.g. from a
    weather API). Its effective part is subtracted before deciding, so a field
    is not watered just before rain that would refill it anyway, and a field
    that still needs water gets only what the rain will not cover.
    """
    soil = soil.lower()
    if soil not in SOIL_AVAILABLE_WATER:
        raise ValueError(f"soil must be one of {sorted(SOIL_AVAILABLE_WATER)}")
    if not 0 <= soil_moisture_pct <= 100:
        raise ValueError("soil_moisture_pct must be between 0 and 100")
    if root_depth_m <= 0:
        raise ValueError("root_depth_m must be positive")
    if rainfall_mm < 0:
        raise ValueError("rainfall_mm cannot be negative")
    if forecast_rain_mm < 0:
        raise ValueError("forecast_rain_mm cannot be negative")

    et0 = hargreaves_et0(t_min, t_max, latitude, day_of_year)
    etc = crop_coefficient(crop, stage) * et0

    total_available = SOIL_AVAILABLE_WATER[soil] * root_depth_m
    current_deficit = total_available * (1 - soil_moisture_pct / 100)
    effective_rain = EFFECTIVE_RAIN_FRACTION * rainfall_mm
    deficit_tomorrow = max(0.0, current_deficit + etc - effective_rain)
    effective_forecast = EFFECTIVE_RAIN_FRACTION * forecast_rain_mm
    deficit_after_forecast = max(0.0, deficit_tomorrow - effective_forecast)
    threshold = DEPLETION_FRACTION * total_available

    if deficit_after_forecast >= threshold:
        msg = (
            f"Irrigate {deficit_after_forecast:.0f} mm today: the root zone will be "
            f"{deficit_after_forecast / total_available:.0%} depleted by tomorrow"
        )
        if forecast_rain_mm > 0:
            msg += f" even after the {forecast_rain_mm:.0f} mm of rain forecast"
        return IrrigationAdvice(et0, etc, deficit_tomorrow, True, deficit_after_forecast,
                                msg + ".", forecast_rain_mm)

    if deficit_tomorrow >= threshold:
        msg = (
            f"Skip irrigation today: {forecast_rain_mm:.0f} mm of rain is forecast, which "
            f"should bring the soil deficit down from {deficit_tomorrow:.0f} mm to "
            f"{deficit_after_forecast:.0f} mm, below the stress level. "
            f"Recheck tomorrow if the rain does not come."
        )
        return IrrigationAdvice(et0, etc, deficit_tomorrow, False, 0.0, msg, forecast_rain_mm)

    msg = (
        f"No irrigation needed. Soil can absorb about "
        f"{threshold - deficit_tomorrow:.0f} mm more loss before the crop is stressed."
    )
    return IrrigationAdvice(et0, etc, deficit_tomorrow, False, 0.0, msg, forecast_rain_mm)
