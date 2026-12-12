from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel, Field

from database import get_db, init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Commute Logger API", lifespan=lifespan)


class VehicleCreate(BaseModel):
    name: str = Field(..., min_length=1, examples=["Honda Activa"])
    vehicle_type: str = Field(..., min_length=1, examples=["Scooter"])


class VehicleOut(BaseModel):
    id: int
    name: str
    vehicle_type: str
    created_at: str


@app.get("/")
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