from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import math
import xml.etree.ElementTree as ET
import httpx

EARTH_RADIUS_M = 6_371_000.0
STOPPED_SPEED_KMH = 3.0      # Below 3 km/h counts as stopped / crawling in traffic
MIN_STOP_SECONDS = 10.0      # Ignore tiny blips shorter than 10 seconds
MAX_REALISTIC_KMH = 200.0    # Filter out GPS teleport spikes


@dataclass
class TrackPoint:
    lat: float
    lng: float
    time: datetime


@dataclass
class GpxSummary:
    start_time: datetime
    end_time: datetime
    duration_min: float
    stopped_min: float
    distance_km: float
    start_lat: float
    start_lng: float
    end_lat: float
    end_lng: float
    route_geojson: str
    raw_point_count: int
    simplified_point_count: int


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calculate distance in meters between two GPS coordinates on Earth."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _perpendicular_distance(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> float:
    if start == end:
        return math.hypot(point[0] - start[0], point[1] - start[1])

    dx = end[0] - start[0]
    dy = end[1] - start[1]
    numerator = abs(dy * point[0] - dx * point[1] + end[0] * start[1] - end[1] * start[0])
    return numerator / math.hypot(dx, dy)


def simplify_points(
    coords: list[tuple[float, float]], epsilon: float = 0.00005
) -> list[tuple[float, float]]:
    """Compress a GPS polyline using the Ramer-Douglas-Peucker algorithm."""
    if len(coords) <= 2:
        return coords

    start, end = coords[0], coords[-1]
    max_dist = -1.0
    max_idx = 0

    for i in range(1, len(coords) - 1):
        dist = _perpendicular_distance(coords[i], start, end)
        if dist > max_dist:
            max_dist = dist
            max_idx = i

    if max_dist > epsilon:
        left = simplify_points(coords[: max_idx + 1], epsilon)
        right = simplify_points(coords[max_idx:], epsilon)
        return left[:-1] + right

    return [start, end]


def _local_tag(tag: str) -> str:
    """Strip XML namespace prefix, e.g. '{http://...}trkpt' -> 'trkpt'."""
    return tag.split("}", 1)[-1]


def parse_gpx_points(gpx_content: bytes | str) -> list[TrackPoint]:
    """Extract timestamped GPS track points from a GPX XML document."""
    try:
        root = ET.fromstring(gpx_content)
    except ET.ParseError as exc:
        raise ValueError("Invalid GPX XML file") from exc

    points: list[TrackPoint] = []
    for elem in root.iter():
        if _local_tag(elem.tag) != "trkpt":
            continue

        lat_str = elem.attrib.get("lat")
        lng_str = elem.attrib.get("lon")
        if lat_str is None or lng_str is None:
            continue

        time_elem = next(
            (child for child in elem if _local_tag(child.tag) == "time"), None
        )
        if time_elem is None or not time_elem.text:
            continue

        ts = datetime.fromisoformat(time_elem.text.strip().replace("Z", "+00:00"))
        points.append(TrackPoint(lat=float(lat_str), lng=float(lng_str), time=ts))

    points.sort(key=lambda p: p.time)
    if len(points) < 2:
        raise ValueError("GPX file must contain at least 2 timestamped track points")
    return points


def analyze_gpx(gpx_content: bytes | str) -> GpxSummary:
    """Compute distance, duration, stopped time, and simplified GeoJSON from a GPX track."""
    points = parse_gpx_points(gpx_content)

    total_distance_m = 0.0
    stopped_sec = 0.0
    current_stop_sec = 0.0
    clean_coords: list[tuple[float, float]] = [(points[0].lng, points[0].lat)]

    for prev, curr in zip(points, points[1:]):
        dt_sec = (curr.time - prev.time).total_seconds()
        if dt_sec <= 0:
            continue

        dist_m = haversine_m(prev.lat, prev.lng, curr.lat, curr.lng)
        speed_kmh = (dist_m / dt_sec) * 3.6

        # Drop unrealistic GPS teleport spikes
        if speed_kmh > MAX_REALISTIC_KMH:
            continue

        clean_coords.append((curr.lng, curr.lat))

        if speed_kmh < STOPPED_SPEED_KMH:
            # While stopped, ignore tiny GPS drift meters so distance stays accurate
            current_stop_sec += dt_sec
        else:
            if current_stop_sec >= MIN_STOP_SECONDS:
                stopped_sec += current_stop_sec
            current_stop_sec = 0.0
            total_distance_m += dist_m

    if current_stop_sec >= MIN_STOP_SECONDS:
        stopped_sec += current_stop_sec

    simplified = simplify_points(clean_coords)
    geojson = json.dumps(
        {"type": "LineString", "coordinates": [[lng, lat] for lng, lat in simplified]}
    )

    start_pt, end_pt = points[0], points[-1]
    duration_min = round((end_pt.time - start_pt.time).total_seconds() / 60, 2)

    return GpxSummary(
        start_time=start_pt.time,
        end_time=end_pt.time,
        duration_min=duration_min,
        stopped_min=round(stopped_sec / 60, 2),
        distance_km=round(total_distance_m / 1000, 2),
        start_lat=start_pt.lat,
        start_lng=start_pt.lng,
        end_lat=end_pt.lat,
        end_lng=end_pt.lng,
        route_geojson=geojson,
        raw_point_count=len(points),
        simplified_point_count=len(simplified),
    )

OSRM_MATCH_URL = "https://router.project-osrm.org/match/v1/driving"
OSRM_ROUTE_URL = "https://router.project-osrm.org/route/v1/driving"


def _downsample_coords(
    coords: list[list[float]], max_points: int = 50, min_gap_m: float = 20.0
) -> list[list[float]]:
    """Drop tiny stopped-jitter duplicates and cap point count for OSRM URL limits."""
    if len(coords) <= 2:
        return coords

    filtered = [coords[0]]
    for pt in coords[1:-1]:
        prev = filtered[-1]
        if haversine_m(prev[1], prev[0], pt[1], pt[0]) >= min_gap_m:
            filtered.append(pt)
    filtered.append(coords[-1])

    if len(filtered) <= max_points:
        return filtered

    # Pick evenly spaced indices while always keeping start and end
    step = (len(filtered) - 1) / (max_points - 1)
    indices = [round(i * step) for i in range(max_points)]
    return [filtered[i] for i in indices]


def snap_to_roads(route_geojson: str) -> tuple[str, float | None]:
    """Snap a GPS LineString onto actual roads via OSRM map-matching."""
    try:
        coords = json.loads(route_geojson).get("coordinates", [])
    except (ValueError, AttributeError):
        return route_geojson, None

    sampled = _downsample_coords(coords)
    if len(sampled) < 2:
        return route_geojson, None

    coords_str = ";".join(f"{lng:.6f},{lat:.6f}" for lng, lat in sampled)

    # 1. Try OSRM Map Matching (best for real GPS tracks)
    try:
        match_res = httpx.get(
            f"{OSRM_MATCH_URL}/{coords_str}",
            params={
                "overview": "full",
                "geometries": "geojson",
                "gaps": "ignore",
                "tidy": "true",
                "radiuses": ";".join(["50"] * len(sampled)),
            },
            timeout=5.0,
        )
        if match_res.status_code == 200:
            data = match_res.json()
            matchings = data.get("matchings", [])
            if data.get("code") == "Ok" and matchings:
                stitched: list[list[float]] = []
                total_m = 0.0
                for seg in matchings:
                    stitched.extend(seg["geometry"]["coordinates"])
                    total_m += seg.get("distance", 0.0)
                if len(stitched) >= 2:
                    snapped = json.dumps({"type": "LineString", "coordinates": stitched})
                    return snapped, round(total_m / 1000, 2)
    except (httpx.HTTPError, ValueError, KeyError):
        pass

    # 2. Fallback to OSRM Route (handles very sparse 2-4 point test GPX files)
    try:
        route_res = httpx.get(
            f"{OSRM_ROUTE_URL}/{coords_str}",
            params={"overview": "full", "geometries": "geojson"},
            timeout=5.0,
        )
        if route_res.status_code == 200:
            data = route_res.json()
            routes = data.get("routes", [])
            if data.get("code") == "Ok" and routes:
                snapped = json.dumps(routes[0]["geometry"])
                return snapped, round(routes[0]["distance"] / 1000, 2)
    except (httpx.HTTPError, ValueError, KeyError):
        pass

    # 3. Offline fallback: keep the original GPS track
    return route_geojson, None