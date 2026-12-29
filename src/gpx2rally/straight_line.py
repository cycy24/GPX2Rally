"""Step 1: a flat straight of 500 timed metres, to prove that the export works in the game.

python src/gpx2rally/straight_line.py [folder]
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from gpx2rally.stage import Stage, export  # noqa: E402

STRAIGHT_LINE = Stage(
    id="G2rLigneDroite",
    name="Ligne droite 500 m",
    location="GPX2Rally",
    country="FR",
    line=[(0, 100, 0), (850, 100, 0)],
    start=100,
    finish=600,
    stop=700,
    lat=45.0,
    lon=3.0,
)

if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "routes" / "ligne_droite"
    ir = export(STRAIGHT_LINE, folder)
    print(
        f"{ir['name']} : {ir['length_m']:.0f} m, {len(ir['gates'])} portes, "
        f"{ir['collision']['triangles']} triangles -> {folder}"
    )
