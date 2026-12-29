import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import details, point_cloud, scenery


class Tests(unittest.TestCase):
    def setUp(self):
        n = 200
        self.p = np.column_stack([np.arange(n) * 2.0, np.zeros(n)])  # eastwards: right is south
        self.s, self.width, self.right = np.arange(n) * 2.0, np.full(n, 6.0), np.tile([0.0, -1.0], (n, 1))
        self.edge = scenery.RoadEdge(self.p, self.width / 2)
        self.o = scenery.Objects((0.0, 0.0))

    def clearance(self, xy):
        return self.edge(np.asarray(xy))[0]

    @staticmethod
    def flat(xy):
        return np.zeros(np.asarray(xy).shape[:-1])

    def cloud(self):
        """Flat ground; guardrail on the right from 100 to 150 m; bushes on the left from 100 to 150; rock face on the left from 250 to 280."""
        a = np.random.default_rng(0)
        x, y = a.uniform(0, 398, 60000), a.uniform(-7.9, 7.9, 60000)
        z = np.where((x > 250) & (x < 280) & (y > 4.2), 2.5, 0) + a.normal(0, 0.02, 60000)
        ground = np.column_stack([x, y, z, np.full(60000, 2)])
        g = np.column_stack(
            [a.uniform(100, 150, 400), -4.0 + a.normal(0, 0.03, 400), a.uniform(0.6, 0.85, 400), np.ones(400)]
        )
        b = np.column_stack(
            [a.uniform(100, 150, 2000), a.uniform(3.5, 6, 2000), a.uniform(0.2, 2.5, 2000), np.full(2000, 4)]
        )
        return np.vstack([ground, g, b])

    def test_detect_edges(self):
        q = self.cloud()
        r = point_cloud.detect_edges(q, self.p, self.right, self.s, self.width)
        self.assertEqual([(x["genre"], x["cote"]) for x in r], [("glissiere", 1), ("mur", -1)])
        self.assertLess(abs(r[0]["de"] - 100) + abs(r[0]["a"] - 150), 8)
        self.assertAlmostEqual(float(np.median(r[0]["offset"])), 1.0, delta=0.15)
        self.assertLess(abs(r[1]["de"] - 250) + abs(r[1]["a"] - 280), 6)
        self.assertAlmostEqual(float(np.median(r[1]["height"])), 2.5, delta=0.2)
        self.assertGreater(point_cloud.seen_profiles(q, self.p).mean(), 0.97)
        self.assertEqual(point_cloud.detect_edges(np.zeros((0, 4)), self.p, self.right, self.s, self.width), [])
        self.assertFalse(point_cloud.seen_profiles(np.zeros((0, 4)), self.p).any())

    def test_mapped_walls(self):
        r = details.mapped_walls(
            [
                ("wall", np.array([[100.0, 5.0], [140.0, 5.0]]), ""),
                ("fence", np.array([[100.0, 5.0], [140.0, 5.0]]), ""),
                ("wall", np.array([[200.0, 3.5], [200.0, 60.0]]), ""),
            ],
            self.p,
            self.width,
            self.s,
        )  # the last one goes away
        self.assertEqual([(x["genre"], x["cote"], x["de"], x["a"]) for x in r], [("mur", -1, 100, 140)])
        self.assertAlmostEqual(float(r[0]["offset"][10]), 2.0)

    def test_stop_faces_arriving_traffic(self):
        q = np.column_stack([np.full(20, 100.0), np.linspace(0, -38, 20)])  # road coming from the south
        c = [{"p": q, "half": np.full(20, 2.0), "touches": (True, False)}]
        n = details.place_posts(self.o, [("stop", 100.0, -5.0), ("stop", 300.0, 0.0)], self.p, self.edge, c, self.flat)
        self.assertEqual(n, {"stop": 1})  # the second one is ours: not placed
        t = self.o.placed[0]["transform"]
        self.assertAlmostEqual(t["position"][0], 102.7, delta=0.1)  # on the right of whoever drives north
        self.assertAlmostEqual(t["rotation"][1] ** 2, 0.0, delta=0.01)  # facing south

    def test_hedges(self):
        lines = [np.array([[100.0, 8.0], [140.0, 8.0]]), np.array([[200.0, 8.0], [240.0, 8.0]])]
        m, in_hedge = details.hedges(
            self.o, lines, lambda xy: np.where(xy[:, 0] < 170, 1.6, 9.0), self.clearance, self.flat
        )
        self.assertAlmostEqual(m, 40, delta=0.1)  # the second one is 9 m high: those are trees
        self.assertEqual(in_hedge(np.array([[120.0, 8.5], [120.0, 20.0]])).tolist(), [True, False])

    def test_water_and_fences(self):
        square = np.array([[100.0, 10], [130, 10], [130, 40], [100, 40], [100, 10]])
        self.assertGreater(details.water(self.o, [[square]], self.p, self.clearance, self.flat), 100)
        self.assertEqual(details.water(self.o, [[square + [0, 500]]], self.p, self.clearance, self.flat), 0)
        self.assertAlmostEqual(
            details.place_fences(
                self.o, [("fence", np.array([[10.0, 6.0], [50.0, 6.0]]), "")], self.edge, self.clearance, self.flat
            ),
            40,
            delta=0.1,
        )
        self.assertEqual(
            details.place_fences(
                self.o, [("fence", np.array([[10.0, 1.0], [50.0, 1.0]]), "")], self.edge, self.clearance, self.flat
            ),
            0,
        )

    def test_spectators(self):
        def pose(level, ground=self.flat):
            o = scenery.Objects((0.0, 0.0))
            return (
                details.place_spectators(
                    o,
                    level,
                    self.p,
                    self.s,
                    20.0,
                    380.0,
                    self.width,
                    self.edge,
                    self.clearance,
                    np.zeros((0, 2)),
                    ground,
                    np.zeros(200, bool),
                ),
                o,
            )

        self.assertEqual(pose("aucun")[0], 0)
        n, o = pose("nombreux")
        self.assertGreater(n, 8)
        self.assertEqual(n, len(o.placed))
        for i in o.placed:
            self.assertGreaterEqual(abs(i["transform"]["position"][2]), 3 + 13.9)  # on the flat: far from the road
            self.assertEqual(len(i["custom_data"]), 3)
        with self.assertRaises(ValueError):
            pose("foule")


if __name__ == "__main__":
    unittest.main()
