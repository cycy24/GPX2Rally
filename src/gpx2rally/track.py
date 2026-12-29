"""Reads and cleans a GPS recording (GPX)."""

import math
import xml.etree.ElementTree as ET
from datetime import datetime

MAX_SPEED = 70.0  # m/s: beyond, the point is an error of the GPS
MIN_STEP = 10.0  # m between two points kept


class LocalPlane:
    """Local plan in metres around a point: x = east, y = north."""

    def __init__(self, lat: float, lon: float) -> None:
        self.lat, self.lon = lat, lon
        r = math.radians(lat)
        self.ky = 111132.954 - 559.822 * math.cos(2 * r) + 1.175 * math.cos(4 * r)
        self.kx = 111412.84 * math.cos(r) - 93.5 * math.cos(3 * r)

    def xy(self, lat: float, lon: float) -> tuple[float, float]:
        return (lon - self.lon) * self.kx, (lat - self.lat) * self.ky

    def latlon(self, x: float, y: float) -> tuple[float, float]:
        return self.lat + y / self.ky, self.lon + x / self.kx


def _timestamp(text: str | None) -> float | None:
    try:
        return datetime.fromisoformat(text.strip()).timestamp()
    except (AttributeError, ValueError):
        return None


def read_gpx(text: str) -> list[tuple]:
    """Points (lat, lon, time or None) in order; the track first, otherwise the route."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise ValueError(f"ce fichier n'est pas un GPX lisible ({e})") from None
    if root.tag.rpartition("}")[2] != "gpx":
        raise ValueError("ce fichier n'est pas un GPX")
    for tag_name in ("trkpt", "rtept"):
        points = []
        for e in root.iter():
            if e.tag.rpartition("}")[2] != tag_name:
                continue
            try:
                lat, lon = float(e.get("lat")), float(e.get("lon"))
            except (TypeError, ValueError):
                continue
            if not (-85 < lat < 85 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
                continue
            t = next((c.text for c in e if c.tag.rpartition("}")[2] == "time"), None)
            points.append((lat, lon, _timestamp(t)))
        if len(points) >= 2:
            return points
    raise ValueError("ce GPX ne contient aucun trajet")


def clean_track(points: list[tuple], plane: LocalPlane) -> tuple[list[tuple], int]:
    """[(x, y)] without jumps, stops or crowded points, and the number of outliers removed."""
    groups, pending = [[]], []

    def consistent(p: tuple, q: tuple) -> bool:
        d = math.dist(p[:2], q[:2])
        if p[2] is not None and q[2] is not None:
            return d <= MAX_SPEED * max(q[2] - p[2], 0.5) + 20
        return d <= 1000

    for lat, lon, t in points:
        p = (*plane.xy(lat, lon), t)
        if not groups[-1] or consistent(groups[-1][-1], p):
            groups[-1].append(p)
            pending = []
        elif pending and consistent(pending[-1], p):
            pending.append(p)
            if len(pending) == 5:  # it was not an error: the signal came back elsewhere
                groups.append(pending)
                pending = []
        else:
            pending = [p]
    # a small lone group (start without a signal) is an error; the others follow each other
    largest = max(map(len, groups))
    kept = [p for g in groups if len(g) >= 0.05 * largest for p in g]
    removed = len(points) - len(kept)
    # spikes without timestamps: a point far from its two neighbours, themselves close together
    clean = kept[:1]
    for a, p, b in zip(kept, kept[1:], kept[2:]):
        ab = math.dist(a[:2], b[:2])
        if min(math.dist(a[:2], p[:2]), math.dist(p[:2], b[:2])) > max(30.0, 1.5 * ab):
            removed += 1
        else:
            clean.append(p)
    clean += kept[-1:]
    result = [clean[0][:2]]
    for p in clean[1:]:
        if math.dist(result[-1], p[:2]) >= MIN_STEP:
            result.append(p[:2])
    return result, removed
