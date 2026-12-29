"""OpenStreetMap roads around a track, through the Overpass API, kept on the disk.
If OpenStreetMap does not answer, those of the IGN's BD TOPO (France)."""

import json
import math
from collections.abc import Iterable
from pathlib import Path

from gpx2rally import download

SERVERS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter")
CELL = 0.02  # degrees: only these large cells are sent, never the track
MARGIN = 0.002
ROAD_TYPES = (
    "motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|service|track|road|"
    "motorway_link|trunk_link|primary_link|secondary_link|tertiary_link|raceway"
)
UNPAVED = {
    "unpaved",
    "gravel",
    "fine_gravel",
    "compacted",
    "dirt",
    "earth",
    "ground",
    "pebblestone",
    "grass",
    "sand",
    "mud",
    "rock",
}


def cells(latlon: Iterable, margin: float = MARGIN) -> list[tuple[int, int]]:
    seen = set()
    for lat, lon in latlon:
        for i in range(math.floor((lat - margin) / CELL), math.floor((lat + margin) / CELL) + 1):
            for j in range(math.floor((lon - margin) / CELL), math.floor((lon + margin) / CELL) + 1):
                seen.add((i, j))
    return sorted(seen)


def query(entries: list[tuple[int, int]]) -> str:
    """One answer per cell, separated by a "count"."""
    return "[out:json][timeout:60];" + "".join(
        f'way["highway"~"^({ROAD_TYPES})$"]({i * CELL:.2f},{j * CELL:.2f},{(i + 1) * CELL:.2f},{(j + 1) * CELL:.2f});'
        "out geom;out count;"
        for i, j in entries
    )


def _download(entries: list[tuple[int, int]]) -> list[list[dict]]:
    def request(attempt: int, timeout: float) -> list[list[dict]]:
        d = json.loads(download.fetch(SERVERS[attempt % len(SERVERS)], timeout, form={"data": query(entries)}))
        groups = [[]]
        for e in d["elements"]:
            if e["type"] == "count":
                groups.append([])
            elif e["type"] == "way":
                groups[-1].append(
                    {
                        "id": e["id"],
                        "noeuds": e["nodes"],
                        "tags": e.get("tags", {}),
                        "points": [(p["lat"], p["lon"]) for p in e["geometry"]],
                    }
                )
        if len(groups) != len(entries) + 1:
            raise ValueError(d.get("remark", "réponse incomplète"))
        return groups[:-1]

    return download.retry(request, (45, 45, 45), "OpenStreetMap ne répond pas, réessayez dans quelques minutes ({})")


IGN = "https://data.geopf.fr/wfs/ows?"
IGN_CLASSES = {"1": "primary", "2": "primary", "3": "secondary", "4": "tertiary", "5": "unclassified"}


def _ign_section(f: dict) -> dict | None:
    """A section of BD TOPO in the same form as an OpenStreetMap road, or None."""
    p, g = f["properties"], f["geometry"]
    if (
        not g
        or g["type"] != "LineString"
        or p.get("fictif")
        or p.get("nature") in ("Sentier", "Escalier", "Bac ou liaison maritime")
    ):
        return None
    pts = [(c[1], c[0]) for c in g["coordinates"]]
    unpaved = p.get("nature") in ("Chemin", "Route empierrée")
    tags = {
        "highway": "track" if unpaved else IGN_CLASSES.get(p.get("importance"), "service"),
        "surface": "gravel" if unpaved else "asphalt",
    }
    name = p.get("nom_collaboratif_gauche") or p.get("nom_collaboratif_droite")
    tags.update({c: v for c, v in (("name", name), ("ref", p.get("cpx_numero"))) if v})
    if str(p.get("position_par_rapport_au_sol") or "0") not in ("0", "Gué ou radier") and not str(
        p["position_par_rapport_au_sol"]
    ).startswith("-"):
        tags["bridge"] = "yes"
    return {"id": p["cleabs"], "noeuds": [f"{a:.7f},{b:.7f}" for a, b in pts], "points": pts, "tags": tags}


def _download_ign(cell: tuple[int, int]) -> list[dict]:
    i, j = cell
    ways, begin = [], 0
    while True:
        q = {
            "SERVICE": "WFS",
            "VERSION": "2.0.0",
            "REQUEST": "GetFeature",
            "TYPENAMES": "BDTOPO_V3:troncon_de_route",
            "SRSNAME": "EPSG:4326",
            "OUTPUTFORMAT": "application/json",
            "COUNT": 1000,
            "STARTINDEX": begin,
            "BBOX": f"{i * CELL:.2f},{j * CELL:.2f},{(i + 1) * CELL:.2f},{(j + 1) * CELL:.2f},urn:ogc:def:crs:EPSG::4326",
        }
        page = json.loads(download.fetch(IGN, 40, q))["features"]
        ways += filter(None, map(_ign_section, page))
        begin += len(page)
        if len(page) < 1000:
            return ways


def load(latlon: Iterable, cache: Path, margin: float = MARGIN) -> list[dict]:
    """Roads of the cells crossed; each cell is downloaded only once."""
    entries = cells(latlon, margin)
    if len(entries) > 400:
        raise ValueError("la zone est trop étendue")
    missing = [c for c in entries if not (cache / f"{c[0]}_{c[1]}.json").exists()]
    cache.mkdir(parents=True, exist_ok=True)
    try:
        for k in range(0, len(missing), 12):
            batch = missing[k : k + 12]
            for (i, j), ways in zip(batch, _download(batch)):
                (cache / f"{i}_{j}.json").write_text(json.dumps(ways), "utf-8")
    except ConnectionError as failure:  # the whole area from the IGN: the two maps do not join up
        cache = cache / "ign"
        cache.mkdir(exist_ok=True)
        try:
            for i, j in entries:
                f = cache / f"{i}_{j}.json"
                if not f.exists():
                    f.write_text(json.dumps(_download_ign((i, j))), "utf-8")
        except (OSError, ValueError, KeyError):
            raise failure from None
        if not any(json.loads((cache / f"{i}_{j}.json").read_text("utf-8")) for i, j in entries):
            raise  # outside France
    all_ways = {}
    for i, j in entries:
        for v in json.loads((cache / f"{i}_{j}.json").read_text("utf-8")):
            all_ways[v["id"]] = v
    return list(all_ways.values())


def surface(tags: dict) -> str:
    s = tags.get("surface", "").split(";")[0].split(":")[0]
    if s:
        return "GravelHard" if s in UNPAVED else "TarmacSmooth"
    unpaved_track = tags.get("highway") == "track" and tags.get("tracktype", "grade2") != "grade1"
    return "GravelHard" if unpaved_track else "TarmacSmooth"
