import pytest

from agricloud import fungal, irrigation
from agricloud.fungal import HourlyReading


def test_et0_is_reasonable_for_chennai_summer():
    # Chennai ~13N, mid-May, 28-38 C: ET0 should be roughly 5-8 mm/day
    et0 = irrigation.hargreaves_et0(28, 38, 13.0, 135)
    assert 5 < et0 < 8


def test_et0_rejects_bad_temperatures():
    with pytest.raises(ValueError):
        irrigation.hargreaves_et0(30, 20, 13.0, 100)


def test_dry_soil_triggers_irrigation():
    advice = irrigation.advise(
        crop="tomato", stage="mid", soil="sandy", root_depth_m=0.6,
        t_min=26, t_max=36, rainfall_mm=0, soil_moisture_pct=40,
        latitude=13.0, day_of_year=120,
    )
    assert advice.irrigate
    assert advice.water_mm > 0


def test_rain_and_wet_soil_skip_irrigation():
    advice = irrigation.advise(
        crop="rice", stage="mid", soil="clay", root_depth_m=0.5,
        t_min=24, t_max=30, rainfall_mm=25, soil_moisture_pct=90,
        latitude=13.0, day_of_year=300,
    )
    assert not advice.irrigate
    assert advice.water_mm == 0


DRY_TOMATO = dict(
    crop="tomato", stage="mid", soil="sandy", root_depth_m=0.6,
    t_min=26, t_max=36, rainfall_mm=0, soil_moisture_pct=40,
    latitude=13.0, day_of_year=120,
)


def test_forecast_rain_that_covers_deficit_skips_irrigation():
    without = irrigation.advise(**DRY_TOMATO)
    assert without.irrigate
    # Enough rain to bring the deficit back under the stress threshold.
    advice = irrigation.advise(**DRY_TOMATO, forecast_rain_mm=20)
    assert not advice.irrigate
    assert advice.water_mm == 0
    assert "Skip irrigation" in advice.message
    assert advice.to_dict()["forecast_rain_mm"] == 20


def test_light_forecast_rain_reduces_irrigation_amount():
    without = irrigation.advise(**DRY_TOMATO)
    advice = irrigation.advise(**DRY_TOMATO, forecast_rain_mm=2)
    assert advice.irrigate
    assert advice.water_mm == pytest.approx(without.water_mm - 0.8 * 2)
    assert "rain forecast" in advice.message


def test_negative_forecast_rain_is_rejected():
    with pytest.raises(ValueError, match="forecast_rain_mm"):
        irrigation.advise(**DRY_TOMATO, forecast_rain_mm=-1)


def test_unknown_crop_is_rejected():
    with pytest.raises(ValueError, match="unknown crop"):
        irrigation.crop_coefficient("banana", "mid")


def test_dry_weather_is_low_fungal_risk():
    hours = [HourlyReading(32, 50)] * 24
    risk = fungal.assess(hours)
    assert risk.level == "LOW"
    assert risk.wet_hours == 0


def test_long_warm_wet_spell_is_high_risk():
    hours = [HourlyReading(22, 95)] * 10 + [HourlyReading(30, 60)] * 14
    risk = fungal.assess(hours)
    assert risk.level == "HIGH"
    assert risk.favourable_wet_hours == 10


def test_smith_period_flags_late_blight_for_potato():
    day = [HourlyReading(12, 93)] * 12 + [HourlyReading(14, 70)] * 12
    risk = fungal.assess(day * 2, crop="potato")
    assert risk.smith_period
    assert risk.level == "HIGH"


def test_smith_period_ignored_for_wheat():
    day = [HourlyReading(12, 93)] * 12 + [HourlyReading(14, 70)] * 12
    assert not fungal.assess(day * 2, crop="wheat").smith_period


def test_empty_readings_rejected():
    with pytest.raises(ValueError):
        fungal.assess([])
