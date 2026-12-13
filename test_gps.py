import pytest
from gps import analyze_gpx, haversine_m, simplify_points

SAMPLE_GPX = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">
  <trk>
    <name>Morning Commute</name>
    <trkseg>
      <trkpt lat="12.9716" lon="77.5946"><time>2026-12-13T08:00:00Z</time></trkpt>
      <trkpt lat="12.9761" lon="77.5946"><time>2026-12-13T08:01:00Z</time></trkpt>
      <trkpt lat="12.97611" lon="77.59461"><time>2026-12-13T08:01:20Z</time></trkpt>
      <trkpt lat="12.97610" lon="77.59460"><time>2026-12-13T08:02:00Z</time></trkpt>
      <trkpt lat="12.9806" lon="77.5946"><time>2026-12-13T08:03:00Z</time></trkpt>
    </trkseg>
  </trk>
</gpx>
"""


def test_haversine_one_degree_latitude():
    # 1 degree of latitude is ~111.19 km anywhere on Earth
    dist_km = haversine_m(12.0, 77.0, 13.0, 77.0) / 1000
    assert 111.0 < dist_km < 111.4


def test_simplify_points_keeps_corners_and_drops_straight_noise():
    straight = [(0.0, 0.0), (0.0, 0.5), (0.0, 1.0)]
    assert simplify_points(straight, epsilon=0.001) == [(0.0, 0.0), (0.0, 1.0)]

    l_shape = [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0)]
    assert simplify_points(l_shape, epsilon=0.001) == l_shape


def test_analyze_gpx_calculates_duration_stopped_time_and_distance():
    summary = analyze_gpx(SAMPLE_GPX)

    assert summary.duration_min == 3.0
    assert summary.stopped_min == 1.0
    assert 0.95 < summary.distance_km < 1.05
    assert summary.raw_point_count == 5
    assert summary.simplified_point_count < summary.raw_point_count


def test_analyze_gpx_rejects_too_few_points():
    bad_gpx = """<gpx><trk><trkseg>
      <trkpt lat="12.97" lon="77.59"><time>2026-12-13T08:00:00Z</time></trkpt>
    </trkseg></trk></gpx>"""
    with pytest.raises(ValueError, match="at least 2"):
        analyze_gpx(bad_gpx)