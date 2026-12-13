from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import httpx

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


@dataclass
class WeatherSnapshot:
    temp_c: float | None
    precipitation_mm: float | None
    weather_code: int | None
    weather_label: str


def map_weather_code(code: int | None) -> str:
    """Convert a numeric WMO weather code into a clean category label."""
    if code is None:
        return "Unknown"
    if code == 0:
        return "Clear"
    if code in {1, 2, 3}:
        return "Cloudy"
    if code in {45, 48}:
        return "Fog"
    if code in {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82}:
        return "Rain"
    if code in {71, 73, 75, 77, 85, 86}:
        return "Snow"
    if code in {95, 96, 99}:
        return "Storm"
    return "Unknown"


def extract_hourly_weather(payload: dict, start_time: datetime) -> WeatherSnapshot | None:
    """Pull temperature, rainfall, and weather code for the hour matching start_time."""
    hourly = payload.get("hourly", {})
    times = hourly.get("time", [])
    target_hour = start_time.strftime("%Y-%m-%dT%H:00")

    if target_hour not in times:
        return None

    idx = times.index(target_hour)
    temps = hourly.get("temperature_2m", [])
    precip = hourly.get("precipitation", [])
    codes = hourly.get("weather_code", [])

    code = codes[idx] if idx < len(codes) else None
    return WeatherSnapshot(
        temp_c=temps[idx] if idx < len(temps) else None,
        precipitation_mm=precip[idx] if idx < len(precip) else None,
        weather_code=code,
        weather_label=map_weather_code(code),
    )


def fetch_weather(lat: float, lng: float, start_time: datetime) -> WeatherSnapshot | None:
    """Fetch weather from Open-Meteo for a given coordinate and timestamp."""
    if start_time.tzinfo is not None:
        query_time = start_time.astimezone(timezone.utc)
        tz_param = "GMT"
    else:
        query_time = start_time
        tz_param = "auto"

    days_ago = (date.today() - query_time.date()).days
    url = ARCHIVE_URL if days_ago > 5 else FORECAST_URL

    date_str = query_time.strftime("%Y-%m-%d")
    params = {
        "latitude": lat,
        "longitude": lng,
        "start_date": date_str,
        "end_date": date_str,
        "hourly": "temperature_2m,precipitation,weather_code",
        "timezone": tz_param,
    }

    try:
        response = httpx.get(url, params=params, timeout=5.0)
        response.raise_for_status()
        return extract_hourly_weather(response.json(), query_time)
    except (httpx.HTTPError, ValueError):
        return None