"""
Route outlines for activity icons — a run's GPS track as a tiny SVG path

Built locally from activity_trackpoints (parsed from the FIT files at sync);
no map tiles or external services. Indoor activities have no GPS and get no
outline.
"""
import math
import sqlite3

VIEWBOX = 100     # paths are drawn in a VIEWBOX x VIEWBOX box
PADDING = 6       # room for the stroke at the edges
MAX_POINTS = 60   # enough to read the shape at icon size
MIN_POINTS = 10   # fewer GPS points than this isn't a route worth drawing

# A drawn route never changes, so keep it per (db, activity). Misses aren't
# kept: a just-synced run may not have its FIT trackpoints parsed yet.
_cache = {}


def routes_for_user(email, activity_ids):
    """route_paths for a user's Garmin DB — {} if there's no DB or it can't be
    read, since a missing icon should never break the page it decorates"""
    from paths import garmin_db_for
    try:
        garmin_db = garmin_db_for(email)
        return route_paths(garmin_db, activity_ids) if garmin_db.exists() else {}
    except Exception as e:
        print(f"[route_shape] skipped route outlines: {e}")
        return {}


def route_paths(garmin_db_path, activity_ids):
    """{activity_id: SVG path d-string} for the activities that have a GPS track"""
    paths = {}
    for activity_id in {str(a) for a in activity_ids if a}:
        key = (str(garmin_db_path), activity_id)
        if key not in _cache:
            path = _route_path(*key)
            if not path:
                continue
            _cache[key] = path
        paths[activity_id] = _cache[key]
    return paths


def _route_path(garmin_db_path, activity_id):
    conn = sqlite3.connect(f'file:{garmin_db_path}?mode=ro', uri=True)
    try:
        rows = conn.execute(
            'SELECT latitude, longitude FROM activity_trackpoints '
            'WHERE activity_id = ? AND latitude IS NOT NULL AND longitude IS NOT NULL '
            'AND NOT (latitude = 0 AND longitude = 0) ORDER BY seq',
            (activity_id,)
        ).fetchall()
    finally:
        conn.close()
    return outline(rows)


def outline(latlons):
    """Lat/lon points -> SVG path fitted to the viewbox, or None if too few"""
    if len(latlons) < MIN_POINTS:
        return None

    # Equirectangular projection is plenty at the scale of one run; y flipped
    # so north is up.
    mean_lat = math.radians(sum(lat for lat, _ in latlons) / len(latlons))
    points = [(lon * math.cos(mean_lat), -lat) for lat, lon in latlons]

    xs, ys = [p[0] for p in points], [p[1] for p in points]
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    extent = max(width, height)
    if extent == 0:
        return None

    points = _simplify(points, extent * 0.01)
    if len(points) > MAX_POINTS:
        step = len(points) / MAX_POINTS
        points = [points[int(i * step)] for i in range(MAX_POINTS)] + [points[-1]]

    # Scale the longer side to fill the box and centre the shorter one
    scale = (VIEWBOX - 2 * PADDING) / extent
    off_x = PADDING + (extent - width) * scale / 2
    off_y = PADDING + (extent - height) * scale / 2
    min_x, min_y = min(xs), min(ys)
    coords = [((x - min_x) * scale + off_x, (y - min_y) * scale + off_y) for x, y in points]

    return 'M' + 'L'.join(f'{x:.1f} {y:.1f}' for x, y in coords)


def _simplify(points, tolerance):
    """Ramer–Douglas–Peucker, iterative so long tracks can't hit the recursion limit"""
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        best, best_dist = None, tolerance
        for i in range(start + 1, end):
            d = _distance_to_segment(points[i], points[start], points[end])
            if d > best_dist:
                best, best_dist = i, d
        if best is not None:
            keep[best] = True
            stack.append((start, best))
            stack.append((best, end))
    return [p for p, k in zip(points, keep) if k]


def _distance_to_segment(p, a, b):
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))
