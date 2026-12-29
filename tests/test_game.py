import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import diagnostics, game, portable_copy


class Tests(unittest.TestCase):
    def test_other_disk(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            b = t / "Jeux" / "steamapps"
            paks = b / "common" / "ACR" / "acr" / "Content" / "Paks"
            paks.mkdir(parents=True)
            (t / "Steam" / "steamapps").mkdir(parents=True)
            (t / "Steam" / "steamapps" / "libraryfolders.vdf").write_text(
                '"0" { "path" "%s" }' % str(t / "Jeux").replace("\\", "\\\\")
            )
            (b / game.MANIFEST).write_text('"AppState" { "installdir" "ACR" "buildid" "42" }')
            seen = game.libraries([t / "Steam"])[:2]
            self.assertEqual(game.find_game(extra=seen), (None, None))  # manifest without the game's files
            (paks / "global.utoc").touch()
            self.assertEqual(game.find_game(extra=seen)[1], "42")

    def test_installed(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            self.assertEqual(game.installed(t / "work"), {})
            a = t / "work" / "acr"
            (a / "install").mkdir(parents=True)
            (a / "specs-ir").mkdir()
            (a / "install" / "state.json").write_text('{"ids": ["A"]}', "utf-8-sig")
            for i in "AB":
                (a / "specs-ir" / f"{i}.json").write_text(json.dumps({"Id": i, "IrDir": f"E:\\x\\routes\\r{i}\\ir"}))
            (a / "versions.json").write_text('{"A": "7", "B": "7"}')
            self.assertEqual(game.installed(t / "work"), {"rA": "7"})

    def test_settings_of_this_pc(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t).resolve()
            f = t / "settings.json"
            self.assertEqual(game.read_settings(f), {})
            game.change_settings(f, jeu="D:\\Jeux é", travail="")
            self.assertEqual(game.read_settings(f), {"jeu": "D:\\Jeux é"})
            self.assertEqual(game.change_settings(f, jeu=None), {})
            f.write_text("abîmé")
            self.assertEqual(game.read_settings(f), {})
            paks = t / "common" / "ACR" / "acr" / "Content" / "Paks"
            paks.mkdir(parents=True)
            (paks / "global.utoc").touch()
            for pasted in (paks.parents[2], paks, f'"{paks / "global.utoc"}"'):
                self.assertEqual(game.game_folder(pasted), t / "common" / "ACR")
            self.assertIsNone(game.game_folder(t))
            self.assertIsNone(game.game_folder("ACR"))
            self.assertEqual(game.work_dir(paks, t, {}), t / "work")  # same disk
            self.assertEqual(game.work_dir(paks, t, {"travail": "Q:\\w"}), Path("Q:\\w"))
            self.assertEqual(diagnostics._check_disks(paks.parents[2], t / "work")["bon"], True)
            self.assertEqual([x.name for x in paks.iterdir()], ["global.utoc"])  # nothing is left in the game

    def test_copy_without_personal_files(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            for x in (
                *portable_copy.FILES,
                *portable_copy.SINGLE_FILES,
                "src/a.py",
                "work/bin/bin/retoc.exe",
                "work/bin/bin/oo2core_9_win64.dll",
                "work/bin/.crates.toml",
                "work/mappings/1.usmap",
                "work/logs/a.txt",
                "routes/chez moi/projet.json",
                "settings.json",
                "tools/cargo/x",
                "export/tools/a.cs",
                "tests/a.py",
                "tools/python/Lib/site-packages/scipy/stats/a.py",
                "tools/python/Lib/site-packages/numpy/lib/tests/a.py",
            ):
                (t / x).parent.mkdir(parents=True, exist_ok=True)
                (t / x).write_text("x")
            with zipfile.ZipFile(portable_copy.create(t)) as z:
                self.assertEqual(
                    {n.removeprefix("GPX2Rally/") for n in z.namelist()},
                    {*portable_copy.FILES, *portable_copy.SINGLE_FILES, "src/a.py", "work/bin/bin/retoc.exe"},
                )

    def test_anonymous_report(self):
        self.assertEqual(diagnostics._anonymous(r"C:\Users\Jean Dupont\x.txt"), r"C:\Users\...\x.txt")


if __name__ == "__main__":
    unittest.main()
