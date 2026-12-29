"""The zip to download, or to copy to another PC: the least that runs the application, nothing personal, nothing of the game."""

import zipfile
from pathlib import Path

from gpx2rally.game import ROOT

FILES = ("build.ps1", "GPX2Rally.cmd", "Uninstall-stages.cmd", "HOWTO.md", "HOWTO.en.md", "README.md", "README.en.md", "LICENSE")
FOLDERS = (
    "src",
    "export",
    "tools/python",
    "tools/pwsh",
    "tools/dotnet/host",
    "tools/dotnet/shared/Microsoft.NETCore.App",
    "work/bin",
)
_SCIPY = ("cluster", "datasets", "differentiate", "fftpack", "integrate", "io", "misc", "odr", "signal", "stats")
_LIB = ("ensurepip", "idlelib", "pydoc_data", "sqlite3", "tkinter", "turtledemo", "venv")
_MODULES = ("Microsoft.PowerShell.PSResourceGet", "PackageManagement", "PowerShellGet", "PSReadLine")
_WINDOWS_UI = (
    "Presentation",
    "System.Windows.Forms",
    "System.Windows.Controls.Ribbon",
    "WindowsFormsIntegration",
    "UIAutomation",
    "ReachFramework",
    "wpfgfx",
    "D3DCompiler",
    "System.ServiceModel",
    "System.Data.SqlClient",
)
UNNEEDED = tuple(
    x.lower()
    for x in (  # never loaded by the application: for development, or for other uses
        "export/tools/",
        "export/docs/",
        "export/CHANGELOG.md",
        "export/CONTRIBUTING.md",
        "export/SECURITY.md",
        "tools/python/include/",
        "tools/python/libs/",
        "tools/python/DLLs/tcl",
        "tools/python/DLLs/_tkinter",
        "tools/python/DLLs/libtommath",
        "tools/python/DLLs/sqlite3",
        "tools/python/DLLs/_sqlite3",
        *(f"tools/python/Lib/{d}/" for d in _LIB),
        *(f"tools/python/Lib/site-packages/scipy/{d}/" for d in _SCIPY),
        *(f"tools/pwsh/Modules/{d}/" for d in _MODULES),
        *(f"tools/pwsh/{d}" for d in _WINDOWS_UI),
    )
)
SINGLE_FILES = ("tools/dotnet/dotnet.exe", "tools/dotnet/LICENSE.txt", "tools/dotnet/ThirdPartyNotices.txt")
ZIP_NAME = "GPX2Rally.zip"
COMPRESSED = {".zip", ".png", ".gz", ".whl", ".jpg"}


def allowed(f: Path, root: Path = ROOT) -> bool:
    """Only what is needed. No Oodle library (proprietary: each PC downloads it), and no trace of this PC."""
    rel = f.relative_to(root).as_posix().lower()
    if (
        rel.startswith(UNNEEDED)
        or "/site-packages/" in rel
        and ("/tests/" in rel or rel.endswith((".dll.a", ".lib", ".pyi")))
    ):
        return False
    n, full_path = f.name.lower(), f.as_posix().lower()
    if "/__pycache__/" in full_path:
        return False  # left by running: they contain the name of the Windows account
    return not (
        n.startswith(("oo2core", ".crates"))
        or "oodle-data" in n
        or n.endswith((".pyc", ".pdb", ".log", ".tmp", ".kept", ".usmap", ".utoc", ".ucas", ".pak"))
    )


def create(root: Path = ROOT) -> Path:
    target = root / ZIP_NAME
    tmp = target.with_suffix(".tmp")
    entries = [root / f for f in (*FILES, *SINGLE_FILES)]
    for d in FOLDERS:
        entries += sorted(f for f in (root / d).rglob("*") if f.is_file())
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for f in entries:
                if allowed(f, root):
                    z.write(
                        f,
                        "GPX2Rally/" + f.relative_to(root).as_posix(),
                        zipfile.ZIP_STORED if f.suffix in COMPRESSED else None,
                    )
        tmp.replace(target)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"la copie n'a pas pu être créée ({e.strerror or e}). Il faut environ 1 Go libre") from None
    return target
