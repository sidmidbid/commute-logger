from contextlib import contextmanager
from pathlib import Path
import sqlite3

DB_PATH = Path("commute_logger.db")


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS vehicles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                vehicle_type TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS commutes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id INTEGER NOT NULL,
                route_label TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                duration_min REAL NOT NULL,
                stopped_min REAL DEFAULT 0,
                start_lat REAL NOT NULL,
                start_lng REAL NOT NULL,
                end_lat REAL NOT NULL,
                end_lng REAL NOT NULL,
                distance_km REAL,
                route_geojson TEXT,
                temp_c REAL,
                precipitation_mm REAL,
                weather_code INTEGER,
                weather_label TEXT,
                FOREIGN KEY (vehicle_id) REFERENCES vehicles(id)
            )
            """
        )

        # Lightweight migration for existing databases created in V1
        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(commutes)").fetchall()
        }
        if "stopped_min" not in existing_cols:
            conn.execute("ALTER TABLE commutes ADD COLUMN stopped_min REAL DEFAULT 0")