"""Local application: import or draw a route, set its start, finish and surface, correct the pace notes, install in the game.

python src/gpx2rally/app.py [--port 8765] [--sans-navigateur] [--routes folder]
"""

import argparse
import json
import re
import sys
import threading
import traceback
import unicodedata
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from gpx2rally import (  # noqa: E402
    callouts,  # noqa: E402
    diagnostics,
    game,
    portable_copy,
)
from gpx2rally.builder import Build  # noqa: E402
from gpx2rally.importer import RUN_OUT, RUN_UP, import_gpx, route_from_clicks  # noqa: E402
from gpx2rally.stage import SURFACES  # noqa: E402

WEB, CACHE = ROOT / "src" / "web", ROOT / "work" / "osm"
FILES = {
    "/": ("index.html", "text/html"),
    "/leaflet.js": ("leaflet.js", "text/javascript"),
    "/leaflet.css": ("leaflet.css", "text/css"),
}
MAX_SIZE = 64 << 20
MAX_CORRECTIONS = 500
SETTINGS = {
    "marquage": ("auto", "aucun", "axe", "complet"),
    "glissieres": ("auto", "ponts", "aucune"),
    "murs": ("auto", "aucun"),
    "public": ("normal", "aucun", "nombreux"),
    "parc": ("auto", "aucun"),
    "bosses": ("reelles", "aucune", "accentuees"),
}  # the first one is a new route's


class Conflict(Exception):
    """The user must confirm: reason = « existe » (it exists) or « corrections » (they would be lost)."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, "utf-8")
    tmp.replace(path)


def read_project(routes: Path, folder: object) -> dict:
    f = routes / str(folder) / "projet.json"
    if not re.fullmatch(r"[a-z0-9_]{1,50}", str(folder)) or not f.is_file():
        raise ValueError("cette route n'existe plus")
    return json.loads(f.read_text("utf-8"))


def list_routes(routes: Path, installed: dict | None = None, version: str | None = None) -> dict:
    result, installed = [], installed or {}
    for f in sorted(routes.glob("*/projet.json"), key=lambda f: -f.stat().st_mtime):
        try:
            p = read_project(routes, f.parent.name)
            result.append(
                {
                    "dossier": f.parent.name,
                    "nom": p["nom"],
                    "lieu": p["lieu"],
                    "longueur": p["arrivee"] - p["depart"],
                    "corrections": len(p.get("corrections", [])),
                    "dans_le_jeu": f.parent.name in installed,
                    "a_refaire": f.parent.name in installed and installed[f.parent.name] != version,
                }
            )
        except (ValueError, KeyError, OSError):
            continue
    return {"routes": result}


def open_route(d: dict, routes: Path) -> dict:
    """A saved route, in the same form as an import, with its automatic pace notes and their corrections."""
    p, notes = read_project(routes, d["dossier"]), None
    f = routes / d["dossier"] / "copilote.json"
    if f.is_file():
        notes = json.loads(f.read_text("utf-8"))
    f = routes / d["dossier"] / "bords.json"
    placed_edges = json.loads(f.read_text("utf-8")) if f.is_file() else []
    end = p["distances"][-1]
    return {
        "dossier": d["dossier"],
        "nom": p["nom"],
        "lieu": p["lieu"],
        "depart": p["depart"],
        "arrivee": p["arrivee"],
        "gps": [],
        "route": p["route"],
        "distances": p["distances"],
        "segments": p["segments"],
        "noms": [],
        "alertes": [],
        "limites": {"depart": RUN_UP, "arrivee": round(end - RUN_OUT, 1)},
        "stats": {"longueur": end, "points_gps": 0},
        "copilote": notes,
        **{c: p.get(c, v[0]) for c, v in SETTINGS.items()},
        "bords": p.get("bords", []),
        "bords_poses": placed_edges,
        "corrections": p.get("corrections", []),
        "mots": {"severites": callouts.SEVERITIES, "modificateurs": callouts.MODIFIERS, "extras": callouts.EXTRAS},
    }


def save_corrections(d: dict, routes: Path) -> dict:
    p, result = read_project(routes, d["dossier"]), []
    if len(d["corrections"]) > MAX_CORRECTIONS:
        raise ValueError("trop de corrections")
    for c in d["corrections"]:
        x = {"distance": round(float(c["distance"]), 1), "action": c["action"]}
        if x["action"] not in ("modifier", "supprimer", "ajouter") or not 0 <= x["distance"] <= p["distances"][-1]:
            raise ValueError("correction invalide")
        if x["action"] != "supprimer":
            severity = c.get("severity")
            mods, words = list(c.get("modifiers") or []), list(c.get("extras") or [])
            if (
                severity
                and (severity not in callouts.SEVERITIES or c.get("direction") not in ("left", "right"))
                or not set(mods) <= set(callouts.MODIFIERS)
                or not set(words) <= set(callouts.EXTRAS)
            ):
                raise ValueError("correction invalide")
            if not severity and not words:
                raise ValueError("choisissez une note ou au moins un mot")
            x.update(
                direction=c["direction"] if severity else None,
                severity=severity or None,
                modifiers=mods if severity else [],
                extras=words,
            )
        result.append(x)
    p["corrections"] = sorted(result, key=lambda x: x["distance"])
    write(routes / d["dossier"] / "projet.json", json.dumps(p, ensure_ascii=False))
    return {"corrections": p["corrections"]}


def folder_for(name: str) -> str:
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", n).strip("_")[:50]


def to_gpx(name: str, route: list) -> str:
    pts = "".join(f'<trkpt lat="{lat:.7f}" lon="{lon:.7f}"/>' for lat, lon in route)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="GPX2Rally" '
        f'xmlns="http://www.topografix.com/GPX/1/1"><trk><name>{escape(name)}</name><trkseg>{pts}</trkseg></trk></gpx>\n'
    )


def save(d: dict, routes: Path) -> dict:
    name, location = str(d["nom"]).strip()[:60], str(d["lieu"]).strip()[:40]
    folder = folder_for(name)
    if not folder or not location:
        raise ValueError("donnez un nom et un lieu à la spéciale")
    route = [(float(a), float(b)) for a, b in d["route"]]
    s = [float(x) for x in d["distances"]]
    start, finish, limits = float(d["depart"]), float(d["arrivee"]), d["limites"]
    if len(route) != len(s) or len(route) < 2:
        raise ValueError("route incomplète")
    if not limits["depart"] <= start <= finish - 200 or finish > limits["arrivee"]:
        raise ValueError("il faut au moins 200 m entre le départ et l'arrivée")
    segments = d["segments"]
    if d["revetement"] != "auto":
        segments = [{"de": 0.0, "a": s[-1], "revetement": d["revetement"]}]
    if any(x["revetement"] not in SURFACES for x in segments):
        raise ValueError("revêtement inconnu")
    target, previous, fixes = routes / folder, {}, {}
    if (target / "projet.json").is_file():
        previous = read_project(routes, folder)
    elif d.get("origine"):  # a route opened again, then renamed: its corrections follow it
        previous = read_project(routes, d["origine"])
    if target.exists() and not d.get("remplacer"):
        raise Conflict("existe", f"une route « {name} » existe déjà")
    settings = {c: d.get(c) or previous.get(c, v[0]) for c, v in SETTINGS.items()}
    for c, v in settings.items():
        if v not in SETTINGS[c]:
            raise ValueError(f"réglage inconnu : {c}")
    project = {
        "format": "route-vers-rally/1",
        "nom": name,
        "lieu": location,
        "depart": start,
        "arrivee": finish,
        "segments": segments,
        **settings,
        "route": route,
        "distances": s,
        "attribution": ["© OpenStreetMap contributors (ODbL)"],
    }
    same = [tuple(p) for p in previous.get("route", [])] == route
    n = len(previous.get("corrections", [])) + len(previous.get("bords", []))
    if same:  # same line: keep the corrections and any other setting
        fixes = {c: v for c, v in previous.items() if c not in project}
    elif n and not d.get("perdre_corrections"):
        raise Conflict(
            "corrections",
            f"le tracé a changé : {n} correction{'s' * (n > 1)} de « {previous['nom']} » ne "
            f"correspond{'ent' * (n > 1)} plus aux virages et ne ser{'ont' if n > 1 else 'a'} pas reprise{'s' * (n > 1)}",
        )
    target.mkdir(parents=True, exist_ok=True)
    if n and not same and (target / "projet.json").is_file():
        write(
            target / "corrections_anciennes.json",
            json.dumps({c: previous.get(c, []) for c in ("corrections", "bords")}, ensure_ascii=False),
        )
    write(target / "projet.json", json.dumps({**project, **fixes}, ensure_ascii=False))
    write(target / "trajet.gpx", to_gpx(name, route))
    if not same:  # pace notes of the former line: made again at the next installation
        (target / "copilote.json").unlink(missing_ok=True)
        (target / "bords.json").unlink(missing_ok=True)
    return {"dossier": folder, "chemin": str(target)}


def save_edges(d: dict, routes: Path) -> dict:
    """Guardrails and walls corrected by hand."""
    p, result = read_project(routes, d["dossier"]), []
    if len(d["bords"]) > MAX_CORRECTIONS:
        raise ValueError("trop de corrections")
    for x in d["bords"]:
        x = {"de": round(float(x["de"]), 1), "a": round(float(x["a"]), 1), "cote": x["cote"], "genre": x["genre"]}
        if x["cote"] not in ("gauche", "droite", "deux") or x["genre"] not in ("rien", "glissiere", "mur"):
            raise ValueError("correction invalide")
        if not 0 <= x["de"] < x["a"] <= p["distances"][-1] or x["a"] - x["de"] < 6:
            raise ValueError("indiquez un début et une fin sur la route, à 6 m d'écart au moins")
        result.append(x)
    p["bords"] = result  # in this order: the last one wins
    write(routes / d["dossier"] / "projet.json", json.dumps(p, ensure_ascii=False))
    return {"bords": result}


def config() -> dict:
    choice, (folder, version) = game.read_settings(), game.find_game()
    return {
        "jeu": str(folder) if folder else None,
        "version": version,
        "jeu_choisi": choice.get("jeu", ""),
        "travail": str(game.work_dir(folder)),
        "travail_choisi": choice.get("travail", ""),
        "a_verifier": not folder or not choice.get("verifie"),
    }


def configure(d: dict, installed: dict) -> dict:
    """Folders set by hand; empty: automatic."""
    updated, path = {}, str(d.get("jeu") or "").strip()
    if path:
        folder = game.game_folder(path)
        if not folder:
            raise ValueError(
                "Assetto Corsa Rally n'est pas dans ce dossier. Dans Steam : clic droit sur le jeu, Gérer, Parcourir les fichiers locaux, puis copiez l'adresse"
            )
        updated["jeu"] = str(folder)
    path = str(d.get("travail") or "").strip().strip('"')
    if path and not Path(path).is_absolute():
        raise ValueError("indiquez le dossier de travail en entier, par exemple D:\\GPX2Rally-work")
    current = game.read_settings()
    changed = (updated.get("jeu", ""), path) != (current.get("jeu", ""), current.get("travail", ""))
    if changed and installed:
        raise ValueError(
            "des routes sont dans le jeu : retirez-les d'abord (« Retirer toutes les routes du jeu »), puis changez les dossiers"
        )
    game.change_settings(jeu=updated.get("jeu"), travail=path, **({"verifie": None} if changed else {}))
    return config()


def check() -> dict:
    r = diagnostics.check(game.find_game())
    game.change_settings(verifie=all(p["bon"] for p in r["points"]))
    return r


class Handler(BaseHTTPRequestHandler):
    routes = ROOT / "routes"
    build, copy_lock = Build(), threading.Lock()
    find_game, installed = staticmethod(game.find_game), staticmethod(game.installed)

    def log_message(self, *a: object) -> None:
        pass

    def _is_local(self) -> bool:
        """Refuses outside web pages that would aim at this server."""
        port = f"{self.server.server_address[1]}"
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}") and origin in (
            None,
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
        )

    def _reply(self, code: int, body: dict | bytes, kind: str = "application/json") -> None:
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if not self._is_local():
            return self._reply(403, {"erreur": "accès refusé"})
        if self.path == "/api/routes":
            return self._reply(200, list_routes(self.routes, self.installed(), self.find_game()[1]))
        if self.path == "/api/construction":
            return self._reply(200, self.build.status())
        if self.path == "/api/etat":
            return self._reply(200, {**diagnostics.status(self.find_game(), self.installed()), "racine": str(ROOT)})
        if self.path == "/api/config":
            return self._reply(200, config())
        if self.path not in FILES:
            return self._reply(404, {"erreur": "introuvable"})
        name, kind = FILES[self.path]
        self._reply(200, (WEB / name).read_bytes(), kind)

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length") or 0)
        if not self._is_local() or self.headers.get("Content-Type") != "application/json" or n > MAX_SIZE:
            self.close_connection = True
            return self._reply(403, {"erreur": "accès refusé"})
        try:
            d = json.loads(self.rfile.read(n))
            if self.path == "/api/importer":
                r = import_gpx(d["gpx"], CACHE)
            elif self.path == "/api/dessiner":
                r = route_from_clicks([(float(a), float(b)) for a, b in d["points"]], CACHE)
            elif self.path == "/api/enregistrer":
                r = save(d, self.routes)
            elif self.path == "/api/ouvrir":
                r = open_route(d, self.routes)
            elif self.path == "/api/corriger":
                r = save_corrections(d, self.routes)
            elif self.path == "/api/bords":
                r = save_edges(d, self.routes)
            elif self.path == "/api/installer":
                self.build.launch(self.routes.resolve() / d["dossier"], read_project(self.routes, d["dossier"])["nom"])
                r = self.build.status()
            elif self.path == "/api/retirer":
                self.build.launch(
                    self.routes.resolve() / d["dossier"], read_project(self.routes, d["dossier"])["nom"], "retirer"
                )
                r = self.build.status()
            elif self.path in ("/api/tout_refaire", "/api/desinstaller"):
                self.build.launch(None, "Toutes les routes", self.path[5:])
                r = self.build.status()
            elif self.path == "/api/verifier":
                r = check()
            elif self.path == "/api/configurer":
                if self.build.status()["en_cours"]:
                    raise ValueError("une installation est en cours : attendez la fin")
                r = configure(d, self.installed())
            elif self.path == "/api/copier":
                with self.copy_lock:
                    r = {"chemin": str(portable_copy.create())}
            elif self.path == "/api/rapport":
                r = {"chemin": str(diagnostics.report(self.find_game(), self.installed(), self.routes))}
            else:
                return self._reply(404, {"erreur": "introuvable"})
            self._reply(200, r)
        except Conflict as e:
            self._reply(409, {"erreur": str(e), "quoi": e.reason})
        except (ValueError, ConnectionError) as e:
            self._reply(400, {"erreur": str(e)})
        except Exception:
            traceback.print_exc()
            self._reply(500, {"erreur": "erreur interne : voir la fenêtre noire de l'application"})


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, two programs would share the same port


def already_open(address: str) -> bool:
    """Our own application already answers at this address."""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(address + "api/etat", timeout=2) as f:
            d = json.load(f)
        return "installees" in d and d.get("racine", str(ROOT)) == str(ROOT)
    except (OSError, ValueError, TypeError):
        return False


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=8765)
    a.add_argument("--sans-navigateur", action="store_true")
    a.add_argument("--routes", type=Path, default=ROOT / "routes")
    a.add_argument("--commande", type=Path, help="essais : script Python lancé à la place de la vraie construction")
    o = a.parse_args()
    Handler.routes = o.routes
    if o.commande:
        Handler.build = Build(
            lambda folder, action: [sys.executable, str(o.commande), str(folder), action], lambda: False
        )
    for port in range(o.port, o.port + 10):  # another program may hold the port
        address = f"http://127.0.0.1:{port}/"
        try:
            server = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            if already_open(address):
                print("L'application est déjà ouverte :", address)
                if not o.sans_navigateur:
                    webbrowser.open(address)
                return
    else:
        sys.exit("ERREUR : aucun port libre. Redémarrez le PC, puis relancez l'application.")
    print(f"GPX2Rally : {address}\nFermez cette fenêtre pour quitter.")
    if not o.sans_navigateur:
        threading.Timer(0.5, webbrowser.open, (address,)).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
