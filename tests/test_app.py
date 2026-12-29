import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import app
from gpx2rally.builder import Build, decode_line

ROUTE = [[45 + i * 4.5e-5, 0.4] for i in range(200)]
DIST = [i * 5.0 for i in range(200)]
FAKE = """
import sys, time
print("== Relief et terrain", flush=True); print("Mesure de la route…", flush=True)
if "lent" in sys.argv[1]: time.sleep(1)
if "rate" in sys.argv[1]: print("ERREUR : l'IGN ne répond pas", file=sys.stderr); sys.exit(1)
print("== Construction"); sys.stdout.flush()
if "casse" in sys.argv[1]: sys.exit(3)
print("== Installation")
"""


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        (d / "faux.py").write_text(FAKE, "utf-8")
        self.routes, self.game_dir = d / "routes", False
        launch = Build(
            lambda folder, action: [sys.executable, str(d / "faux.py"), str(folder), action],
            lambda: self.game_dir,
            d / "logs",
        )
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            type(
                "R",
                (app.Handler,),
                {
                    "routes": self.routes,
                    "build": launch,
                    "find_game": staticmethod(lambda: (d, "2")),
                    "installed": staticmethod(lambda: {"essai": "1"}),
                },
            ),
        )
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, d=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=20)
        c.request(
            "GET" if d is None else "POST",
            "/api/" + path,
            None if d is None else json.dumps(d),
            {"Content-Type": "application/json", **headers},
        )
        r = c.getresponse()
        x = json.loads(r.read())
        c.close()
        return r.status, x

    def save(self, name="Essai", route=ROUTE, **extra):
        return self.call(
            "enregistrer",
            {
                "nom": name,
                "lieu": "Ici",
                "route": route,
                "distances": DIST,
                "depart": 100,
                "arrivee": 700,
                "limites": {"depart": 100, "arrivee": 795},
                "revetement": "auto",
                "segments": [{"de": 0, "a": 995, "revetement": "TarmacSmooth"}],
                **extra,
            },
        )

    def wait_end(self):
        for _ in range(100):
            e = self.call("construction")[1]
            if not e["en_cours"]:
                return e
            time.sleep(0.1)
        self.fail("construction sans fin")

    def test_corrections_never_lost(self):
        self.assertEqual(self.save()[0], 200)
        c = [
            {
                "distance": 300,
                "action": "modifier",
                "severity": "3",
                "direction": "left",
                "modifiers": ["dont_cut"],
                "extras": [],
            }
        ]
        self.assertEqual(self.call("corriger", {"dossier": "essai", "corrections": c})[0], 200)
        f = self.routes / "essai" / "projet.json"
        p = json.loads(f.read_text("utf-8"))
        f.write_text(json.dumps({**p, "autre": 1}), "utf-8")
        self.assertEqual(self.save()[1]["quoi"], "existe")
        self.assertEqual(self.save(remplacer=True, depart=150)[0], 200)  # same line: kept, with the rest
        p = json.loads(f.read_text("utf-8"))
        self.assertEqual((len(p["corrections"]), p["autre"], p["depart"]), (1, 1, 150))
        self.assertEqual(self.save("Copie", origine="essai")[0], 200)  # renamed: they follow
        self.assertEqual(len(self.call("ouvrir", {"dossier": "copie"})[1]["corrections"]), 1)
        reversed_route = ROUTE[::-1]
        code, x = self.save(route=reversed_route, remplacer=True)
        self.assertEqual((code, x["quoi"]), (409, "corrections"))
        self.assertEqual(len(json.loads(f.read_text("utf-8"))["corrections"]), 1)
        self.assertEqual(self.save(route=reversed_route, remplacer=True, perdre_corrections=True)[0], 200)
        self.assertNotIn("corrections", json.loads(f.read_text("utf-8")))
        self.assertTrue((f.parent / "corrections_anciennes.json").is_file())

    def test_road_paint_setting(self):
        self.assertEqual(self.save(marquage="jaune")[0], 400)
        self.assertFalse((self.routes / "essai").exists())
        paint_setting = lambda: self.call("ouvrir", {"dossier": "essai"})[1]["marquage"]
        self.save()
        self.assertEqual(paint_setting(), "auto")
        self.save(remplacer=True, marquage="axe")
        self.assertEqual(paint_setting(), "axe")
        self.save(remplacer=True)  # not given: kept
        self.assertEqual(paint_setting(), "axe")
        f = self.routes / "essai" / "projet.json"
        p = json.loads(f.read_text("utf-8"))
        del p["marquage"]  # route of a former version
        f.write_text(json.dumps(p), "utf-8")
        self.assertEqual(paint_setting(), "auto")

    def test_invalid_corrections(self):
        self.save()
        good = {"distance": 300, "action": "ajouter", "severity": "3", "direction": "left"}
        for wrong in (
            {"action": "x"},
            {"severity": "9"},
            {"direction": "haut"},
            {"extras": ["Nimporte"]},
            {"distance": 5000},
            {"severity": None},
        ):
            self.assertEqual(
                self.call("corriger", {"dossier": "essai", "corrections": [{**good, **wrong}]})[0], 400, wrong
            )
        for folder in ("../essai", "absent", ""):
            for api in ("ouvrir", "installer"):
                self.assertEqual(self.call(api, {"dossier": folder})[0], 400)
        self.assertEqual([r["dossier"] for r in self.call("routes")[1]["routes"]], ["essai"])

    def test_installation(self):
        self.save("Lent")
        self.assertEqual(self.call("installer", {"dossier": "lent"})[0], 200)
        self.assertIn("déjà en cours", self.call("installer", {"dossier": "lent"})[1]["erreur"])
        e = self.wait_end()
        self.assertTrue(e["reussi"])
        self.assertEqual(
            (e["faites"], e["messages"]),
            (["Relief et terrain", "Construction", "Installation"], ["Mesure de la route…"]),
        )
        self.save("Rate")
        self.call("installer", {"dossier": "rate"})
        e = self.wait_end()
        self.assertEqual((e["reussi"], e["erreur"]), (False, "l'IGN ne répond pas"))
        self.save("Casse")
        self.call("installer", {"dossier": "casse"})
        self.assertIn("« Construction »", self.wait_end()["erreur"])
        self.game_dir = True
        self.assertIn("le jeu est ouvert", self.call("installer", {"dossier": "lent"})[1]["erreur"])

    def test_update_and_removal(self):
        self.save()
        x = self.call("routes")[1]["routes"][0]
        self.assertTrue(x["dans_le_jeu"] and x["a_refaire"])
        self.assertEqual(self.call("etat")[1]["a_refaire"], ["essai"])
        for action, d in (("retirer", {"dossier": "essai"}), ("tout_refaire", {}), ("desinstaller", {})):
            self.assertEqual(self.call(action, d)[0], 200)
            self.assertTrue(self.wait_end()["reussi"])
        self.assertEqual(len(list((Path(self.tmp.name) / "logs").glob("*_ok.txt"))), 3)
        self.assertEqual(self.call("retirer", {"dossier": "../x"})[0], 400)

    def test_copy_for_another_pc(self):
        with mock.patch.object(app.portable_copy, "create", return_value=Path("GPX2Rally.zip")):
            self.assertEqual(self.call("copier", {}), (200, {"chemin": "GPX2Rally.zip"}))

    def test_foreign_origin(self):
        for path, d in (("installer", {"dossier": "x"}), ("corriger", {}), ("routes", None), ("construction", None)):
            self.assertEqual(self.call(path, d, Origin="http://mechant.fr")[0], 403)
        self.assertEqual(self.call("installer", {"dossier": "x"}, **{"Content-Type": "text/plain"})[0], 403)

    def test_encodings(self):
        self.assertEqual(decode_line("\x1b[31;1mspéciale\x1b[0m\r\n".encode()), "spéciale")
        self.assertEqual(decode_line("spéciale".encode("cp850")), "spéciale")


if __name__ == "__main__":
    unittest.main()
