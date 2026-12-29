"""Road and ground measured on the LiDAR, then a stage ready to export.

tools/python/python src/gpx2rally/terrain.py routes/<name>
"""

import json
import re
import sys
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
from scipy.interpolate import LinearNDInterpolator
from scipy.ndimage import gaussian_filter1d, median_filter, percentile_filter
from scipy.spatial import Delaunay, cKDTree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from gpx2rally import details, lidar, pacenotes, point_cloud, road_edges, road_surface, scenery  # noqa: E402
from gpx2rally.aliases import Array, Say, Surface  # noqa: E402
from gpx2rally.glb import write_glb, write_templates  # noqa: E402
from gpx2rally.osm import load  # noqa: E402
from gpx2rally.stage import GRASS_CODE, PAINT_CODE, Stage, export  # noqa: E402

STEP = 2.0  # m between two profiles across the road
ACROSS = np.arange(-12, 12.01, 0.5)
SHIFTS = np.arange(-2.5, 2.51, 0.5)  # possible shifts of the OSM axis towards the roadway of the LiDAR
DEFAULT_WIDTH, MIN_WIDTH, MAX_WIDTH = 5.5, 2.2, 10.0
EXTRA_WIDTH = 0.7  # m of tarmac beyond the IGN's width, which is rounded to the metre (observed: 0.5 to 0.8)
WIDTH_GAP = 60.0  # m without a visible edge (junction, driveway) filled with the width measured on each side
MAX_CROSS_SLOPE = 0.10
ZONES = ((14.0, 1.5), (45.0, 4.0), (110.0, 10.0), (260.0, 20.0))  # (distance to the edge, step of the ground)
HORIZON = 3000.0


def directions(p: Array) -> tuple[Array, Array]:
    t = np.gradient(p, axis=0)
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    return t, np.column_stack([t[:, 1], -t[:, 0]])  # forward, right (east, north)


def resample(p: Array, u: Array, step: float) -> tuple[Array, Array]:
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    d = np.linspace(0, s[-1], max(2, round(s[-1] / step) + 1))
    return np.column_stack([np.interp(d, s, p[:, 0]), np.interp(d, s, p[:, 1])]), np.interp(d, s, u)


def radius(p: Array) -> Array:
    t, _ = directions(p)
    d = np.gradient(np.unwrap(np.arctan2(t[:, 1], t[:, 0])))
    return STEP / np.maximum(np.abs(gaussian_filter1d(d, 2)), 1e-6)


def _profiles(p: Array, ground: Surface) -> Array:
    _, right = directions(p)
    z = ground(p[:, None, :] + right[:, None, :] * ACROSS[None, :, None])
    if np.isnan(z).any():
        raise ValueError("il manque des altitudes le long de la route (le relief n'est disponible qu'en France)")
    return z


def _plane(z: Array, centre: Array) -> tuple[Array, Array, Array]:
    """Slope across and deviation from the plane of a 4 m strip around each shift (indices of ACROSS)."""
    o = np.arange(-4, 5) * 0.5
    b = z[:, centre[:, None] + np.arange(-4, 5)[None, :]]  # (n, centres, 9)
    m = b.mean(axis=2, keepdims=True)
    k = ((b - m) * o).sum(axis=2) / (o * o).sum()
    return k, np.sqrt(((b - m - k[..., None] * o) ** 2).mean(axis=2)), m[..., 0]


def centre_on_road(p: Array, ground: Surface) -> tuple[Array, Array]:
    """Slides the axis by 2.5 m at most towards the flattest strip, as smoothly as possible (Viterbi)."""
    z, middle = _profiles(p, ground), len(ACROSS) // 2
    k, deviation, _ = _plane(z, middle + np.arange(len(SHIFTS)) - len(SHIFTS) // 2)
    pull_back = np.where(radius(p) < 20, 3.0, 1.0)[:, None]
    cost = (
        np.minimum(deviation / 0.03, 5)
        + np.minimum(np.abs(k) / 0.05, 3) * 0.5
        + pull_back * 0.35 * SHIFTS[None, :] ** 2
    )
    m, total, choice = len(SHIFTS), cost[0], []
    jump = np.abs(np.subtract.outer(np.arange(m), np.arange(m))).astype(float)
    jump = np.where(jump > 1, np.inf, 1.5 * jump)
    for c in cost[1:]:
        t = total[:, None] + jump
        choice.append(t.argmin(axis=0))
        total = t.min(axis=0) + c
    i = [int(total.argmin())]
    for c in reversed(choice):
        i.append(int(c[i[-1]]))
    d = gaussian_filter1d(SHIFTS[np.array(i[::-1])], 5)
    return p + directions(p)[1] * d[:, None], d


def bridges(p: Array, ways: list[dict]) -> Array:
    """Profiles where the road takes a bridge of OpenStreetMap."""
    on_bridge = np.zeros(len(p), bool)
    t, _ = directions(p)
    for v in ways:
        if v["tags"].get("bridge", "no") == "no":
            continue
        q = np.column_stack(lidar.lambert93(*np.array(v["points"]).T))
        for a, b in zip(q, q[1:]):
            n = np.linalg.norm(b - a)
            if n < 0.1:
                continue
            u = (b - a) / n
            along, e = (p - a) @ u, np.abs((p - a) @ np.array([u[1], -u[0]]))
            on_bridge |= (along > -4) & (along < n + 4) & (e < 6) & (np.abs(t @ u) > 0.9)
    return on_bridge


def _continuous(v: Array, valid: Array, window: int = 15) -> Array:
    """Measured values without lone outliers, short gaps filled; nan in the long ones."""
    i, ok = np.arange(len(v)), np.nonzero(valid)[0]
    if len(ok) < 10:
        return np.full(len(v), np.nan)
    r = np.interp(i, ok, median_filter(v[ok], size=window, mode="nearest"))
    j = np.searchsorted(ok, i).clip(1, len(ok) - 1)
    return np.where(np.minimum(np.abs(i - ok[j - 1]), np.abs(ok[j] - i)) * STEP <= WIDTH_GAP / 2, r, np.nan)


def visible_road(p: Array, q: Array | None, window: int = 15) -> tuple[Array, Array]:
    """(width of the tarmac, shift of its middle to the right) per profile, from the laser points; nan: not seen."""
    if q is None:
        return np.full(len(p), np.nan), np.full(len(p), np.nan)
    g, d = point_cloud.tarmac(q, p, directions(p)[1])
    valid = (g + d >= MIN_WIDTH) & (g + d <= MAX_WIDTH)
    return _continuous(g + d, valid, window), _continuous((d - g) / 2, valid, window)


def profile(
    p: Array,
    ground: Surface,
    on_bridge: Array,
    mapped_width: Array | None = None,
    no_lidar: Array | None = None,
    visible: Array | None = None,
    smoothing: float = 5,
) -> tuple[Array, Array, Array, dict]:
    """Height of the axis, cross slope (rise per metre to the right) and width, smooth along the road.
    mapped_width: the IGN's width per profile (nan: unknown), which limits what the relief shows and replaces it without LiDAR.
    smoothing: of the width, in profiles.
    visible: width of the tarmac (visible_road). It comes first: the relief alone takes a flat verge for road."""
    z, middle = _profiles(p, ground), len(ACROSS) // 2
    k, _, m = _plane(z, np.array([middle]))
    zc, k = m[:, 0], np.clip(k[:, 0], -MAX_CROSS_SLOPE, MAX_CROSS_SLOPE)
    # hole under a bridge OSM does not know: the ground drops or rises by more than 25 %
    dips = np.zeros(len(p), bool)
    steep = np.nonzero(np.abs(np.diff(zc)) / STEP > 0.25)[0]
    if len(steep):
        for g in np.split(steep, np.nonzero(np.diff(steep) > 30)[0] + 1):
            dips[max(g[0] - 1, 0) : g[-1] + 3] = True
    filled = ~(on_bridge | dips)
    if filled.sum() < 2:
        raise ValueError("altitude de la route incohérente")
    i = np.arange(len(p))
    zc, k = np.interp(i, i[filled], zc[filled]), np.interp(i, i[filled], k[filled])
    k = gaussian_filter1d(k, 8 / STEP)
    zc = gaussian_filter1d(zc, 4 / STEP)

    right, left = np.full(len(p), np.nan), np.full(len(p), np.nan)
    outside = np.abs(z - zc[:, None] - k[:, None] * ACROSS) > 0.10
    for j in range(4, len(ACROSS) // 2):  # from 2 m off the axis
        d = outside[:, middle + j] & outside[:, min(middle + j + 1, len(ACROSS) - 1)] & np.isnan(right)
        g = outside[:, middle - j] & outside[:, max(middle - j - 1, 0)] & np.isnan(left)
        right[d], left[g] = j * 0.5 - 0.25, j * 0.5 - 0.25
    width = np.where(np.isnan(right), 2 * left, np.where(np.isnan(left), 2 * right, left + right))
    measured_mask = ~np.isnan(width) & filled
    if mapped_width is not None:
        measured_mask &= ~(no_lidar & np.isfinite(mapped_width))
        width = np.fmin(width, mapped_width + EXTRA_WIDTH)
    width = np.where(
        measured_mask,
        width,
        (
            DEFAULT_WIDTH
            if mapped_width is None
            else np.where(np.isnan(mapped_width), DEFAULT_WIDTH, mapped_width + EXTRA_WIDTH)
        ),
    )
    width = percentile_filter(np.clip(width, MIN_WIDTH, MAX_WIDTH), 25, size=21, mode="nearest")
    if visible is not None:
        width = np.where(np.isnan(visible), width, np.clip(visible, MIN_WIDTH, MAX_WIDTH))
        measured_mask = np.isfinite(visible)
    return (
        zc,
        k,
        gaussian_filter1d(width, smoothing),
        {"seen": float(measured_mask.mean()), "dips": int((dips & ~on_bridge).sum() * STEP)},
    )


def _grid(low: Array, high: Array, step: float) -> Array:
    x = np.arange(np.floor(low[0] / step), np.ceil(high[0] / step) + 1) * step
    y = np.arange(np.floor(low[1] / step), np.ceil(high[1] / step) + 1) * step
    return np.stack(np.meshgrid(x, y), axis=-1).reshape(-1, 2)


def _facing_up(p: Array, tri: Array) -> Array:
    a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    tri = np.where((area < 0)[:, None], tri[:, [0, 2, 1]], tri)
    return tri[np.abs(area) > 1e-4]


def terrain(
    p: Array,
    zc: Array,
    k: Array,
    width: Array,
    ground: Surface,
    side_roads: Sequence[dict] = (),
    paint: tuple | None = None,
    bumps: Array | None = None,
) -> tuple:
    """Vertices (east, north, height), triangles of road and grass, and the profile nearest to each triangle of road.
    The edges of the road are real edges of the mesh; the ground meets the LiDAR 2.5 m from the edge.
    side_roads: from scenery.find_side_roads, drawn into the ground in the same way.
    paint: (style of the centre line, {side: edge line}) from road_edges.road_paint, None without paint.
    bumps: fine relief of the road (road_surface.bumps), None for a smooth road."""
    _, right = directions(p)
    n, half = len(p), width / 2
    fine = np.linspace(0, n - 1, (n - 1) * 8 + 1)
    axis = np.column_stack([np.interp(fine, np.arange(n), p[:, c]) for c in (0, 1)])
    tree = cKDTree(axis)
    nearest = np.rint(fine).astype(int)

    def band(offset: float, side: int, inset: float) -> tuple[Array, Array]:
        q = p + right * ((half + offset) * side)[:, None]
        return q, tree.query(q)[0] > half + offset - inset  # false: folded over the other arm of a hairpin

    row_kind, place = None, None
    edge_bump = {c: 0.0 if bumps is None else road_surface.at(bumps, np.full(len(bumps), c))[::2] for c in (-1, 1)}
    if paint is None and bumps is None:
        pts, alt = [p], [zc]
        for c in (-1, 1):
            q, ok = band(0.0, c, 0.15)
            pts.append(q[ok])
            alt.append((zc + k * half * c)[ok])
    else:  # one row per metre, and two per painted line
        f = road_surface.fine(n)
        pf, df = (np.column_stack([np.interp(f, np.arange(n), v[:, c]) for c in (0, 1)]) for v in (p, right))
        zf, kf, hf = (np.interp(f, np.arange(n), v) for v in (zc, k, half))
        pts, alt, row_kind, place = [], [], [], []
        t = road_edges.LINE_WIDTH / 2
        rows = [(3, -hf), (4, hf)] + (
            [(0, np.zeros(len(f)))] if paint is None else [(0, np.full(len(f), -t)), (0, np.full(len(f), t))]
        )
        if bumps is not None:
            rows += [(5, -hf / 2), (6, hf / 2)]
        if paint is not None and any(v.any() for v in paint[1].values()):
            for num, c in ((1, -1), (2, 1)):
                rows += [
                    (num, c * (hf - road_edges.EDGE_LINE_OFFSET)),
                    (num, c * (hf - road_edges.EDGE_LINE_OFFSET - road_edges.LINE_WIDTH)),
                ]
        for num, e in rows:
            q = pf + df * e[:, None]
            ok = tree.query(q)[0] > np.abs(e) - (0.15 if num in (3, 4) else 0.05)
            pts.append(q[ok])
            alt.append((zf + kf * e + (0 if bumps is None else road_surface.at(bumps, e / hf)))[ok])
            row_kind.append(np.full(ok.sum(), num))
            place.append(f[ok])
        row_kind, place = np.concatenate(row_kind), np.concatenate(place)
    n_road = sum(map(len, pts))
    side_edges = [scenery.RoadEdge(c["p"], c["half"]) for c in side_roads]

    def side_of(q: Array) -> tuple[Array, Array]:
        d, i = tree.query(q)
        return np.sign(((q - axis[i]) * right[nearest[i]]).sum(axis=1)), (i > 0) & (i < len(axis) - 1)

    def in_side_road(j: int, q: Array, margin: float) -> Array:
        """Points within margin of the edge of side road j, without spilling over to the far side of a junction."""
        c, b, m = side_roads[j], side_edges[j], np.zeros(len(q), bool)
        i = np.nonzero(((q > b.axis.min(0) - 12) & (q < b.axis.max(0) + 12)).all(axis=1))[0]
        if not len(i):
            return m
        m[i] = b(q[i])[0] < margin
        for touches, end, witness in (
            (c["touches"][0], c["p"][0], c["p"][1:4]),
            (c["touches"][1], c["p"][-1], c["p"][-4:-1]),
        ):
            i = np.nonzero(m)[0]
            i = i[np.linalg.norm(q[i] - end, axis=1) < 14] if touches else i[:0]
            if len(i):
                side, along = side_of(q[i])  # at the end of the route the road goes on: nothing to cut
                m[i[along & (side != np.sign(side_of(witness)[0].sum()))]] = False
        return m

    def on_side_road(q: Array, margin: float, up_to: int | None = None) -> Array:
        """Points within margin of the edge of a side road (the first `up_to`)."""
        m = np.zeros(len(q), bool)
        for j in range(len(side_roads) if up_to is None else up_to):
            m |= in_side_road(j, q, margin)
        return m

    def from_our_edge(q: Array) -> Array:
        d, i = tree.query(q)
        return d - half[nearest[i]]

    for j, c in enumerate(side_roads):
        for e in (-1, 0, 1):
            q = c["p"] + c["right"] * (c["half"] * e)[:, None]
            ok = (from_our_edge(q) > 0.7) & ~on_side_road(q, 0.4, j) & (side_edges[j](q)[0] > (-0.15 if e else -99))
            pts.append(q[ok])
            alt.append((c["z"] + c["k"] * c["half"] * e)[ok])
        for e in (-1, 1):
            q = c["p"] + c["right"] * ((c["half"] + 1.2) * e)[:, None]
            ok = (from_our_edge(q) > 1.4) & ~on_side_road(q, 0.5)
            at_edge = c["z"] + c["k"] * c["half"] * e
            pts.append(q[ok])
            alt.append(np.clip(ground(q), at_edge - 0.7, at_edge + 0.7)[ok])
    for e, tolerance in ((1.0, 0.7), (2.5, 3.0)):
        for c in (-1, 1):
            q, ok = band(e, c, 0.3)
            ok &= ~on_side_road(q, 0.4)
            edge = zc + k * half * c + edge_bump[c]
            pts.append(q[ok])
            alt.append(np.clip(ground(q), edge - tolerance, edge + tolerance)[ok])
    inner = 3.2
    for limit, step in ZONES:
        g = _grid(p.min(0) - limit - 10, p.max(0) + limit + 10, step)
        d, i = tree.query(g, distance_upper_bound=limit + 10)
        ok = np.isfinite(d)
        g, d, i = g[ok], d[ok], i[ok]
        d = d - half[nearest[i]]
        g = g[(d > inner) & (d <= limit)]
        g = g[~on_side_road(g, 1.8)]
        pts.append(g)
        alt.append(ground(g))
        inner = limit
    xy, z = np.concatenate(pts), np.concatenate(alt)
    kept = np.isfinite(z)
    if not kept[:n_road].all():
        raise ValueError("altitude de la route incohérente")
    xy, z = xy[kept], z[kept]
    triangulation = Delaunay(xy - xy.mean(0))
    tri = _facing_up(xy, triangulation.simplices)
    longest = np.max(
        [np.linalg.norm(xy[tri[:, a]] - xy[tri[:, b]], axis=1) for a, b in ((0, 1), (1, 2), (2, 0))], axis=0
    )
    tri = tri[longest < 45]  # outside the corridor: nothing
    d, i = tree.query(xy[tri].mean(axis=1))
    i = nearest[i]
    road = (tri < n_road).all(axis=1) & (d < half[i])
    around, codes = tri[~road], np.full((~road).sum(), GRASS_CODE, dtype=object)
    middle = xy[around].mean(axis=1)
    for j in reversed(range(len(side_roads))):  # tarmac ones last: they win
        codes[in_side_road(j, middle, 0.0)] = side_roads[j]["code"]
    painted = np.zeros(int(road.sum()), bool)
    if paint is not None:
        t = tri[road]
        r, x = row_kind[t], place[t].mean(axis=1)
        j = np.minimum(np.rint(x).astype(int), n - 1)
        m = r[:, 0]
        ribbon = (r == m[:, None]).all(axis=1) & (np.ptp(place[t], axis=1) <= 1.01)
        style = paint[0][j]
        dash = (x * STEP) % road_edges.CYCLE < road_edges.DASH
        painted = ribbon & (
            ((m == 0) & ((style == 2) | ((style == 1) & dash)))
            | ((m == 1) & paint[1][-1][j])
            | ((m == 2) & paint[1][1][j])
        )
    height, centre = LinearNDInterpolator(triangulation, z), xy.mean(0)
    return (
        np.column_stack([xy, z]),
        tri[road],
        around,
        i[road],
        codes,
        lambda q: height(np.asarray(q) - centre),
        painted,
    )


def horizon(p: Array, ground: Surface) -> tuple[Array, Array]:
    """Relief up to 3 km, coarse and light, drawn only."""
    tree, pts, before = cKDTree(p), [], -1.0
    for limit, step in ((180.0, 60.0), (700.0, 30.0), (HORIZON, 90.0)):
        g = _grid(p.min(0) - limit, p.max(0) + limit, step)
        d = tree.query(g, distance_upper_bound=limit)[0]
        pts.append(g[np.isfinite(d) & (d > before)])
        before = limit
    xy = np.concatenate(pts)
    z = ground(xy)
    xy, z = xy[np.isfinite(z)], z[np.isfinite(z)]
    return np.column_stack([xy, z]), _facing_up(xy, Delaunay(xy - xy.mean(0)).simplices)


START_SEARCH = 300.0  # m: beyond, the chosen start is kept


def identifier(text: str) -> str:
    n = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "G2r" + "".join(m[:1].upper() + m[1:] for m in re.findall(r"[a-z0-9]+", n.lower()))


def good_start(p: Array, zc: Array, width: Array, s: Array, d: float) -> bool:
    """The game needs a straight, nearly level and wide enough start: 30 m before and after the line."""
    i = (s >= d - 30) & (s <= d + 30)
    a, b = p[i][0], p[i][-1]
    u = (b - a) / np.linalg.norm(b - a)
    sagitta = np.abs((p[i] - a) @ np.array([u[1], -u[0]])).max()
    return sagitta <= 0.75 and abs(zc[i][-1] - zc[i][0]) / 60 < 0.05 and width[i].min() >= 4.5


def cut_forbidden(
    p: Array, s: Array, zc: Array, k: Array, width: Array, drawn_ground: Surface, objects: scenery.Objects
) -> Callable[[float, float, str], bool]:
    """Tells whether the inside of a turn is dangerous: ditch, bank or solid obstacle right at the edge of the road."""
    _, right = directions(p)
    solids = np.array(
        [
            [o["transform"]["position"][0] + objects.origin[0], objects.origin[1] - o["transform"]["position"][2]]
            for o in objects.placed
            if o["template"].startswith("g2r_arbre") and not o["template"].endswith("_loin")
        ]
        or [[1e9, 1e9]]
    )
    trees = cKDTree(solids)

    def judge(a: float, b: float, direction: str) -> bool:
        i = np.nonzero((s >= a) & (s <= b))[0]
        c = -1 if direction == "left" else 1
        edge = zc[i] + k[i] * c * width[i] / 2
        q = [p[i] + right[i] * ((width[i] / 2 + e) * c)[:, None] for e in (1.0, 1.75)]
        ledge = np.max([np.abs(drawn_ground(x) - edge) for x in q], axis=0) > 0.45
        return bool(len(i)) and bool(ledge.mean() > 0.4 or (trees.query(q[0])[0] < 1.0).any())

    return judge


def build(folder: Path | str, cache: Path = ROOT / "work", say: Say = print) -> dict:
    folder = Path(folder)
    d = json.loads((folder / "projet.json").read_text("utf-8"))
    if d.get("format") != "route-vers-rally/1":
        raise ValueError(f"projet illisible : {folder}")
    latlon = np.array(d["route"])
    p, u = resample(np.column_stack(lidar.lambert93(latlon[:, 0], latlon[:, 1])), np.array(d["distances"]), STEP)
    waypoints = p[::10]
    say("Téléchargement du relief…")
    fine = lidar.Layer(cache / "lidar", 0.5, 500, waypoints, 45)
    base = lidar.Layer(cache / "lidar", 2, 2000, waypoints, 330)
    far = lidar.Layer(cache / "lidar", 25, 10000, waypoints, HORIZON + 100)
    ground = lidar.Ground(fine, base, far)

    say("Mesure de la route…")
    p, shift = centre_on_road(p, ground)
    p, u = resample(p, u, STEP)
    laser = details.laser_points(p, cache, say)
    middle = np.clip(np.nan_to_num(visible_road(p, laser)[1]), -1.5, 1.5)
    p, u = resample(p + directions(p)[1] * gaussian_filter1d(middle, 5)[:, None], u, STEP)
    on_bridge = bridges(p, load([tuple(x) for x in latlon[::20]], cache / "osm"))
    sections = scenery.map_layer("BDTOPO_V3:troncon_de_route", waypoints, cache)
    mapped_road, trees = road_edges.ign_road(p, sections), scenery.tree_layer(p, cache)
    no_lidar = np.isnan(trees.z(p))
    if no_lidar.mean() > 0.05:
        say(
            f"  ATTENTION : pas encore de LiDAR de l'IGN sur {100 * no_lidar.mean():.0f} % de la route : relief moins fin, arbres placés au hasard dans les bois."
        )
    setting = d.get("bosses", "reelles")
    detailed = setting != "aucune"  # less regular edges too
    zc, k, width, measurement = profile(
        p,
        ground,
        on_bridge,
        mapped_road[0],
        no_lidar,
        visible_road(p, laser, 5 if detailed else 15)[0],
        1.5 if detailed else 5,
    )
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    start, finish = float(np.interp(d["depart"], u, s)), float(np.interp(d["arrivee"], u, s))
    finish = min(finish, s[-1] - 160)
    wanted = start
    if not good_start(p, zc, width, s, start):
        tries = [
            x
            for x in np.arange(max(wanted, 80), min(wanted + START_SEARCH, finish - 200), 5)
            if good_start(p, zc, width, s, x)
        ]
        if tries:
            start = float(tries[0])
            say(f"  Départ avancé de {start - wanted:.0f} m : il faut un endroit droit, plat et assez large.")
        else:
            say(
                "  ATTENTION : le départ n'est ni droit ni plat. Si le compte à rebours ne démarre pas dans le jeu, déplacez le départ."
            )

    say("Fabrication du terrain…")
    side_roads = scenery.find_side_roads(sections, p, zc, k, width, ground, on_bridge)

    def crossing(c: int) -> Array:
        q = p + directions(p)[1] * ((width / 2 + 1.0) * c)[:, None]
        return np.any(
            [scenery.RoadEdge(x["p"], x["half"])(q)[0] < 0 for x in side_roads] or [np.zeros(len(p), bool)], axis=0
        )

    paint = road_edges.road_paint(d.get("marquage", "auto"), p, mapped_road, s, crossing)
    has_paint = bool(paint[0].any() or paint[1][-1].any() or paint[1][1].any())
    bumps = road_surface.bumps(laser, p, directions(p)[1], s, zc, k, width, start, on_bridge, setting)
    if bumps is not None:
        say(
            f"  bosses de la chaussée : {100 * np.abs(bumps).mean():.1f} cm en moyenne, {100 * np.abs(bumps).max():.0f} cm au plus"
        )
    vertices, road, grass, profile_of, codes, drawn_ground, painted = terrain(
        p, zc, k, width, ground, side_roads, paint if has_paint else None, bumps
    )
    boundaries = np.interp([x["a"] for x in d["segments"]], u, s)
    names = [x["revetement"] for x in d["segments"]]
    segment_of = np.minimum(np.searchsorted(boundaries, s[profile_of]), len(names) - 1)
    prims = {}
    for j, name in enumerate(names):
        t = road[(segment_of == j) & ~(painted & (name == "TarmacSmooth"))]
        if len(t):
            prims[name] = np.concatenate([prims[name], t]) if name in prims else t
    line = road[painted & (np.array(names)[segment_of] == "TarmacSmooth")]
    if len(line):
        prims[PAINT_CODE] = line
    for name in np.unique(codes.astype(str)):
        t = grass[codes == name]
        prims[name] = np.concatenate([prims[name], t]) if name in prims else t
    origin = np.round(p.mean(axis=0))

    def ir(v: Array) -> Array:
        """(east, north, height) -> x east, y up, z south. Triangles keep their direction seen from above."""
        return np.column_stack([v[:, 0] - origin[0], v[:, 2], origin[1] - v[:, 1]])

    begins = np.r_[0, boundaries[:-1]]
    i0 = int(np.argmin(np.abs(np.array(d["distances"]) - np.interp(start, s, u))))
    sp = Stage(
        id=identifier(d["nom"]),
        name=d["nom"],
        location=d["lieu"],
        location_id=identifier(d["lieu"]),
        country="FR",
        line=ir(np.column_stack([p, zc])).tolist(),
        width=width.tolist(),
        cross_slope=k.tolist(),
        start=start,
        finish=finish,
        stop=finish + 100,
        lat=float(latlon[i0, 0]),
        lon=float(latlon[i0, 1]),
        surfaces=[(float(a), float(b), n) for a, b, n in zip(begins, boundaries, names)],
        attribution=(lidar.ATTRIBUTION, scenery.ATTRIBUTION, *d["attribution"]),
    )
    out_dir = folder / "ir"
    (out_dir / "render").mkdir(parents=True, exist_ok=True)
    say("Décor…")
    points, mapped_lines, water_areas, hedges = details.map_data(latlon, waypoints, cache, say)
    objects, clearance = scenery.build(
        out_dir,
        p,
        width,
        side_roads,
        drawn_ground,
        cache,
        origin,
        say,
        trees=trees,
        hedges=hedges,
        water_outlines=water_areas,
    )
    say("Glissières et murs, d'après les points laser de l'IGN…")
    measured, seen = details.detect_edges(
        laser,
        p,
        directions(p)[1],
        s,
        width,
        say,
        d.get("glissieres", "auto") == "auto" or d.get("murs", "auto") == "auto",
    )
    planned = road_edges.plan_edges(
        p,
        zc,
        k,
        width,
        on_bridge,
        side_roads,
        s,
        start,
        d.get("glissieres", "auto"),
        d.get("murs", "auto"),
        [{**x, "de": float(np.interp(x["de"], u, s)), "a": float(np.interp(x["a"], u, s))} for x in d.get("bords", [])],
        measured + details.mapped_walls(mapped_lines, p, width, s),
        seen,
    )
    (folder / "bords.json").write_text(
        json.dumps(
            [
                {
                    "genre": x["genre"],
                    "cote": "gauche" if x["cote"] < 0 else "droite",
                    "de": round(float(np.interp(s[x["a"]], s, u)), 1),
                    "a": round(float(np.interp(s[x["b"] - 1], s, u)), 1),
                }
                for x in planned
            ]
        ),
        "utf-8",
    )
    m = road_edges.place(objects, planned, p, zc, k, width, drawn_ground)
    say(
        f"  {m['glissiere']:.0f} m de glissières, {m['mur']:.0f} m de murs, "
        + (f"lignes peintes sur {STEP * (paint[0] > 0).sum():.0f} m" if has_paint else "pas de ligne peinte")
    )
    details.place(
        objects,
        points,
        mapped_lines,
        water_areas,
        d.get("public", "normal"),
        p,
        s,
        start,
        finish,
        width,
        side_roads,
        clearance,
        drawn_ground,
        on_bridge,
        say,
    )
    write_templates(out_dir / "render" / "objects.glb", objects.shapes)
    grip = np.array([pacenotes.GRIP[names[min(int(j), len(names) - 1)]] for j in np.searchsorted(boundaries, s)])
    pts = np.nonzero(np.diff(np.r_[False, on_bridge, False].astype(int)))[0].reshape(-1, 2)
    notes = pacenotes.pace_notes(
        p,
        s,
        zc,
        start,
        finish,
        grip,
        cut_forbidden(p, s, zc, k, width, drawn_ground, objects),
        [s[j] for j in objects.turnings],
        [(s[a], s[b - 1]) for a, b in pts if s[b - 1] - s[a] > 12],
        [{**c, "distance": float(np.interp(c["distance"], u, s))} for c in d.get("corrections", [])],
    )
    # for the application: the automatic pace notes (it lays the corrections over them), at the distances of projet.json
    auto = notes.pop("auto", notes["tokens"])
    written = [
        {
            **{
                c: j[c]
                for c in ("call", "kind", "direction", "severity", "modifiers", "extras", "distance_call_m")
                if c in j
            },
            "debut": round(float(np.interp(j.get("corner_start_gate", j["gate_distance"]), s, u)), 1),
            "fin": round(float(np.interp(j.get("corner_end_gate", j["gate_distance"]), s, u)), 1),
        }
        for j in auto
    ]
    (folder / "copilote.json").write_text(
        json.dumps({"depart": round(float(np.interp(start, s, u)), 1), "annonces": written}, ensure_ascii=False),
        "utf-8",
    )
    (folder / "copilote.txt").write_text(pacenotes.readable(notes, start), "utf-8")
    say(
        f"  copilote : {sum(j['kind'] == 'corner' for j in notes['tokens'])} virages annoncés, à lire dans copilote.txt"
    )
    r = export(sp, out_dir, (ir(vertices).tolist(), {c: t.tolist() for c, t in prims.items()}), objects.block(), notes)
    vs, vt = horizon(p, ground)
    write_glb(out_dir / "render" / "vista.glb", ir(vs).tolist(), {"vista": vt.tolist()}, "vista")
    slope = np.abs(np.diff(zc)) / np.diff(s)
    say(
        f"  {r['length_m'] / 1000:.2f} km chronométrés, altitude {zc.min():.0f} à {zc.max():.0f} m, pente max {100 * slope.max():.0f} %"
    )
    say(
        f"  largeur {width.min():.1f} à {width.max():.1f} m (médiane {np.median(width):.1f}), goudron vu au laser sur {100 * measurement['seen']:.0f} % de la route"
    )
    say(f"  axe déplacé de {np.median(np.abs(shift)):.1f} m (médiane), {np.abs(shift).max():.1f} m au plus")
    say(
        f"  ponts : {on_bridge.sum() * STEP:.0f} m connus, {measurement['dips']} m déduits ; {len(road) + len(grass)} triangles, horizon {len(vt)}"
    )
    return r


if __name__ == "__main__":
    try:
        build(Path(sys.argv[1]))
    except (ValueError, ConnectionError) as e:
        sys.exit(f"ERREUR : {e}")
