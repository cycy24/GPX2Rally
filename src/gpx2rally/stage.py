"""Writes a stage in the "Stage IR" v2 format, read by the export module (export/docs/stage-ir.md).

Frame: x = east, y = up, z = south, in metres. The right of the road is therefore forward x up.
"""

import json
import math
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .glb import write_glb

PAINT_CODE = "RoadLine"  # drives like tarmac, drawn in white
PM = "/Game/Data/Gameplay/PhysicalMaterials/"
GRASS_CODE = "GRS+"
SURFACES = {"TarmacSmooth": "Tarmac", "GravelHard": "Gravel", "GravelFine": "Gravel"}
GATE_SPACING = 10.0
# Offsets of the ground from the edge of the road, wider and wider
TERRAIN = (1.5, 4.0, 8.0, 15.0, 30.0, 60.0, 120.0, 250.0)


@dataclass
class Stage:
    id: str
    name: str
    location: str
    country: str
    line: list  # axis of the road: (x, y, z), y = height
    start: float  # m along the axis
    finish: float
    stop: float  # stopping area after the finish
    lat: float
    lon: float
    width: float | list = 6.0  # m, or one value per point of the line
    cross_slope: float | list = 0.0  # rise per metre to the right, or one value per point
    location_id: str = "G2rRoutes"
    surfaces: list | None = None  # [(from, to, surface)]; None: `surface` everywhere
    surface: str = "TarmacSmooth"
    attribution: tuple = ()


class RoadAxis:
    """The axis of the road, by distance travelled (on the flat)."""

    def __init__(self, points: Sequence) -> None:
        self.p, self.s = [tuple(map(float, points[0]))], [0.0]
        for q in points[1:]:
            d = math.dist((q[0], q[2]), (self.p[-1][0], self.p[-1][2]))
            if d > 1e-6:
                self.p.append(tuple(map(float, q)))
                self.s.append(self.s[-1] + d)
        if len(self.p) < 2:
            raise ValueError("la route doit avoir au moins deux points distincts")
        self.length = self.s[-1]
        self.complete = len(self.p) == len(points)

    def value_at(self, v: Any, d: float) -> float:
        """Value at distance d of a quantity that is constant or given point by point."""
        if not isinstance(v, (list, tuple)):
            return v
        if len(v) != len(self.p) or not self.complete:
            raise ValueError("il faut une valeur par point de la ligne")
        c = min(max(d, 0.0), self.length)
        i = min(bisect_right(self.s, c), len(self.s) - 1)
        return v[i - 1] + (c - self.s[i - 1]) / (self.s[i] - self.s[i - 1]) * (v[i] - v[i - 1])

    def point(self, d: float) -> tuple[float, float, float]:
        """Point at distance d; continued straight and level beyond the road."""
        c = min(max(d, 0.0), self.length)
        i = min(bisect_right(self.s, c), len(self.s) - 1)
        a, b = self.p[i - 1], self.p[i]
        t = (c - self.s[i - 1]) / (self.s[i] - self.s[i - 1])
        x, y, z = (a[k] + t * (b[k] - a[k]) for k in range(3))
        if d != c:
            fx, fz = self.forward(c)
            x, z = x + fx * (d - c), z + fz * (d - c)
        return x, y, z

    def forward(self, d: float) -> tuple[float, float]:
        """Direction of travel (x, z), unit length."""
        d = min(max(d, 0.0), self.length)
        a, b = max(d - 1.0, 0.0), min(d + 1.0, self.length)
        p, q = self.point(a), self.point(b)
        n = math.hypot(q[0] - p[0], q[2] - p[2])
        return (q[0] - p[0]) / n, (q[2] - p[2]) / n

    def beside(self, d: float, e: float) -> tuple[float, float, float]:
        """Point at distance d, moved e m to the right."""
        (x, y, z), (fx, fz) = self.point(d), self.forward(d)
        return x - fz * e, y, z + fx * e


def _check(sp: Stage, axis: RoadAxis) -> None:
    for _, _, name in sp.surfaces or [(0, 0, sp.surface)]:
        if name not in SURFACES:
            raise ValueError(f"revêtement inconnu : {name} ({', '.join(SURFACES)})")
    if not 80 <= sp.start < sp.finish < sp.stop <= axis.length:
        raise ValueError("il faut : 80 m d'élan <= départ < arrivée < stop <= longueur de la route")
    if not all(2 <= v <= 20 for v in (sp.width if isinstance(sp.width, list) else [sp.width])):
        raise ValueError("largeur de route invalide")


def _mesh(sp: Stage, axis: RoadAxis) -> tuple[list, dict[str, list]]:
    """Ground in strips parallel to the road. It folds over itself in a tight turn:
    for tests only, the real ground comes from terrain.py."""
    half, limit = sp.width / 2, TERRAIN[-1]
    lateral = [-half - t for t in reversed(TERRAIN)] + [-half, 0.0, half] + [half + t for t in TERRAIN]
    n_road = max(1, round(axis.length / 2.0))
    stations = [-limit, -limit / 2, -60.0, -20.0]
    stations += [axis.length * i / n_road for i in range(n_road + 1)]
    stations += [axis.length + v for v in (20.0, 60.0, limit / 2, limit)]
    pos = [axis.beside(s, e) for s in stations for e in lateral]
    m, road, grass = len(lateral), [], []
    for i in range(len(stations) - 1):
        on_road = stations[i] >= 0 and stations[i + 1] <= axis.length + 1e-9
        for j in range(m - 1):
            a, b, c, d = i * m + j, i * m + j + 1, (i + 1) * m + j, (i + 1) * m + j + 1
            target = road if on_road and abs(lateral[j]) <= half and abs(lateral[j + 1]) <= half else grass
            target += [(a, b, d), (a, d, c)]
    for t in road + grass:
        if normal_y(pos, t) <= 0:
            raise ValueError("terrain replié : la route a un virage trop serré pour ce maillage")
    return pos, {sp.surface: road, GRASS_CODE: grass}


def normal_y(pos: Sequence, t: Sequence[int]) -> float:
    a, b, c = (pos[i] for i in t)
    return (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])


def _rounded(v: Iterable[float], n: int = 3) -> list[float]:
    return [round(c, n) for c in v]


def difficulty(notes: dict, timed_length: float, gates: list[dict], sp: Stage) -> dict:
    """Level 1 to 10 of the menu, estimated as ACR Map Generator does (tuned on the game's stages, to within one level)."""
    turns = [j["severity"] for j in notes["tokens"] if j["kind"] == "corner"]
    tight_turns = sum(v in ("1", "2", "hairpin") for v in turns)
    l = sorted(p["width"] for p in gates if sp.start <= p["distance"] <= sp.finish)
    width, km = l[len(l) // 2], timed_length / 1000
    raw = 1.8 + 0.55 * min(tight_turns / km, 5) + 0.37 * min(len(turns) / km, 14) + 0.5 * (width < 4)
    return {"level": max(1, min(10, int(raw + 0.5))), "width_m": width}


def export(
    sp: Stage, folder: Path, mesh: tuple | None = None, objects: dict | None = None, notes: dict | None = None
) -> dict:
    """mesh: (vertices, {surface code: triangles}); None: flat test ground."""
    axis = RoadAxis(sp.line)
    _check(sp, axis)
    timed_length = sp.finish - sp.start
    keys = [
        ("start", sp.start),
        ("time", sp.start + timed_length / 3),
        ("time", sp.start + 2 * timed_length / 3),
        ("finish", sp.finish),
    ]
    n = int(axis.length // GATE_SPACING)
    dist = [i * GATE_SPACING for i in range(n + 1)]
    dist = [
        d for d in dist if all(abs(d - k) > GATE_SPACING / 3 for _, k in keys) and axis.length - d > GATE_SPACING / 3
    ]
    dist = sorted(dist + [k for _, k in keys] + [axis.length])

    def edge(d: float, side: int) -> list[float]:
        e = side * axis.value_at(sp.width, d) / 2
        x, y, z = axis.beside(d, e)
        return _rounded((x, y + e * axis.value_at(sp.cross_slope, d), z))

    gates = [
        {
            "id": i,
            "distance": round(d, 3),
            "crossing": _rounded(axis.point(d)),
            "left": edge(d, -1),
            "right": edge(d, 1),
            "width": round(axis.value_at(sp.width, d), 3),
        }
        for i, d in enumerate(dist)
    ]

    def forward3(d: float) -> list[float]:
        fx, fz = axis.forward(d)
        return [round(fx, 5), 0.0, round(fz, 5)]

    timing = []
    for i, (kind, d) in enumerate(keys):
        p = gates[dist.index(d)]
        timing.append(
            {
                "type": kind,
                "split_id": i,
                "gate": p["id"],
                "distance": p["distance"],
                "distance_from_start": round(d - sp.start, 3),
                "position": p["crossing"],
                "forward": forward3(d),
                "left": p["left"],
                "right": p["right"],
            }
        )

    pos, prims = mesh or _mesh(sp, axis)
    material = {
        c: "PM_SurfaceGrass" if c == GRASS_CODE else "PM_SurfaceTarmacSmooth" if c == PAINT_CODE else "PM_Surface" + c
        for c in prims
    }
    sections = sp.surfaces or [(0.0, axis.length, sp.surface)]
    timed_by_surface = {}
    for a, b, name in sections:
        timed_by_surface[SURFACES[name]] = timed_by_surface.get(SURFACES[name], 0) + max(
            0, min(b, sp.finish) - max(a, sp.start)
        )
    step = round(axis.length)
    ir = {
        "schema": "acrxs/stage-ir",
        "version": 2,
        "id": sp.id,
        "name": sp.name,
        "location": {
            "id": sp.location_id,
            "country": sp.country,
            "name": sp.location,
            "surface": max(timed_by_surface, key=timed_by_surface.get),
            "archive": None,
            "route_index": None,
        },
        "length_m": round(timed_length, 3),
        "total_distance_m": round(axis.length, 3),
        "track_type": "point_to_point",
        "direction": "forwards",
        "coordinates": {
            "frame": "mètres, altitude absolue",
            "axes": "x = est, y = haut, z = sud",
            "start_geo": {"lat": sp.lat, "lon": sp.lon},
        },
        "centreline": [p["crossing"] for p in gates],
        "road_line": [
            _rounded(axis.point(d)) + [round(axis.value_at(sp.width, d), 3)]
            for d in (axis.length * i / step for i in range(step + 1))
        ],
        "gates": gates,
        "timing": timing,
        "pacenotes": notes,
        **({"difficulty": difficulty(notes, timed_length, gates, sp)} if notes else {}),
        "triggers": [
            {
                "type": "VehicleBox",
                "name": "EndSequenceTriggerBox",
                "position": _rounded(axis.point(sp.stop)),
                "forward": forward3(sp.stop),
                "size_whl": [round(axis.value_at(sp.width, sp.stop) + 2, 2), 4.0, 10.0],
            }
        ],
        "respawn": {"method": "gates", "notes": "", "median_gate_spacing_m": GATE_SPACING, "resetlines": None},
        "collision": {
            "file": "collision.glb",
            "source": "route-vers-rally",
            "corridor_m": TERRAIN[-1],
            "triangles": sum(map(len, prims.values())),
            "bounds": {"min": _rounded(map(min, zip(*pos))), "max": _rounded(map(max, zip(*pos)))},
            "meshes": [
                {
                    "mesh": "collision",
                    "gltf_material": c,
                    "dr2_surface": None,
                    "acr_physical_material": material[c],
                    "acr_asset_path": PM + material[c],
                    "triangles": len(t),
                }
                for c, t in prims.items()
            ],
            "flags": None,
        },
        "surfaces": [
            {"code": c, "acr_physical_material": material[c], "triangles": len(t), "dr2": None}
            for c, t in prims.items()
        ],
        "objects": objects,
        "render": [],
        "surface_segments": [
            {"from": round(a, 1), "to": round(b, 1), "surface": c, "code": c, "style": None} for a, b, c in sections
        ],
        "validation": {},
        "sources": {"producer": "route-vers-rally", "attribution": list(sp.attribution)},
    }
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    write_glb(folder / "collision.glb", pos, prims)
    (folder / "stage.json").write_text(json.dumps(ir, ensure_ascii=False), encoding="utf-8")
    return ir
