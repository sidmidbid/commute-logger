# Commute & Fuel Logger

A mobile-friendly full-stack web application for logging daily commutes across multiple vehicles, processing real GPS tracks with road-snapping and stopped-time detection, tagging trips with weather data, and tracking fuel efficiency across fuel grades.

## Key Features

### Commute & Route Tracking
- **Multi-vehicle management:** Track commutes and fuel logs separately per vehicle.
- **Interactive map & road routing:** Drop Start/End pins on OpenStreetMap (Leaflet.js) to generate road-snapped routes and distances via OSRM, and tap any past commute to replay its route.
- **Manual commute editing:** Update past trip times, labels, distances, stopped time, or assigned vehicles—automatically refreshing weather only when the start time changes.
- **Automatic weather enrichment:** Fetches hourly temperature, rainfall, and WMO weather codes from Open-Meteo, automatically switching between forecast and historical archive endpoints and handling both local and UTC timestamps.

### GPS / GPX Track Processing
- **GPX file import:** Upload `.gpx` recordings from mobile GPS apps to extract start/end times, duration, distance, and route geometry.
- **Geospatial filtering:** Computes spherical distance via the Haversine formula, discards GPS teleport spikes (`> 200 km/h`), detects stopped/traffic time (`< 3 km/h` for `>= 10s`) without accumulating GPS drift distance, and compresses polylines with Ramer-Douglas-Peucker.
- **Road snapping:** Snaps GPS tracks onto the road network via OSRM Map Matching (with OSRM routing and raw-track offline fallbacks).

### Fuel & Mileage Ledger
- **Accurate partial-tank math:** Rolls consecutive partial top-ups into the next full tank using an open-segment accumulator to avoid distorted mileage readings, with a chain-reset flag for missed fill-ups.
- **Efficiency & spend metrics:** Computes weighted average `km/L`, latest tank mileage, `₹/km`, live unit price (`₹/L`), and monthly fuel spend per vehicle.
- **Fuel grade tracking:** Pre-loaded with common Indian fuel grades (Normal Petrol E20, XP95, XP100, Speed, Speed 97/100, Power 95, Diesel, CNG) plus custom user-added grades remembered across sessions.
- **Chronological odometer validation:** Prevents out-of-order or decreasing odometer entries per vehicle.

## Tech Stack
- **Backend:** Python, FastAPI, Uvicorn, Pydantic, SQLite, HTTPX
- **Frontend:** HTML, CSS, Vanilla JavaScript, Leaflet.js
- **External APIs:** OpenStreetMap, OSRM (Routing & Map Matching), Open-Meteo
- **Testing:** pytest (13 unit tests covering weather parsing, GPS math, and fuel ledger edge cases)

## Project Structure

```text
commute-logger/
├── main.py             # FastAPI app, Pydantic schemas, and REST endpoints
├── database.py         # SQLite connection manager, schema, and lightweight migrations
├── weather.py          # Open-Meteo client and WMO weather-code mapping
├── gps.py              # GPX parser, Haversine math, stopped-time detection, RDP, OSRM snapping
├── fuel.py             # Stateful fuel ledger engine (partial tanks, chain resets, monthly totals)
├── static/
│   └── index.html      # Mobile-first tabbed UI (Commutes & Fuel)
├── test_weather.py     # Weather parsing & code-mapping unit tests
├── test_gps.py         # Haversine, RDP simplification, and GPX analysis tests
├── test_fuel.py        # Full/partial tank, missed fill-up, and monthly spend tests
└── requirements.txt

## Run Locally

```bash
# 1. Clone the repository
git clone [https://github.com/](https://github.com/)sidmidbid/commute-logger.git
cd commute-logger

# 2. Create and activate a virtual environment
python -m venv venv
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# macOS / Linux:
# source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Start the server
uvicorn main:app --reload