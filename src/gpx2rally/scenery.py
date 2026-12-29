"""What surrounds the road, from the IGN: side roads, trees, houses, kind of ground, grass.

Plans in Lambert-93 (east, north). Objects are drawn with the game's own models (game_models.py)."""

import gzip
import json
import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path

import numpy as np
from numpy.random import Generator
from scipy.ndimage import binary_dilation, gaussian_filter, gaussian_filter1d, maximum_filter
from scipy.spatial import ConvexHull, cKDTree

from gpx2rally import download, lidar
from gpx2rally.aliases import Array, Say, Surface
from gpx2rally.game_models import HOUSES, MORE_HOUSES, MORE_TREES, GameMesh

WFS = "https://data.geopf.fr/wfs/ows?"
ATTRIBUTION = "© IGN – BD TOPO, BD Forêt (Etalab 2.0) ; RPG – ASP/IGN (Etalab 2.0)"
TRACK_CODE = "GravelHard"  # drawn as earth: class_chemin in export/config/native-ground.toml
SIDE_ROAD_REACH = 160.0  # m: side roads are drawn that far
REACH = 250.0  # m: trees and houses
SOLID_REACH = 30.0  # m: beyond, trees no longer stop the car
MAX_NEAR, MAX_FAR, MAX_BUSHES = 30000, 90000, 3000
BARRIER = 4.5  # m between the edge of the road and the barriers of a junction
PROPS = "/Game/Props/"


# --- data ----------------------------------------------------------------------------------------------------------


def _wfs(layer: str, x: float, y: float, side: float, begin: int) -> list[dict]:
    q = {
        "SERVICE": "WFS",
        "VERSION": "2.0.0",
        "REQUEST": "GetFeature",
        "TYPENAMES": layer,
        "SRSNAME": "EPSG:2154",
        "OUTPUTFORMAT": "application/json",
        "COUNT": 1000,
        "STARTINDEX": begin,
        "BBOX": f"{x},{y},{x + side},{y + side},EPSG:2154",
    }
    return download.retry(
        lambda _, timeout: json.loads(download.fetch(WFS, timeout, q))["features"],
        (30, 30, 60, 90),
        "le service de cartes de l'IGN ne répond pas, réessayez plus tard ({})",
    )


def map_layer(
    layer: str, points: Array, cache: Path, reach: float = REACH, side: float = 2000
) -> list[tuple[dict, dict]]:
    """Objects of an IGN layer around the road: [(properties, geometry)], by cells kept on the disk."""
    folder = cache / "ign" / layer.replace(":", "_")
    folder.mkdir(parents=True, exist_ok=True)
    keys = set()
    for dx in (-reach, 0, reach):
        for dy in (-reach, 0, reach):
            keys.update(map(tuple, np.floor((np.asarray(points) + (dx, dy)) / side).astype(int).tolist()))
    seen = {}
    for i, j in sorted(keys):
        f = folder / f"{i}_{j}.json"
        if not f.exists():
            everything = []
            while True:
                page = _wfs(layer, i * side, j * side, side, len(everything))
                everything += page
                if len(page) < 1000:
                    break
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(everything), "utf-8")
            tmp.replace(f)
        for o in json.loads(f.read_text("utf-8")):
            if o.get("geometry"):
                seen[o["id"]] = (o["properties"], o["geometry"])
    return list(seen.values())


def _polygons(g: dict) -> Iterator[list[Array]]:
    """Rings (n, 2) of each polygon of a geometry."""
    c = g["coordinates"]
    for poly in ([c] if g["type"] == "Polygon" else c if g["type"] == "MultiPolygon" else []):
        yield [np.array(a, float)[:, :2] for a in poly]


def _lines(g: dict) -> Iterator[Array]:
    c = g["coordinates"]
    for q in ([c] if g["type"] == "LineString" else c if g["type"] == "MultiLineString" else []):
        yield np.array(q, float)[:, :2]


class Raster:
    """Image aligned on the plan: row 0 is north."""

    def __init__(self, low: Array, high: Array, step: float) -> None:
        self.step = step
        self.x0, self.y1 = math.floor(low[0] / step) * step, math.ceil(high[1] / step) * step
        self.l = math.ceil((high[0] - self.x0) / step)
        self.h = math.ceil((self.y1 - low[1]) / step)

    def centres(self) -> Array:
        x = self.x0 + (np.arange(self.l) + 0.5) * self.step
        y = self.y1 - (np.arange(self.h) + 0.5) * self.step
        return np.stack(np.meshgrid(x, y), axis=-1)

    def fill(self, rings: Iterable[Array]) -> Array:
        """Cells whose centre is in the polygon (even-odd rule)."""
        m = np.zeros((self.h, self.l + 1), np.int32)
        for a in rings:
            u, v = (a[:, 0] - self.x0) / self.step - 0.5, (self.y1 - a[:, 1]) / self.step - 0.5
            for x0, y0, x1, y1 in zip(u, v, np.roll(u, -1), np.roll(v, -1)):
                if y0 > y1:
                    x0, y0, x1, y1 = x1, y1, x0, y0
                j = np.arange(max(math.ceil(y0), 0), min(math.ceil(y1), self.h))
                if len(j):
                    x = x0 + (j - y0) * (x1 - x0) / (y1 - y0)
                    np.add.at(m, (j, np.clip(np.ceil(x), 0, self.l).astype(int)), 1)
        return (np.cumsum(m, axis=1)[:, :-1] % 2).astype(bool)

    def read(self, image: Array, xy: Array) -> Array:
        i = np.clip(((xy[:, 0] - self.x0) / self.step).astype(int), 0, self.l - 1)
        j = np.clip(((self.y1 - xy[:, 1]) / self.step).astype(int), 0, self.h - 1)
        return image[j, i]


class RoadEdge:
    """Distance to the edge of a road (negative on it) and index of the nearest profile."""

    def __init__(self, p: Array, half: Array) -> None:
        n = len(p)
        f = np.linspace(0, n - 1, (n - 1) * 4 + 1)
        self.axis = np.column_stack([np.interp(f, np.arange(n), p[:, c]) for c in (0, 1)])
        self.half, self.i, self.tree = np.interp(f, np.arange(n), half), np.rint(f).astype(int), cKDTree(self.axis)

    def __call__(self, xy: Array) -> tuple[Array, Array]:
        d, j = self.tree.query(xy)
        return d - self.half[j], self.i[j]


# --- side roads ----------------------------------------------------------------------------------------------------


def _resample(q: Array, step: float) -> Array:
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
    d = np.linspace(0, s[-1], max(2, round(s[-1] / step) + 1))
    return np.column_stack([np.interp(d, s, q[:, 0]), np.interp(d, s, q[:, 1])])


def cut_out(q: Array, p: Array, half: Array, on_bridge: Array) -> list[tuple[Array, bool, bool]]:
    """Pieces of a road of the map that are not our road: [(points, touches ours at its start, touches ours at its end)]."""
    q = _resample(q, 2.0)
    d, i = cKDTree(p).query(q)
    t, a = np.gradient(q, axis=0), np.gradient(p, axis=0)[i]
    aligned = np.abs((t * a).sum(1)) / np.maximum(np.linalg.norm(t, axis=1) * np.linalg.norm(a, axis=1), 1e-9) > 0.87
    under = on_bridge[i] & (d < half[i] + 8)  # passes under our bridge
    ours = (d < 3.0) | ((d < half[i] + 3.5) & aligned)
    good = ~ours & ~under & (d < SIDE_ROAD_REACH)
    boundaries = np.nonzero(np.diff(np.r_[False, good, False].astype(int)))[0]
    result = []
    for a, b in zip(boundaries[::2], boundaries[1::2]):
        before = a > 0 and ours[a - 1] and not under[a - 1]
        after = b < len(q) and ours[b] and not under[b]
        if b - a < 3:
            continue
        m = q[a:b]
        if before:
            m = np.vstack([p[i[a]], m])
        if after:
            m = np.vstack([m, p[i[b - 1]]])
        result.append((m, before, after))
    return result


def find_side_roads(
    sections: list, p: Array, zc: Array, k: Array, width: Array, ground: Surface, on_bridge: Array
) -> list[dict]:
    """[{p, z, k, half, code, touches: (start, end)}], profiles every 2 m."""
    edge, result = RoadEdge(p, width / 2), []
    right = np.column_stack([np.gradient(p[:, 1]), -np.gradient(p[:, 0])])
    right /= np.linalg.norm(right, axis=1, keepdims=True)
    for prop, g in sections:
        nature = prop.get("nature") or ""
        if nature in ("Sentier", "Escalier", "Bac ou liaison maritime") or prop.get("fictif"):
            continue
        if str(prop.get("position_par_rapport_au_sol") or "0") != "0":
            continue
        unpaved = nature in ("Chemin", "Route empierrée")
        mapped_width = float(prop.get("largeur_de_chaussee") or (2.6 if nature == "Chemin" else 3.0))
        for line in _lines(g):
            for m, before, after in cut_out(line, p, width / 2, on_bridge):
                q = _resample(m, 2.0)
                q[1:-1] = (q[:-2] + 2 * q[1:-1] + q[2:]) / 4
                t = np.gradient(q, axis=0)
                t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
                r = np.column_stack([t[:, 1], -t[:, 0]])
                o = np.array([-1.0, 0.0, 1.0])
                z = ground(q[:, None] + r[:, None] * o[None, :, None])
                if np.isnan(z).any():
                    continue
                kk = gaussian_filter1d(np.clip((z[:, 2] - z[:, 0]) / 2, -0.1, 0.1), 3, mode="nearest")
                zz = gaussian_filter1d(z.mean(axis=1), 2, mode="nearest")
                half = np.full(len(q), min(max(mapped_width, 2.4), 12.0) / 2)
                if before or after:  # join: as high as our road, flared mouth
                    e, i = edge(q)
                    side = np.sign(((q - p[i]) * right[i]).sum(1))
                    near = np.clip(1 - np.maximum(e, 0) / 5, 0, 1)
                    zz = zz * (1 - near) + (zc[i] + k[i] * side * width[i] / 2) * near
                    kk = kk * (1 - near)
                    half = half + (0.8 if unpaved else 2.5) * np.clip(1 - np.maximum(e, 0) / 6, 0, 1) ** 2
                result.append(
                    {
                        "p": q,
                        "z": zz,
                        "k": kk,
                        "half": half,
                        "right": r,
                        "touches": (before, after),
                        "code": TRACK_CODE if unpaved else "TarmacSmooth",
                    }
                )
    result.sort(key=lambda c: (c["code"] != "TarmacSmooth", -c["half"].min()))
    return result


# --- objects -------------------------------------------------------------------------------------------------------


def _quat(yaw: float) -> list[float]:
    return [0.0, round(math.sin(yaw / 2), 6), 0.0, round(math.cos(yaw / 2), 6)]


def _shape(name: str, kind: str, dims: dict, centre: Sequence[float], shape_class: str, wall_material: str) -> dict:
    return {
        "id": name + "_col",
        "kind": kind,
        "dimensions": {**dims, "shell": 0.0},
        "shape_class": shape_class,
        "transform": {"position": list(centre), "rotation": [0, 0, 0, 1], "scale": None, "matrix": None},
        "dr2_material": None,
        "acr_wall": wall_material,
        "breaks_on_impulse": None,
        "mesh_file": None,
    }


class Objects:
    """The "objects" block of a stage (export/docs/stage-ir.md) and its simple preview shapes."""

    def __init__(self, origin: Sequence[float] | Array) -> None:
        self.origin, self.templates, self.shapes, self.placed = origin, {}, {}, []
        self.turnings = []  # profiles where our road turns at a junction

    def add_template(
        self,
        name: str,
        size: tuple,
        mesh: str | None = None,
        shapes: Iterable[dict] = (),
        origin_offset: Sequence[float] = (0.0, 0.0, 0.0),
        **extra: object,
    ) -> None:
        if name in self.templates:
            return
        m = {
            "source": "route-vers-rally",
            "renderables": [name],
            "inactive_subentities": 0,
            "constraints": 0,
            "bodies": [{"sub_entity": name, "static": True, "renderable": name, "shapes": list(shapes)}],
            **extra,
        }
        if mesh:
            m["acr_render"] = {
                "mesh": mesh,
                "material": None,
                "lod": 0,
                "transform": {
                    "position": list(origin_offset),
                    "rotation": [0.0, 0.0, 0.0, 1.0],
                    "scale": None,
                    "matrix": None,
                },
            }
        self.templates[name], self.shapes[name] = m, size

    def place(
        self,
        name: str,
        x: float,
        y: float,
        z: float,
        yaw: float = 0.0,
        scale: Sequence[float] | None = None,
        rotation: list[float] | None = None,
    ) -> None:
        self.placed.append(
            {
                "id": f"{name}_{len(self.placed)}",
                "template": name,
                "kind": "basic",
                "tag": None,
                "transform": {
                    "position": [
                        round(float(x - self.origin[0]), 3),
                        round(float(z), 3),
                        round(float(self.origin[1] - y), 3),
                    ],
                    "rotation": rotation or _quat(yaw),
                    "scale": None if scale is None else [round(float(e), 4) for e in scale],
                    "matrix": None,
                },
            }
        )

    def block(self) -> dict:
        n = len(self.placed)
        return {
            "sources": {"producer": "route-vers-rally"},
            "corridor_m": REACH,
            "instances_total": n,
            "instances_in_corridor": n,
            "templates": self.templates,
            "instances": self.placed,
            "render": {
                "file": "render/objects.glb",
                "materials": None,
                "prototypes": len(self.shapes),
                "triangles": 12 * len(self.shapes),
            },
        }


def close_junctions(objects: Objects, side_roads: list[dict], edge: RoadEdge, ground: Surface, p: Array) -> list[Array]:
    """Solid barriers across each side road, signs facing the road, and an arrow
    when our road turns while the other goes straight on."""
    objects.add_template(
        "g2r_barriere",
        (2.0, 1.05, 0.6),
        PROPS + "ServicePark/CrowdBarrier1/SM_CrowdBarrier",
        [
            _shape(
                "g2r_barriere",
                "box",
                {"width": 2.0, "height": 1.1, "length": 0.3},
                (0, 0.55, 0),
                "sArmco",
                "PM_WallMetalPole",
            )
        ],
        on_road=True,
    )
    objects.add_template(
        "g2r_interdit",
        (0.5, 1.8, 0.08),
        PROPS + "RallyProps/Signs/SM_NopublicSign",
        on_road=True,
        knock_over=True,
        decor=True,
    )
    for direction in ("Left", "Right"):
        objects.add_template(
            "g2r_fleche_" + direction.lower(),
            (0.9, 1.0, 0.08),
            f"{PROPS}RallyProps/Signs/SM_ChicaneSign{direction}B",
            on_road=True,
            knock_over=True,
            decor=True,
        )
    closed = []
    for c in side_roads:
        for end in (0, 1):
            if not c["touches"][end]:
                continue
            q, half = (c["p"], c["half"]) if end == 0 else (c["p"][::-1], c["half"][::-1])
            e = edge(q)[0]
            ok = np.nonzero(e >= BARRIER)[0]
            i = int(ok[0]) if len(ok) else len(q) - 1
            u = q[i] - q[max(i - 2, 0)]
            u /= max(np.linalg.norm(u), 1e-9)
            v, centre = np.array([u[1], -u[0]]), q[i]
            n = math.ceil((2 * half[min(i, len(half) - 1)] + 1.6) / 2.05)
            shifts = (np.arange(n) - (n - 1) / 2) * 2.05
            for _ in range(12):  # a road that leaves at an angle: move back until ours is clear
                if edge(centre + np.outer(np.r_[shifts[0] - 1.2, shifts, shifts[-1] + 1.2], v))[0].min() >= 2.0:
                    break
                centre = centre + u
            else:
                continue
            if any(np.linalg.norm(centre - f) < 3 for f in closed):
                continue
            closed.append(centre)
            yaw = math.atan2(v[1], v[0])
            pts = centre + np.outer(shifts, v)
            for xy, z in zip(pts, ground(pts)):
                objects.place("g2r_barriere", *xy, z, yaw)
            # the face of the sign (z of the model, south) looks at the road: -u
            face = math.atan2(-u[1], -u[0]) + math.pi / 2
            pan = centre - u * 0.7 + np.outer([shifts[0] * 0.6 - 0.3, shifts[-1] * 0.6 + 0.3], v)
            for xy, z in zip(pan, ground(pan)):
                objects.place("g2r_interdit", *xy, z, face)
            j = int(edge(q[:1])[1][0])
            before, after = p[max(j - 4, 0)] - p[max(j - 14, 0)], p[min(j + 14, len(p) - 1)] - p[min(j + 4, len(p) - 1)]
            turns = math.atan2(before[0] * after[1] - before[1] * after[0], before @ after)
            if abs(turns) > 0.4 and before @ u > 0.6 * np.linalg.norm(before):
                xy = centre - u * 0.7
                objects.turnings.append(j)
                objects.place("g2r_fleche_left" if turns > 0 else "g2r_fleche_right", *xy, ground(xy[None])[0], face)
    return closed


HOUSE_MODELS = {
    n: (m if isinstance(m, GameMesh) else GameMesh(*m))
    for n, m in {**HOUSES, **MORE_HOUSES}.items()
    if n.startswith(("FraSav", "MonSis", "MonBol", "MonCol", "ItaLiv", "GreLouBldShed")) and n != "FraSavBldRestaurantA"
}


def rectangle(a: Array) -> tuple:
    """Smallest rectangle around an outline: centre, length, width, angle."""
    h = a[ConvexHull(a).vertices]
    best = None
    for t in np.unique(np.arctan2(*(np.roll(h, -1, 0) - h).T[::-1]) % (math.pi / 2)):
        u, v = np.array([math.cos(t), math.sin(t)]), np.array([-math.sin(t), math.cos(t)])
        x, y = h @ u, h @ v
        lx, ly = np.ptp(x), np.ptp(y)
        if best is None or lx * ly < best[0]:
            best = (lx * ly, u * (x.min() + x.max()) / 2 + v * (y.min() + y.max()) / 2, lx, ly, t)
    _, c, lx, ly, t = best
    return (c, lx, ly, t) if lx >= ly else (c, ly, lx, t + math.pi / 2)


def choose_house(length: float, width: float, height: float, rng: Generator) -> tuple | None:
    """The nearest model of the game (one of the three best) and how to stretch it; None if nothing looks like it."""
    choices = []
    for n, m in HOUSE_MODELS.items():
        if m.tris > 9900:
            continue
        for turned, (a, b) in ((False, (m.ex, m.ey)), (True, (m.ey, m.ex))):
            sx, sy, sh = length / a, width / b, max(height + 1.2, 2.6) / m.top  # the map gives the height of the gutter
            if 0.65 <= min(sx, sy) and max(sx, sy) <= 1.7:
                score = abs(math.log(sx)) + abs(math.log(sy)) + 0.5 * abs(math.log(sh)) + 0.7 * abs(math.log(sx / sy))
                choices.append((score, n, turned, sx, sy, min(max(sh, 0.75), 1.35)))
    choices.sort()
    if not choices or choices[0][0] > 1.5:
        return None
    return choices[int(rng.integers(min(3, sum(c[0] < choices[0][0] + 0.35 for c in choices))))][1:]


def place_houses(objects: Objects, buildings: list, clearance: Surface, ground: Surface, say: Say) -> list[list[Array]]:
    """clearance(xy): distance to the edge of the nearest road, ours or a side road."""
    objects.add_template(
        "g2r_bloc",
        (1.0, 1.0, 1.0),
        None,
        [
            _shape(
                "g2r_bloc",
                "box",
                {"width": 1.0, "height": 1.0, "length": 1.0},
                (0, 0.5, 0),
                "sConcrete",
                "PM_WallConcrete",
            )
        ],
    )
    footprints, tally = [], {"houses": 0, "blocks": 0, "no room": 0}
    for prop, g in buildings:
        for rings in _polygons(g):
            a = rings[0]
            c, length, width, t = rectangle(a)
            if width < 2 or length < 2.5 or length > 70:
                continue
            u, v = np.array([math.cos(t), math.sin(t)]), np.array([-math.sin(t), math.cos(t)])
            f = np.linspace(-0.5, 0.5, 9)
            outline_points = np.vstack(
                [
                    np.column_stack([f, 0 * f - 0.5]),
                    np.column_stack([f, 0 * f + 0.5]),
                    np.column_stack([0 * f - 0.5, f]),
                    np.column_stack([0 * f + 0.5, f]),
                ]
            )
            for _ in range(8):  # the map is right to within 2.5 m: move away what bites into the road
                pts = c + np.outer(outline_points[:, 0] * length, u) + np.outer(outline_points[:, 1] * width, v)
                e = clearance(pts)
                if e.min() >= 0.6:
                    break
                w = c - pts[int(e.argmin())]
                c = c + w / max(np.linalg.norm(w), 1e-6) * min(0.6 - e.min() + 0.05, 1.0)
            else:
                tally["no room"] += 1
                continue
            z = ground(pts)
            if np.isnan(z).any() or clearance(c[None])[0] > REACH:
                continue
            h = float(prop.get("hauteur") or 3.0)
            rng = np.random.default_rng(int(abs(c[0] * 10)) * 7 + int(abs(c[1] * 10)))
            m = choose_house(length, width, h, rng)
            if m:
                n, turned, sx, sy, sh = m
                k = HOUSE_MODELS[n]
                name = "g2r_maison_" + n.lower()
                objects.add_template(
                    name,
                    (k.ex, k.top, k.ey),
                    k.path,
                    [
                        _shape(
                            name,
                            "box",
                            {"width": k.ex, "height": k.top, "length": k.ey},
                            (0, k.top / 2, 0),
                            "sConcrete",
                            "PM_WallConcrete",
                        )
                    ],
                    (-k.cx, 0.0, -k.cy),
                )
                yaw = t + (math.pi / 2 if turned else 0) + (math.pi if rng.integers(2) else 0)
                low = z.min() + min(np.ptp(z), max(-k.z0 * sh - 0.2, 0.0))
                objects.place(name, *c, low, yaw, (sy, sh, sx) if turned else (sx, sh, sy))
                tally["houses"] += 1
            else:
                objects.place("g2r_bloc", *c, z.min() - 0.3, t, (length, h + np.ptp(z) + 0.3, width))
                tally["blocks"] += 1
            footprints.append(
                [
                    c + sx_ * u * (length / 2 + 1) + sy_ * v * (width / 2 + 1)
                    for sx_, sy_ in ((-1, -1), (1, -1), (1, 1), (-1, 1))
                ]
            )
    say(
        f"  bâtiments : {tally['houses']} maisons du jeu, {tally['blocks']} blocs simples, {tally['no room']} sans place"
    )
    return footprints


PINES = [n for n in MORE_TREES if n.startswith("Blackpine") and "MonteCarlo" not in n]
BROADLEAVES = [
    n
    for n in (
        "Blackmaple01",
        "Blackmaple02",
        "Blackmaple03",
        "Blackmaple06",
        "Silverbirch04",
        "Silverbirch11",
        "Silverbirch03",
        "Silverbirch12",
        "Silverbirch13",
        "Silverbirch14",
    )
]


def tree_tops(h: Array) -> tuple[Array, Array]:
    """Tree tops in an image of heights at 1 m: local maximum, within a radius that grows with the height."""
    h = gaussian_filter(np.nan_to_num(h), 0.7)
    tops = np.zeros(h.shape, bool)
    for low, high, r in ((2.8, 9, 1), (9, 17, 2), (17, 60, 3)):
        o = np.arange(-r, r + 1)
        disk = np.add.outer(o * o, o * o) <= r * r + 1
        tops |= (h >= low) & (h < high) & (h >= maximum_filter(h, footprint=disk))
    return tops, h


def plant_trees(
    objects: Objects, xy: Array, h: Array, pine: Array, clearance: Array, ground: Surface, rng: Generator
) -> int:
    """One tree of the game per top: the model nearest in height, squeezed if it would hang over the road."""
    order = np.argsort(clearance)
    near = order[clearance[order] <= SOLID_REACH][:MAX_NEAR]
    far = order[clearance[order] > SOLID_REACH][:MAX_FAR]
    z, n = ground(xy), 0
    turns, picks = rng.uniform(0, 2 * math.pi, len(xy)), rng.integers(0, 3, len(xy))
    tables = [[(x, MORE_TREES[x]) for x in names] for names in (BROADLEAVES, PINES)]
    for i in np.r_[near, far]:
        if np.isnan(z[i]):
            continue
        room, choices = clearance[i] - 0.15, []
        for name, m in tables[int(pine[i])]:
            e = h[i] / m.height
            squeeze = min(1.0, room / (max(m.hx, m.hy) * e))
            if 0.45 <= e <= 1.9 and squeeze >= 0.45:
                choices.append((abs(math.log(e)) - 0.7 * math.log(squeeze), name, e, squeeze))
        if not choices:
            continue
        choices.sort()
        _, name, e, squeeze = choices[min(int(picks[i]), len(choices) - 1)]
        m, solid = MORE_TREES[name], clearance[i] <= SOLID_REACH
        t = f"g2r_arbre_{name.lower()}" + ("" if solid else "_loin")
        objects.add_template(
            t,
            (0.6, m.height, 0.6),
            m.path,
            (
                [
                    _shape(
                        t,
                        "cylinder",
                        {"radius": 0.22, "height": 3.0},
                        (0, 1.5, 0),
                        "sSolidTreeLeafy",
                        "PM_WallWoodTreeTrunks",
                    )
                ]
                if solid
                else ()
            ),
            **({} if solid else {"decor": True}),
        )
        objects.place(t, *xy[i], z[i] - 0.12, turns[i], (e * squeeze, e, e * squeeze))
        n += 1
    return n


PLANTS = (
    ("WildGrass02", "WildGrass/SM_WildGrass02", 0.5, 1.4, 2.6),
    ("GrassTall_01", "Greece/GrassTall/SM_GrassTall_01", 0.36, 1.2, 2.6),
    ("Willow_01", "Willow/SM_Willow_01", 0.46, 0.9, 1.6),
    ("Starwort_01", "Greece/Starwort/SM_Starwort_01", 0.54, 0.7, 1.3),
    ("Flowerplant01", "FlowerPlant01/SM_Flowerplant01", 0.54, 1.0, 1.9),
)


def sow_plants(
    objects: Objects, p: Array, width: Array, clearance: Surface, in_house: Surface, ground: Surface, rng: Generator
) -> int:
    """Tall grass and low plants of the verges, up to 8 m from the edge."""
    right = np.column_stack([np.gradient(p[:, 1]), -np.gradient(p[:, 0])])
    right /= np.linalg.norm(right, axis=1, keepdims=True)
    per_profile = 16  # ~1 plant per m² near the edge, fewer further away
    i = np.repeat(np.arange(len(p)), per_profile)
    e = 0.3 + 7.7 * rng.random(len(i)) ** 1.5
    xy = (
        p[i]
        + right[i] * ((width[i] / 2 + e) * rng.choice([-1, 1], len(i)))[:, None]
        + rng.uniform(-1, 1, (len(i), 2)) * [1, 1]
    )
    margin = clearance(xy)
    ok = (margin > 0.25) & ~in_house(xy)
    xy, margin = xy[ok], margin[ok]
    z, q = ground(xy), rng.choice(len(PLANTS), len(xy), p=(0.45, 0.25, 0.12, 0.1, 0.08))
    n = 0
    for a, zz, j, m, r, t in zip(xy, z, q, margin, rng.random(len(xy)), rng.uniform(0, 6.283, len(xy))):
        name, path, half, low, high = PLANTS[j]
        s = min(low + r * (high - low), m / half)
        if np.isnan(zz) or s < 0.5:
            continue
        objects.add_template("g2r_" + name.lower(), (0.6, 0.3, 0.6), "/Game/Foliage/GroundCover/" + path, decor=True)
        objects.place("g2r_" + name.lower(), *a, zz - 0.02, t, (s, s, s))
        n += 1
    return n


BUSHES = (("Boxthorn01", 3.5, 2.0), ("Boxthorn02", 5.4, 2.8), ("Boxthorn03", 4.2, 4.3))


def plant_bushes(objects: Objects, xy: Array, h: Array, clearance: Array, ground: Surface, rng: Generator) -> int:
    n, z = 0, ground(xy)
    for i in np.argsort(clearance)[:MAX_BUSHES]:
        name, height, half = BUSHES[int(rng.integers(3))]
        s = h[i] / height
        spread = min(s * 1.2, (clearance[i] - 0.1) / half)
        if np.isnan(z[i]) or spread < 0.35 * s:
            continue
        objects.add_template(
            "g2r_" + name.lower(), (1.0, height, 1.0), f"/Game/Foliage/Trees/Boxthorn/SM_{name}", decor=True
        )
        objects.place("g2r_" + name.lower(), *xy[i], z[i] - 0.05, rng.uniform(0, 6.283), (spread, s, spread))
        n += 1
    return n


# --- all together ----------------------------------------------------------------------------------------------------


def tree_layer(p: Array, cache: Path) -> lidar.Layer:
    return lidar.Layer(cache / "lidar" / "trees", 1, 1000, p[::10], REACH + 20, lidar.CANOPY)


WOODED = {"Haie": (3, 7), "Bois": (8, 17), "Verger": (3, 5), "Forêt ouverte": (7, 14), "Peupleraie": (14, 22)}  # m


def plant_woods(h: Array, missing: Array, g: Raster, zones: list, rng: Generator) -> None:
    """Where the LiDAR is missing: a tree about every 5 m in the woods and hedges of BD TOPO."""
    step = 5
    for prop, geo in zones:
        nature = prop.get("nature") or ""
        low_high = WOODED.get(nature) or ((9, 18) if nature.startswith("Forêt") else None)
        for a in _polygons(geo) if low_high else ():
            points = np.concatenate(a)
            i0, i1 = np.clip(
                [(points[:, 0].min() - g.x0) / g.step, (points[:, 0].max() - g.x0) / g.step + 1], 0, g.l
            ).astype(int)
            j0, j1 = np.clip(
                [(g.y1 - points[:, 1].max()) / g.step, (g.y1 - points[:, 1].min()) / g.step + 1], 0, g.h
            ).astype(int)
            j, i = np.mgrid[j0:j1:step, i0:i1:step]
            if not j.size:
                continue
            j = np.clip(j + rng.integers(0, step - 1, j.shape), 0, g.h - 1).ravel()
            i = np.clip(i + rng.integers(0, step - 1, i.shape), 0, g.l - 1).ravel()
            ok = g.fill(a)[j, i] & missing[j, i]
            # a top 3 m wide: it survives the smoothing of tree_tops
            for dj in (-1, 0, 1):
                for di in (-1, 0, 1):
                    y, x = np.clip(j[ok] + dj, 0, g.h - 1), np.clip(i[ok] + di, 0, g.l - 1)
                    if dj == di == -1:
                        t = rng.uniform(*low_high, len(y))
                    h[y, x] = np.maximum(h[y, x], t * (1.0 if dj == di == 0 else 0.9))


CLASSES = ["", "forest", "forest_conifer", "scrub", "soil", "yard"]


def build(
    out_dir: Path,
    p: Array,
    width: Array,
    side_roads: list[dict],
    drawn_ground: Surface,
    cache: Path,
    origin: Array,
    say: Say = print,
    objects: Objects | None = None,
    trees: lidar.Layer | None = None,
    hedges: Callable | None = None,
    water_outlines: Iterable = (),
) -> tuple[Objects, Surface]:
    """Places all the scenery and writes the map of the kinds of ground. Returns the objects and clearance(xy), the distance to
    the nearest road.

    hedges(objects, height, clearance, ground) places the hedges and returns the "in a hedge" test; water_outlines: outlines
    of the stretches of water."""
    waypoints, rng = p[::10], np.random.default_rng(1)
    edge = RoadEdge(p, width / 2)
    others = [RoadEdge(c["p"], c["half"]) for c in side_roads]

    def clearance(xy: Array) -> Array:
        xy = np.asarray(xy, float)
        d = edge(xy)[0]
        for b in others:
            low, high = b.axis.min(0) - 12, b.axis.max(0) + 12
            i = np.nonzero(((xy > low) & (xy < high)).all(axis=1))[0]
            if len(i):
                d[i] = np.minimum(d[i], b(xy[i])[0])
        return d

    objects = objects or Objects(origin)
    closed = close_junctions(objects, side_roads, edge, drawn_ground, p)
    say(f"  {len(side_roads)} morceaux de routes secondaires, {len(closed)} croisements fermés")
    footprints = place_houses(objects, map_layer("BDTOPO_V3:batiment", waypoints, cache), clearance, drawn_ground, say)

    g = Raster(p.min(0) - REACH, p.max(0) + REACH, 1.0)
    centres = g.centres()
    flat = centres.reshape(-1, 2)
    corridor = cKDTree(p).query(flat, distance_upper_bound=REACH)[0].reshape(g.h, g.l) < REACH
    house_mask = np.zeros((g.h, g.l), bool)
    for e in footprints:
        house_mask |= g.fill([np.array(e)])
    layer = trees or tree_layer(p, cache)
    h = np.full((g.h, g.l), 0.0)
    h[corridor] = layer.z(centres[corridor])
    no_lidar = np.isnan(h)
    h[no_lidar] = 0
    if no_lidar.any():
        plant_woods(h, no_lidar, g, map_layer("BDTOPO_V3:zone_de_vegetation", waypoints, cache), rng)
    h[binary_dilation(house_mask, iterations=1)] = 0
    water = np.zeros((g.h, g.l), bool)
    for a in water_outlines:
        water |= g.fill(a)
    h[water] = 0
    if hedges:
        in_hedge = hedges(objects, lambda xy: g.read(h, xy), clearance, drawn_ground)
        low = corridor & (h > 0.5) & (h < 4)
        h[low] = np.where(in_hedge(centres[low]), 0, h[low])
    tops, smooth = tree_tops(h)

    forests = map_layer("LANDCOVER.FORESTINVENTORY.V2:formation_vegetale", waypoints, cache)
    ground_type, pine_share = np.zeros((g.h, g.l), np.uint8), np.full((g.h, g.l), 0.05)
    for prop, geo in map_layer("RPG.LATEST:parcelles_graphiques", waypoints, cache):
        # meadows: grass; maize, cereals...: earth in this season
        if str(prop.get("code_group")) in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "14", "15", "24", "25"):
            for a in _polygons(geo):
                ground_type[g.fill(a)] = 4
    for prop, geo in forests:
        species, tfv = prop.get("essence") or "", prop.get("tfv_g11") or ""
        pine = 0.95 if "conif" in tfv or "Pin" in species else 0.5 if "mixte" in tfv else 0.03
        ground_kind = 3 if "Lande" in tfv or "sans couvert" in tfv else 2 if pine > 0.9 else 1
        for a in _polygons(geo):
            m = g.fill(a)
            ground_type[m], pine_share[m] = ground_kind, pine
    yards = np.zeros_like(house_mask)
    for e in footprints:
        c = np.mean(e, axis=0)
        yards |= g.fill([c + (np.array(e) - c) * 1.9])
    ground_type[yards & (ground_type == 0)] = 5
    ground_type[water] = 4
    margin = np.full((g.h, g.l), 999.0)
    margin[corridor] = clearance(centres[corridor])
    ground_type[(margin < 3.0) | ~corridor] = 0
    folder = out_dir / "render" / "land_cover"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cover.u8.gz").write_bytes(gzip.compress(ground_type.tobytes(), 6, mtime=0))
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "schema": "land_cover/1",
                "grid": "cover.u8.gz",
                "width": g.l,
                "height": g.h,
                "cell_m": 1.0,
                "min_x": float(g.x0 - origin[0]),
                "min_z": float(origin[1] - g.y1),
                "classes": CLASSES,
                "source": {"provider": "IGN", "title": "BD Forêt, RPG", "attribution": ATTRIBUTION},
            }
        ),
        "utf-8",
    )

    ok = tops & (margin > 0.9) & corridor
    xy = centres[ok] + rng.uniform(-0.4, 0.4, (int(ok.sum()), 2))
    n = plant_trees(objects, xy, smooth[ok], rng.random(len(xy)) < pine_share[ok], margin[ok], drawn_ground, rng)
    low_plants = (
        (smooth > 0.9)
        & (smooth < 2.8)
        & (smooth >= maximum_filter(smooth, size=3))
        & (margin > 0.6)
        & (margin < 40)
        & corridor
    )
    b = plant_bushes(objects, centres[low_plants], smooth[low_plants], margin[low_plants], drawn_ground, rng)
    house_zone = binary_dilation(house_mask, iterations=1)
    s = sow_plants(objects, p, width, clearance, lambda q: g.read(house_zone, q), drawn_ground, rng)
    say(f"  {n} arbres, {b} buissons, {s} touffes d'herbe")
    return objects, clearance
