from analytics import CommuteRecord, compute_analytics, compute_fuel_grade_stats
from fuel import FuelEntry


def test_empty_analytics_handles_gracefully():
    report = compute_analytics([], {})
    assert report.total_commutes == 0
    assert report.total_distance_km == 0.0
    assert report.avg_duration_min is None
    assert report.median_duration_min is None
    assert report.by_vehicle == []
    assert report.by_fuel_grade == []


def test_commute_groupings_and_outlier_median():
    commutes = [
        # Mon 8:30 AM (Morning Peak), Scooter, Clear
        CommuteRecord(1, 1, "Activa", "Bypass", "2026-12-14T08:30:00", 20.0, 2.0, 10.0, "Clear"),
        # Mon 9:00 AM (Morning Peak), Scooter, Clear
        CommuteRecord(2, 1, "Activa", "Bypass", "2026-12-14T09:00:00", 22.0, 3.0, 10.0, "Clear"),
        # Wed 8:45 AM (Morning Peak), Scooter, Rain (outlier jam: 54 min)
        CommuteRecord(3, 1, "Activa", "Bypass", "2026-12-16T08:45:00", 54.0, 16.0, 10.0, "Rain"),
        # Fri 18:15 (Evening Peak), Car, Clear
        CommuteRecord(4, 2, "Swift", "City", "2026-12-18T18:15:00", 35.0, 8.0, 10.0, "Clear"),
    ]

    report = compute_analytics(commutes)

    assert report.total_commutes == 4
    assert report.total_distance_km == 40.0

    # Vehicle stats: Activa has [20, 22, 54] -> avg 32.0, median 22.0
    activa = next(v for v in report.by_vehicle if v.label == "Activa")
    assert activa.avg_duration_min == 32.0
    assert activa.median_duration_min == 22.0
    assert activa.avg_stopped_min == 7.0

    # Weekdays stay in Mon -> Sun chronological order
    assert [d.label for d in report.by_weekday] == ["Mon", "Wed", "Fri"]

    # Departure windows stay in chronological order
    assert [w.label for w in report.by_departure_window] == [
        "Morning Peak (8-11 AM)",
        "Evening Peak (4-8 PM)",
    ]

    # Weather comparison separates Clear vs Rain
    weather_map = {w.label: w for w in report.by_weather}
    assert weather_map["Clear"].trip_count == 3
    assert weather_map["Rain"].median_duration_min == 54.0


def test_fuel_grade_attributes_mileage_to_burned_tank():
    logs = {
        1: [
            # Fill 1: Full tank XP95 @ Rs 110/L
            FuelEntry(1, "2026-11-01", 1000, 10, 1100, True, False, "XP95"),
            # Fill 2: Switch to Normal Petrol (E20) @ Rs 104/L -> burned 10L of XP95 over 440 km
            FuelEntry(2, "2026-11-15", 1440, 10, 1040, True, False, "Normal Petrol (E20)"),
            # Fill 3: Full E20 @ Rs 104/L -> burned 10L of E20 over 400 km
            FuelEntry(3, "2026-12-01", 1840, 10, 1040, True, False, "Normal Petrol (E20)"),
        ]
    }

    stats = {s.fuel_type: s for s in compute_fuel_grade_stats(logs)}

    # XP95 got 440 km / 10 L = 44.0 km/L at Rs 110/L -> Rs 2.50/km
    assert stats["XP95"].segment_count == 1
    assert stats["XP95"].avg_km_per_l == 44.0
    assert stats["XP95"].avg_cost_per_km == 2.5

    # E20 got 400 km / 10 L = 40.0 km/L at Rs 104/L -> Rs 2.60/km
    assert stats["Normal Petrol (E20)"].segment_count == 1
    assert stats["Normal Petrol (E20)"].avg_km_per_l == 40.0
    assert stats["Normal Petrol (E20)"].avg_cost_per_km == 2.6


def test_fuel_grade_isolates_mixed_partial_tanks():
    logs = {
        1: [
            FuelEntry(1, "2026-11-01", 1000, 10, 1100, True, False, "XP95"),
            FuelEntry(2, "2026-11-10", 1150, 3, 312, False, False, "Normal Petrol (E20)"),
            FuelEntry(3, "2026-11-20", 1400, 7, 728, True, False, "Normal Petrol (E20)"),
        ]
    }

    stats = {s.fuel_type: s for s in compute_fuel_grade_stats(logs)}

    assert stats["Mixed"].segment_count == 1
    assert stats["Mixed"].avg_km_per_l == 40.0
    assert stats["XP95"].avg_km_per_l is None
    assert stats["Normal Petrol (E20)"].avg_km_per_l is None
