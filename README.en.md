# GPX2Rally

[Français](README.md) | **English**

**Turn a real French road into an Assetto Corsa Rally stage.**

Draw a route on a map, or drop in a GPX file: the tool rebuilds the road, its terrain and its surroundings from open data, writes
the pace notes and installs the stage in the game.

> **Before you start:** Windows only, metropolitan France only (Corsica included), and the application itself is in French.
> The [guide](HOWTO.en.md) gives every button with its English meaning.

This is an amateur project, not affiliated with the publishers of the game. It contains no game files: you need to own the game.

## What the tool reproduces

| From real data | Added or approximated |
|---|---|
| Route, terrain, camber | Grass, spectators |
| Width of the tarmac, measured by laser | Service park |
| Trees, houses, hedges, ponds, wide rivers | Barriers and signs that close the junctions |
| Guardrails, low walls and walls seen by the laser | Road markings, chosen from the type of road |
| Stop signs, street lamps, fences and wayside crosses found in OpenStreetMap | 3D models: the game's own, similar but not identical |

## Getting started

You need Windows, Assetto Corsa Rally (Steam) and an internet connection.

1. Download `GPX2Rally.zip` from the [Releases](../../releases) and unzip it.
2. Double-click `GPX2Rally.cmd`: the application opens in your browser.
3. Draw a road, then click « Installer dans le jeu » (install in the game).

**➜ Detailed installation, tutorial and troubleshooting: [HOWTO.en.md](HOWTO.en.md)**

The tool only adds its own files (`zz_g2r_*`, in the game's `~mods` folder) and does not modify the original ones. Everything can
be removed in one click.

## How it works

```
GPX or clicks ─► route matched to OpenStreetMap / BD TOPO
                        │
IGN LiDAR HD ───────────┼─► terrain, road axis and width, guardrails, walls, trees
BD TOPO, OpenStreetMap ─┘                 │
                                          ▼
                       stage description ("Stage IR") + pace notes
                                          │
                                          ▼
                       game files (export/) ─► installed in ~mods
```

IGN is the French national mapping agency. LiDAR HD is its laser survey of the country, and BD TOPO its map database.

- **Route**: your track is matched to the road known to the maps, which removes GPS errors.
- **Width**: tarmac returns far less laser light than grass. The edge is placed where the intensity changes. Without a clear
  contrast, the width given by BD TOPO is the fallback.
- **Guardrails and walls**: searched for in the raw laser points, close to the edge of the road.
- **Pace notes**: worked out from the bends and the terrain, and can be corrected on the map.

| Folder | Contents |
|---|---|
| `src/gpx2rally` | the program (Python, code in English; messages, `projet.json` and the web API are in French) |
| `src/web` | the interface, served to this PC only |
| `export` | conversion to the game's format, derived from ACR Extra Stages |
| `tests` | the tests |
| `build.ps1` | runs the build and the installation |

## Limits

- Offline use only: not online, nor for leaderboards or competition.
- Metropolitan France only (mainland and Corsica), 60 km at most per road.
- LiDAR HD does not cover the whole country yet. Elsewhere, the terrain is less detailed and trees in woods are placed at random.
- A tree can hide a piece of guardrail, and a rock face becomes a wall.
- A game update can break the stages until they are rebuilt, or until the tools are updated.

## Privacy

The application runs on your PC, without an account. To download the data, it asks the IGN and OpenStreetMap services for the
areas your road goes through. Your tracks stay in `routes/`, which is excluded from the repository: they can show where you live,
so think about it before attaching one to a message.

## Development

The tools (Python, PowerShell, .NET, converters) are too large for the repository. The easiest way:

1. Install the version from the [Releases](../../releases) (see [HOWTO.en.md](HOWTO.en.md)).
2. Clone this repository somewhere else.
3. Copy the `tools` and `work` folders of the installed version into the clone.

Then, at the root of the clone:

```
tools\python\python.exe -m unittest discover -s tests
```

Python 3.15, numpy, scipy, laspy and lazrs are in `tools/python`; their versions are in `pyproject.toml`.

### Compiled programs

GPX2Rally uses precompiled programs to read and write the game files. They are in `work/bin`, supplied with the zip in the
Releases, and their source code is not in this repository:

| Program | Role | Source code |
|---|---|---|
| `acr-ref.exe`, `acr-additive.exe` | build the stage and the menus (C#) | [ACR Map Generator][acrmg], `builder/tools` folder |
| `acr-mappings.exe` | reads the game's types (Rust) | [ACR Map Generator][acrmg], `builder/tools` folder |
| `retoc.exe` | converts the game's archives | [retoc](https://github.com/trumank/retoc) |

[acrmg]: https://github.com/icq4ever/ACRMapGenerator/tree/746d11df7c036bb328152267c32812448801cd73/builder/tools

You only need to recompile them to modify them, or if a game update breaks them:

1. Get [ACR Map Generator][acrmg] at this exact commit, and copy its `builder/tools` folder to `export/tools` (ignored by git).
2. For the two C# programs, install the .NET 10 SDK, remove `$env:ACRXS_TOOLS_READY = '1'` from `build.ps1`, then build a road:
   they are recompiled into `work/bin`.
3. For `acr-mappings`, install Rust, run `cargo build --release --locked` in `export/tools/acr-mappings`, then copy the
   executable to `work/bin/bin`. Before distributing it, add `--remap-path-prefix` to `RUSTFLAGS` and `strip` to the profile:
   otherwise it contains the paths of your PC.

Bug reports and contributions are welcome. Attach the file created by « Configuration > Créer un rapport de problème » (create a
problem report). Never attach a game file or an Oodle library.

<details>
<summary><b>Technical notes</b>: processing chain, formats, settings, known pitfalls</summary>

#### Processing chain

1. `src/web/index.html` + `src/gpx2rally/app.py`: local application (port 8765), plain Python, without numpy.
2. `src/gpx2rally/importer.py`, `map_matching.py`, `osm.py`: GPX or clicks → route matched to OpenStreetMap (fallback: IGN's BD TOPO) → `routes/<name>/projet.json`.
3. `src/gpx2rally/builder.py` runs `build.ps1` and follows its steps (lines `== …`, `ERREUR : …`, `ATTENTION : …`).
4. `src/gpx2rally/terrain.py`: `projet.json` → "Stage IR" in `routes/<name>/ir`. Relies on `lidar.py` (elevations), `scenery.py` (trees, houses, junctions), `point_cloud.py` (raw laser points: real guardrails and walls), `road_edges.py` (placing them, paint), `road_surface.py` (bumps and crown of the road), `details.py` (stop signs, hedges, fences, water, spectators), `pacenotes.py` (pace notes), `stage.py` and `glb.py` (writing).
5. `export/`: copy of an open source project (see `export/ORIGINE.txt`) that turns the Stage IR into game files. Format: `export/docs/stage-ir.md`.
6. Installation in `…/acr/Content/Paks/~mods`, `zz_g2r_*` files only.

#### `projet.json`

Keys and values are in French; type them exactly as shown.

| Key | Meaning | Values |
|---|---|---|
| `route` | points of the road | lat, lon |
| `distances` | distance of each point | metres |
| `depart`, `arrivee` | start, finish | |
| `segments` | surfaces along the road | |
| `marquage` | road markings | `auto`, `aucun` (none), `axe` (centre line), `complet` (full) |
| `glissieres` | guardrails | `auto`, `ponts` (bridges only), `aucune` (none) |
| `murs` | walls | `auto`, `aucun` (none) |
| `public` | spectators | `normal`, `aucun` (none), `nombreux` (many) |
| `parc` | service park | `auto`, `aucun` (none) |
| `bosses` | bumps | `reelles` (real), `aucune` (none), `accentuees` (stronger) |
| `corrections` | pace note corrections | |
| `bords` | guardrail and wall corrections | `de` (from), `a` (to), `cote` (side), `genre` (kind) |

Any other key is kept as long as the route does not change.

#### This PC, another PC

- `src/gpx2rally/game.py`: game folder, work folder, `settings.json` (specific to the PC, never copied).
- The work folder must be on the same disk as the game (NTFS links). If the software is elsewhere, `build.ps1` copies `work/bin` there.
  Downloaded maps and points stay in the software's `work/lidar`, `ign` and `osm`.
- `src/gpx2rally/portable_copy.py`: zip for another PC. Never included: roads, settings, game files, Oodle library (proprietary; each tool downloads it).
- If port 8765 is taken, the application tries the next nine.

#### Road width

`point_cloud.tarmac` looks, profile by profile, for the place where the laser intensity of the ground goes from tarmac (dark) to grass (light).
`terrain.visible_road` smooths the result and re-centres the axis on the tarmac. Fallback without contrast: the terrain, limited by the
BD TOPO width + `EXTRA_WIDTH`. Do not go back to the terrain alone: it takes a flat verge for road (6.5 m instead of 4.8 m when tested).

#### Real guardrails and walls

`point_cloud.py` reads, piece by piece, the COPC files of the IGN's LiDAR HD (laspy, lazrs; one request per second at most) within 8 m of the axis.
Guardrail: unclassified points, 0.4–1.3 m above the ground, on a narrow continuous line, with no foliage around. Thicker than 0.3 m: low wall.
Wall: the ground rises by at least 1 m almost vertically; a rock face counts too. Nothing is assumed, except on a bridge with no survey.
`routes/<name>/sans-parc.txt` records that a route is too steep for the service park (more than 6 m of earthworks).

#### Game versions

- `work/mappings/<version>.usmap`: description of the game's types, read from the running game by `acr-mappings.exe`, then validated. A file obtained another way can also be placed there.
- `work/acr/version-extraite.txt`: version of the extracted files. `work/acr/versions.json`: version each road was built for. An outdated road is rebuilt at the next installation.
- `work/acr` is rebuilt entirely if it is missing.

#### Useful settings

- `point_cloud.py`: `HALF_WIDTH`, `POINT_SPACING`, and the thresholds of `detect_edges`. `details.py`: `SPECTATORS`, `REACH`, `POSTS`.
- `terrain.py`: `*_WIDTH`, `START_SEARCH` (how far the start can move forward).
- `scenery.py`: `*REACH`, `MAX_*` (amount of scenery).

#### Known pitfalls

- A model without collision must have `decor: true`, otherwise it is not drawn.
- An unknown surface code makes the build fail: see `SURFACES` in `stage.py`.
- The game must be closed to install.

</details>

## Support the project

The tool is free and will stay free. If you want to help, a donation is welcome; it does not unlock anything.

[![Support the project](https://img.shields.io/badge/%E2%99%A5_Support_the_project-ffb224?style=for-the-badge)](https://ko-fi.com/cycy24/tip)

## Licences and credits

- **GPX2Rally**: [MIT](LICENSE).
- **`export/`**: modified copy of part of [ACR Map Generator](https://github.com/icq4ever/ACRMapGenerator), based on
  [ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages), under the MIT or Apache 2.0 licence. See the
  [exact origin](export/ORIGINE.txt) (in French) and the [third-party licences](export/THIRD_PARTY_NOTICES.md).
- **Map**: [Leaflet](https://leafletjs.com), [BSD 2-Clause](src/web/leaflet-LICENSE.txt).
- **Data**: © IGN (LiDAR HD, BD TOPO, BD Forêt), RPG © ASP/IGN, Licence Ouverte Etalab 2.0;
  © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, ODbL.

If you share a stage made with the tool, keep the credits of these data sources.

Assetto Corsa Rally and the other trademarks mentioned belong to their owners.
