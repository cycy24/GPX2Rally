import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import terrain


def smooth(points):
    """Rounded road, one point every 2 m."""
    p = np.array(points, float)
    p, _ = terrain.resample(p, np.zeros(len(p)), 2.0)
    for _ in range(12):
        p[1:-1] = (p[:-2] + 2 * p[1:-1] + p[2:]) / 4
    return terrain.resample(p, np.zeros(len(p)), 2.0)[0]


SWITCHBACKS = smooth(
    [(0, 0), (300, 0), (312, 6), (312, 18), (300, 24), (0, 24), (-12, 30), (-12, 42), (0, 48), (300, 48)]
)


class Tests(unittest.TestCase):
    def hill(self, xy):
        return 100 + 0.12 * np.asarray(xy)[..., 1] + 0.02 * np.asarray(xy)[..., 0]

    def test_hairpins(self):
        n = len(SWITCHBACKS)
        width = np.full(n, 6.0)
        zc = self.hill(SWITCHBACKS)
        vertices, road, grass, *_ = terrain.terrain(SWITCHBACKS, zc, np.zeros(n), width, self.hill)
        tri = np.concatenate([road, grass])
        a, b, c = (vertices[tri[:, i], :2] for i in range(3))
        area = ((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) / 2
        self.assertGreater(area.min(), 0)
        # the road surface is that of a 6 m ribbon, without holes or overlaps
        length = np.linalg.norm(np.diff(SWITCHBACKS, axis=0), axis=1).sum()
        self.assertAlmostEqual(area[: len(road)].sum() / (6 * length), 1, delta=0.03)
        # each inner edge is shared by two triangles
        ar = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
        _, nb = np.unique(ar, axis=0, return_counts=True)
        self.assertLessEqual(nb.max(), 2)
        self.assertLess((nb == 1).sum(), 400)

    def test_axis_and_width_recovered(self):
        """A flat roadway 5 m wide, 1.5 m from the given axis, between two banks."""
        p = np.column_stack([np.arange(0, 600, 2.0), np.zeros(300)])

        def ground(xy):
            e = np.abs(xy[..., 1] + 1.5) - 2.5
            return 50 + np.where(e > 0, np.minimum(e, 3) * 0.8, 0)

        q, d = terrain.centre_on_road(p, ground)
        self.assertLess(np.abs(q[20:-20, 1] + 1.5).max(), 0.6)
        zc, k, width, _ = terrain.profile(q, ground, np.zeros(300, bool))
        self.assertLess(np.abs(zc - 50).max(), 0.05)
        self.assertLess(np.abs(width - 5).max(), 0.8)

    def test_tarmac_seen_by_laser(self):
        """Roadway 4.8 m wide, shifted by 0.6 m, between two flat verges: only the intensity tells it apart."""
        p, rng = np.column_stack([np.arange(0, 600, 2.0), np.zeros(300)]), np.random.default_rng(1)
        xy = np.column_stack([rng.uniform(0, 598, 120000), rng.uniform(-7.5, 7.5, 120000)])
        on_road = np.abs(xy[:, 1] + 0.6) < 2.4  # right = south
        on_road |= np.abs(xy[:, 0] - 300) < 10  # junction: no edge
        tone = np.where(on_road, 950, 2800) * rng.normal(1, 0.15, len(xy)).clip(0.5, 1.5)
        q = np.column_stack([xy, np.full(len(xy), 50.0), np.full(len(xy), 2), tone])
        visible, middle = terrain.visible_road(p, q)
        self.assertLess(np.abs(visible - 4.8).max(), 0.3)
        self.assertLess(np.abs(middle - 0.6).max(), 0.2)
        width = terrain.profile(
            p,
            lambda x: np.full(x.shape[:-1], 50.0),
            np.zeros(300, bool),
            np.full(300, 4.0),
            np.zeros(300, bool),
            visible,
        )[2]
        self.assertLess(np.abs(width - 4.8).max(), 0.3)
        # without contrast or points nothing is claimed: the IGN's width is used
        q[:, 4] = 950
        for nothing in (q, q[:0], None):
            self.assertTrue(np.isnan(terrain.visible_road(p, nothing)[0]).all())

    def test_narrow_road(self):
        """A lane 2.6 m wide is not made wider."""
        p, rng = np.column_stack([np.arange(0, 400, 2.0), np.zeros(200)]), np.random.default_rng(2)
        xy = np.column_stack([rng.uniform(0, 398, 80000), rng.uniform(-7.5, 7.5, 80000)])
        tone = np.where(np.abs(xy[:, 1]) < 1.3, 950, 2800) * rng.normal(1, 0.15, len(xy)).clip(0.5, 1.5)
        visible = terrain.visible_road(p, np.column_stack([xy, np.full(len(xy), 50.0), np.full(len(xy), 2), tone]))[0]
        self.assertLess(np.abs(visible - 2.6).max(), 0.25)
        width = terrain.profile(p, lambda x: np.full(x.shape[:-1], 50.0), np.zeros(200, bool), visible=visible)[2]
        self.assertLess(np.abs(width - 2.6).max(), 0.25)

    def test_bridge(self):
        p = np.column_stack([np.arange(0, 400, 2.0), np.zeros(200)])

        def ground(xy):
            return np.where(np.abs(xy[..., 0] - 200) < 10, 42.0, 50.0)

        zc, *_ = terrain.profile(p, ground, np.zeros(200, bool))
        self.assertLess(np.abs(zc - 50).max(), 0.2)


if __name__ == "__main__":
    unittest.main()
