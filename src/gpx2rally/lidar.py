"""Heights of the IGN (LiDAR HD 50 cm, otherwise RGE ALTI), in Lambert-93, kept on the disk."""

import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import ArrayLike

from gpx2rally import download
from gpx2rally.aliases import Array

URL = "https://data.geopf.fr/wms-r/wms?"
LIDAR = "IGNF_LIDAR-HD_MNT_ELEVATION.ELEVATIONGRIDCOVERAGE.LAMB93"
CANOPY = "IGNF_LIDAR-HD_MNH_ELEVATION.ELEVATIONGRIDCOVERAGE.LAMB93"  # trees and buildings above the ground
RGE = "ELEVATION.ELEVATIONGRIDCOVERAGE.HIGHRES"
ATTRIBUTION = "© IGN – LiDAR HD (Etalab 2.0)"


def lambert93(lat: ArrayLike, lon: ArrayLike) -> tuple[Array, Array]:
    """WGS84 (degrees) -> Lambert-93 (east, north)."""
    a, f = 6378137.0, 1 / 298.257222101
    e = math.sqrt(2 * f - f * f)

    def m(p: float) -> float:
        return math.cos(p) / math.sqrt(1 - (e * math.sin(p)) ** 2)

    def t(p: ArrayLike) -> Any:
        return np.tan(math.pi / 4 - p / 2) / ((1 - e * np.sin(p)) / (1 + e * np.sin(p))) ** (e / 2)

    p1, p2, p0 = map(math.radians, (44, 49, 46.5))
    n = math.log(m(p1) / m(p2)) / math.log(t(p1) / t(p2))
    c = a * m(p1) / (n * t(p1) ** n)
    r, g = c * t(np.radians(lat)) ** n, n * np.radians(np.asarray(lon) - 3.0)
    return 700000 + r * np.sin(g), 6600000 + c * t(p0) ** n - r * np.cos(g)


def _request(layer: str, x0: float, y0: float, side: float, n: int) -> Array:
    q = {
        "SERVICE": "WMS",
        "VERSION": "1.3.0",
        "REQUEST": "GetMap",
        "LAYERS": layer,
        "STYLES": "",
        "CRS": "EPSG:2154",
        "BBOX": f"{x0},{y0},{x0 + side},{y0 + side}",
        "WIDTH": n,
        "HEIGHT": n,
        "FORMAT": "image/x-bil;bits=32",
    }

    def request(_: int, timeout: float) -> Array:
        b = download.fetch(URL, timeout, q)
        if len(b) != 4 * n * n:
            raise ValueError(b[:200])
        z = np.frombuffer(b, "<f4").reshape(n, n)
        return np.where((z < -400) | (z > 5000), np.nan, z).astype(np.float32)

    return download.retry(
        request, (20, 20, 60, 90), "le service d'altitude de l'IGN ne répond pas, réessayez plus tard ({})"
    )


class Layer:
    """Square tiles of one resolution. Each tile extends one pixel further, to interpolate without a seam."""

    def __init__(
        self, cache: Path, res: float, side: float, points: Array, radius: float, service: str = LIDAR
    ) -> None:
        self.res, self.side, self.n = res, side, round(side / res) + 2
        p = np.asarray(points)
        keys = set()
        for dx in np.arange(-radius, radius + 1, min(radius, side / 2)):
            for dy in np.arange(-radius, radius + 1, min(radius, side / 2)):
                keys.update(map(tuple, np.floor((p + (dx, dy)) / side).astype(int).tolist()))
        folder = cache / f"{res:g}m"
        folder.mkdir(parents=True, exist_ok=True)

        def read(c: tuple[int, int]) -> Array:
            f = folder / f"{c[0]}_{c[1]}.npy"
            if f.exists():
                return np.load(f)
            x0, y0, span = c[0] * side - res, c[1] * side - res, self.n * res
            z = _request(service, x0, y0, span, self.n)
            if service == LIDAR and np.isnan(z).any():
                z = np.where(np.isnan(z), _request(RGE, x0, y0, span, self.n), z)
            tmp = f.with_suffix(".tmp")
            with open(tmp, "wb") as s:
                np.save(s, z)
            tmp.replace(f)
            return z

        keys = sorted(keys)
        with ThreadPoolExecutor(4) as pool:
            self.tiles = dict(zip(keys, pool.map(read, keys)))

    def z(self, xy: Array) -> Array:
        """Interpolated heights; nan outside the tiles or without data."""
        xy = np.asarray(xy, float)
        result, keys = np.full(len(xy), np.nan), np.floor(xy / self.side).astype(int)
        for c in map(tuple, np.unique(keys, axis=0).tolist()):
            t = self.tiles.get(c)
            if t is None:
                continue
            k = np.nonzero((keys == c).all(axis=1))[0]
            u = (xy[k, 0] - c[0] * self.side) / self.res + 0.5
            v = self.n - 1 - ((xy[k, 1] - c[1] * self.side) / self.res + 0.5)
            i = np.clip(np.floor(u).astype(int), 0, self.n - 2)
            j = np.clip(np.floor(v).astype(int), 0, self.n - 2)
            u, v = u - i, v - j
            result[k] = (t[j, i] * (1 - u) + t[j, i + 1] * u) * (1 - v) + (
                t[j + 1, i] * (1 - u) + t[j + 1, i + 1] * u
            ) * v
        return result


class Ground:
    """Height of the ground: the finest layer available at each point."""

    def __init__(self, *layers: Layer) -> None:
        self.layers = layers

    def __call__(self, xy: Array) -> Array:
        xy = np.asarray(xy, float)
        shape = xy.shape[:-1]
        xy = xy.reshape(-1, 2)
        z = np.full(len(xy), np.nan)
        for c in self.layers:
            k = np.isnan(z)
            if k.any():
                z[k] = c.z(xy[k])
        return z.reshape(shape)
