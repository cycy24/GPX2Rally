"""What the application checks by itself, and the report to send with a request for help. No numpy."""

import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from gpx2rally import download, game

ROOT = game.ROOT
TOOLS = (
    "tools/python/python.exe",
    "tools/pwsh/pwsh.exe",
    "tools/dotnet/dotnet.exe",
    "work/bin/bin/retoc.exe",
    "work/bin/bin/acr-mappings.exe",
    "work/bin/acr-additive/acr-additive.exe",
    "work/bin/acr-ref/acr-ref.exe",
    "export/mods/additive/build.ps1",
    "build.ps1",
)
SERVICES = (
    (
        "Relief et cartes de l'IGN",
        "https://data.geopf.fr/wms-r/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=IGNF_LIDAR-HD_MNT_ELEVATION.ELEVATIONGRIDCOVERAGE.LAMB93"
        "&STYLES=&CRS=EPSG:2154&BBOX=652000,6862000,652010,6862010&WIDTH=4&HEIGHT=4&FORMAT=image/x-bil;bits=32",
    ),
    ("Routes OpenStreetMap", "https://overpass-api.de/api/status"),
)


def status(found: tuple[Path | None, str | None], installed: dict) -> dict:
    folder, version = found
    return {
        "jeu": str(folder) if folder else None,
        "version": version,
        "installees": sorted(installed),
        "a_refaire": sorted(d for d, v in installed.items() if version and v != version),
    }


def _check_service(x: tuple[str, str]) -> dict:
    name, url = x
    try:
        download.fetch(url, 20, limit=200)
        return {"nom": name, "bon": True, "detail": "répond"}
    except OSError as e:
        return {
            "nom": name,
            "bon": False,
            "detail": f"ne répond pas ({e}). Vérifiez votre connexion, ou réessayez plus tard",
        }


def _check_disks(folder: Path, work_dir: Path) -> dict:
    """The game and the work folder: same disk, links possible, right to write. Nothing is left in the game."""
    if not game.same_disk(work_dir, folder):
        return {
            "nom": "Dossier de travail",
            "bon": False,
            "detail": f"{work_dir} n'est pas sur le disque du jeu. Laissez la case vide : l'application choisira",
        }
    paks = folder / "acr" / "Content" / "Paks"
    link_probe, write_probe = work_dir / "essai.lien", paks / "zz_g2r_essai.tmp"
    try:
        work_dir.mkdir(parents=True, exist_ok=True)
        link_probe.unlink(missing_ok=True)
        os.link(paks / "global.utoc", link_probe)
        link_probe.unlink()
    except OSError:
        return {
            "nom": "Dossier de travail",
            "bon": False,
            "detail": f"{work_dir} ne convient pas : il faut un disque au format NTFS où vous avez le droit d'écrire",
        }
    try:
        write_probe.write_bytes(b"")
        write_probe.unlink()
    except OSError:
        return {
            "nom": "Dossier du jeu",
            "bon": False,
            "detail": f"Windows interdit d'écrire dans {paks}. Fermez le jeu ; si rien ne change, donnez à votre compte le droit de modifier ce dossier",
        }
    if len(str(work_dir)) > 90 or len(str(ROOT)) > 90:
        return {
            "nom": "Dossier de travail",
            "bon": False,
            "detail": "le chemin est trop long pour Windows. Mettez le logiciel dans un dossier court, par exemple D:\\GPX2Rally",
        }
    return {"nom": "Dossier de travail", "bon": True, "detail": str(work_dir)}


def check(found: tuple[Path | None, str | None]) -> dict:
    folder, version = found
    work_dir = game.work_dir(folder)
    points = [
        {
            "nom": "Assetto Corsa Rally",
            "bon": bool(folder),
            "detail": (
                f"{folder} (version {version})"
                if folder
                else "introuvable : installez-le avec Steam, ou indiquez son dossier ci-dessus"
            ),
        }
    ]
    if folder:
        points.append(_check_disks(folder, work_dir))
        if not version:
            points.append(
                {"nom": "Version du jeu", "bon": False, "detail": "illisible : lancez Steam une fois, puis recommencez"}
            )
    if version:
        known = (work_dir / "mappings" / f"{version}.usmap").is_file()
        points.append(
            {
                "nom": "Version du jeu",
                "bon": True,
                "detail": (
                    "déjà connue"
                    if known
                    else "nouvelle : à la prochaine installation, le jeu s'ouvrira puis se fermera tout seul"
                ),
            }
        )
    missing = [o for o in TOOLS if not (ROOT / o).is_file()]
    points.append(
        {
            "nom": "Fichiers du logiciel",
            "bon": not missing,
            "detail": "complets" if not missing else "manquants : " + ", ".join(missing),
        }
    )
    if (ROOT / TOOLS[0]).is_file():
        r = subprocess.run(
            [str(ROOT / TOOLS[0]), "-c", "import numpy, scipy.spatial, scipy.ndimage, scipy.interpolate, laspy, lazrs"],
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        points.append(
            {
                "nom": "Moteur de calcul",
                "bon": r.returncode == 0,
                "detail": "fonctionne" if r.returncode == 0 else "abîmé : remettez votre copie de sauvegarde",
            }
        )
    for d in dict.fromkeys((work_dir.anchor, ROOT.anchor)):
        free_gb = shutil.disk_usage(d).free / 1e9
        points.append(
            {
                "nom": f"Place sur le disque {d}",
                "bon": free_gb > 5,
                "detail": f"{free_gb:.0f} Go libres" + ("" if free_gb > 5 else " : il en faut au moins 5"),
            }
        )
    with ThreadPoolExecutor(2) as pool:
        points += pool.map(_check_service, SERVICES)
    return {"points": points}


def _anonymous(t: str) -> str:
    """Removes the name of the Windows account from paths."""
    return re.sub(r"(?i)([\\/]users[\\/])[^\\/\r\n\"']+", r"\1...", t)


def report(found: tuple[Path | None, str | None], installed: dict, routes: Path) -> Path:
    """A zip: versions, checks, logs. Not the routes: they tell where one drives."""
    result = ROOT / "work" / "reports"
    result.mkdir(parents=True, exist_ok=True)
    f = result / f"rapport_{datetime.now():%Y-%m-%d_%Hh%Mm%S}.zip"
    info = {
        "etat": status(found, installed),
        "verifications": check(found)["points"],
        "python": sys.version,
        "routes": len(list(Path(routes).glob("*/projet.json"))),
    }
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("etat.json", _anonymous(json.dumps(info, ensure_ascii=False, indent=1).replace("\\\\", "\\")))
        for j in sorted((ROOT / "work" / "logs").glob("*.txt"))[-5:]:
            z.writestr("logs/" + j.name, _anonymous(j.read_text("utf-8", "replace")))
    return f
