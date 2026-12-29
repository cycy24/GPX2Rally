"""Runs build.ps1 in the background for the application and follows its steps."""

import os
import re
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOGS = ROOT / "work" / "logs"
STEPS = ("Relief et terrain", "Extraction des modèles du jeu", "Fiche de la spéciale", "Construction", "Installation")
ANSI_COLOURS = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
CAUSES = (  # what the tools say -> what we say
    (r"Fermez le jeu", "le jeu est ouvert. Fermez-le, puis relancez l'installation"),
    (r"(?i)no space left|not enough space|espace insuffisant|disk full", "il n'y a plus assez de place sur le disque"),
    (
        r"(?i)access to the path .* is denied|being used by another process|accès .* refusé",
        "un fichier est utilisé par un autre programme. Fermez le jeu et les autres outils, puis recommencez",
    ),
    (
        r"no game file with the path|KeyNotFoundException",
        "un modèle du jeu est introuvable, sans doute après une mise à jour du jeu",
    ),
)


ACTIONS = {  # action -> (options of build.ps1, title, closing message)
    "installer": (["-Installer"], "Installation de « {} »", "Installée en {s} s. Lancez le jeu et choisissez « {} »."),
    "retirer": ([], "Retrait de « {} »", "« {} » n'est plus dans le jeu. La route reste enregistrée ici."),
    "tout_refaire": (["-Toutes"], "Remise à jour de toutes les routes", "Toutes les routes sont à jour dans le jeu."),
    "desinstaller": (
        ["-Desinstaller"],
        "Retrait de toutes les routes",
        "Le jeu est revenu à son état d'origine. Vos routes restent enregistrées ici.",
    ),
}


def command(folder: Path | str | None, action: str = "installer") -> list[str]:
    route = {"installer": ["-Route", str(folder)], "retirer": ["-Retirer", str(folder)]}.get(action, [])
    return [
        str(ROOT / "tools" / "pwsh" / "pwsh.exe"),
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ROOT / "build.ps1"),
        *route,
        *ACTIONS[action][0],
    ]


def game_running() -> bool:
    r = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq acr.exe", "/NH"],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return b"acr.exe" in r.stdout.lower()


def decode_line(data: bytes) -> str:
    """A line from the tools: UTF-8, or the console's old encoding."""
    try:
        t = data.decode("utf-8")
    except UnicodeDecodeError:
        t = data.decode("cp850")
    return ANSI_COLOURS.sub("", t).rstrip()


def explain(lines: list[str], step: str | None) -> str:
    for l in reversed(lines):
        if "ERREUR :" in l:
            return l.split("ERREUR :", 1)[1].strip()
    for l in reversed(lines):
        for pattern, said in CAUSES:
            if re.search(pattern, l):
                return said
    return (
        f"l'étape « {step} » s'est arrêtée. Le détail est dans le journal ci-dessous"
        if step
        else "la construction n'a pas pu démarrer"
    )


class Build:
    """One build at a time."""

    def __init__(
        self,
        command: Callable[..., list[str]] = command,
        game_running: Callable[[], bool] = game_running,
        logs: Path = LOGS,
    ) -> None:
        self.logs = logs
        self.command, self.game_running, self.lock = command, game_running, threading.Lock()
        self.state = {"en_cours": False, "nom": None}
        self.lines = []

    def launch(self, folder: Path | None, name: str, action: str = "installer") -> None:
        with self.lock:
            if self.state["en_cours"]:
                raise ValueError(f"« {self.state['nom']} » est déjà en cours : attendez la fin")
            if self.game_running():
                raise ValueError("le jeu est ouvert : fermez Assetto Corsa Rally, puis recommencez")
            self.state = {
                "en_cours": True,
                "nom": name,
                "quoi": action,
                "titre": ACTIONS[action][1].format(name),
                "avertissements": [],
                "etape": None,
                "faites": [],
                "messages": [],
                "reussi": None,
                "erreur": None,
            }
            self.lines, self.begin, self.end = [], time.monotonic(), None
        threading.Thread(target=self._follow, args=(folder, action), daemon=True).start()

    def _follow(self, folder: Path | None, action: str) -> None:
        code = None
        try:
            env = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"}
            with subprocess.Popen(
                self.command(folder, action),
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            ) as p:
                for data in p.stdout:
                    self._line(decode_line(data))
            code = p.returncode
        except OSError as e:
            self._line(str(e))
        self._keep_log(action, code)
        with self.lock:
            v = self.state
            if code == 0:
                v["faites"] = v["faites"] + ([v["etape"]] if v["etape"] else [])
            else:
                v["erreur"] = explain(self.lines, v["etape"])
            v.update(en_cours=False, reussi=code == 0)
            self.end = time.monotonic()

    def _keep_log(self, action: str, code: int | None) -> None:
        """The whole log on the disk: the last 20."""
        try:
            self.logs.mkdir(parents=True, exist_ok=True)
            name = f"{datetime.now():%Y-%m-%d_%Hh%Mm%S}_{action}_{'ok' if code == 0 else 'echec'}.txt"
            (self.logs / name).write_text(f"{self.state['titre']}\n" + "\n".join(self.lines), "utf-8")
            for f in sorted(self.logs.glob("*.txt"))[:-20]:
                f.unlink()
        except OSError:
            pass

    def _line(self, l: str) -> None:
        if not l.strip():
            return
        with self.lock:
            self.lines = self.lines[-1999:] + [l]
            v = self.state
            if l.lstrip().startswith("ATTENTION :"):
                v["avertissements"] = v["avertissements"] + [l.split(":", 1)[1].strip()]
            if l.startswith("== "):
                v["faites"] = v["faites"] + ([v["etape"]] if v["etape"] else [])
                v["etape"] = l[3:].strip()
            elif v["etape"] == STEPS[0]:  # the messages of terrain.py are written for the user
                v["messages"] = v["messages"] + [l.strip()]

    def status(self) -> dict:
        with self.lock:
            if not self.state["nom"]:
                return dict(self.state)
            seconds = round((self.end or time.monotonic()) - self.begin)
            steps = STEPS if self.state["quoi"] == "installer" else ()
            planned = self.state["faites"] + (
                [self.state["etape"]] if self.state["etape"] and not self.state["reussi"] else []
            )
            return {
                **self.state,
                "secondes": seconds,
                "fin": ACTIONS[self.state["quoi"]][2].format(self.state["nom"], s=seconds),
                "prevues": planned + ([e for e in steps if e not in planned] if not self.state["reussi"] else []),
                "journal": self.lines[-60:],
            }
