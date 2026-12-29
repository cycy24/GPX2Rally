"""Raw points of the IGN's LiDAR HD in a corridor along the road.

The tiles (1 km, ~200 MB) are stored as a tree (COPC): only the pieces that touch the road are requested.
The result (a few MB) is kept on the disk."""

import hashlib
import io
import json
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np
from scipy.ndimage import gaussian_filter1d, uniform_filter1d
from scipy.spatial import cKDTree

from gpx2rally import download
from gpx2rally.aliases import Array, Say

WFS = "https://data.geopf.fr/wfs/ows?"
HALF_WIDTH = 8.0  # m each side of the axis
POINT_SPACING = 0.25  # m between points, roughly: finer levels of the tree are not read
MAX_WASTE = 6_000_000  # useless bytes accepted to save one more request
MIN_INTERVAL = 1.05  # s between two requests: the limit of the service


_last_request = [0.0]


def _open(url: str, params: dict | None = None, byte_range: tuple[int, int] | None = None) -> bytes:
    """Several short tries: the service limits requests and sometimes leaves an answer hanging."""

    def request(_: int, timeout: float) -> bytes:
        time.sleep(max(0.0, _last_request[0] + MIN_INTERVAL - time.monotonic()))
        _last_request[0] = time.monotonic()
        return download.fetch(url, timeout, params, byte_range=byte_range)

    return download.retry(request, range(8, 56, 8), "les points du LiDAR ne se téléchargent pas ({})", first_pause=0)


class _RemoteFile(io.RawIOBase):
    """Remote file read by ranges kept in memory."""

    def __init__(self, url: str) -> None:
        self.url, self.p, self.ranges, self.bytes_read = url, 0, [], 0

    def load(self, a: int, b: int) -> None:
        d = _open(self.url, byte_range=(a, b))
        self.ranges.append((a, d))
        self.bytes_read += len(d)

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.p

    def seek(self, o: int, d: int = 0) -> int:
        self.p = o if d == 0 else self.p + o
        return self.p

    def read(self, n: int = -1) -> bytes:
        for a, d in reversed(self.ranges):
            if a <= self.p and self.p + n <= a + len(d):
                break
        else:
            self.load(self.p, self.p + max(n, 1 << 16))
            a, d = self.ranges[-1]
        r = d[self.p - a : self.p - a + n]
        self.p += len(r)
        return r

    def readinto(self, b: Any) -> int:
        d = self.read(len(b))
        b[: len(d)] = d
        return len(d)


def tile_urls(low: Array, high: Array) -> dict[tuple[int, int], str]:
    """{(km east, km north) of the south-west corner: address of the file}."""
    q = {
        "SERVICE": "WFS",
        "VERSION": "2.0.0",
        "REQUEST": "GetFeature",
        "TYPENAMES": "IGNF_LIDAR-HD_METADONNEE:metadata",
        "SRSNAME": "EPSG:2154",
        "OUTPUTFORMAT": "application/json",
        "COUNT": 1000,
        "BBOX": f"{low[0]:.0f},{low[1]:.0f},{high[0]:.0f},{high[1]:.0f},EPSG:2154",
    }
    result = {}
    for f in json.loads(_open(WFS, q))["features"]:
        x, y = f["properties"]["coordonnees_nw"].split("-")
        if f["properties"].get("url_npl"):
            result[int(x), int(y) - 1] = f["properties"]["url_npl"]
    return result


def _nodes(reader: Any, p: Array) -> list:
    """Pieces of the tree that touch the corridor."""
    from laspy.copc import Bounds, load_octree_for_query

    info = reader.copc_info
    depth = max(1, int(np.ceil(np.log2(info.spacing / POINT_SPACING))) + 1)
    seen = {}
    whole = Bounds(mins=p.min(0) - HALF_WIDTH, maxs=p.max(0) + HALF_WIDTH).ensure_3d(
        reader.header.mins, reader.header.maxs
    )
    tree = cKDTree(p)
    for n in load_octree_for_query(reader.source, info, reader.root_page, whole, range(0, depth)):
        a, b = n.bounds.mins[:2], n.bounds.maxs[:2]
        c, r = (a + b) / 2, np.linalg.norm(b - a) / 2
        i = tree.query_ball_point(c, r + HALF_WIDTH)
        if (
            i
            and (np.linalg.norm(np.maximum(np.maximum(a - p[i], p[i] - b), 0), axis=1) < HALF_WIDTH).any()
            and n.point_count
        ):
            seen[n.offset] = n
    return [seen[o] for o in sorted(seen)]


def _read(url: str, p: Array, tree: cKDTree) -> tuple[Array, int]:
    from laspy.copc import CopcReader

    f = _RemoteFile(url)
    reader = CopcReader(f)
    nodes = _nodes(reader, p)
    ranges = []
    for n in nodes:
        if ranges and n.offset - ranges[-1][1] < MAX_WASTE and n.offset + n.byte_size - ranges[-1][0] < 32 << 20:
            ranges[-1][1] = n.offset + n.byte_size
        else:
            ranges.append([n.offset, n.offset + n.byte_size])
    result, k = [np.zeros((0, 5))], 0
    for a, b in ranges:
        f.ranges = []
        f.load(a, b)
        batch = []
        while k < len(nodes) and nodes[k].offset < b:
            batch.append(nodes[k])
            k += 1
        t = reader._fetch_and_decompress_points_of_nodes(batch)
        q = np.column_stack([t.x, t.y, t.z, np.asarray(t.classification), np.asarray(t.intensity)])
        result.append(q[tree.query(q[:, :2], distance_upper_bound=HALF_WIDTH)[0] < np.inf])
    return np.concatenate(result), f.bytes_read


def corridor(p: Array, cache: Path, say: Say = print) -> Array:
    """(n, 5): east, north, height, class, intensity of the return. Empty where the IGN has no points. Each square kilometre read
    is kept: a failure on the way, or a changed bit of road, does not mean reading everything again."""
    folder = cache / "lidar" / "points"
    folder.mkdir(parents=True, exist_ok=True)
    tree = cKDTree(p)
    cells = sorted(
        {
            (int(x), int(y))
            for d in (
                (0, 0),
                (HALF_WIDTH, HALF_WIDTH),
                (-HALF_WIDTH, -HALF_WIDTH),
                (HALF_WIDTH, -HALF_WIDTH),
                (-HALF_WIDTH, HALF_WIDTH),
            )
            for x, y in (p + d) // 1000
        }
    )
    urls, everything, bytes_read = None, [np.zeros((0, 5))], 0
    for n, c in enumerate(cells):
        o = np.r_[np.array(c) * 1000.0, 0, 0, 0]
        near = p[((p > o[:2] - HALF_WIDTH) & (p < o[:2] + 1000 + HALF_WIDTH)).all(axis=1)]
        key = hashlib.sha1(
            np.round(near[::3], 0).astype(int).tobytes() + f"{HALF_WIDTH} {POINT_SPACING} intensite".encode()
        ).hexdigest()[:12]
        f = folder / f"{c[0]}_{c[1]}_{key}.npz"
        if f.exists():
            everything.append(np.load(f)["q"].astype(float) + o)
            continue
        if urls is None:
            urls = tile_urls(p.min(0) - HALF_WIDTH, p.max(0) + HALF_WIDTH)
        if c not in urls:
            continue
        say(f"  points laser de l'IGN, première fois seulement : zone {n + 1} sur {len(cells)}")
        q, k = _read(urls[c], near, tree)
        bytes_read += k
        tmp = f.with_name(f.stem + ".tmp.npz")
        q = (q - o).astype(np.float32)
        np.savez_compressed(tmp, q=q)
        tmp.replace(f)
        everything.append(
            q.astype(float) + o
        )  # rounded as when read back: the first build and the next ones give the same road
    q = np.concatenate(everything)
    say(
        f"  {len(q) / 1e6:.1f} millions de points laser au bord de la route"
        + (f" ({bytes_read / 1e6:.0f} Mo lus)" if bytes_read else "")
    )
    return q


# --- what the points show at the edge of the road --------------------------------------------------------------------

COLUMN = 0.1  # m, width of the columns across
MAX_OFFSET = 6.0  # m from the edge: further away does not matter for driving
VEGETATION, GROUND, BRIDGE, BUILDING = (3, 4, 5), 2, 17, 6


def _runs(j: Array, valid: Array, gap: float, jump: float) -> list[list[int]]:
    """Pieces [indices] along the road: gaps of at most `gap` m, an offset that varies little."""
    result = []
    for t in np.nonzero(valid)[0]:
        if result and t - result[-1][-1] <= gap and abs(j[t] - np.median(j[result[-1][-8:]])) * COLUMN <= jump:
            result[-1].append(int(t))
        else:
            result.append([int(t)])
    return result


def tarmac(q: Array, p: Array, right: Array) -> tuple[Array, Array]:
    """Distance from the axis to the left and right edges of the tarmac (m, per profile; nan: not seen).

    Tarmac returns two to three times less laser light than grass: the edge is where the intensity of the ground crosses the
    mean of both. Without a clear contrast (village, bare earth), nothing is said."""
    step, n = 0.25, len(p)
    m = int(HALF_WIDTH / step)
    if not len(q):
        return np.full(n, np.nan), np.full(n, np.nan)
    i = cKDTree(p).query(q[:, :2])[1]
    across = ((q[:, :2] - p[i]) * right[i]).sum(axis=1)
    ok = np.isin(q[:, 3], (GROUND, BRIDGE)) & (np.abs(across) < HALF_WIDTH - 0.01) & (q[:, 4] > 0)
    i, c, v = i[ok], ((across[ok] + HALF_WIDTH) / step).astype(int), np.log(q[ok, 4])
    total, nb = np.zeros((n, 2 * m)), np.zeros((n, 2 * m))
    np.add.at(total, (i, c), v)
    np.add.at(nb, (i, c), 1)
    total, nb = (uniform_filter1d(a, 5, axis=0, mode="constant") * 5 for a in (total, nb))
    tone = np.where(nb > 3.5, total / np.maximum(nb, 1), np.nan)
    x, edges = (np.arange(m) + 0.5) * step, []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # profiles without any point: nan
        road = np.nanmedian(tone[:, m - 5 : m + 5], axis=1)
        for t in (tone[:, :m][:, ::-1], tone[:, m:]):
            grass = np.nanpercentile(t[:, (x > 2) & (x < 6)], 75, axis=1)
            threshold, clean = (road + grass) / 2, grass - road > np.log(1.6)
            e = np.full(n, np.nan)
            for j in range(5, m - 1):
                b = (
                    clean & np.isnan(e) & (t[:, j] > threshold) & (t[:, j + 1] > threshold)
                )  # two in a row: a painted line does not count
                share = np.clip((threshold - t[:, j - 1]) / np.maximum(t[:, j] - t[:, j - 1], 1e-6), 0, 1)
                e[b] = (x[j - 1] + np.where(np.isnan(share), 0.5, share) * step)[b]
            edges.append(e)
    return edges[0], edges[1]


def detect_edges(q: Array, p: Array, right: Array, s: Array, width: Array) -> list[dict]:
    """Guardrails, low walls and walls seen in the points q, along the profiles p.

    [{genre, cote, de, a (m), offset (m from the edge of the road, per metre), height (m)}]. Nothing is assumed: no points, nothing.
    """
    if not len(q):
        return []
    i = cKDTree(p).query(q[:, :2])[1]
    v = q[:, :2] - p[i]
    across = (v * right[i]).sum(axis=1)
    along = s[i] - v[:, 0] * right[i, 1] + v[:, 1] * right[i, 0]
    n, m = int(s[-1]) + 1, int(2 * HALF_WIDTH / COLUMN)
    ok = (along >= 0) & (along < n) & (np.abs(across) < HALF_WIDTH - 0.01)
    along, across, z, category = along[ok].astype(int), across[ok], q[ok, 2], q[ok, 3].astype(int)
    column = ((across + HALF_WIDTH) / COLUMN).astype(int)

    # median ground per metre and quarter of a metre
    step = 0.25
    ground_columns = int(2 * HALF_WIDTH / step)
    on_ground = np.isin(category, (GROUND, BRIDGE))
    key = along[on_ground] * ground_columns + ((across[on_ground] + HALF_WIDTH) / step).astype(int)
    o = np.lexsort((z[on_ground], key))
    u, d, c = np.unique(key[o], return_index=True, return_counts=True)
    ground = np.full(n * ground_columns, np.nan)
    ground[u] = z[on_ground][o][d + c // 2]
    ground = ground.reshape(n, ground_columns)
    filled, x = ground.copy(), np.arange(ground_columns)
    for r in range(n):
        b = np.isfinite(ground[r])
        if b.sum() > 3:
            filled[r] = np.interp(x, x[b], ground[r][b])
    height = z - filled[along, ((across + HALF_WIDTH) / step).astype(int)]

    def count_where(choice: Array) -> Array:
        t = np.zeros((n, m))
        np.add.at(t, (along[choice], column[choice]), 1)
        return t

    def window(t: Array, a: int, b: int) -> Array:
        return uniform_filter1d(uniform_filter1d(t, a, axis=0, mode="constant"), b, axis=1, mode="constant") * a * b

    green = np.isin(category, VEGETATION)
    hard = ~green & ~np.isin(category, (GROUND, BRIDGE, BUILDING, 9))
    at_height = (height > 0.4) & (height < 1.3)
    smooth = count_where(hard & at_height)
    near = window(smooth, 5, 5)
    around = window(smooth, 5, 21) - window(smooth, 5, 9)
    leaves = window(count_where(green & at_height), 5, 5)
    above = window(count_where(~green & (height > 1.5) & (height < 4)), 5, 9)
    column_offset = (np.arange(m) + 0.5) * COLUMN - HALF_WIDTH
    half = np.interp(np.arange(n), s, width) / 2
    result = []
    for side in (-1, 1):
        e = column_offset[None] * side - half[:, None]
        zone = (e > -0.8) & (e < MAX_OFFSET) & (column_offset[None] * side > 1.4)
        score = np.where(
            zone & (near >= 5) & (leaves <= 0.5 * near) & (above <= 0.3 * near) & (around <= 0.5 * near), near, 0
        )
        j = score.argmax(axis=1)
        for r in _runs(j, score.max(axis=1) > 0, 8, 0.5):
            if r[-1] - r[0] < 8 or len(r) < 0.6 * (r[-1] - r[0] + 1):
                continue
            t = np.arange(r[0], r[-1] + 1)
            line = gaussian_filter1d(np.interp(t, r, e[r, j[r]]), 3, mode="nearest")
            # thickness and height of the points of this line
            inside = (along >= t[0]) & (along <= t[-1]) & hard & at_height
            w = across[inside] * side - half[along[inside]] - line[along[inside] - t[0]]
            w0 = np.abs(w) < 0.5
            thickness = np.subtract(*np.percentile(w[w0], [85, 15]))
            h = float(np.percentile(height[inside][w0], 75))
            result.append(
                {
                    "genre": "mur" if thickness > 0.3 else "glissiere",
                    "cote": side,
                    "de": float(t[0]),
                    "a": float(t[-1]),
                    "offset": line,
                    "height": np.full(len(t), h),
                    "thickness": float(thickness),
                }
            )

        # retaining wall: the ground rises more than 1.2 m within 50 cm, with measured ground on both sides
        c = np.arange(ground_columns)
        edge_offset = ((c + 0.5) * step - HALF_WIDTH)[None] * side - half[:, None]
        smoothed = np.where(np.isfinite(ground), filled, np.nan)
        rise = np.full((n, ground_columns), np.nan)
        for w in (1, 2, 3):
            shifted = np.full_like(smoothed, np.nan)
            if side > 0:
                shifted[:, :-w] = smoothed[:, w:]
            else:
                shifted[:, w:] = smoothed[:, :-w]
            rise = np.fmax(rise, np.where((shifted - smoothed) >= 2.4 * w * step, shifted - smoothed, np.nan))
        rise = np.where((edge_offset > -0.3) & (edge_offset < MAX_OFFSET) & (rise >= 1.0), rise, 0)
        j = rise.argmax(axis=1)
        for r in _runs(np.where(True, j * step / COLUMN, 0), rise.max(axis=1) > 0, 5, 0.8):
            if r[-1] - r[0] < 5 or len(r) < 0.6 * (r[-1] - r[0] + 1):
                continue
            t = np.arange(r[0], r[-1] + 1)
            result.append(
                {
                    "genre": "mur",
                    "cote": side,
                    "de": float(t[0]),
                    "a": float(t[-1]),
                    "offset": gaussian_filter1d(np.interp(t, r, edge_offset[r, j[r]]), 2, mode="nearest"),
                    "height": gaussian_filter1d(np.interp(t, r, rise[r, j[r]]), 2, mode="nearest"),
                    "thickness": 9.0,
                }
            )
    return sorted(result, key=lambda x: (x["de"], x["cote"]))


def seen_profiles(q: Array, p: Array) -> Array:
    """Profiles with enough points to know whether there is something at the edge, or not."""
    if not len(q):
        return np.zeros(len(p), bool)
    return np.bincount(cKDTree(p).query(q[:, :2])[1], minlength=len(p)) >= 40
