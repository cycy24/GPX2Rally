"""Small things around the road.

Rule: nothing is invented. Every sign, cross, street lamp, cabinet, hedge or stretch of water comes from OpenStreetMap or
BD TOPO, at its own place. Only the spectators are added: they are the mood of the rally, and a setting of the application.
"""

import json
import math
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from gpx2rally import download, lidar, osm, road_edges, scenery
from gpx2rally.aliases import Array, Say, Surface

PROPS = "/Game/Props/"
# OpenStreetMap tag -> (name, model, size)
POSTS = {
    ("highway", "stop"): ("stop", PROPS + "FranceTrafficSigns/SM_TrafficSignFraStop", (0.9, 3.0, 0.1)),
    ("highway", "street_lamp"): (
        "lampadaire",
        PROPS + "AlsaceProps/FraMunSteetlampA/SM_FraMunSteetlampA",
        (1.7, 10.1, 0.6),
    ),
    ("man_made", "street_cabinet"): (
        "coffret",
        PROPS + "Misc/ElectricBoxUllibjd/SM_ElectricBoxUllibjd",
        (1.0, 1.0, 0.25),
    ),
    ("historic", "wayside_cross"): ("croix", PROPS + "MonteCarloProps/HolyCrossE/SM_HolyCrossE", (1.4, 3.0, 0.45)),
}
LINE_KINDS = ("wall", "retaining_wall", "guard_rail", "fence", "hedge")
REACH = 60.0  # m from the edge: beyond, they cannot be seen among the trees
HEDGE = "/Game/Foliage/Trees/Hedge/SM_Hedge02"
HEDGE_LENGTH, HEDGE_HEIGHT = 6.6, 2.06  # m
WATER, PLANE = "/Game/Environments/RallyShared/Materials/M_Water", "/Game/Environments/Limbo/Meshes/SM_LimboPlane"
MAX_WATER = 6000
SPECTATORS = {"aucun": 0, "normal": 24, "nombreux": 60}  # people per kilometre
CROWD = "/Game/Data/Crowd/CrowdMeshes/"
PEOPLE = ("Amit_Summer", "Carla_Summer", "Isabelle_Summer", "James_Summer", "Nathan_Summer", "Rin_Summer")
POSES = {"debout": "DA_StandingAnimations", "parle": "DA_TalkingAnimations"}
# (shirt, trousers): the game's own pairs (DA_CrowdClothesCustomizations)
CLOTHES = (
    (0x0F3313, 0x11131F),
    (0x0A0A0A, 0x1B2538),
    (0x0D101A, 0x36260F),
    (0x36414C, 0x131620),
    (0x868683, 0x2A3B45),
    (0x6E0905, 0x0F1A26),
    (0x7E2A00, 0x201F0F),
    (0x3F4026, 0x794524),
    (0x88827C, 0x0B1F1B),
    (0x691B1C, 0x1E1A26),
    (0x6B3215, 0x332C30),
    (0x1E261F, 0x25202E),
)


def _query(batch: list[tuple[int, int]]) -> str:
    p = "[out:json][timeout:50];"
    for i, j in batch:
        b = f"({i * osm.CELL:.2f},{j * osm.CELL:.2f},{(i + 1) * osm.CELL:.2f},{(j + 1) * osm.CELL:.2f})"
        p += (
            "("
            + "".join(f'node["{x}"="{y}"]{b};' for x, y in POSTS)
            + f'way["barrier"~"^({"|".join(LINE_KINDS)})$"]{b};'
            + ");out geom;out count;"
        )
    return p


def _download(batch: list[tuple[int, int]]) -> list[dict]:
    """One {points, lignes} per cell of the batch."""

    def request(attempt: int, timeout: float) -> list[dict]:
        everything = json.loads(
            download.fetch(osm.SERVERS[attempt % len(osm.SERVERS)], timeout, form={"data": _query(batch)})
        )["elements"]
        groups = [{"points": [], "lignes": []}]
        for e in everything:
            t = e.get("tags", {})
            if e["type"] == "count":
                groups.append({"points": [], "lignes": []})
            elif e["type"] == "node":
                kind = next((v[0] for c, v in POSTS.items() if t.get(c[0]) == c[1]), None)
                if kind:
                    groups[-1]["points"].append([kind, e["lat"], e["lon"]])
            elif e["type"] == "way" and t.get("barrier") in LINE_KINDS:
                groups[-1]["lignes"].append(
                    [e["id"], t["barrier"], [[q["lat"], q["lon"]] for q in e["geometry"]], t.get("fence_type", "")]
                )
        if len(groups) != len(batch) + 1:
            raise ValueError("réponse incomplète")
        return groups[:-1]

    return download.retry(request, (55, 55, 55))


def read_osm(latlon: Sequence, cache: Path) -> tuple[list, list]:
    """(points [(kind, x, y)], lines [(kind, points (n, 2), type)]) in Lambert-93, by large cells kept on the disk.
    Raises ConnectionError."""
    folder = cache / "osm" / "details"
    folder.mkdir(parents=True, exist_ok=True)
    entries = osm.cells(latlon)
    missing = [c for c in entries if not (folder / f"{c[0]}_{c[1]}.json").exists()]
    for k in range(0, len(missing), 6):
        batch = missing[k : k + 6]
        for c, g in zip(batch, _download(batch)):
            (folder / f"{c[0]}_{c[1]}.json").write_text(json.dumps(g), "utf-8")
    points, lines = [], {}
    for i, j in entries:
        g = json.loads((folder / f"{i}_{j}.json").read_text("utf-8"))
        points += g["points"]
        lines.update({x[0]: x[1:] for x in g["lignes"]})

    def plan(ll: list) -> Array:
        a = np.array(ll, float)
        return np.column_stack(lidar.lambert93(a[:, 0], a[:, 1]))

    xy = plan([q[1:] for q in points]) if points else []
    return [(q[0], *v) for q, v in zip(points, xy)], [(g, plan(q), t) for g, q, t in lines.values() if len(q) > 1]


def mapped_walls(lines: list, p: Array, width: Array, s: Array) -> list[dict]:
    """Walls and guardrails of OpenStreetMap that run along the road within 5 m, in the form of point_cloud.detect_edges."""
    right = np.column_stack([np.gradient(p[:, 1]), -np.gradient(p[:, 0])])
    right /= np.linalg.norm(right, axis=1, keepdims=True)
    tree, result = cKDTree(p), []
    for kind, q, _ in lines:
        if kind not in ("wall", "retaining_wall", "guard_rail"):
            continue
        q = scenery._resample(q, 1.0)
        d, i = tree.query(q)
        across = ((q - p[i]) * right[i]).sum(1)
        for c in (-1, 1):
            e = across * c - width[i] / 2
            ok = (d < width[i] / 2 + 5) & (e > -1.0) & (e < 5)
            if ok.sum() < 6:
                continue
            m = np.unique(np.round(s[i[ok]]))
            t = np.arange(m.min(), m.max() + 1)
            if t[-1] - t[0] < 6 or t[-1] - t[0] > 1.5 * len(q):
                continue
            o = np.argsort(s[i[ok]])
            result.append(
                {
                    "genre": "glissiere" if kind == "guard_rail" else "mur",
                    "cote": c,
                    "de": float(t[0]),
                    "a": float(t[-1]),
                    "offset": np.interp(t, s[i[ok]][o], e[ok][o]),
                    "height": np.full(len(t), 1.2),
                }
            )
    return result


def place_fences(
    objects: scenery.Objects, lines: list, edge: scenery.RoadEdge, clearance: Surface, ground: Surface
) -> float:
    """Fences of OpenStreetMap: wire mesh when the map says so, a field fence otherwise."""
    metres = 0.0
    for kind, q, subtype in lines:
        if kind != "fence" or edge(q)[0].min() > REACH:
            continue
        wire = subtype in ("chain_link", "metal", "bars", "wire_mesh", "railing")
        name, mesh, length, height = (
            ("g2r_grillage", PROPS + "Walls/ChainlinkFenceA/SM_ChainlinkFenceA1", 2.34, 1.7)
            if wire
            else ("g2r_cloture", PROPS + "Fences/SmallFencesA/SM_SmallFencesSquareNet", 4.0, 1.2)
        )
        for A, B in zip(q, q[1:]):
            l = float(np.linalg.norm(B - A))
            n = max(1, round(l / length))
            if l < 0.8:
                continue
            b = A + np.outer(np.linspace(0, 1, n + 1), B - A)
            z, d = ground(b), clearance(b)
            for i in range(n):
                if np.isnan(z[i : i + 2]).any() or d[i : i + 2].min() < 0.8 or d[i] > REACH:
                    continue
                X, Y = (np.array([b[t][0], z[t], -b[t][1]]) for t in (i, i + 1))
                e = float(np.linalg.norm(Y - X)) / length
                objects.add_template(name, (length, height, 0.1), mesh, decor=True)
                objects.place(name, *b[i], z[i], 0, (e, 1, 1), road_edges._rotation(Y - X, np.array([0.0, 1.0, 0.0])))
                if not wire:
                    objects.add_template(
                        "g2r_piquet", (0.1, 1.3, 0.1), PROPS + "Fences/SmallFencesPoles/SM_SmallFencesPole1", decor=True
                    )
                    objects.place("g2r_piquet", *b[i], z[i], 0)
                metres += e * length
    return metres


def _template(objects: scenery.Objects, kind: str) -> str:
    name, mesh, (x, y, z) = next(v for v in POSTS.values() if v[0] == kind)
    t = "g2r_" + name
    if name == "stop":
        objects.add_template(t, (x, y, z), mesh, on_road=True, knock_over=True, decor=True)
    else:
        l, h, e = (0.3, 4.0, 0.3) if name == "lampadaire" else (x * 0.8, y * 0.95, z * 0.8)
        objects.add_template(
            t,
            (x, y, z),
            mesh,
            [
                scenery._shape(
                    t,
                    "box",
                    {"width": round(l, 2), "height": round(h, 2), "length": round(e, 2)},
                    (0, round(h / 2, 2), 0),
                    "sConcrete",
                    "PM_WallRock",
                )
            ],
        )
    return t


def place_posts(
    objects: scenery.Objects, found: list, p: Array, edge: scenery.RoadEdge, side_roads: list[dict], ground: Surface
) -> dict[str, int]:
    """found: [(kind, x, y)]. A stop sign stands on the right of the side road and faces whoever arrives by it."""
    n = {}
    right = np.column_stack([np.gradient(p[:, 1]), -np.gradient(p[:, 0])])
    right /= np.linalg.norm(right, axis=1, keepdims=True)
    for kind, x, y in found:
        xy = np.array([x, y])
        d, i = (v[0] for v in edge(xy[None]))
        if d > REACH:
            continue
        if kind == "stop":
            nearby = [
                (np.linalg.norm(c["p"] - xy, axis=1).min(), k) for k, c in enumerate(side_roads) if any(c["touches"])
            ]
            if not nearby or min(nearby)[0] > 6:
                continue  # ours, or a road we do not draw
            c = side_roads[min(nearby)[1]]
            j = int(np.linalg.norm(c["p"] - xy, axis=1).argmin())
            u = c["p"][min(j + 1, len(c["p"]) - 1)] - c["p"][max(j - 1, 0)]
            u = u / max(np.linalg.norm(u), 1e-9)
            if u @ (p[i] - xy) < 0:  # u: the direction of whoever arrives at our road
                u = -u
            xy = c["p"][j] + np.array([u[1], -u[0]]) * (c["half"][j] + 0.7)
            for _ in range(10):
                if edge(xy[None])[0][0] >= 1.2:
                    break
                xy = xy - u * 0.5
            face = -u
        else:
            face = (p[i] - xy) / max(np.linalg.norm(p[i] - xy), 1e-9)
            minimum = {"lampadaire": 0.8, "coffret": 1.6, "croix": 1.3}[kind]
            if edge(xy[None])[0][0] < minimum:  # mapped to within a metre or two: put it just beside the road
                xy = xy - face * (minimum - edge(xy[None])[0][0])
        z = ground(xy[None])[0]
        if np.isnan(z):
            continue
        # the model's face (z, south) looks towards `face`; so does the arm of the street lamp (x)
        yaw = math.atan2(face[1], face[0]) + (0 if kind == "lampadaire" else math.pi / 2)
        objects.place(_template(objects, kind), *xy, z, yaw)
        n[kind] = n.get(kind, 0) + 1
    return n


def hedges(
    objects: scenery.Objects, lines: list, height: Surface, clearance: Surface, ground: Surface
) -> tuple[float, Callable[[Array], Array]]:
    """Trimmed hedges of BD TOPO, where the LiDAR measures 0.8 to 3 m. Any higher they are trees, already placed one by one.
    height(xy): vegetation. Returns the metres placed and a function that tells whether a point is in a hedge."""
    metres, planted = 0.0, []
    for q in lines:
        along = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
        n = int(round(along[-1] / HEDGE_LENGTH))
        if n < 1:
            continue
        d = np.linspace(0, along[-1], n + 1)
        b = np.column_stack([np.interp(d, along, q[:, 0]), np.interp(d, along, q[:, 1])])
        for A, B in zip(b, b[1:]):
            l = np.linalg.norm(B - A)
            if l < 3:
                continue
            u = (B - A) / l
            t = A + np.outer(np.linspace(0.1, 0.9, 7) * l, u)
            v = np.array([u[1], -u[0]])
            h = np.nanmax([height(t + v * e) for e in (-1.5, -0.75, 0, 0.75, 1.5)] + [np.full(7, -1.0)], axis=0)
            m = float(np.median(h))
            if not 0.8 <= m <= 3.0 or (h > 0.6).sum() < 5 or not 1.0 < clearance(t).min() < REACH:
                continue
            c = (A + B) / 2
            z = np.min(ground(np.array([A, c, B])))
            if np.isnan(z):
                continue
            objects.add_template("g2r_haie", (0.83, 2.06, 6.9), HEDGE, decor=True)
            objects.place(
                "g2r_haie", *c, z, math.atan2(u[1], u[0]) + math.pi / 2, (1.0, m / HEDGE_HEIGHT, l / HEDGE_LENGTH)
            )
            metres += l
            planted.append(t)
    tree = cKDTree(np.concatenate(planted)) if planted else None
    return metres, (lambda xy: tree.query(xy)[0] < 1.6) if tree else (lambda xy: np.zeros(len(xy), bool))


def water(
    objects: scenery.Objects, surfaces: list, p: Array, clearance: Surface, ground: Surface, reach: float = 150.0
) -> int:
    """Ponds and wide rivers of BD TOPO: the game's water material, on flat tiles."""
    n = 0
    for rings in surfaces:
        a = rings[0]
        if cKDTree(p).query(a)[0].min() > reach:
            continue
        side = 2.0 if np.ptp(a, axis=0).max() < 200 else 4.0
        g = scenery.Raster(a.min(0) - side, a.max(0) + side, side)
        c = g.centres()[g.fill(rings)]
        c = c[clearance(c) > max(1.5, side)] if len(c) else c
        if not len(c) or n + len(c) > MAX_WATER:
            continue
        z = ground(c)
        c, z = c[np.isfinite(z)], z[np.isfinite(z)]
        if len(c) < 3:
            continue
        # level: the surveyed ground, which is the surface of the water; even from one tile to the next
        _, i = cKDTree(c).query(c, k=min(25, len(c)))
        z = np.median(z[i], axis=1) if np.ptp(z) > 1.0 else np.full(len(z), np.median(z))
        name = f"g2r_eau_{side:.0f}"
        objects.add_template(name, (side, 0.02, side), PLANE, decor=True)
        objects.templates[name]["acr_render"].update(
            material=WATER,
            transform={
                "position": [0.0, 0.0, 0.0],
                "rotation": [0.0, 0.0, 0.0, 1.0],
                "scale": [side / 30, 1.0, side / 30],
                "matrix": None,
            },
        )
        for xy, h in zip(c, z):
            objects.place(name, *xy, h + 0.12)
        n += len(c)
    return n


def place_spectators(
    objects: scenery.Objects,
    level: str,
    p: Array,
    s: Array,
    start: float,
    finish: float,
    width: Array,
    edge: scenery.RoadEdge,
    clearance: Surface,
    solids: Array,
    ground: Surface,
    on_bridge: Array,
) -> int:
    """Groups of spectators in safe places: set back, never on the outside of a bend, after a crest or on a bridge."""
    if level not in SPECTATORS:
        raise ValueError(f"réglage inconnu : public {level}")
    remaining = int(SPECTATORS[level] * (finish - start) / 1000)
    if not remaining:
        return 0
    rng = np.random.default_rng(5)
    t = np.gradient(p, axis=0)
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    right = np.column_stack([t[:, 1], -t[:, 0]])
    heading = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
    k = np.convolve(np.gradient(heading, s), np.ones(7) / 7, "same")  # positive: turns left
    z = np.nan_to_num(ground(p))
    slope = np.gradient(np.convolve(np.pad(z, 5, "edge"), np.ones(11) / 11, "valid"), s)
    after_crest = np.zeros(len(s), bool)
    for i in np.nonzero(slope[:-10] - slope[10:] > 0.05)[0]:
        after_crest[i : i + 50] = True
    trees = cKDTree(solids) if len(solids) else None

    def safe(xy: Array, side: Array, i: Array) -> Array:
        """Above the road 4 m are enough; level with it 10 m; lower 25 m."""
        d, j = edge(xy)
        h = ground(xy)
        rise = h - z[i]
        enough = np.where(rise > 2.0, 4.0, np.where(rise > 1.0, 10.0, np.where(rise > -0.3, 14.0, 25.0)))
        ground_slope = np.max(
            [np.abs(ground(xy + e) - ground(xy - e)) for e in (np.array([0.8, 0]), np.array([0, 0.8]))], axis=0
        )
        ok = np.isfinite(h) & (d >= enough) & (np.abs(j - i) < 8) & (clearance(xy) > 3.0) & (ground_slope < 0.8)
        return ok & (trees.query(xy)[0] > 1.2 if trees else True)

    tries = [
        (i, c, e)
        for i in np.nonzero((s > start + 40) & (s < finish - 5) & ~after_crest & ~on_bridge)[0][::3]
        for c in (-1, 1)
        for e in (4.5, 7.0, 10.5, 14.5, 18.0)
        if -k[i] * c < 1 / 120
    ]  # c = 1: on the right
    if not tries:
        return 0
    I, C, E = map(np.array, zip(*tries))
    xy = p[I] + right[I] * ((width[I] / 2 + E) * C)[:, None]
    ok = safe(xy, C, I)
    if trees is not None:  # they see the road: no tree between them and it
        for f in np.linspace(0.1, 0.9, 7):
            q = xy + (p[I] - xy) * f
            ok &= trees.query(q)[0] > 1.3
    I, C, E = I[ok], C[ok], E[ok]
    weights = 1 + 60 * np.minimum(np.abs(k[I]), 0.05) + 1.5 * (E < 12)
    taken, n = [], 0
    for m in np.argsort(-(rng.random(len(I)) ** (1 / weights))):
        if remaining <= 0:
            break
        if any(c == C[m] and abs(s[i] - s[I[m]]) < 50 for i, c in taken):
            continue
        nb = min(int(rng.integers(4, 13)), remaining)
        centre = p[I[m]] + right[I[m]] * (width[I[m]] / 2 + E[m]) * C[m]
        spots = []
        for _ in range(nb * 12):
            q = centre + t[I[m]] * rng.normal(0, 0.8 + 0.22 * nb) + right[I[m]] * C[m] * rng.uniform(0, 2.8)
            if all(np.linalg.norm(q - o) > 0.7 for o in spots):
                spots.append(q)
            if len(spots) == nb:
                break
        spots = np.array(spots)
        spots = spots[safe(spots, C[m], np.full(len(spots), I[m]))]
        if len(spots) < 3:
            continue
        taken.append((I[m], C[m]))
        facing = -right[I[m]] * C[m]
        for q, h in zip(spots, ground(spots)):
            who, pose = PEOPLE[rng.integers(len(PEOPLE))], ("debout", "debout", "parle")[rng.integers(3)]
            name = f"g2r_public_{who.lower()}_{pose}"
            objects.add_template(name, (0.5, 1.75, 0.3), f"{CROWD}{who}/SM_{who}_Generated", decor=True)
            objects.templates[name]["acr_render"]["materials"] = [
                f"{CROWD}{who}/{POSES[pose]}/LOD{x}/MI_{who}_Generated_AnimLOD{x}" for x in range(3)
            ] + [None]
            objects.place(name, *q, h, math.atan2(facing[1], facing[0]) + math.pi / 2 + rng.uniform(-0.5, 0.5))
            shirt, trousers = CLOTHES[rng.integers(len(CLOTHES))]
            objects.placed[-1]["custom_data"] = [0, shirt << 8 | int(rng.integers(4)), trousers << 8]
            n += 1
        remaining -= len(spots)
    return n


# --- what terrain.py calls --------------------------------------------------------------------------------------------


def map_data(latlon: Array, waypoints: Array, cache: Path, say: Say) -> tuple[list, list, list, Callable]:
    """(points, lines, stretches of water, hedge planter). A silent map stops nothing: its details are missing, and we say so."""
    points, mapped_lines, water_areas, lines = [], [], [], []
    try:
        points, mapped_lines = read_osm([tuple(x) for x in latlon[::20]], cache)
    except ConnectionError:
        say(
            "  ATTENTION : OpenStreetMap ne répond pas : panneaux, clôtures et lampadaires absents. Réinstallez la route plus tard pour les avoir."
        )
    lines += [q for g, q, _ in mapped_lines if g == "hedge"]
    try:
        for prop, g in scenery.map_layer("BDTOPO_V3:haie", waypoints, cache):
            lines += scenery._lines(g)
        for prop, g in scenery.map_layer("BDTOPO_V3:surface_hydrographique", waypoints, cache):
            if (
                str(prop.get("position_par_rapport_au_sol") or "0") == "0"
                and prop.get("persistance") != "Intermittent"
                and prop.get("nature")
                in (
                    "Ecoulement naturel",
                    "Ecoulement canalisé",
                    "Canal",
                    "Retenue",
                    "Retenue-barrage",
                    "Retenue-digue",
                    "Plan d'eau de gravière",
                    "Lac",
                    "Mare",
                    "Réservoir-bassin",
                    "Réservoir-bassin piscicole",
                    "Plan d'eau de mine",
                    "Estuaire",
                    "Lagune",
                )
            ):
                water_areas += scenery._polygons(g)
    except ConnectionError:
        say(
            "  ATTENTION : la carte des haies et de l'eau ne répond pas. Réinstallez la route plus tard pour les avoir."
        )

    def plant_hedges(
        objects: scenery.Objects, height: Surface, clearance: Surface, ground: Surface
    ) -> Callable[[Array], Array]:
        metres, in_hedge = hedges(objects, lines, height, clearance, ground)
        say(f"  {metres:.0f} m de haies taillées")
        return in_hedge

    return points, mapped_lines, water_areas, plant_hedges


def laser_points(p: Array, cache: Path, say: Say) -> Array | None:
    """Laser points along the road, or None if they cannot be read."""
    try:
        from gpx2rally import point_cloud

        return point_cloud.corridor(p, cache, say)
    except (ImportError, ConnectionError, OSError, ValueError) as e:
        say(
            f"  ATTENTION : points laser illisibles ({e}) : largeur de la route moins sûre, et seules les glissières des ponts sont posées. "
            "Réinstallez la route plus tard."
        )
        return None


def detect_edges(
    q: Array | None, p: Array, right: Array, s: Array, width: Array, say: Say, useful: bool = True
) -> tuple[list[dict], Array | None]:
    """(what the laser points show, profiles seen)."""
    if not useful or q is None:
        return [], None
    from gpx2rally import point_cloud

    seen = point_cloud.seen_profiles(q, p)
    found = point_cloud.detect_edges(q, p, right, s, width)
    if seen.mean() < 0.95:
        say(
            f"  ATTENTION : pas de points laser sur {100 * (1 - seen.mean()):.0f} % de la route : là, les glissières et les murs ne sont pas connus."
        )
    return found, seen


def place(
    objects: scenery.Objects,
    points: list,
    mapped_lines: list,
    water_areas: list,
    level: str,
    p: Array,
    s: Array,
    start: float,
    finish: float,
    width: Array,
    side_roads: list[dict],
    clearance: Surface,
    ground: Surface,
    on_bridge: Array,
    say: Say,
) -> None:
    edge = scenery.RoadEdge(p, width / 2)
    n = place_posts(objects, points, p, edge, side_roads, ground)
    m = place_fences(objects, mapped_lines, edge, clearance, ground)
    e = water(objects, water_areas, p, clearance, ground)
    obstacles = [
        i["transform"]["position"]
        for i in objects.placed
        if i["template"].startswith(("g2r_arbre", "g2r_maison", "g2r_bloc", "g2r_box"))
    ]
    solids = np.array([[x + objects.origin[0], objects.origin[1] - z] for x, _, z in obstacles]).reshape(-1, 2)
    t = place_spectators(objects, level, p, s, start, finish, width, edge, clearance, solids, ground, on_bridge)
    say(
        f"  relevés sur les cartes : {n.get('stop', 0)} stops, {n.get('lampadaire', 0)} lampadaires, {n.get('croix', 0)} croix, "
        f"{n.get('coffret', 0)} coffrets, {m:.0f} m de clôture, {'de l’eau' if e else 'pas d’eau visible'}"
    )
    say(f"  {t} spectateurs")
