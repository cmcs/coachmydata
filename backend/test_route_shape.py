"""
Tests for route_shape — GPS tracks to icon-sized SVG paths.
"""
import re
import sqlite3

import pytest

import route_shape


def _coords(path):
    return [(float(x), float(y)) for x, y in re.findall(r'([\d.]+) ([\d.]+)', path)]


def _loop(n=200, lat=51.9, lon=-8.47, size=0.01):
    """A rectangle-ish loop, twice as wide (east-west) as tall"""
    pts = []
    for i in range(n):
        t = i / n
        if t < 0.25:
            pts.append((lat, lon + 2 * size * t * 4))
        elif t < 0.5:
            pts.append((lat + size * (t - 0.25) * 4, lon + 2 * size))
        elif t < 0.75:
            pts.append((lat + size, lon + 2 * size * (1 - (t - 0.5) * 4)))
        else:
            pts.append((lat + size * (1 - (t - 0.75) * 4), lon))
    return pts


@pytest.fixture
def garmin_db(tmp_path):
    path = tmp_path / 'garmin.db'
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE activity_trackpoints (activity_id INTEGER, seq INTEGER, '
                 'latitude REAL, longitude REAL)')
    conn.executemany('INSERT INTO activity_trackpoints VALUES (1, ?, ?, ?)',
                     [(i, lat, lon) for i, (lat, lon) in enumerate(_loop())])
    conn.commit()
    conn.close()
    route_shape._cache.clear()
    yield path
    route_shape._cache.clear()


class TestOutline:
    def test_fits_inside_the_padded_viewbox(self):
        coords = _coords(route_shape.outline(_loop()))
        lo, hi = route_shape.PADDING, route_shape.VIEWBOX - route_shape.PADDING
        assert all(lo - 0.1 <= v <= hi + 0.1 for xy in coords for v in xy)

    def test_keeps_shape_and_north_up(self):
        coords = _coords(route_shape.outline(_loop()))
        xs, ys = [x for x, _ in coords], [y for _, y in coords]
        width, height = max(xs) - min(xs), max(ys) - min(ys)
        # ~2:1 at 51.9N once longitude is scaled by cos(lat)
        assert width == pytest.approx(route_shape.VIEWBOX - 2 * route_shape.PADDING, abs=0.2)
        assert 1.0 < width / height < 2.0
        # The second leg heads north, which is up the screen (smaller y)
        assert coords[0][1] > min(ys)

    def test_simplified_to_at_most_max_points(self):
        jittery = [(51.9 + i * 1e-4, -8.47 + (i % 2) * 1e-4) for i in range(2000)]
        assert len(_coords(route_shape.outline(jittery))) <= route_shape.MAX_POINTS + 1

    def test_too_few_points_or_no_movement_is_no_route(self):
        assert route_shape.outline(_loop()[:5]) is None
        assert route_shape.outline([(51.9, -8.47)] * 50) is None


class TestRoutePaths:
    def test_returns_paths_only_for_activities_with_gps(self, garmin_db):
        paths = route_shape.route_paths(garmin_db, [1, '2', None])
        assert list(paths) == ['1']
        assert paths['1'].startswith('M')

    def test_a_miss_is_not_cached(self, garmin_db):
        # Trackpoints for a just-synced run can land after its first page load
        assert route_shape.route_paths(garmin_db, [2]) == {}
        conn = sqlite3.connect(garmin_db)
        conn.executemany('INSERT INTO activity_trackpoints VALUES (2, ?, ?, ?)',
                         [(i, lat, lon) for i, (lat, lon) in enumerate(_loop())])
        conn.commit()
        conn.close()
        assert '2' in route_shape.route_paths(garmin_db, [2])

    def test_missing_db_gives_no_routes(self, monkeypatch, tmp_path):
        monkeypatch.setattr('paths.garmin_db_for', lambda email: tmp_path / 'nope.db')
        assert route_shape.routes_for_user('a@b.c', [1]) == {}
