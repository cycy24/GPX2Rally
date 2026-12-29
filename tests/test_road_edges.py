import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import road_edges, scenery, terrain


class Tests(unittest.TestCase):
    def setUp(self):
        n = 300
        self.p = np.column_stack([np.arange(n) * 2.0, np.zeros(n)])  # eastwards: right is south
        self.z, self.k, self.width = np.full(n, 50.0), np.zeros(n), np.full(n, 6.0)
        self.s, self.nowhere = np.arange(n) * 2.0, np.zeros(n, bool)

    def measured(self):
        """A wall on the left from 400 to 440 m, a guardrail on the right from 200 to 300 m."""
        return [
            {
                "genre": "mur",
                "cote": -1,
                "de": 400.0,
                "a": 440.0,
                "offset": np.full(41, 1.0),
                "height": np.full(41, 2.0),
            },
            {
                "genre": "glissiere",
                "cote": 1,
                "de": 200.0,
                "a": 300.0,
                "offset": np.full(101, 0.1),
                "height": np.full(101, 0.8),
            },
        ]

    def plan_edges(self, *remaining, bridge=None, measured=None, **extra):
        return road_edges.plan_edges(
            self.p,
            self.z,
            self.k,
            self.width,
            self.nowhere if bridge is None else bridge,
            [],
            self.s,
            0.0,
            *remaining,
            measured=self.measured() if measured is None else measured,
            **extra
        )

    def test_only_what_exists(self):
        self.assertEqual(self.plan_edges(measured=[]), [])
        r = self.plan_edges()
        self.assertEqual(
            [(x["genre"], x["cote"], x["a"] * 2, x["b"] * 2) for x in r],
            [("mur", -1, 400, 442), ("glissiere", 1, 200, 302)],
        )
        self.assertAlmostEqual(r[0]["offset"][5], 1.0)
        self.assertAlmostEqual(r[1]["offset"][5], road_edges.MEASURED_OFFSET)  # never on the road
        bridge = self.nowhere.copy()
        bridge[120:140] = True  # on the right, already seen; on the left, nothing: we protect
        r = [x for x in self.plan_edges(bridge=bridge) if x["genre"] == "glissiere"]
        self.assertEqual(sorted((x["cote"], x["a"] * 2) for x in r), [(-1, 220), (1, 200)])

    def test_map_does_not_repeat_the_laser(self):
        extra_wall = {
            "genre": "mur",
            "cote": 1,
            "de": 250.0,
            "a": 350.0,
            "offset": np.full(101, 1.0),
            "height": np.full(101, 1.2),
        }
        r = [x for x in self.plan_edges(measured=self.measured() + [extra_wall]) if x["cote"] == 1]
        self.assertEqual(
            [(x["genre"], x["a"] * 2, x["b"] * 2) for x in r], [("glissiere", 200, 302), ("mur", 302, 352)]
        )

    def test_settings_and_exceptions(self):
        def r(**extra):
            return [(x["genre"], x["cote"], x["a"] * 2, x["b"] * 2) for x in self.plan_edges(**extra)]

        self.assertEqual([x[0] for x in r(guardrails="ponts")], ["mur"])
        self.assertEqual(r(guardrails="aucune", walls="aucun"), [])
        x = r(walls="aucun", exceptions=[{"de": 230, "a": 260, "cote": "droite", "genre": "rien"}])
        self.assertEqual((len(x), x[0][3], x[1][2]), (2, 230, 262))
        x = r(walls="aucun", guardrails="aucune", exceptions=[{"de": 500, "a": 540, "cote": "deux", "genre": "mur"}])
        self.assertEqual(sorted(x), [("mur", -1, 500, 542), ("mur", 1, 500, 542)])
        planned = self.plan_edges("aucune", "aucun", [{"de": 500, "a": 540, "cote": "deux", "genre": "mur"}])
        self.assertAlmostEqual(
            road_edges.place(scenery.Objects((0, 0)), planned, self.p, self.z, self.k, self.width, self.flat)["mur"],
            80,
            delta=2,
        )

    @staticmethod
    def flat(q):
        return np.full(np.asarray(q).shape[:-1], 50.0)

    def test_pieces_face_the_road(self):
        o = scenery.Objects((0, 0))
        m = road_edges.place(o, self.plan_edges(), self.p, self.z, self.k, self.width, self.flat)
        self.assertAlmostEqual(m["glissiere"], 100, delta=3)
        for i in o.placed:
            x, y, z, w = i["transform"]["rotation"]
            face = -np.array([2 * (x * z + w * y), 1 - 2 * (x * x + y * y)])  # -z of the model, as (east, south)
            towards_road = -np.sign(i["transform"]["position"][2])
            self.assertGreater(face[1] * towards_road, 0.9, i)
            self.assertGreaterEqual(abs(i["transform"]["position"][2]), 3.3)

    def test_road_paint(self):
        style, edge_line = road_edges.road_paint(
            "complet", self.p, None, self.s, lambda c: self.s < 100 if c > 0 else self.nowhere
        )
        self.assertTrue((style == 1).all())
        flat = lambda q: np.full(np.asarray(q).shape[:-1], 50.0)
        vertices, road, grass, _, _, _, painted = terrain.terrain(
            self.p, self.z, self.k, self.width, flat, (), (style, edge_line)
        )
        a, b, c = (vertices[road[:, i], :2] for i in range(3))
        area = np.abs((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) / 2
        self.assertAlmostEqual(area.sum(), 598 * 6, delta=1)
        expected = road_edges.LINE_WIDTH * (598 * 3 / 13 + 598 + 498)
        self.assertAlmostEqual(area[painted].sum(), expected, delta=expected * 0.03)

    def test_auto(self):
        def t(width):
            return [
                (
                    {"nature": "Route à 1 chaussée", "largeur_de_chaussee": width, "importance": "4"},
                    {"type": "LineString", "coordinates": [[0, 1, 0], [600, 1, 0]]},
                )
            ]

        self.assertFalse(
            road_edges.road_paint("auto", self.p, road_edges.ign_road(self.p, t(4)), self.s, lambda c: self.nowhere)[
                0
            ].any()
        )
        style, edge_line = road_edges.road_paint(
            "auto", self.p, road_edges.ign_road(self.p, t(6)), self.s, lambda c: self.nowhere
        )
        self.assertTrue(style.all() and not edge_line[1].any())


if __name__ == "__main__":
    unittest.main()
