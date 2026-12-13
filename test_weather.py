from datetime import datetime
from weather import extract_hourly_weather, map_weather_code


def test_map_weather_code_known_values():
    assert map_weather_code(0) == "Clear"
    assert map_weather_code(2) == "Cloudy"
    assert map_weather_code(63) == "Rain"
    assert map_weather_code(95) == "Storm"


def test_map_weather_code_unknown_or_none():
    assert map_weather_code(None) == "Unknown"
    assert map_weather_code(999) == "Unknown"


def test_extract_hourly_weather_matches_hour():
    sample_payload = {
        "hourly": {
            "time": ["2026-12-10T08:00", "2026-12-10T09:00"],
            "temperature_2m": [24.5, 26.0],
            "precipitation": [0.0, 1.4],
            "weather_code": [0, 61],
        }
    }

    result = extract_hourly_weather(sample_payload, datetime(2026, 12, 10, 9, 25))

    assert result is not None
    assert result.temp_c == 26.0
    assert result.precipitation_mm == 1.4
    assert result.weather_code == 61
    assert result.weather_label == "Rain"


def test_extract_hourly_weather_returns_none_when_hour_missing():
    sample_payload = {"hourly": {"time": ["2026-12-10T08:00"]}}
    result = extract_hourly_weather(sample_payload, datetime(2026, 12, 10, 15, 0))
    assert result is None