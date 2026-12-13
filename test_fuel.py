from fuel import FuelEntry, compute_fuel_summary


def test_full_to_full_mileage():
    logs = [
        FuelEntry(id=1, filled_at="2026-12-01", odometer_km=1000, litres=10, total_cost=1000, is_full_tank=True),
        FuelEntry(id=2, filled_at="2026-12-10", odometer_km=1400, litres=10, total_cost=1040, is_full_tank=True),
    ]
    summary = compute_fuel_summary(logs)

    assert summary.avg_km_per_l == 40.0
    assert summary.latest_km_per_l == 40.0
    assert summary.cost_per_km == 2.6
    assert summary.total_spend == 2040.0
    assert summary.tracked_distance_km == 400.0
    assert summary.per_log_metrics[1].km_per_l is None
    assert summary.per_log_metrics[2].km_per_l == 40.0


def test_partial_fillups_roll_into_next_full_tank():
    logs = [
        FuelEntry(id=1, filled_at="2026-11-01", odometer_km=1000, litres=8, total_cost=800, is_full_tank=True),
        FuelEntry(id=2, filled_at="2026-11-10", odometer_km=1150, litres=3, total_cost=300, is_full_tank=False),
        FuelEntry(id=3, filled_at="2026-11-20", odometer_km=1400, litres=7, total_cost=700, is_full_tank=True),
    ]
    summary = compute_fuel_summary(logs)

    # 400 km / (3 + 7) L = 40.0 km/L; (300 + 700) / 400 km = 2.50/km
    assert summary.avg_km_per_l == 40.0
    assert summary.cost_per_km == 2.5
    assert summary.per_log_metrics[2].km_per_l is None
    assert summary.per_log_metrics[3].km_per_l == 40.0
    assert summary.per_log_metrics[3].distance_km == 400.0


def test_missed_previous_resets_chain():
    logs = [
        FuelEntry(id=1, filled_at="2026-11-01", odometer_km=1000, litres=10, total_cost=1000, is_full_tank=True),
        FuelEntry(id=2, filled_at="2026-11-08", odometer_km=1200, litres=4, total_cost=400, is_full_tank=False),
        FuelEntry(id=3, filled_at="2026-11-25", odometer_km=1800, litres=9, total_cost=900, is_full_tank=True, missed_previous=True),
        FuelEntry(id=4, filled_at="2026-12-05", odometer_km=2000, litres=5, total_cost=500, is_full_tank=True),
    ]
    summary = compute_fuel_summary(logs)

    # Only the 1800 -> 2000 km segment is valid (200 km / 5 L = 40.0 km/L)
    assert summary.tracked_distance_km == 200.0
    assert summary.avg_km_per_l == 40.0
    assert summary.cost_per_km == 2.5
    assert summary.per_log_metrics[3].km_per_l is None
    assert summary.per_log_metrics[4].km_per_l == 40.0


def test_monthly_spend_groups_newest_first():
    logs = [
        FuelEntry(id=1, filled_at="2026-11-05", odometer_km=1000, litres=5, total_cost=500),
        FuelEntry(id=2, filled_at="2026-11-22", odometer_km=1200, litres=6, total_cost=600),
        FuelEntry(id=3, filled_at="2026-12-03", odometer_km=1450, litres=7.5, total_cost=750),
    ]
    summary = compute_fuel_summary(logs)

    assert len(summary.monthly_spend) == 2
    assert summary.monthly_spend[0].month == "2026-12"
    assert summary.monthly_spend[0].total_cost == 750.0
    assert summary.monthly_spend[0].fill_count == 1
    assert summary.monthly_spend[1].month == "2026-11"
    assert summary.monthly_spend[1].total_cost == 1100.0
    assert summary.monthly_spend[1].fill_count == 2


def test_empty_and_single_log_handle_gracefully():
    empty = compute_fuel_summary([])
    assert empty.avg_km_per_l is None
    assert empty.total_spend == 0.0
    assert empty.monthly_spend == []

    single = compute_fuel_summary(
        [FuelEntry(id=1, filled_at="2026-12-13", odometer_km=500, litres=5, total_cost=500)]
    )
    assert single.avg_km_per_l is None
    assert single.total_spend == 500.0
    assert single.fill_count == 1