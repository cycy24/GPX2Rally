"""Finds the game (set by hand, or through Steam), its version, the work folder, and what we have installed.
No numpy: the application uses this.

settings.json, at the root, belongs to each PC: {"jeu": game folder, "travail": work folder, "verifie": checked}, all optional.
"""

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = "3917090"
MANIFEST = f"appmanifest_{APP}.acf"
SETTINGS_FILE = ROOT / "settings.json"


def read_settings(file: Path | None = None) -> dict:
    try:
        d = json.loads((file or SETTINGS_FILE).read_text("utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def change_settings(file: Path | None = None, **values: object) -> dict:
    """Changes settings; an empty value goes back to automatic."""
    f = file or SETTINGS_FILE
    d = {c: v for c, v in {**read_settings(f), **values}.items() if v}
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(f)
    return d


def game_folder(path: Path | str) -> Path | None:
    """The game's folder, from what the user pasted: that folder, one inside it or a file. None otherwise."""
    c = Path(str(path).strip().strip('"'))
    if not c.is_absolute():
        return None
    for d in (c, *c.parents):
        if (d / "acr" / "Content" / "Paks" / "global.utoc").is_file():
            return d.resolve()
    return None


def version_of(folder: Path) -> str | None:
    try:
        v = _values((folder.parent.parent / MANIFEST).read_text("utf-8", "replace"), "buildid")
    except OSError:
        return None
    return v[0] if v else None


def same_disk(a: Path, b: Path) -> bool:
    """Links between the game's files and the work folder need the same disk."""

    def disk(d: Path) -> int:
        d = Path(d)
        while not d.exists() and d != d.parent:
            d = d.parent
        return os.stat(d).st_dev

    try:
        return disk(a) == disk(b)
    except OSError:
        return False


def work_dir(game_dir: Path | None, root: Path = ROOT, choice: dict | None = None) -> Path:
    """Work folder: the program's own if it is on the game's disk, otherwise a folder on that disk."""
    chosen = (read_settings() if choice is None else choice).get("travail")
    if chosen:
        return Path(chosen)
    here = root / "work"
    return here if game_dir is None or same_disk(here, game_dir) else Path(game_dir.anchor) / "GPX2Rally-work"


def _values(text: str, key: str) -> list[str]:
    return [v.replace("\\\\", "\\") for v in re.findall(rf'"{key}"\s+"([^"]*)"', text)]


def steam_folders() -> list[Path]:
    try:
        import winreg
    except ImportError:
        return []
    result = []
    for hive, key, name in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(hive, key) as k:
                result.append(Path(winreg.QueryValueEx(k, name)[0]))
        except OSError:
            pass
    return result


def libraries(steam: list[Path]) -> list[Path]:
    """The steamapps folders: those Steam declares, then the usual places on each disk."""
    seen = []
    for s in steam:
        seen.append(s / "steamapps")
        try:
            seen += [
                Path(c) / "steamapps"
                for c in _values((s / "steamapps" / "libraryfolders.vdf").read_text("utf-8", "replace"), "path")
            ]
        except OSError:
            pass
    return seen + [
        Path(f"{d}:/") / n / "steamapps"
        for d in "CDEFGHIJKLMNOPQRSTUVWXYZAB"
        for n in ("SteamLibrary", "Steam", "Program Files (x86)/Steam")
    ]


def find_game(steam: list[Path] | None = None, extra: list[Path] | None = None) -> tuple[Path | None, str | None]:
    """(game folder, version) or (None, None)."""
    if steam is None and extra is None and read_settings().get("jeu"):
        d = game_folder(read_settings()["jeu"])
        if d:
            return d, version_of(d)
    for b in libraries(steam_folders() if steam is None else steam) if extra is None else extra:
        try:
            t = (b / MANIFEST).read_text("utf-8", "replace")
        except OSError:
            continue
        name, version = _values(t, "installdir"), _values(t, "buildid")
        game_dir = b / "common" / (name[0] if name else "Assetto Corsa Rally")
        if (game_dir / "acr" / "Content" / "Paks" / "global.utoc").is_file():
            return game_dir.resolve(), version[0] if version else None
    return None, None


def installed(folder: Path | None = None) -> dict[str, str | None]:
    """{route folder: version of the game it is built for}."""
    acr, result = (folder or work_dir(find_game()[0])) / "acr", {}
    try:
        ids = set(json.loads((acr / "install" / "state.json").read_text("utf-8-sig"))["ids"])
    except (OSError, ValueError, KeyError):
        return {}
    try:
        versions = json.loads((acr / "versions.json").read_text("utf-8-sig"))
    except (OSError, ValueError):
        versions = {}
    for f in (acr / "specs-ir").glob("*.json"):
        try:
            s = json.loads(f.read_text("utf-8-sig"))
        except (OSError, ValueError):
            continue
        if s.get("Id") in ids:
            d = Path(s["IrDir"])
            result[d.parent.name if d.name == "ir" else d.name] = versions.get(s["Id"])
    return result


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    j = game_folder(sys.argv[1]) if len(sys.argv) > 1 else find_game()[0]
    if not j:
        sys.exit(1)
    print(j)
    print(work_dir(j))
