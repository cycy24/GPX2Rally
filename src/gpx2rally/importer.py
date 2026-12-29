"""From a GPX to a clean road: cleaning, matching to OpenStreetMap, smoothing."""

import math
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from . import osm
from .map_matching import RoadNetwork, match_track, shortest_route
from .track import LocalPlane, clean_track, read_gpx

STEP = 5.0  # m between two points of the road
SMOOTHING = 4.0  # m: rounds the angles of the OSM drawing without cutting the hairpins
RUN_UP, RUN_OUT = 100.0, 200.0  # road kept before the start and after the finish
MIN_LENGTH = RUN_UP + RUN_OUT + 200


def _curve(pts: list[tuple]) -> list[tuple]:
    """Centripetal Catmull-Rom curve through the points (x, y, way), about one point per metre."""
    p = [pts[0]]
    for q in pts[1:]:
        if math.dist(p[-1][:2], q[:2]) > 1.0:
            p.append(q)
    # a long straight stays straight: without these points the curve swells before a tight turn
    straight = [p[0]]
    for a, b in zip(p, p[1:]):
        d = math.dist(a[:2], b[:2])
        if d > 60:
            straight += [(a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1]), a[2]) for u in (20 / d, 1 - 20 / d)]
        straight.append(b)
    p = straight
    if len(p) < 3:
        return p
    extend = lambda a, b: (2 * a[0] - b[0], 2 * a[1] - b[1])
    c = [extend(p[0], p[1]), *p, extend(p[-1], p[-2])]
    result = []
    for a, b, d, e in zip(c, c[1:], c[2:], c[3:]):
        t1 = math.dist(a[:2], b[:2]) ** 0.5
        t2 = t1 + math.dist(b[:2], d[:2]) ** 0.5
        t3 = t2 + math.dist(d[:2], e[:2]) ** 0.5
        n = max(1, math.ceil(math.dist(b[:2], d[:2])))
        for k in range(n):
            t = t1 + (t2 - t1) * k / n
            xy = []
            for i in (0, 1):
                a1 = (a[i] * (t1 - t) + b[i] * t) / t1
                a2 = (b[i] * (t2 - t) + d[i] * (t - t1)) / (t2 - t1)
                a3 = (d[i] * (t3 - t) + e[i] * (t - t2)) / (t3 - t2)
                b1 = (a1 * (t2 - t) + a2 * t) / t2
                b2 = (a2 * (t3 - t) + a3 * (t - t1)) / (t3 - t1)
                xy.append((b1 * (t2 - t) + b2 * (t - t1)) / (t2 - t1))
            result.append((*xy, b[2]))
    return result + [p[-1]]


def _resample(pts: list[tuple], step: float) -> list[tuple]:
    result, remaining = [pts[0]], step
    for a, b in zip(pts, pts[1:]):
        d, done = math.dist(a[:2], b[:2]), 0.0
        while d - done >= remaining:
            done += remaining
            u = done / d
            result.append((a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1]), a[2]))
            remaining = step
        remaining -= d - done
    if math.dist(result[-1][:2], pts[-1][:2]) > step / 2:
        result.append(pts[-1])
    return result


def _smooth(pts: list[tuple], step: float, sigma: float) -> list[tuple]:
    r = math.ceil(3 * sigma / step)
    weights = [math.exp(-((k * step / sigma) ** 2) / 2) for k in range(-r, r + 1)]
    n, result = len(pts), []
    for i in range(n):
        m = min(r, i, n - 1 - i)  # symmetrical window: the ends do not move
        w = weights[r - m : r + m + 1]
        s = sum(w)
        result.append(
            (
                sum(q * pts[i + k - m][0] for k, q in enumerate(w)) / s,
                sum(q * pts[i + k - m][1] for k, q in enumerate(w)) / s,
                pts[i][2],
            )
        )
    return result


def distances(pts: list[tuple]) -> list[float]:
    s = [0.0]
    for a, b in zip(pts, pts[1:]):
        s.append(s[-1] + math.dist(a[:2], b[:2]))
    return s


def min_radius(pts: list[tuple]) -> float:
    m = math.inf
    for a, b, c in zip(pts, pts[2:], pts[4:]):
        double_area = abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))
        if double_area > 1e-6:
            m = min(m, math.dist(a[:2], b[:2]) * math.dist(b[:2], c[:2]) * math.dist(a[:2], c[:2]) / (2 * double_area))
    return m


def _segments(route: list[tuple], s: list[float], tags: dict) -> list[dict]:
    """Sections of one surface; those under 50 m join the one before."""
    seg = []
    for i in range(len(route) - 1):
        r = osm.surface(tags.get(route[i][2], {}))
        if seg and seg[-1]["revetement"] == r:
            seg[-1]["a"] = s[i + 1]
        else:
            seg.append({"de": s[i], "a": s[i + 1], "revetement": r})
    result = []
    for x in seg:
        if result and (x["a"] - x["de"] < 50 or result[-1]["revetement"] == x["revetement"]):
            result[-1]["a"] = x["a"]
        else:
            result.append(x)
    return [{**x, "de": round(x["de"], 1), "a": round(x["a"], 1)} for x in result]


def _waypoints(pts: list[tuple], plane: LocalPlane) -> list[tuple[float, float]]:
    return [plane.latlon(x, y) for x, y, _ in _resample([(*p, None) for p in pts], 100.0)]


def route_from_clicks(
    clicks: list[tuple[float, float]], cache: Path, load: Callable[..., list[dict]] = osm.load
) -> dict:
    """Road that follows OpenStreetMap between clicked points [(lat, lon)]."""
    if not 2 <= len(clicks) <= 200:
        raise ValueError("placez entre 2 et 200 points")
    plane = LocalPlane(*clicks[len(clicks) // 2])
    pts = [plane.xy(*c) for c in clicks]
    if distances(pts)[-1] > 60000:
        raise ValueError("trajet trop long (60 km au maximum)")
    network = RoadNetwork(load(_waypoints(pts, plane), cache, 0.01), plane)
    section = shortest_route(pts, network)
    return _finish(section[2], [section], [], network, plane, 0.0, {"points_gps": 0, "retires": 0})


def import_gpx(text: str, cache: Path, load: Callable[..., list[dict]] = osm.load) -> dict:
    raw = read_gpx(text)
    lat = sorted(p[0] for p in raw)[len(raw) // 2]
    lon = sorted(p[1] for p in raw)[len(raw) // 2]
    plane = LocalPlane(lat, lon)
    gps, removed = clean_track(raw, plane)
    gps_length = distances(gps)[-1]
    if gps_length < MIN_LENGTH:
        raise ValueError(f"trajet trop court : {gps_length:.0f} m, il en faut au moins {MIN_LENGTH:.0f}")
    if gps_length > 60000:
        raise ValueError(f"trajet trop long : {gps_length / 1000:.0f} km (60 au maximum). Découpez le GPX.")
    ways = load(_waypoints(gps, plane), cache)
    network = RoadNetwork(ways, plane)
    sections = match_track(gps, network)
    if not sections:
        raise ValueError("aucune route OpenStreetMap ne correspond à ce trajet")

    pts, off_map, end = [], 0.0, 0
    for begin, last, piece in sections:
        unmatched = [(*p, None) for p in gps[end:begin]]
        if pts or len(unmatched) > 1:
            stretch = pts[-1:] + unmatched + piece[:1]
            off_map += distances(stretch)[-1]
            if pts:
                pts[-1] = (*pts[-1][:2], None)
            pts += unmatched
        pts += piece
        end = last + 1
    unmatched = [(*p, None) for p in gps[end:]]
    if unmatched:
        off_map += distances(pts[-1:] + unmatched)[-1]
        if distances(pts[-1:] + unmatched)[-1] > 60:
            pts += unmatched
    return _finish(pts, sections, gps, network, plane, off_map, {"points_gps": len(raw), "retires": removed})


def _finish(
    pts: list[tuple],
    sections: list[tuple],
    gps: list[tuple],
    network: RoadNetwork,
    plane: LocalPlane,
    off_map: float,
    stats: dict,
) -> dict:
    route = _smooth(_resample(_curve(pts), STEP), STEP, SMOOTHING)
    s = distances(route)
    if s[-1] < MIN_LENGTH:
        raise ValueError(f"route trop courte : {s[-1]:.0f} m, il en faut au moins {MIN_LENGTH:.0f}")

    # gap from the GPS to the road: tells the quality, not the truth on the ground
    grid = {}
    for x, y, _ in route:
        grid.setdefault((x // 50, y // 50), []).append((x, y))
    gaps = sorted(
        min(
            (
                math.dist(p, q)
                for u in (-1, 0, 1)
                for v in (-1, 0, 1)
                for q in grid.get((p[0] // 50 + u, p[1] // 50 + v), ())
            ),
            default=50.0,
        )
        for p in gps
    )
    alerts = []
    if off_map > 60:
        alerts.append(
            f"{off_map:.0f} m ne suivent aucune route connue d'OpenStreetMap : la trace GPS y est gardée telle quelle."
        )
    passes = Counter(
        tuple(sorted((a[:2], b[:2]))) for _, _, m in sections for a, b in zip(m, m[1:]) if math.dist(a[:2], b[:2]) > 1
    )
    if any(n > 1 for n in passes.values()):
        alerts.append(
            "Le trajet repasse par une même route : placez le départ et l'arrivée pour n'en garder qu'un passage."
        )
    if gaps and gaps[int(0.95 * (len(gaps) - 1))] > 25:
        alerts.append("La trace s'écarte souvent de la route retrouvée : vérifiez le tracé sur la carte.")
    r = min_radius(route)
    if r < 6:
        alerts.append(f"Un virage est très serré ({r:.0f} m de rayon) : sans doute une intersection ou un demi-tour.")
    names = []
    for _, _, v in route:
        t = network.tags.get(v, {})
        n = t.get("ref") or t.get("name")
        if n and n not in names:
            names.append(n)
    return {
        "gps": [[round(c, 7) for c in plane.latlon(*p)] for p in gps],
        "route": [[round(c, 7) for c in plane.latlon(x, y)] for x, y, _ in route],
        "distances": [round(d, 2) for d in s],
        "segments": _segments(route, s, network.tags),
        "noms": names,
        "alertes": alerts,
        "limites": {"depart": RUN_UP, "arrivee": round(s[-1] - RUN_OUT, 1)},
        "stats": {
            "longueur": round(s[-1], 1),
            **stats,
            "ecart_median": round(gaps[len(gaps) // 2], 1) if gaps else None,
            "hors_osm": round(off_map),
            "rayon_min": round(min(r, 9999), 1),
        },
    }
