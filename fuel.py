from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass


@dataclass
class FuelEntry:
    id: int
    filled_at: str          # ISO date/datetime string, e.g. "2026-12-13" or "2026-12-13T09:00"
    odometer_km: float
    litres: float
    total_cost: float
    is_full_tank: bool = True
    missed_previous: bool = False
    fuel_type: str = "Normal Petrol (E20)"


@dataclass
class SegmentMetric:
    distance_km: float | None = None
    km_per_l: float | None = None
    cost_per_km: float | None = None


@dataclass
class MonthlySpend:
    month: str              # "YYYY-MM"
    total_cost: float
    total_litres: float
    fill_count: int


@dataclass
class FuelSummary:
    avg_km_per_l: float | None
    latest_km_per_l: float | None
    cost_per_km: float | None
    total_spend: float
    total_litres: float
    tracked_distance_km: float
    fill_count: int
    monthly_spend: list[MonthlySpend]
    per_log_metrics: dict[int, SegmentMetric]


def compute_fuel_summary(entries: list[FuelEntry]) -> FuelSummary:
    """Compute accurate mileage (km/L), cost/km, and monthly spend for one vehicle."""
    ordered = sorted(entries, key=lambda e: (e.odometer_km, e.filled_at, e.id))

    total_spend = 0.0
    total_litres = 0.0
    tracked_distance_km = 0.0
    tracked_litres = 0.0
    tracked_cost = 0.0
    latest_km_per_l: float | None = None

    # Open-segment state for rolling up partial fill-ups into the next full tank
    last_full_odo: float | None = None
    pending_litres = 0.0
    pending_cost = 0.0

    monthly_buckets: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"cost": 0.0, "litres": 0.0, "count": 0}
    )
    per_log_metrics: dict[int, SegmentMetric] = {}

    for entry in ordered:
        total_spend += entry.total_cost
        total_litres += entry.litres

        month_key = entry.filled_at[:7]
        bucket = monthly_buckets[month_key]
        bucket["cost"] += entry.total_cost
        bucket["litres"] += entry.litres
        bucket["count"] += 1

        per_log_metrics[entry.id] = SegmentMetric()

        # A missed fill-up breaks the odometer-to-litres chain
        if entry.missed_previous:
            pending_litres = 0.0
            pending_cost = 0.0
            last_full_odo = entry.odometer_km if entry.is_full_tank else None
            continue

        # Need a full tank baseline before we can measure fuel consumed
        if last_full_odo is None:
            if entry.is_full_tank:
                last_full_odo = entry.odometer_km
            continue

        # Partial fill-up: accumulate fuel and cost until the next full tank
        if not entry.is_full_tank:
            pending_litres += entry.litres
            pending_cost += entry.total_cost
            continue

        # Full tank closes the segment
        dist_km = entry.odometer_km - last_full_odo
        seg_litres = pending_litres + entry.litres
        seg_cost = pending_cost + entry.total_cost

        if dist_km > 0 and seg_litres > 0:
            km_per_l = round(dist_km / seg_litres, 2)
            cost_per_km = round(seg_cost / dist_km, 2)
            per_log_metrics[entry.id] = SegmentMetric(
                distance_km=round(dist_km, 2),
                km_per_l=km_per_l,
                cost_per_km=cost_per_km,
            )
            tracked_distance_km += dist_km
            tracked_litres += seg_litres
            tracked_cost += seg_cost
            latest_km_per_l = km_per_l

        last_full_odo = entry.odometer_km
        pending_litres = 0.0
        pending_cost = 0.0

    avg_km_per_l = (
        round(tracked_distance_km / tracked_litres, 2)
        if tracked_distance_km > 0 and tracked_litres > 0
        else None
    )
    avg_cost_per_km = (
        round(tracked_cost / tracked_distance_km, 2)
        if tracked_distance_km > 0
        else None
    )

    monthly_spend = [
        MonthlySpend(
            month=month,
            total_cost=round(float(data["cost"]), 2),
            total_litres=round(float(data["litres"]), 2),
            fill_count=int(data["count"]),
        )
        for month, data in sorted(monthly_buckets.items(), reverse=True)
    ]

    return FuelSummary(
        avg_km_per_l=avg_km_per_l,
        latest_km_per_l=latest_km_per_l,
        cost_per_km=avg_cost_per_km,
        total_spend=round(total_spend, 2),
        total_litres=round(total_litres, 2),
        tracked_distance_km=round(tracked_distance_km, 2),
        fill_count=len(ordered),
        monthly_spend=monthly_spend,
        per_log_metrics=per_log_metrics,
    )