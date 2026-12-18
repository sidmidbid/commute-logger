"""Populate realistic demo commutes and fuel logs for testing analytics and ML."""
from datetime import datetime, timedelta
import random
import sys

from database import get_db, init_db

ROUTES = [
    ("Home -> Office (Bypass)", 11.4, 21.0),
    ("Home -> Office (City Road)", 9.2, 24.5),
    ("Office -> Home (Bypass)", 11.4, 23.0),
]

WEATHER_OPTIONS = [
    ("Clear", 0, 29.0, 0.0, 0.0),
    ("Cloudy", 3, 27.5, 0.0, 1.5),
    ("Rain", 61, 25.0, 4.2, 7.5),
    ("Heavy Rain", 65, 24.0, 11.5, 13.0),
]


def seed(reset: bool = False) -> None:
    init_db()
    rng = random.Random(42)

    with get_db() as conn:
        if reset:
            conn.execute("DELETE FROM commutes")
            conn.execute("DELETE FROM fuel_logs")
            conn.execute("DELETE FROM vehicles")

        existing = {
            row["name"]: row["id"]
            for row in conn.execute("SELECT id, name FROM vehicles").fetchall()
        }

        def ensure_vehicle(name: str, vtype: str) -> int:
            if name in existing:
                return existing[name]
            cur = conn.execute(
                "INSERT INTO vehicles (name, vehicle_type) VALUES (?, ?)",
                (name, vtype),
            )
            return cur.lastrowid

        scooter_id = ensure_vehicle("Honda Activa 6G (Demo)", "Scooter")
        car_id = ensure_vehicle("Maruti Swift (Demo)", "Car")

        # Generate 36 realistic commutes over the last 30 days
        base_day = datetime.now().replace(minute=0, second=0, microsecond=0)
        commute_count = 0

        for days_ago in range(30, 0, -1):
            day = base_day - timedelta(days=days_ago)
            is_weekend = day.weekday() >= 5

            # Morning and evening commutes on weekdays; occasional midday rides on weekends
            slots = [(12, 15)] if is_weekend else [(8, 25), (17, 45)]
            for hour, minute in slots:
                if is_weekend and rng.random() > 0.5:
                    continue

                use_car = rng.random() < 0.35
                vehicle_id = car_id if use_car else scooter_id
                route_label, base_dist, base_min = (
                    ROUTES[2] if hour >= 16 else rng.choice(ROUTES[:2])
                )
                weather_label, wcode, temp_c, precip, weather_delay = rng.choices(
                    WEATHER_OPTIONS, weights=[50, 25, 18, 7], k=1
                )[0]

                peak_delay = 5.5 if (not is_weekend and hour in (8, 17)) else -3.0
                vehicle_delay = 4.0 if use_car else 0.0
                noise = rng.uniform(-2.5, 3.0)

                duration_min = round(
                    max(12.0, base_min + peak_delay + vehicle_delay + weather_delay + noise),
                    1,
                )
                stopped_min = round(
                    max(0.5, duration_min * (0.28 if weather_delay > 0 else 0.16) + rng.uniform(-1, 2)),
                    1,
                )
                start_dt = day.replace(hour=hour, minute=minute) + timedelta(minutes=rng.randint(-15, 25))
                end_dt = start_dt + timedelta(minutes=duration_min)

                conn.execute(
                    """
                    INSERT INTO commutes (
                        vehicle_id, route_label, start_time, end_time, duration_min, stopped_min,
                        start_lat, start_lng, end_lat, end_lng, distance_km, route_geojson,
                        temp_c, precipitation_mm, weather_code, weather_label
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        vehicle_id,
                        route_label,
                        start_dt.isoformat(),
                        end_dt.isoformat(),
                        duration_min,
                        stopped_min,
                        8.5241,
                        76.9366,
                        8.5580,
                        76.8815,
                        round(base_dist + rng.uniform(-0.3, 0.4), 2),
                        None,
                        round(temp_c + rng.uniform(-1.5, 1.5), 1),
                        precip,
                        wcode,
                        weather_label,
                    ),
                )
                commute_count += 1

        # Seed realistic Indian petrol fill-ups (comparing Normal E20 vs XP95)
        scooter_fills = [
            (28, 12000.0, 4.5, 481.5, "Normal Petrol (E20)", 1),
            (21, 12198.0, 4.5, 481.5, "Normal Petrol (E20)", 1),
            (14, 12396.0, 4.5, 513.0, "XP95", 1),
            (7, 12612.0, 4.5, 513.0, "XP95", 1),
            (2, 12826.0, 4.5, 481.5, "Normal Petrol (E20)", 1),
        ]
        car_fills = [
            (27, 45000.0, 28.0, 2996.0, "Normal Petrol (E20)", 1),
            (16, 45420.0, 28.0, 3192.0, "XP95", 1),
            (4, 45882.0, 28.0, 3192.0, "XP95", 1),
        ]

        fuel_count = 0
        for vid, fills in [(scooter_id, scooter_fills), (car_id, car_fills)]:
            for days_ago, odo, litres, cost, ftype, full in fills:
                filled_dt = (base_day - timedelta(days=days_ago)).replace(hour=9, minute=15)
                conn.execute(
                    """
                    INSERT INTO fuel_logs (
                        vehicle_id, filled_at, odometer_km, litres, total_cost,
                        fuel_type, is_full_tank, missed_previous, notes
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'Demo seed entry')
                    """,
                    (vid, filled_dt.isoformat(), odo, litres, cost, ftype, full),
                )
                fuel_count += 1

    print(f"Seeded {commute_count} commutes and {fuel_count} fuel logs.")


if __name__ == "__main__":
    seed(reset="--reset" in sys.argv)
