"""Guardrails, walls and paint at the edge of the road and on it.

Nothing is guessed: guardrails, low walls and rock faces come from the IGN's laser points (point_cloud.py), completed by the
walls and guardrails of OpenStreetMap (details.py). One exception: a bridge where nothing could be seen gets guardrails.
Paint: from the width and importance of the road in BD TOPO, or as chosen (projet.json, « marquage »)."""

import math
from collections.abc import Callable, Iterable, Iterator

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

from gpx2rally import scenery
from gpx2rally.aliases import Array, Surface

STEP = 2.0
BRIDGE_APPROACH = 20.0  # m of guardrail before and after a bridge
GUARDRAIL_OFFSET, WALL_OFFSET, MEASURED_OFFSET = (
    0.6,
    0.5,
    0.35,
)  # m from the edge of the road, at least (MEASURED_OFFSET: a measured guardrail)
MAX_HEIGHT = 4.0  # m: beyond, the car no longer sees the difference
LINE_WIDTH = 0.12  # m, width of the lines
EDGE_LINE_OFFSET = 0.15  # m between the edge and the edge line
DASH, CYCLE = 3.0, 13.0  # m painted, m in all
PAINT_MODES = ("auto", "aucun", "axe", "complet")
GUARDRAIL_MODES, WALL_MODES = ("auto", "ponts", "aucune"), ("auto", "aucun")
SIDES = {"gauche": (-1,), "droite": (1,), "deux": (-1, 1)}


def runs(m: Array, gap: int = 1, minimum: int = 1) -> list[tuple[int, int]]:
    """True pieces [(begin, end excluded)], joined if the gap is under `gap`, at least `minimum` long."""
    result = []
    for a, b in np.nonzero(np.diff(np.r_[False, m, False].astype(int)))[0].reshape(-1, 2).tolist():
        if result and a - result[-1][1] < gap:
            result[-1][1] = b
        else:
            result.append([a, b])
    return [(a, b) for a, b in result if b - a >= minimum]


def _without(r: dict, m: Array) -> Iterator[dict]:
    """What is left of an item once the profiles of m are taken away."""
    for i, j in runs(~m[r["a"] : r["b"]], 1, 3):
        yield {**r, "a": r["a"] + i, "b": r["a"] + j, **{c: r[c][i:j] for c in ("offset", "height") if c in r}}


def _on_profiles(measured: Iterable[dict], s: Array, c: int) -> Iterator[dict]:
    """The measured items (point_cloud.detect_edges, details.mapped_walls: offset and height per metre) brought to the profiles."""
    for r in measured:
        i = np.nonzero((s >= r["de"]) & (s <= r["a"]))[0]
        if r["cote"] == c and len(i) >= 3:
            d = r["de"] + np.arange(len(r["offset"]))
            wall = r["genre"] == "mur"
            yield {
                "genre": r["genre"],
                "cote": c,
                "a": int(i[0]),
                "b": int(i[-1]) + 1,
                "offset": np.maximum(np.interp(s[i], d, r["offset"]), WALL_OFFSET if wall else MEASURED_OFFSET),
                "height": np.clip(np.interp(s[i], d, r["height"]), 0.5, MAX_HEIGHT),
            }


def plan_edges(
    p: Array,
    zc: Array,
    k: Array,
    width: Array,
    on_bridge: Array,
    side_roads: list[dict],
    s: Array,
    start: float,
    guardrails: str = "auto",
    walls: str = "auto",
    exceptions: Iterable[dict] = (),
    measured: Iterable[dict] = (),
    seen: Array | None = None,
) -> list[dict]:
    """[{genre, cote (-1 left, 1 right), a, b (profile indices), offset, height}]

    measured: what really exists, most trusted first; seen: profiles the laser looked at.
    exceptions: what the user corrected, [{de, a (m), cote: gauche, droite or deux, genre: rien, glissiere or mur}]."""
    if guardrails not in GUARDRAIL_MODES or walls not in WALL_MODES:
        raise ValueError(f"réglage inconnu : glissières {guardrails}, murs {walls}")
    right = np.column_stack([np.gradient(p[:, 1]), -np.gradient(p[:, 0])])
    right /= np.linalg.norm(right, axis=1, keepdims=True)
    others, planned = [scenery.RoadEdge(c["p"], c["half"]) for c in side_roads], []
    marshals = (s > start - 122) & (s < start + 10)  # the game puts people there, right at the edge
    for c in (-1, 1):
        free = ~marshals
        for b in others:  # open at junctions
            free &= b(p + right * ((width / 2 + 1.0) * c)[:, None])[0] > 3.0
        taken = np.zeros(len(p), bool)
        for r in _on_profiles(measured, s, c):
            if r["genre"] == "mur" and walls == "auto" or r["genre"] == "glissiere" and guardrails == "auto":
                m = np.zeros(len(p), bool)
                m[r["a"] : r["b"]] = True
                planned += _without(r, taken | ~free)
                taken |= m
        # a bridge where nothing was seen (hidden, too thin, no laser): every road bridge is protected
        if guardrails != "aucune":
            bridge = maximum_filter1d(on_bridge.astype(np.uint8), 2 * round(BRIDGE_APPROACH / STEP) + 1).astype(bool)
            for a, b in runs(bridge, 1, 1):
                if taken[a:b].sum() < 0.3 * on_bridge[a:b].sum() and on_bridge[a:b].sum() * STEP >= (
                    8 if seen is None or seen[a:b].mean() < 0.5 else 12
                ):
                    m = np.zeros(len(p), bool)
                    m[a:b] = True
                    planned += [
                        {"genre": "glissiere", "cote": c, "a": i, "b": j, "offset": np.full(j - i, GUARDRAIL_OFFSET)}
                        for i, j in runs(m & free & ~taken, 1, 5)
                    ]
        for x in exceptions:
            if c in SIDES[x["cote"]]:
                m = (s >= x["de"]) & (s <= x["a"])
                planned = [y for r in planned for y in (_without(r, m) if r["cote"] == c else (r,))]
                if x["genre"] != "rien":
                    planned += [
                        {
                            "genre": x["genre"],
                            "cote": c,
                            "a": i,
                            "b": j,
                            "offset": np.full(j - i, GUARDRAIL_OFFSET if x["genre"] == "glissiere" else WALL_OFFSET),
                            "height": np.full(j - i, 1.0),
                        }
                        for i, j in runs(m & free, 1, 3)
                    ]
    return planned


def _rotation(x: Array, up: Array) -> list[float]:
    """Quaternion whose x axis follows x and whose y axis stays closest to the vertical (frame x east, y up, z south)."""
    x = x / np.linalg.norm(x)
    y = up - x * (up @ x)
    y /= np.linalg.norm(y)
    m = np.column_stack([x, y, np.cross(x, y)])
    w = math.sqrt(max(1 + m[0, 0] + m[1, 1] + m[2, 2], 0)) / 2
    if w > 1e-3:
        q = [(m[2, 1] - m[1, 2]) / (4 * w), (m[0, 2] - m[2, 0]) / (4 * w), (m[1, 0] - m[0, 1]) / (4 * w), w]
    else:  # half a turn around the vertical
        q = [0.0, 1.0, 0.0, 0.0]
    n = math.sqrt(sum(v * v for v in q))
    return [round(v / n, 6) for v in q]


def _pieces(xy: Array, length: float) -> Iterator[tuple[int, int]]:
    """Cuts a line (points every 0.5 m) into straight pieces, shorter in bends."""
    i, n = 0, len(xy)
    while i < n - 1:
        j = i + 1
        while j + 1 < n and np.linalg.norm(xy[j + 1] - xy[i]) <= length + 1e-6:
            d = xy[j + 1] - xy[i]
            m = xy[i + 1 : j + 1] - xy[i]
            if np.abs(m[:, 0] * d[1] - m[:, 1] * d[0]).max() / np.linalg.norm(d) > 0.04:
                break
            j += 1
        yield i, j
        i = j


def place(
    objects: scenery.Objects, planned: list[dict], p: Array, zc: Array, k: Array, width: Array, drawn_ground: Surface
) -> dict[str, float]:
    """Adds the pieces; returns the metres of guardrail and wall."""
    right = np.column_stack([np.gradient(p[:, 1]), -np.gradient(p[:, 0])])
    right /= np.linalg.norm(right, axis=1, keepdims=True)
    objects.add_template(
        "g2r_glissiere",
        (4.0, 0.75, 0.3),
        None,
        [
            scenery._shape(
                "g2r_glissiere",
                "box",
                {"width": 4.0, "height": 0.8, "length": 0.32},
                (2.0, 0.35, -0.11),
                "sArmco",
                "PM_WallMetalGuardrail",
            )
        ],
        acr_render={
            "mesh": "/Game/Props/Guardrails/MetalGuardrailA/SM_MetalGuardrailASimpleCenter",
            "lod": 0,
            "material": "/Game/Props/Guardrails/MetalGuardrailA/MI_MetalGuardrailA",
            "transform": {
                "position": [4.0, 0.0, -0.25],
                "rotation": [0.0, 1.0, 0.0, 0.0],
                "scale": None,
                "matrix": None,
            },
        },
    )
    objects.add_template(
        "g2r_mur",
        (2.0, 1.0, 0.5),
        None,
        [
            scenery._shape(
                "g2r_mur", "box", {"width": 2.0, "height": 1.0, "length": 0.5}, (0.0, 0.5, 0.0), "sStone", "PM_WallRock"
            )
        ],
    )
    metres = {"glissiere": 0.0, "mur": 0.0}
    for r in planned:
        i = np.arange(r["a"], r["b"])
        f = np.linspace(0, len(i) - 1, (len(i) - 1) * 4 + 1)

        def fine(v: Array) -> Array:
            return np.interp(f, np.arange(len(i)), v)

        q = p[i] + right[i] * ((width[i] / 2 + r["offset"]) * r["cote"])[:, None]
        xy = np.column_stack([fine(q[:, 0]), fine(q[:, 1])])
        edge = fine(zc[i] + k[i] * r["cote"] * width[i] / 2)
        z = drawn_ground(xy)
        z = np.where(np.isnan(z), edge, z)
        d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
        if r["genre"] == "glissiere":
            z = gaussian_filter1d(np.clip(z, edge - 0.25, edge + 0.1), 3, mode="nearest")
            ramp = min(6.0, d[-1] / 3)  # the ends go down into the ground
            z = z - 0.75 * np.clip(1 - np.minimum(d, d[-1] - d) / ramp, 0, 1)
            height = None
        else:
            height = fine(r["height"])
            z = gaussian_filter1d(z, 3, mode="nearest") - 0.3
        for a, b in _pieces(xy, 4.0 if height is None else 2.0):
            # the face (-z of the model) looks at the road: x goes forwards on the right, backwards on the left
            u, v = (a, b) if r["cote"] > 0 else (b, a)
            A, B = (np.array([xy[t, 0], z[t], -xy[t, 1]]) for t in (u, v))
            l = float(np.linalg.norm(B - A))
            rot = _rotation(B - A, np.array([0.0, 1.0, 0.0]))
            if height is None:
                objects.place("g2r_glissiere", *xy[u], z[u], 0, (l / 4, 1, 1), rot)
            else:  # centred box, moved back by half its thickness
                m = (xy[u] + xy[v]) / 2 + right[i[0] + min(int(f[a]), len(i) - 1)] * r["cote"] * 0.25
                objects.place(
                    "g2r_mur", *m, (z[u] + z[v]) / 2, 0, (l * 1.04 / 2, max(height[a : b + 1].max() + 0.3, 0.8), 1), rot
                )
            metres[r["genre"]] += l
    return metres


def ign_road(p: Array, sections: list) -> tuple[Array, Array]:
    """(width of the roadway, importance) of the BD TOPO road each profile follows; nan if none."""
    n = len(p)
    width, importance, best = np.full(n, np.nan), np.full(n, np.nan), np.full(n, 6.0)
    for prop, g in sections:
        for q in scenery._lines(g):
            q = scenery._resample(q, 4.0)
            if ((q.max(0) < p.min(0) - 6) | (q.min(0) > p.max(0) + 6)).any() or prop.get("nature") not in (
                "Route à 1 chaussée",
                "Route à 2 chaussées",
                "Rond-point",
            ):
                continue
            t = np.gradient(q, axis=0)
            d, j = scenery.cKDTree(q).query(p, distance_upper_bound=6.0)
            j = np.minimum(j, len(q) - 1)
            u = np.gradient(p, axis=0)
            aligned = np.abs((t[j] * u).sum(1)) > 0.87 * np.linalg.norm(t[j], axis=1) * np.linalg.norm(u, axis=1)
            ok = np.isfinite(d) & aligned & (d < best)
            best[ok] = d[ok]
            width[ok] = prop.get("largeur_de_chaussee") or np.nan
            importance[ok] = int(prop.get("importance") or 6)
    return width, importance


def road_paint(
    choice: str, p: Array, mapped_road: tuple[Array, Array] | None, s: Array, crossing: Callable[[int], Array]
) -> tuple[Array, dict[int, Array]]:
    """(style of the centre line: 0 none, 1 dashes, 2 solid; edge lines), per profile.

    mapped_road: width and importance from ign_road; crossing(side): profiles in front of a junction on that side."""
    n = len(p)
    if choice not in PAINT_MODES:
        raise ValueError(f"marquage inconnu : {choice} ({', '.join(PAINT_MODES)})")
    centre_line, edge_line = np.full(n, choice in ("axe", "complet")), np.full(n, choice == "complet")
    if choice == "auto":
        centre_line = np.nan_to_num(mapped_road[0]) >= 5.5
        edge_line = centre_line & (np.nan_to_num(mapped_road[1], nan=6) <= 3)
    heading = np.unwrap(np.arctan2(np.gradient(p[:, 1]), np.gradient(p[:, 0])))
    bend = np.abs(gaussian_filter1d(np.gradient(heading), 4)) / STEP > 1 / 150
    style = np.where(centre_line, np.where(maximum_filter1d(bend.astype(np.uint8), 31) > 0, 2, 1), 0)
    return style, {c: edge_line & ~crossing(c) for c in (-1, 1)}
