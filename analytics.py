from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from statistics import median

from fuel import FuelEntry

WEEKDAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WINDOW_ORDER = [
    "Early Morning (5-8 AM)",
    "Morning Peak (8-11 AM)",
    "Midday (11 AM-4 PM)",
    "Evening Peak (4-8 PM)",
    "Night (8 PM-5 AM)",
]


@dataclass
class CommuteRecord:
    id: int
    vehicle_id: int
    vehicle_name: str
    route_label: str
    start_time: str
    duration_min: float
    stopped_min: float | None = 0.0
    distance_km: float | None = None
    weather_label: str | None = None
    precipitation_mm: float | None = None


@dataclass
class GroupStat:
    label: str
    trip_count: int
    avg_duration_min: float
    median_duration_min: float
    avg_stopped_min: float
    avg_distance_km: float | None
    avg_speed_kmh: float | None


@dataclass
class FuelGradeStat:
    fuel_type: str
    fill_count: int
    segment_count: int
    avg_km_per_l: float | None
    avg_cost_per_km: float | None
    avg_price_per_litre: float | None
    total_spend: float
    total_litres: float


@dataclass
class AnalyticsReport:
    total_commutes: int
    total_distance_km: float
    avg_duration_min: float | None
    median_duration_min: float | None
    avg_stopped_min: float | None
    by_vehicle: list[GroupStat]
    by_route: list[GroupStat]
    by_weekday: list[GroupStat]
    by_departure_window: list[GroupStat]
    by_weather: list[GroupStat]
    by_fuel_grade: list[FuelGradeStat]


def _parse_local_time(iso_str: str) -> datetime:
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    # Convert UTC timestamps (e.g., from GPX imports) to local clock time for departure buckets
    if dt.tzinfo is not None:
        return dt.astimezone()
    return dt


def departure_window(dt: datetime) -> str:
    hour = dt.hour
    if 5 <= hour < 8:
        return WINDOW_ORDER[0]
    if 8 <= hour < 11:
        return WINDOW_ORDER[1]
    if 11 <= hour < 16:
        return WINDOW_ORDER[2]
    if 16 <= hour < 20:
        return WINDOW_ORDER[3]
    return WINDOW_ORDER[4]


def _summarize_group(label: str, trips: list[CommuteRecord]) -> GroupStat:
    durations = [t.duration_min for t in trips]
    stopped = [t.stopped_min or 0.0 for t in trips]
    distances = [t.distance_km for t in trips if t.distance_km is not None]

    speed_dist = 0.0
    speed_hours = 0.0
    for t in trips:
        if t.distance_km is not None and t.distance_km > 0 and t.duration_min > 0:
            speed_dist += t.distance_km
            speed_hours += t.duration_min / 60.0

    return GroupStat(
        label=label,
        trip_count=len(trips),
        avg_duration_min=round(sum(durations) / len(durations), 2),
        median_duration_min=round(float(median(durations)), 2),
        avg_stopped_min=round(sum(stopped) / len(stopped), 2),
        avg_distance_km=round(sum(distances) / len(distances), 2) if distances else None,
        avg_speed_kmh=round(speed_dist / speed_hours, 2) if speed_hours > 0 else None,
    )


def compute_fuel_grade_stats(
    entries_by_vehicle: dict[int, list[FuelEntry]],
) -> list[FuelGradeStat]:
    """Compare efficiency (km/L & cost/km) by the fuel grade actually burned in each tank."""
    spend_buckets: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"spend": 0.0, "litres": 0.0, "fills": 0}
    )
    perf_buckets: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"dist": 0.0, "litres": 0.0, "cost": 0.0, "segments": 0}
    )

    for entries in entries_by_vehicle.values():
        ordered = sorted(entries, key=lambda e: (e.odometer_km, e.filled_at, e.id))

        last_full_odo: float | None = None
        start_grade: str | None = None
        start_ppl = 0.0
        pending_litres = 0.0
        pending_cost = 0.0
        pending_grades: set[str] = set()

        for entry in ordered:
            sb = spend_buckets[entry.fuel_type]
            sb["spend"] += entry.total_cost
            sb["litres"] += entry.litres
            sb["fills"] += 1

            entry_ppl = entry.total_cost / entry.litres if entry.litres > 0 else 0.0

            if entry.missed_previous:
                pending_litres = 0.0
                pending_cost = 0.0
                pending_grades.clear()
                if entry.is_full_tank:
                    last_full_odo = entry.odometer_km
                    start_grade = entry.fuel_type
                    start_ppl = entry_ppl
                else:
                    last_full_odo = None
                    start_grade = None
                    start_ppl = 0.0
                continue

            if last_full_odo is None:
                if entry.is_full_tank:
                    last_full_odo = entry.odometer_km
                    start_grade = entry.fuel_type
                    start_ppl = entry_ppl
                continue

            if not entry.is_full_tank:
                pending_litres += entry.litres
                pending_cost += entry.total_cost
                pending_grades.add(entry.fuel_type)
                continue

            dist_km = entry.odometer_km - last_full_odo
            seg_litres = pending_litres + entry.litres
            # Attribute burned fuel and its cost to the tank that was consumed
            burned_cost = pending_cost + (entry.litres * start_ppl)
            burned_grades = {start_grade} | pending_grades
            grade_label = start_grade if len(burned_grades) == 1 and start_grade else "Mixed"

            if dist_km > 0 and seg_litres > 0:
                pb = perf_buckets[grade_label]
                pb["dist"] += dist_km
                pb["litres"] += seg_litres
                pb["cost"] += burned_cost
                pb["segments"] += 1

            last_full_odo = entry.odometer_km
            start_grade = entry.fuel_type
            start_ppl = entry_ppl
            pending_litres = 0.0
            pending_cost = 0.0
            pending_grades.clear()

    all_grades = set(spend_buckets.keys()) | set(perf_buckets.keys())
    results: list[FuelGradeStat] = []

    for grade in all_grades:
        sb = spend_buckets.get(grade, {"spend": 0.0, "litres": 0.0, "fills": 0})
        pb = perf_buckets.get(grade, {"dist": 0.0, "litres": 0.0, "cost": 0.0, "segments": 0})

        spend_litres = float(sb["litres"])
        spend_total = float(sb["spend"])
        perf_dist = float(pb["dist"])
        perf_litres = float(pb["litres"])
        perf_cost = float(pb["cost"])

        results.append(
            FuelGradeStat(
                fuel_type=grade,
                fill_count=int(sb["fills"]),
                segment_count=int(pb["segments"]),
                avg_km_per_l=round(perf_dist / perf_litres, 2) if perf_dist > 0 and perf_litres > 0 else None,
                avg_cost_per_km=round(perf_cost / perf_dist, 2) if perf_dist > 0 else None,
                avg_price_per_litre=round(spend_total / spend_litres, 2) if spend_litres > 0 else None,
                total_spend=round(spend_total, 2),
                total_litres=round(spend_litres, 2),
            )
        )

    results.sort(key=lambda r: (r.avg_km_per_l is None, -(r.avg_km_per_l or 0.0), r.fuel_type))
    return results


def compute_analytics(
    commutes: list[CommuteRecord],
    fuel_entries_by_vehicle: dict[int, list[FuelEntry]] | None = None,
) -> AnalyticsReport:
    """Aggregate commutes and fuel logs into comparative analytics."""
    by_vehicle_map: dict[str, list[CommuteRecord]] = defaultdict(list)
    by_route_map: dict[str, list[CommuteRecord]] = defaultdict(list)
    by_weekday_map: dict[str, list[CommuteRecord]] = defaultdict(list)
    by_window_map: dict[str, list[CommuteRecord]] = defaultdict(list)
    by_weather_map: dict[str, list[CommuteRecord]] = defaultdict(list)

    for c in commutes:
        dt = _parse_local_time(c.start_time)
        by_vehicle_map[c.vehicle_name].append(c)
        by_route_map[c.route_label].append(c)
        by_weekday_map[WEEKDAY_ORDER[dt.weekday()]].append(c)
        by_window_map[departure_window(dt)].append(c)
        by_weather_map[c.weather_label or "Unknown"].append(c)

    by_vehicle = sorted(
        (_summarize_group(k, v) for k, v in by_vehicle_map.items()),
        key=lambda g: g.median_duration_min,
    )
    by_route = sorted(
        (_summarize_group(k, v) for k, v in by_route_map.items()),
        key=lambda g: (-g.trip_count, g.median_duration_min),
    )
    by_weekday = [
        _summarize_group(day, by_weekday_map[day])
        for day in WEEKDAY_ORDER
        if day in by_weekday_map
    ]
    by_window = [
        _summarize_group(win, by_window_map[win])
        for win in WINDOW_ORDER
        if win in by_window_map
    ]
    by_weather = sorted(
        (_summarize_group(k, v) for k, v in by_weather_map.items()),
        key=lambda g: g.median_duration_min,
    )

    if commutes:
        durations = [c.duration_min for c in commutes]
        stopped = [c.stopped_min or 0.0 for c in commutes]
        total_dist = round(sum(c.distance_km for c in commutes if c.distance_km is not None), 2)
        avg_dur = round(sum(durations) / len(durations), 2)
        med_dur = round(float(median(durations)), 2)
        avg_stop = round(sum(stopped) / len(stopped), 2)
    else:
        total_dist = 0.0
        avg_dur = med_dur = avg_stop = None

    fuel_grades = compute_fuel_grade_stats(fuel_entries_by_vehicle or {})

    return AnalyticsReport(
        total_commutes=len(commutes),
        total_distance_km=total_dist,
        avg_duration_min=avg_dur,
        median_duration_min=med_dur,
        avg_stopped_min=avg_stop,
        by_vehicle=by_vehicle,
        by_route=by_route,
        by_weekday=by_weekday,
        by_departure_window=by_window,
        by_weather=by_weather,
        by_fuel_grade=fuel_grades,
    )
