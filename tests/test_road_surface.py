import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import road_surface, terrain

N = 200


class Tests(unittest.TestCase):
    def setUp(self):
        self.p, self.z = np.column_stack([np.arange(N) * 2.0, np.zeros(N)]), np.full(
            N, 50.0
        )  # eastwards: right is south
        self.s, self.width = np.arange(N) * 2.0, np.full(N, 5.0)
        rng = np.random.default_rng(1)
        x, y = rng.uniform(0, 398, 24000), rng.uniform(-3, 3, 24000)  # 10 points per m2
        self.q = np.column_stack(
            [x, y, 50 + self.shape(x) * (y < 0) + rng.normal(0, 0.015, len(x)), np.full(len(x), 2.0), np.ones(len(x))]
        )

    @staticmethod
    def shape(x):
        """A 5 cm bump, 6 m long, at 200 m, on the right only; the same one on the start line, at 60 m."""
        return sum(0.05 * np.exp(-(((x - c) / 2) ** 2)) for c in (60, 200))

    def bumps(self, q=None, bridge=None, level="reelles"):
        return road_surface.bumps(
            self.q if q is None else q,
            self.p,
            terrain.directions(self.p)[1],
            self.s,
            self.z,
            np.zeros(N),
            self.width,
            60.0,
            np.zeros(N, bool) if bridge is None else bridge,
            level,
        )

    def test_real_bump_found(self):
        g = self.bumps()
        self.assertEqual(g.shape, (2 * N - 1, 5))
        self.assertAlmostEqual(g[200, 3], 0.05, delta=0.015)  # right
        self.assertLess(np.abs(g[195:206, 0]).max(), 0.02)  # left
        self.assertLess(np.abs(g[240:]).mean(), 0.008)  # noise of the laser does not become bumps
        np.testing.assert_allclose(self.bumps(level="accentuees"), 2 * g)

    def test_smooth_where_it_must_be(self):
        self.assertEqual(np.abs(self.bumps()[30:90]).max(), 0)  # start
        bridge = np.zeros(N, bool)
        bridge[95:106] = True
        self.assertEqual(np.abs(self.bumps(bridge=bridge)[190:211]).max(), 0)
        self.assertEqual(np.abs(self.bumps(self.q[self.q[:, 0] < 150])[160:]).max(), 0)  # no point there
        for q, level in ((None, "aucune"), (self.q[:0], "reelles")):
            self.assertIsNone(self.bumps(q, level=level))
        with self.assertRaises(ValueError):
            self.bumps(level="enormes")

    def test_in_the_mesh(self):
        """Same road area with and without bumps and paint, no hole, and the height of the bump is in the mesh."""

        def ground(xy):
            return np.full(np.asarray(xy).shape[:-1], 50.0)

        paint = (np.full(N, 2), {-1: np.ones(N, bool), 1: np.ones(N, bool)})
        areas = []
        for marks, g in ((None, None), (None, self.bumps()), (paint, self.bumps())):
            v, road, grass, _, _, height, _ = terrain.terrain(
                self.p, self.z, np.zeros(N), self.width, ground, (), marks, g
            )
            a, b, c = (v[road[:, j], :2] for j in range(3))
            areas.append((((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) / 2).sum())
            tri = np.concatenate([road, grass])
            _, shared = np.unique(
                np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1),
                axis=0,
                return_counts=True,
            )
            self.assertLessEqual(shared.max(), 2)
            self.assertAlmostEqual(
                float(height([[200.0, -1.25]])[0]), 50.0 if g is None else 50 + g[200, 3], delta=0.002
            )
        np.testing.assert_allclose(areas, areas[0], rtol=0.002)


if __name__ == "__main__":
    unittest.main()
