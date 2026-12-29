"""Real bumps, ruts, sags and camber of the road, from the raw laser points of the IGN.

terrain.profile gives a smooth road, flat across. Here is what the laser saw above or below it: nothing is invented, and where
there are too few points the road stays smooth."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

from gpx2rally.aliases import Array

LEVELS = {"aucune": 0.0, "reelles": 1.0, "accentuees": 2.0}  # projet.json, « bosses »
LANES = np.linspace(-1, 1, 5)  # places across the road, as shares of its half width
LENGTH = 0.6  # m, smoothing along the road: a wheel does not feel less, the laser does not see it
FEW = 3.0  # points: with that many a bump is halved, with far more it is kept
OUTLIER = 0.25  # m from the smooth road: not the road
HIGHEST, HIGHEST_RAISED = 0.08, 0.12  # m: as measured, then as built with « accentuees »
FLAT_START, FADE = 35.0, 15.0  # m each side of the start line, then m to reach the full bumps
GROUND = 2


def fine(n: int) -> Array:
    """Rows of the bump grid, in profile numbers: two per profile (1 m)."""
    return np.linspace(0, n - 1, (n - 1) * 2 + 1)


def bumps(
    q: Array | None,
    p: Array,
    right: Array,
    s: Array,
    z: Array,
    slope: Array,
    width: Array,
    start: float,
    bridge: Array,
    level: str = "reelles",
) -> Array | None:
    """Height to add to the smooth road (m): one row per metre, one column per place in LANES. None: smooth road."""
    if level not in LEVELS:
        raise ValueError(f"réglage inconnu : bosses {level} ({', '.join(LEVELS)})")
    if q is None or not len(q) or not LEVELS[level]:
        return None
    n = len(p)
    rows, index = fine(n), np.arange(n)
    axis, across = (np.column_stack([np.interp(rows, index, v[:, c]) for c in (0, 1)]) for v in (p, right))
    height, tilt, half, along = (np.interp(rows, index, v) for v in (z, slope, width / 2, s))
    q = q[q[:, 3] == GROUND]
    far, i = cKDTree(axis).query(q[:, :2])
    side = ((q[:, :2] - axis[i]) * across[i]).sum(axis=1)
    gap = q[:, 2] - height[i] - tilt[i] * side
    ok = (np.abs(side) < half[i] - 0.1) & (far < half[i] + 1) & (np.abs(gap) < OUTLIER)
    i, gap, place = i[ok], gap[ok], (side[ok] / half[i[ok]] + 1) / 2 * (len(LANES) - 1)
    total, count = np.zeros((len(rows), len(LANES))), np.zeros((len(rows), len(LANES)))
    lane = np.minimum(place.astype(int), len(LANES) - 2)
    for j, share in ((lane, 1 - place + lane), (lane + 1, place - lane)):
        np.add.at(total, (i, j), share * gap)
        np.add.at(count, (i, j), share)
    sigma = LENGTH / max(float(np.median(np.diff(along))), 0.1)
    reach = 1 / gaussian_filter1d(np.eye(1, 41, 20)[0], sigma).max()  # the filter averages: back to a number of points
    total, count = (gaussian_filter1d(v, sigma, axis=0, mode="constant") * reach for v in (total, count))
    grid = np.clip(np.clip(total / (count + FEW), -HIGHEST, HIGHEST) * LEVELS[level], -HIGHEST_RAISED, HIGHEST_RAISED)
    keep = np.clip((np.abs(along - start) - FLAT_START) / FADE, 0, 1)  # the game wants a flat start
    deck = np.interp(rows, index, bridge.astype(float)) > 0  # height interpolated there, not measured
    keep = np.minimum(
        keep, np.clip(cKDTree(along[deck][:, None]).query(along[:, None])[0] / FADE, 0, 1) if deck.any() else 1
    )
    return grid * keep[:, None]


def at(grid: Array, share: Array) -> Array:
    """Bumps along a line at `share` of the half width (-1 left edge, 1 right edge), one value per row."""
    place = (np.clip(share, -1, 1) + 1) / 2 * (len(LANES) - 1)
    lane, row = np.minimum(place.astype(int), len(LANES) - 2), np.arange(len(grid))
    return grid[row, lane] * (1 - place + lane) + grid[row, lane + 1] * (place - lane)
