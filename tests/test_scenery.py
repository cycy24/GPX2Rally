import math
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import scenery, terrain


def flat(xy):
    return 50 + 0.02 * np.asarray(xy)[..., 0]


class Tests(unittest.TestCase):
    def setUp(self):
        self.p = np.column_stack([np.arange(0, 400, 2.0), np.zeros(200)])
        self.width = np.full(200, 6.0)
        self.bridge = np.zeros(200, bool)

        def line(nature, *pts):
            return (
                {"nature": nature, "largeur_de_chaussee": 4},
                {"type": "LineString", "coordinates": [[*x, 0] for x in pts]},
            )

        self.map_layer = [
            line("Route à 1 chaussée", (0, 1), (200, 1), (398, 1)),  # our road, shifted
            line("Route à 1 chaussée", (200, 1), (200, 100)),  # junction on the left
            line("Chemin", (300, 1), (330, -60)),  # track on the right
            line("Sentier", (100, 1), (100, 90)),
            line("Route à 1 chaussée", (398, 1), (480, 0)),
        ]
        self.side_roads = scenery.find_side_roads(
            self.map_layer, self.p, flat(self.p), np.zeros(200), self.width, flat, self.bridge
        )

    def test_junctions(self):
        self.assertEqual(
            sorted((c["code"], sum(c["touches"])) for c in self.side_roads),
            [(scenery.TRACK_CODE, 1), ("TarmacSmooth", 1), ("TarmacSmooth", 1)],
        )
        vertices, road, grass, _, codes, drawn_ground, _ = terrain.terrain(
            self.p, flat(self.p), np.zeros(200), self.width, flat, self.side_roads
        )
        m = vertices[grass, :2].mean(axis=1)
        grey = m[codes == "TarmacSmooth"]
        self.assertGreater(grey[grey[:, 0] < 390, 1].min(), 0)  # nothing on the far side of the junction
        self.assertLess(m[codes == scenery.TRACK_CODE][:, 1].max(), 0)
        beyond = grey[(grey[:, 0] > 402) & (grey[:, 0] < 470)]  # the road goes on whole
        self.assertTrue((beyond[:, 1] > 0.3).any() and (beyond[:, 1] < -0.3).any())
        q = np.column_stack([np.full(40, 200.0), np.linspace(0, 80, 40)])
        self.assertLess(np.abs(drawn_ground(q) - flat(q)).max(), 0.05)  # no step

    def test_barriers(self):
        o, edge = scenery.Objects((0, 0)), scenery.RoadEdge(self.p, self.width / 2)
        self.assertEqual(len(scenery.close_junctions(o, self.side_roads, edge, flat, self.p)), 3)
        xy = np.array([[i["transform"]["position"][0], -i["transform"]["position"][2]] for i in o.placed])
        self.assertGreater(edge(xy)[0].min(), 1.5)
        # at the junction (200, 0) the barrier covers the whole width and the sign faces the road (south)
        b = [i for i in o.placed if i["template"] == "g2r_barriere" and abs(i["transform"]["position"][0] - 200) < 8]
        self.assertGreaterEqual(2 * len(b), 5)
        s = next(
            i for i in o.placed if i["template"] == "g2r_interdit" and abs(i["transform"]["position"][0] - 200) < 8
        )
        yaw = 2 * math.atan2(s["transform"]["rotation"][1], s["transform"]["rotation"][3])
        self.assertGreater(math.cos(yaw), 0.95)  # z of the model = south

    def test_polygon(self):
        g = scenery.Raster((0, 0), (20, 20), 1.0)
        m = g.fill([np.array([(2, 2), (12, 2), (12, 8), (2, 8)]), np.array([(4, 4), (6, 4), (6, 6), (4, 6)])])
        self.assertEqual(m.sum(), 60 - 4)
        self.assertTrue(g.read(m, np.array([[3.0, 3.0]]))[0])
        self.assertFalse(g.read(m, np.array([[5.0, 5.0]]))[0])

    def test_rectangle(self):
        t = math.radians(30)
        a = np.array([(-6, -4), (6, -4), (6, 4), (-6, 4)]) @ np.array(
            [[math.cos(t), math.sin(t)], [-math.sin(t), math.cos(t)]]
        )
        c, length, width, angle = scenery.rectangle(a + (100, 50))
        self.assertTrue(np.allclose([*c, length, width], [100, 50, 12, 8]))
        self.assertAlmostEqual(math.sin(angle - t), 0, places=6)


class WithoutLidar(unittest.TestCase):
    def test_plant_woods(self):
        g = scenery.Raster(np.array([0.0, 0.0]), np.array([200.0, 200.0]), 1.0)

        def square(x, y, c):
            return {"type": "Polygon", "coordinates": [[[x, y], [x + c, y], [x + c, y + c], [x, y + c], [x, y]]]}

        h, missing = np.zeros((200, 200)), np.ones((200, 200), bool)
        missing[:, :100] = False  # LiDAR known in the west: nothing is invented there
        zones = [
            ({"nature": "Bois"}, square(50, 50, 100)),
            ({"nature": "Bois"}, square(900, 900, 50)),
            ({"nature": "Vigne"}, square(0, 0, 40)),
        ]
        scenery.plant_woods(h, missing, g, zones, np.random.default_rng(1))
        self.assertEqual(h[:, :98].max(), 0)
        self.assertGreater(scenery.tree_tops(h)[0].sum(), 40)
        self.assertLess(h.max(), 17.1)


if __name__ == "__main__":
    unittest.main()
