import json
import math
import struct
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally.stage import export
from gpx2rally.straight_line import STRAIGHT_LINE


def read_glb(path):
    d = Path(path).read_bytes()
    magic, version, total = struct.unpack_from("<III", d)
    assert (magic, version, total) == (0x46546C67, 2, len(d))
    n = struct.unpack_from("<I", d, 12)[0]
    g = json.loads(d[20 : 20 + n])
    b = d[28 + n :]
    accessors, views = g["accessors"], g["bufferViews"]
    p = struct.unpack_from(f"<{accessors[0]['count'] * 3}f", b, 0)
    pos = [p[i : i + 3] for i in range(0, len(p), 3)]
    prims = {}
    for pr in g["meshes"][0]["primitives"]:
        a = accessors[pr["indices"]]
        ix = struct.unpack_from(f"<{a['count']}I", b, views[a["bufferView"]]["byteOffset"])
        prims[g["materials"][pr["material"]]["name"]] = [ix[i : i + 3] for i in range(0, len(ix), 3)]
    return pos, prims


def height(pos, prims, x, z):
    """(height, material) of the ground under a point, None if there is none."""
    for mat, tris in prims.items():
        for t in tris:
            a, b, c = (pos[i] for i in t)
            d = (b[2] - c[2]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[2] - c[2])
            u = ((b[2] - c[2]) * (x - c[0]) + (c[0] - b[0]) * (z - c[2])) / d
            v = ((c[2] - a[2]) * (x - c[0]) + (a[0] - c[0]) * (z - c[2])) / d
            if min(u, v, 1 - u - v) >= -1e-6:
                return u * a[1] + v * b[1] + (1 - u - v) * c[1], mat
    return None


class Tests(unittest.TestCase):
    def export(self, sp):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        export(sp, Path(d.name))
        return json.loads(Path(d.name, "stage.json").read_text("utf-8")), *read_glb(Path(d.name, "collision.glb"))

    def check(self, sp):
        ir, pos, prims = self.export(sp)
        gates = ir["gates"]
        self.assertEqual(len(gates), len(ir["centreline"]))
        self.assertTrue(all(a["distance"] < b["distance"] for a, b in zip(gates, gates[1:])))
        self.assertEqual([t["type"] for t in ir["timing"]], ["start", "time", "time", "finish"])
        for t in ir["timing"]:
            self.assertEqual(gates[t["gate"]]["distance"], t["distance"])
            # right = forward x up
            f = t["forward"]
            r = [(b - a) / (sp.width / 2) for a, b in zip(t["position"], t["right"])]
            self.assertGreater(-f[2] * r[0] + f[0] * r[2], 0.999)
        for p in gates[1:-1]:
            h, mat = height(pos, prims, p["crossing"][0], p["crossing"][2])
            self.assertEqual(mat, sp.surface)
            self.assertLess(abs(h - p["crossing"][1]), 0.05)
        self.assertEqual(set(prims), {m["gltf_material"] for m in ir["collision"]["meshes"]})
        self.assertEqual(sum(map(len, prims.values())), ir["collision"]["triangles"])
        # faces upwards and mesh without holes: each edge is shared by 2 triangles, except the outline
        edges = {}
        for t in (t for ts in prims.values() for t in ts):
            a, b, c = (pos[i] for i in t)
            self.assertGreater((b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]), 0)
            for e in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                edges[e] = edges.get(e, 0) + 1
        self.assertEqual(set(edges.values()), {1})
        return ir, sum((b, a) not in edges for a, b in edges)

    def test_straight_line(self):
        ir, outline = self.check(STRAIGHT_LINE)
        self.assertEqual(ir["length_m"], 500)
        self.assertLess(outline, 1000)

    def test_sloping_bend(self):
        r = 600
        pts = [(r * math.sin(a / 200), 100 + a / 10, r - r * math.cos(a / 200)) for a in range(0, 300)]
        self.check(replace(STRAIGHT_LINE, line=pts, surface="GravelHard"))

    def test_rejected(self):
        hairpin = [(0, 0, 0), (400, 0, 0), (400, 0, 20), (0, 0, 20)]
        for sp in (
            replace(STRAIGHT_LINE, line=hairpin),
            replace(STRAIGHT_LINE, start=10),
            replace(STRAIGHT_LINE, stop=9999),
            replace(STRAIGHT_LINE, surface="Lave"),
        ):
            with self.assertRaises(ValueError):
                self.export(sp)


if __name__ == "__main__":
    unittest.main()
