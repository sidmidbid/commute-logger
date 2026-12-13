# Commute Logger

A mobile-friendly web app for logging daily commutes across multiple vehicles, plotting road-snapped routes on an interactive map, and automatically tagging each trip with weather conditions.

## Features (V1)
- **Multi-vehicle management:** Add vehicles and filter commute history by vehicle.
- **Interactive map & routing:** Drop Start/End pins on OpenStreetMap (Leaflet.js) to automatically generate road-snapped routes and distances via OSRM, with route replay from history.
- **Automatic weather enrichment:** Fetches temperature, rainfall, and WMO weather conditions from Open-Meteo (automatically switching between current and historical archive endpoints based on trip date).
- **SQLite persistence & validation:** Relational schema with foreign-key enforcement and Pydantic request validation.

## Tech Stack
- **Backend:** Python, FastAPI, Uvicorn, SQLite, HTTPX
- **Frontend:** HTML, CSS, JavaScript, Leaflet.js
- **External APIs:** OpenStreetMap, OSRM, Open-Meteo
- **Testing:** pytest

## Roadmap

[ ] Manual commute editing and GPX/GPS track import with stopped-time detection
[ ] Fuel & odometer logger (full/partial fill-ups, km/L, cost per km, monthly spend)
[ ] Analytics comparing commute times by vehicle, route, weekday, departure window, and weather
[ ] Commute-time prediction model benchmarked against a simple median baseline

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