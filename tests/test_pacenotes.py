import math
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import pacenotes


def road(*pieces):
    """(length, angle in degrees, + = left) -> points every 2 m."""
    heading, p = 0.0, [(0.0, 0.0)]
    for length, angle in pieces:
        n = round(length / 2)
        for _ in range(n):
            heading += math.radians(angle) / n
            p.append((p[-1][0] + 2 * math.cos(heading), p[-1][1] + 2 * math.sin(heading)))
    return np.array(p), np.arange(len(p)) * 2.0


class Tests(unittest.TestCase):
    def notes(self, *m, z=None, **extra):
        p, s = road(*m)
        z = np.zeros(len(s)) if z is None else z(s)
        n = pacenotes.pace_notes(p, s, z, 100.0, s[-1] - 100, np.full(len(s), 0.95), **extra)
        return n["tokens"], s

    def test_direction_and_severity(self):
        j, _ = self.notes((300, 0), (30, 90), (200, 0), (120, -40), (200, 0), (36, 180), (300, 0))
        v = [(x["direction"], x["severity"]) for x in j if x["kind"] == "corner"]
        self.assertEqual([a for a, _ in v], ["left", "right", "left"])
        self.assertIn(v[0][1], "12")
        self.assertIn(v[1][1], "456")
        self.assertEqual(v[2][1], "hairpin")

    def test_order_and_lead(self):
        j, _ = self.notes((300, 0), (30, 60), (10, 0), (30, -60), (300, 0), (30, 60), (300, 0))
        c = [x for x in j if x["kind"] == "corner"]
        self.assertEqual([x["call"] for x in c], [1, 1, 2])  # the first two are linked
        self.assertEqual([x["call"] for x in j], sorted(x["call"] for x in j))
        for x in c:
            self.assertLessEqual(x["gate_distance"], x["corner_start_gate"])
            self.assertLess(x["corner_start_gate"], x["corner_end_gate"])
        self.assertGreater(next(x for x in j if x["kind"] == "distance")["distance_call_m"], 200)

    def test_flat_straight(self):
        j, _ = self.notes((800, 0))
        self.assertEqual([x["kind"] for x in j], ["finish"])

    def test_words(self):
        bump = lambda s: 3 * np.exp(-(((s - 500) / 14) ** 2))
        j, _ = self.notes((1000, 0), z=bump, bridges=[(700, 730)])
        self.assertEqual([x["extras"] for x in j if x["kind"] == "note"][-1], ["OverBridge"])
        self.assertEqual(sum(x["kind"] == "note" for x in j), 2)
        j, _ = self.notes((300, 0), (30, 90), (300, 0), no_cut=lambda *a: True, junctions=[315])
        self.assertEqual((j[0]["modifiers"], j[0]["extras"]), (["dont_cut"], ["AtJunction"]))
        self.assertTrue(pacenotes.readable({"tokens": j}, 100))

    def test_corrections(self):
        m = ((300, 0), (30, 60), (200, 0), (30, -60), (300, 0))
        turns = lambda j: [(x["direction"], x["severity"]) for x in j if x["kind"] == "corner"]
        auto, _ = self.notes(*m)
        a, b = [x for x in auto if x["kind"] == "corner"]
        middle = lambda x: (x["corner_start_gate"] + x["corner_end_gate"]) / 2
        j, _ = self.notes(
            *m,
            corrections=[
                {
                    "distance": middle(a),
                    "action": "modifier",
                    "severity": "hairpin",
                    "direction": "right",
                    "modifiers": ["dont_cut", "long"],
                    "extras": [],
                },
                {"distance": middle(b), "action": "supprimer"},
                {
                    "distance": 430,
                    "action": "ajouter",
                    "severity": None,
                    "direction": None,
                    "modifiers": [],
                    "extras": ["Caution"],
                },
                {"distance": 20, "action": "ajouter", "severity": "2", "direction": "left"},  # before the start
                {"distance": 700, "action": "supprimer"},
            ]
        )  # nothing at that place
        self.assertEqual(turns(j), [("right", "hairpin")])
        self.assertEqual(j[0]["modifiers"], ["long", "dont_cut"])  # in the game's order
        self.assertEqual([x["extras"] for x in j if x["kind"] == "note"], [["Caution"]])
        self.assertEqual([x["call"] for x in j], sorted(x["call"] for x in j))
        p, s = road(*m)
        n = pacenotes.pace_notes(
            p,
            s,
            np.zeros(len(s)),
            100.0,
            s[-1] - 100,
            np.full(len(s), 0.95),
            corrections=[{"distance": middle(b), "action": "supprimer"}],
        )
        self.assertEqual(n["auto"], auto)  # the automatic notes stay known


if __name__ == "__main__":
    unittest.main()
