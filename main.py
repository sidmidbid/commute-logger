from contextlib import asynccontextmanager
from datetime import datetime
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator

from database import get_db, init_db
from gps import analyze_gpx, snap_to_roads
from weather import fetch_weather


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


# --- Routes ---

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

    # Only re-fetch weather if the user actually changed the start time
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