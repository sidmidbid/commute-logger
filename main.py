from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator

from analytics import CommuteRecord, compute_analytics
from database import get_db, init_db
from fuel import FuelEntry, compute_fuel_summary
from gps import analyze_gpx, snap_to_roads
from weather import fetch_weather


DEFAULT_FUEL_TYPES = [
    "Normal Petrol (E20)",
    "XP95",
    "XP100",
    "Speed",
    "Speed 97",
    "Speed 100",
    "Power 95",
    "Normal Diesel",
    "XtraGreen Diesel",
    "CNG",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Commute Logger API", lifespan=lifespan)


# --- Schemas ---

class VehicleCreate(BaseModel):
    name: str = Field(..., min_length=1, examples=["Honda Activa"])
    vehicle_type: str = Field(..., min_length=1, examples=["Scooter"])


class VehicleOut(BaseModel):
    id: int
    name: str
    vehicle_type: str
    created_at: str


class CommuteCreate(BaseModel):
    vehicle_id: int
    route_label: str = Field(..., min_length=1, examples=["Home -> Office"])
    start_time: datetime
    end_time: datetime
    stopped_min: float = Field(default=0.0, ge=0)
    start_lat: float = Field(..., ge=-90, le=90)
    start_lng: float = Field(..., ge=-180, le=180)
    end_lat: float = Field(..., ge=-90, le=90)
    end_lng: float = Field(..., ge=-180, le=180)
    distance_km: float | None = Field(default=None, ge=0)
    route_geojson: str | None = None

    @model_validator(mode="after")
    def validate_times(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class CommuteUpdate(BaseModel):
    vehicle_id: int
    route_label: str = Field(..., min_length=1)
    start_time: datetime
    end_time: datetime
    stopped_min: float = Field(default=0.0, ge=0)
    distance_km: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_times(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class CommuteOut(BaseModel):
    id: int
    vehicle_id: int
    vehicle_name: str
    route_label: str
    start_time: str
    end_time: str
    duration_min: float
    stopped_min: float | None = 0.0
    start_lat: float
    start_lng: float
    end_lat: float
    end_lng: float
    distance_km: float | None
    route_geojson: str | None
    temp_c: float | None
    precipitation_mm: float | None
    weather_code: int | None
    weather_label: str | None


class FuelLogCreate(BaseModel):
    vehicle_id: int
    filled_at: datetime
    odometer_km: float = Field(..., gt=0)
    litres: float = Field(..., gt=0)
    total_cost: float = Field(..., gt=0)
    fuel_type: str = Field(default="Normal Petrol (E20)", min_length=1)
    is_full_tank: bool = True
    missed_previous: bool = False
    notes: str | None = None


class FuelLogOut(BaseModel):
    id: int
    vehicle_id: int
    vehicle_name: str
    filled_at: str
    odometer_km: float
    litres: float
    total_cost: float
    price_per_litre: float
    fuel_type: str
    is_full_tank: bool
    missed_previous: bool
    notes: str | None
    distance_km: float | None = None
    km_per_l: float | None = None
    cost_per_km: float | None = None


class MonthlySpendOut(BaseModel):
    month: str
    total_cost: float
    total_litres: float
    fill_count: int


class FuelSummaryOut(BaseModel):
    avg_km_per_l: float | None
    latest_km_per_l: float | None
    cost_per_km: float | None
    total_spend: float
    total_litres: float
    tracked_distance_km: float
    fill_count: int
    monthly_spend: list[MonthlySpendOut]

class GroupStatOut(BaseModel):
    label: str
    trip_count: int
    avg_duration_min: float
    median_duration_min: float
    avg_stopped_min: float
    avg_distance_km: float | None
    avg_speed_kmh: float | None


class FuelGradeStatOut(BaseModel):
    fuel_type: str
    fill_count: int
    segment_count: int
    avg_km_per_l: float | None
    avg_cost_per_km: float | None
    avg_price_per_litre: float | None
    total_spend: float
    total_litres: float


class AnalyticsReportOut(BaseModel):
    total_commutes: int
    total_distance_km: float
    avg_duration_min: float | None
    median_duration_min: float | None
    avg_stopped_min: float | None
    by_vehicle: list[GroupStatOut]
    by_route: list[GroupStatOut]
    by_weekday: list[GroupStatOut]
    by_departure_window: list[GroupStatOut]
    by_weather: list[GroupStatOut]
    by_fuel_grade: list[FuelGradeStatOut]



# --- Helpers ---

def _fetch_commute_row(conn, commute_id: int):
    return conn.execute(
        """
        SELECT c.*, v.name AS vehicle_name
        FROM commutes c
        JOIN vehicles v ON c.vehicle_id = v.id
        WHERE c.id = ?
        """,
        (commute_id,),
    ).fetchone()


def _row_to_fuel_entry(row) -> FuelEntry:
    return FuelEntry(
        id=row["id"],
        filled_at=row["filled_at"],
        odometer_km=row["odometer_km"],
        litres=row["litres"],
        total_cost=row["total_cost"],
        is_full_tank=bool(row["is_full_tank"]),
        missed_previous=bool(row["missed_previous"]),
        fuel_type=row["fuel_type"],
    )


def _format_fuel_row(row, metric) -> dict:
    return {
        "id": row["id"],
        "vehicle_id": row["vehicle_id"],
        "vehicle_name": row["vehicle_name"],
        "filled_at": row["filled_at"],
        "odometer_km": row["odometer_km"],
        "litres": row["litres"],
        "total_cost": row["total_cost"],
        "price_per_litre": round(row["total_cost"] / row["litres"], 2),
        "fuel_type": row["fuel_type"],
        "is_full_tank": bool(row["is_full_tank"]),
        "missed_previous": bool(row["missed_previous"]),
        "notes": row["notes"],
        "distance_km": metric.distance_km if metric else None,
        "km_per_l": metric.km_per_l if metric else None,
        "cost_per_km": metric.cost_per_km if metric else None,
    }


# --- Core & Vehicle Routes ---

@app.get("/")
def serve_home():
    return FileResponse("static/index.html")


@app.get("/health")
def health_check():
    return {"status": "ok", "message": "Commute Logger is running!"}


@app.post("/vehicles", response_model=VehicleOut, status_code=201)
def create_vehicle(vehicle: VehicleCreate):
    with get_db() as conn:
        cursor = conn.execute(
            "INSERT INTO vehicles (name, vehicle_type) VALUES (?, ?)",
            (vehicle.name.strip(), vehicle.vehicle_type.strip()),
        )
        row = conn.execute(
            "SELECT id, name, vehicle_type, created_at FROM vehicles WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return dict(row)


@app.get("/vehicles", response_model=list[VehicleOut])
def list_vehicles():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, name, vehicle_type, created_at FROM vehicles ORDER BY id ASC"
        ).fetchall()
    return [dict(row) for row in rows]


# --- Commute Routes ---

@app.post("/commutes", response_model=CommuteOut, status_code=201)
def create_commute(commute: CommuteCreate):
    with get_db() as conn:
        vehicle = conn.execute(
            "SELECT id FROM vehicles WHERE id = ?", (commute.vehicle_id,)
        ).fetchone()
    if vehicle is None:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    duration_min = round(
        (commute.end_time - commute.start_time).total_seconds() / 60, 2
    )
    weather = fetch_weather(commute.start_lat, commute.start_lng, commute.start_time)

    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO commutes (
                vehicle_id, route_label, start_time, end_time, duration_min, stopped_min,
                start_lat, start_lng, end_lat, end_lng, distance_km, route_geojson,
                temp_c, precipitation_mm, weather_code, weather_label
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                commute.vehicle_id,
                commute.route_label.strip(),
                commute.start_time.isoformat(),
                commute.end_time.isoformat(),
                duration_min,
                commute.stopped_min,
                commute.start_lat,
                commute.start_lng,
                commute.end_lat,
                commute.end_lng,
                commute.distance_km,
                commute.route_geojson,
                weather.temp_c if weather else None,
                weather.precipitation_mm if weather else None,
                weather.weather_code if weather else None,
                weather.weather_label if weather else "Unknown",
            ),
        )
        row = _fetch_commute_row(conn, cursor.lastrowid)

    return dict(row)


@app.post("/commutes/gpx", response_model=CommuteOut, status_code=201)
async def upload_gpx_commute(
    vehicle_id: int = Form(...),
    route_label: str = Form(...),
    file: UploadFile = File(...),
):
    label = route_label.strip()
    if not label:
        raise HTTPException(status_code=422, detail="route_label cannot be empty")

    with get_db() as conn:
        vehicle = conn.execute(
            "SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)
        ).fetchone()
    if vehicle is None:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    content = await file.read()
    try:
        summary = analyze_gpx(content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    snapped_geojson, snapped_km = snap_to_roads(summary.route_geojson)
    route_geojson = snapped_geojson or summary.route_geojson
    distance_km = snapped_km if snapped_km is not None else summary.distance_km

    weather = fetch_weather(summary.start_lat, summary.start_lng, summary.start_time)

    with get_db() as conn:
        cursor = conn.execute(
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
                label,
                summary.start_time.isoformat(),
                summary.end_time.isoformat(),
                summary.duration_min,
                summary.stopped_min,
                summary.start_lat,
                summary.start_lng,
                summary.end_lat,
                summary.end_lng,
                distance_km,
                route_geojson,
                weather.temp_c if weather else None,
                weather.precipitation_mm if weather else None,
                weather.weather_code if weather else None,
                weather.weather_label if weather else "Unknown",
            ),
        )
        row = _fetch_commute_row(conn, cursor.lastrowid)

    return dict(row)


@app.put("/commutes/{commute_id}", response_model=CommuteOut)
def update_commute(commute_id: int, update: CommuteUpdate):
    with get_db() as conn:
        existing = conn.execute(
            "SELECT * FROM commutes WHERE id = ?", (commute_id,)
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Commute not found")

        vehicle = conn.execute(
            "SELECT id FROM vehicles WHERE id = ?", (update.vehicle_id,)
        ).fetchone()
        if vehicle is None:
            raise HTTPException(status_code=404, detail="Vehicle not found")

    duration_min = round(
        (update.end_time - update.start_time).total_seconds() / 60, 2
    )
    new_start_iso = update.start_time.isoformat()

    if new_start_iso != existing["start_time"]:
        weather = fetch_weather(
            existing["start_lat"], existing["start_lng"], update.start_time
        )
        temp_c = weather.temp_c if weather else None
        precip_mm = weather.precipitation_mm if weather else None
        weather_code = weather.weather_code if weather else None
        weather_label = weather.weather_label if weather else "Unknown"
    else:
        temp_c = existing["temp_c"]
        precip_mm = existing["precipitation_mm"]
        weather_code = existing["weather_code"]
        weather_label = existing["weather_label"]

    with get_db() as conn:
        conn.execute(
            """
            UPDATE commutes
            SET vehicle_id = ?, route_label = ?, start_time = ?, end_time = ?,
                duration_min = ?, stopped_min = ?, distance_km = ?,
                temp_c = ?, precipitation_mm = ?, weather_code = ?, weather_label = ?
            WHERE id = ?
            """,
            (
                update.vehicle_id,
                update.route_label.strip(),
                new_start_iso,
                update.end_time.isoformat(),
                duration_min,
                update.stopped_min,
                update.distance_km,
                temp_c,
                precip_mm,
                weather_code,
                weather_label,
                commute_id,
            ),
        )
        row = _fetch_commute_row(conn, commute_id)

    return dict(row)


@app.get("/commutes", response_model=list[CommuteOut])
def list_commutes(vehicle_id: int | None = None):
    query = """
        SELECT c.*, v.name AS vehicle_name
        FROM commutes c
        JOIN vehicles v ON c.vehicle_id = v.id
    """
    params: tuple = ()

    if vehicle_id is not None:
        query += " WHERE c.vehicle_id = ?"
        params = (vehicle_id,)

    query += " ORDER BY c.start_time DESC"

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


@app.delete("/commutes/{commute_id}", status_code=204)
def delete_commute(commute_id: int):
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM commutes WHERE id = ?", (commute_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Commute not found")
    return Response(status_code=204)


# --- Fuel Routes ---

@app.get("/fuel-types", response_model=list[str])
def list_fuel_types():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT DISTINCT fuel_type FROM fuel_logs ORDER BY fuel_type ASC"
        ).fetchall()
    merged = list(DEFAULT_FUEL_TYPES)
    seen = set(merged)
    for row in rows:
        ft = row["fuel_type"]
        if ft and ft not in seen:
            merged.append(ft)
            seen.add(ft)
    return merged


@app.post("/fuel-logs", response_model=FuelLogOut, status_code=201)
def create_fuel_log(log: FuelLogCreate):
    fuel_type = log.fuel_type.strip()
    if not fuel_type:
        raise HTTPException(status_code=422, detail="fuel_type cannot be empty")

    filled_iso = log.filled_at.isoformat()

    with get_db() as conn:
        vehicle = conn.execute(
            "SELECT id FROM vehicles WHERE id = ?", (log.vehicle_id,)
        ).fetchone()
        if vehicle is None:
            raise HTTPException(status_code=404, detail="Vehicle not found")

        # Keep odometer strictly increasing with time for this vehicle
        prev_row = conn.execute(
            """
            SELECT odometer_km FROM fuel_logs
            WHERE vehicle_id = ? AND filled_at <= ?
            ORDER BY filled_at DESC, id DESC LIMIT 1
            """,
            (log.vehicle_id, filled_iso),
        ).fetchone()
        if prev_row is not None and log.odometer_km <= prev_row["odometer_km"]:
            raise HTTPException(
                status_code=422,
                detail=f"Odometer must be higher than previous reading ({prev_row['odometer_km']} km)",
            )

        next_row = conn.execute(
            """
            SELECT odometer_km FROM fuel_logs
            WHERE vehicle_id = ? AND filled_at > ?
            ORDER BY filled_at ASC, id ASC LIMIT 1
            """,
            (log.vehicle_id, filled_iso),
        ).fetchone()
        if next_row is not None and log.odometer_km >= next_row["odometer_km"]:
            raise HTTPException(
                status_code=422,
                detail=f"Odometer must be lower than later reading ({next_row['odometer_km']} km)",
            )

        cursor = conn.execute(
            """
            INSERT INTO fuel_logs (
                vehicle_id, filled_at, odometer_km, litres, total_cost,
                fuel_type, is_full_tank, missed_previous, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                log.vehicle_id,
                filled_iso,
                log.odometer_km,
                log.litres,
                log.total_cost,
                fuel_type,
                int(log.is_full_tank),
                int(log.missed_previous),
                log.notes.strip() if log.notes and log.notes.strip() else None,
            ),
        )
        new_id = cursor.lastrowid

        vehicle_rows = conn.execute(
            """
            SELECT f.*, v.name AS vehicle_name
            FROM fuel_logs f
            JOIN vehicles v ON f.vehicle_id = v.id
            WHERE f.vehicle_id = ?
            """,
            (log.vehicle_id,),
        ).fetchall()

    summary = compute_fuel_summary([_row_to_fuel_entry(r) for r in vehicle_rows])
    new_row = next(r for r in vehicle_rows if r["id"] == new_id)
    return _format_fuel_row(new_row, summary.per_log_metrics.get(new_id))


@app.get("/fuel-logs", response_model=list[FuelLogOut])
def list_fuel_logs(vehicle_id: int | None = None):
    query = """
        SELECT f.*, v.name AS vehicle_name
        FROM fuel_logs f
        JOIN vehicles v ON f.vehicle_id = v.id
    """
    params: tuple = ()
    if vehicle_id is not None:
        query += " WHERE f.vehicle_id = ?"
        params = (vehicle_id,)
    query += " ORDER BY f.filled_at DESC, f.id DESC"

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()

    # Compute mileage metrics per vehicle so odometers never mix
    by_vehicle: dict[int, list[FuelEntry]] = defaultdict(list)
    for row in rows:
        by_vehicle[row["vehicle_id"]].append(_row_to_fuel_entry(row))

    metrics_by_id = {}
    for entries in by_vehicle.values():
        metrics_by_id.update(compute_fuel_summary(entries).per_log_metrics)

    return [_format_fuel_row(row, metrics_by_id.get(row["id"])) for row in rows]


@app.get("/vehicles/{vehicle_id}/fuel-summary", response_model=FuelSummaryOut)
def get_fuel_summary(vehicle_id: int):
    with get_db() as conn:
        vehicle = conn.execute(
            "SELECT id FROM vehicles WHERE id = ?", (vehicle_id,)
        ).fetchone()
        if vehicle is None:
            raise HTTPException(status_code=404, detail="Vehicle not found")

        rows = conn.execute(
            "SELECT * FROM fuel_logs WHERE vehicle_id = ?", (vehicle_id,)
        ).fetchall()

    summary = compute_fuel_summary([_row_to_fuel_entry(r) for r in rows])
    return {
        "avg_km_per_l": summary.avg_km_per_l,
        "latest_km_per_l": summary.latest_km_per_l,
        "cost_per_km": summary.cost_per_km,
        "total_spend": summary.total_spend,
        "total_litres": summary.total_litres,
        "tracked_distance_km": summary.tracked_distance_km,
        "fill_count": summary.fill_count,
        "monthly_spend": [
            {
                "month": m.month,
                "total_cost": m.total_cost,
                "total_litres": m.total_litres,
                "fill_count": m.fill_count,
            }
            for m in summary.monthly_spend
        ],
    }


@app.delete("/fuel-logs/{log_id}", status_code=204)
def delete_fuel_log(log_id: int):
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM fuel_logs WHERE id = ?", (log_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Fuel log not found")
    return Response(status_code=204)

# --- Analytics Route ---

@app.get("/analytics", response_model=AnalyticsReportOut)
def get_analytics(vehicle_id: int | None = None):
    commute_query = """
        SELECT c.*, v.name AS vehicle_name
        FROM commutes c
        JOIN vehicles v ON c.vehicle_id = v.id
    """
    fuel_query = "SELECT * FROM fuel_logs"
    params: tuple = ()

    if vehicle_id is not None:
        commute_query += " WHERE c.vehicle_id = ?"
        fuel_query += " WHERE vehicle_id = ?"
        params = (vehicle_id,)

    with get_db() as conn:
        commute_rows = conn.execute(commute_query, params).fetchall()
        fuel_rows = conn.execute(fuel_query, params).fetchall()

    commutes = [
        CommuteRecord(
            id=r["id"],
            vehicle_id=r["vehicle_id"],
            vehicle_name=r["vehicle_name"],
            route_label=r["route_label"],
            start_time=r["start_time"],
            duration_min=r["duration_min"],
            stopped_min=r["stopped_min"],
            distance_km=r["distance_km"],
            weather_label=r["weather_label"],
            precipitation_mm=r["precipitation_mm"],
        )
        for r in commute_rows
    ]

    fuel_by_vehicle: dict[int, list[FuelEntry]] = defaultdict(list)
    for r in fuel_rows:
        fuel_by_vehicle[r["vehicle_id"]].append(_row_to_fuel_entry(r))

    report = compute_analytics(commutes, fuel_by_vehicle)
    return asdict(report)
