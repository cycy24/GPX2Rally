import math
import random
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import osm
from gpx2rally.importer import distances, import_gpx, route_from_clicks
from gpx2rally.track import LocalPlane, clean_track, read_gpx

R = LocalPlane(45.0, 3.0)


def gpx(pts, speed=15.0, times=True):
    s = distances(pts)
    lines = []
    for (x, y), d in zip(pts, s):
        lat, lon = R.latlon(x, y)
        t = f"<time>{datetime.fromtimestamp(1.7e9 + d / speed, timezone.utc).isoformat().replace('+00:00', 'Z')}</time>"
        lines.append(f'<trkpt lat="{lat:.7f}" lon="{lon:.7f}">{t if times else ""}</trkpt>')
    return '<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>' + "".join(lines) + "</trkseg></trk></gpx>"


def way(ident, nodes, **tags):
    return {
        "id": ident,
        "noeuds": [n for n, _ in nodes],
        "points": [R.latlon(*p) for _, p in nodes],
        "tags": {"highway": "tertiary", **tags},
    }


def along(pts, step):
    s, result, d = distances(pts), [], 0.0
    while d <= s[-1]:
        i = max(j for j in range(len(s) - 1) if s[j] <= d)
        u = (d - s[i]) / (s[i + 1] - s[i])
        result.append(tuple(pts[i][k] + u * (pts[i + 1][k] - pts[i][k]) for k in (0, 1)))
        d += step
    return result


def add_noise(pts, rng, sigma):
    """Correlated noise, like a real GPS's."""
    ex = ey = 0.0
    out = []
    for x, y in pts:
        ex, ey = 0.9 * ex + rng.gauss(0, sigma * 0.44), 0.9 * ey + rng.gauss(0, sigma * 0.44)
        out.append((x + ex, y + ey))
    return out


def max_gap(route, truth):
    def seg(p, a, b):
        d2 = math.dist(a, b) ** 2
        u = min(max(((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / d2, 0), 1)
        return math.dist(p, (a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])))

    return max(min(seg(p, a, b) for a, b in zip(truth, truth[1:])) for p in route)


# road with two hairpins whose arms are 30 m apart, junctions and a parallel road 25 m away
SWITCHBACKS = [
    (0, 0),
    (400, 0),
    (415, 5),
    (420, 15),
    (415, 25),
    (400, 30),
    (100, 30),
    (85, 35),
    (80, 45),
    (85, 55),
    (100, 60),
    (700, 60),
]
WAYS = [
    way(1, list(enumerate(SWITCHBACKS, 100))[:7]),
    way(2, list(enumerate(SWITCHBACKS, 100))[6:], surface="gravel"),
    way(3, [(101, SWITCHBACKS[1]), (201, (900, -10))]),
    way(4, [(301, (90, 85)), (302, (700, 85))], highway="service"),
]


def launch(text, ways=WAYS):
    r = import_gpx(text, None, load=lambda pts, cache: ways)
    return r, [R.xy(*p) for p in r["route"]]


class Tests(unittest.TestCase):
    def test_noisy_hairpins(self):
        for seed in range(12):
            rng = random.Random(seed)
            r, route = launch(gpx(add_noise(along(SWITCHBACKS, 12), rng, 5)))
            self.assertLess(max_gap(route, SWITCHBACKS), 4, seed)
            self.assertAlmostEqual(r["stats"]["longueur"], distances(SWITCHBACKS)[-1], delta=40, msg=seed)

    def test_surfaces(self):
        r, _ = launch(gpx(along(SWITCHBACKS, 12)))
        self.assertEqual([x["revetement"] for x in r["segments"]], ["TarmacSmooth", "GravelHard"])
        self.assertAlmostEqual(r["segments"][0]["a"], distances(SWITCHBACKS)[6], delta=15)
        self.assertEqual(r["segments"][-1]["a"], round(r["distances"][-1], 1))

    def test_outliers(self):
        pts = along(SWITCHBACKS, 12)
        pts[30] = (pts[30][0] + 3000, pts[30][1])
        clean, removed = clean_track(read_gpx(gpx(pts, times=False)), R)
        self.assertEqual(removed, 1)
        # first point entirely wrong (cold start)
        t = gpx(along(SWITCHBACKS, 12)).replace(
            "<trkseg>", '<trkseg><trkpt lat="46" lon="4"><time>2023-11-14T22:13:19Z</time></trkpt>', 1
        )
        r, route = launch(t)
        self.assertLess(max_gap(route, SWITCHBACKS), 4)

    def test_off_osm(self):
        pts = [(0, 0), (1000, 0), (1500, 400), (2000, 400)]
        r, route = launch(
            gpx(along(pts, 12)), [way(1, [(1, (0, 0)), (2, (1000, 0))]), way(2, [(3, (1500, 400)), (4, (2000, 400))])]
        )
        self.assertLess(max_gap(route, pts), 15)
        self.assertGreater(r["stats"]["hors_osm"], 400)
        self.assertTrue(r["alertes"])

    def test_rejected(self):
        for t in ("pas du xml", "<kml/>", "<gpx/>", gpx([(0, 0), (100, 0)])):
            with self.assertRaises(ValueError):
                launch(t)

    def test_drawing(self):
        r = route_from_clicks([R.latlon(0, 4), R.latlon(200, 33), R.latlon(700, 58)], None, load=lambda *a: WAYS)
        self.assertLess(max_gap([R.xy(*p) for p in r["route"]], SWITCHBACKS), 3)
        self.assertAlmostEqual(r["stats"]["longueur"], distances(SWITCHBACKS)[-1], delta=25)
        for clicks in ([(45, 3)], [R.latlon(0, 0), R.latlon(300, 5000)], [R.latlon(0, 0), R.latlon(300, 85)]):
            with self.assertRaises(ValueError):
                route_from_clicks(clicks, None, load=lambda *a: WAYS)

    def test_privacy(self):
        q = osm.query(osm.cells([(45.123456, 3.654321)]))
        self.assertNotIn("45.1234", q)
        self.assertIn("(45.12,3.64,45.14,3.66)", q)


class Fallback(unittest.TestCase):
    def test_ign_map_when_osm_is_down(self):
        import tempfile
        from unittest import mock

        from gpx2rally import osm

        f = {
            "properties": {
                "cleabs": "T1",
                "nature": "Route à 1 chaussée",
                "importance": "4",
                "position_par_rapport_au_sol": "1",
                "nom_collaboratif_gauche": "RTE DU COL",
            },
            "geometry": {"type": "LineString", "coordinates": [[0.4, 45.0, 1], [0.401, 45.0, 1]]},
        }
        v = osm._ign_section(f)
        self.assertEqual((v["tags"]["highway"], v["tags"]["bridge"], v["points"][0]), ("tertiary", "yes", (45.0, 0.4)))
        with tempfile.TemporaryDirectory() as t, mock.patch.object(
            osm, "_download", side_effect=ConnectionError("panne")
        ):
            with mock.patch.object(osm, "_download_ign", return_value=[v]):
                self.assertEqual(osm.load([(45.001, 0.401)], Path(t))[0]["id"], "T1")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(
            osm, "_download", side_effect=ConnectionError("panne")
        ):
            with mock.patch.object(osm, "_download_ign", return_value=[]), self.assertRaises(ConnectionError):
                osm.load([(10.0, 10.0)], Path(t))


if __name__ == "__main__":
    unittest.main()
