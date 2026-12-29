# GPX2Rally

**Transformez une vraie route de France en spéciale pour Assetto Corsa Rally.**

Dessinez un trajet sur une carte, ou déposez un fichier GPX : l'outil reconstruit la route, son relief et ses abords à partir
de données publiques, écrit les notes du copilote et installe la spéciale dans le jeu.

> 🇬🇧 *Turns real French roads into Assetto Corsa Rally stages, from a GPX track or a few clicks on a map, using open LiDAR and
> map data (IGN, OpenStreetMap). Windows only, mainland France only; the interface is in French.*

Projet amateur, sans lien avec les éditeurs du jeu. Il ne contient aucun fichier du jeu : il faut le posséder.

## Ce que l'outil reproduit

| D'après les données réelles | Ajouté ou approché |
|---|---|
| Tracé, relief, dévers | Herbe, spectateurs |
| Largeur du goudron, mesurée au laser | Parc d'assistance |
| Arbres, maisons, haies, étangs, rivières larges | Barrières et panneaux qui ferment les croisements |
| Glissières, murets et murs vus par le laser | Marquage au sol, choisi selon le type de route |
| Stops, lampadaires, clôtures, croix présents dans OpenStreetMap | Modèles 3D : ceux du jeu, ressemblants mais pas identiques |

## Démarrer

Il faut Windows, Assetto Corsa Rally (Steam) et une connexion internet.

1. Téléchargez `GPX2Rally.zip` dans les [Releases](../../releases) et décompressez-le.
2. Double-cliquez `GPX2Rally.cmd` : l'application s'ouvre dans le navigateur.
3. Tracez une route, puis « Installer dans le jeu ».

**➜ Installation détaillée, tutoriel et dépannage : [HOWTO.md](HOWTO.md)**

L'outil n'ajoute que ses propres fichiers (`zz_g2r_*`, dans le dossier `~mods` du jeu) et ne modifie pas ceux d'origine. Tout se
retire en un clic.

## Comment ça marche

```
GPX ou clics ─► tracé calé sur OpenStreetMap / BD TOPO
                        │
LiDAR HD de l'IGN ──────┼─► relief, axe et largeur de la route, glissières, murs, arbres
BD TOPO, OpenStreetMap ─┘                 │
                                          ▼
                    description de la spéciale (« Stage IR ») + notes du copilote
                                          │
                                          ▼
                     fichiers du jeu (export/) ─► installation dans ~mods
```

- **Tracé** : le trajet est recalé sur la route connue des cartes, ce qui efface les écarts du GPS.
- **Largeur** : le goudron renvoie bien moins le laser que l'herbe. Le bord est placé là où l'intensité change. Sans contraste
  net, la largeur de la BD TOPO sert de repli.
- **Glissières et murs** : cherchés dans les points laser bruts, près du bord de la route.
- **Copilote** : les annonces sont calculées d'après les virages et le relief, et se corrigent sur la carte.

| Dossier | Contenu |
|---|---|
| `src/gpx2rally` | le programme (Python, code en anglais ; les messages, `projet.json` et l'API web restent en français) |
| `src/web` | l'interface, servie sur ce PC seulement |
| `export` | conversion au format du jeu, issue d'ACR Extra Stages |
| `tests` | les essais |
| `build.ps1` | enchaîne la construction et l'installation |

## Limites

- À utiliser hors ligne seulement : pas en ligne, ni pour les classements ou la compétition.
- France métropolitaine seulement, 60 km au plus par route.
- Le LiDAR HD ne couvre pas encore tout le pays. Ailleurs, le relief est moins fin et les arbres des bois sont placés au hasard.
- Un arbre peut cacher un bout de glissière, et une paroi rocheuse devient un mur.
- Une mise à jour du jeu peut casser les spéciales jusqu'à leur reconstruction, ou jusqu'à une mise à jour des outils.

## Vie privée

L'application tourne sur votre PC, sans compte. Pour télécharger les données, elle demande aux services de l'IGN et
d'OpenStreetMap les zones traversées par votre route. Vos traces restent dans `routes/`, exclu du dépôt : elles peuvent montrer
où vous habitez, pensez-y avant d'en joindre une à un message.

## Développer

Les outils (Python, PowerShell, .NET, convertisseurs) pèsent trop lourd pour le dépôt. Le plus simple :

1. Installez la version des [Releases](../../releases) (voir [HOWTO.md](HOWTO.md)).
2. Clonez ce dépôt ailleurs.
3. Copiez dans le clone les dossiers `tools` et `work` de la version installée.

Puis, à la racine du clone :

```
tools\python\python.exe -m unittest discover -s tests
```

Python 3.15, numpy, scipy, laspy et lazrs sont dans `tools/python` ; leurs versions sont dans `pyproject.toml`.

### Les programmes compilés

GPX2Rally utilise des programmes déjà compilés pour lire et écrire les fichiers du jeu. Ils sont dans `work/bin`, fournis avec le
zip des Releases, et leur code source n'est pas dans ce dépôt :

| Programme | Rôle | Code source |
|---|---|---|
| `acr-ref.exe`, `acr-additive.exe` | fabriquent la spéciale et les menus (C#) | [ACR Map Generator][acrmg], dossier `builder/tools` |
| `acr-mappings.exe` | lit les types du jeu (Rust) | [ACR Map Generator][acrmg], dossier `builder/tools` |
| `retoc.exe` | convertit les archives du jeu | [retoc](https://github.com/trumank/retoc) |

[acrmg]: https://github.com/icq4ever/ACRMapGenerator/tree/746d11df7c036bb328152267c32812448801cd73/builder/tools

Les recompiler n'est utile que pour les modifier, ou si une mise à jour du jeu les casse :

1. Récupérez [ACR Map Generator][acrmg] à ce commit précis, et copiez son dossier `builder/tools` dans `export/tools`
   (ignoré par git).
2. Pour les deux programmes C#, installez le SDK .NET 10, enlevez `$env:ACRXS_TOOLS_READY = '1'` de `build.ps1`, puis construisez
   une route : ils sont recompilés dans `work/bin`.
3. Pour `acr-mappings`, installez Rust, lancez `cargo build --release --locked` dans `export/tools/acr-mappings`, puis copiez
   l'exécutable dans `work/bin/bin`. Avant de le
   distribuer, ajoutez `--remap-path-prefix` à `RUSTFLAGS` et `strip` au profil : sinon il contient les chemins de votre PC.

Les rapports de bogue et les propositions sont bienvenus. Joignez le fichier créé par « Configuration > Créer un rapport de
problème ». Ne joignez jamais de fichier du jeu ni de bibliothèque Oodle.

<details>
<summary><b>Notes techniques</b> : chaîne de traitement, formats, réglages, pièges connus</summary>

#### Chaîne

1. `src/web/index.html` + `src/gpx2rally/app.py` : application locale (port 8765), Python seul, sans numpy.
2. `src/gpx2rally/importer.py`, `map_matching.py`, `osm.py` : GPX ou clics → tracé calé sur OpenStreetMap (secours : BD TOPO de l'IGN) → `routes/<nom>/projet.json`.
3. `src/gpx2rally/builder.py` lance `build.ps1` et suit ses étapes (lignes `== …`, `ERREUR : …`, `ATTENTION : …`).
4. `src/gpx2rally/terrain.py` : `projet.json` → « Stage IR » dans `routes/<nom>/ir`. S'appuie sur `lidar.py` (altitudes), `scenery.py` (arbres, maisons, croisements), `point_cloud.py` (points laser bruts : glissières et murs réels), `road_edges.py` (leur pose, peinture), `road_surface.py` (bosses et bombé de la chaussée), `details.py` (stops, haies, clôtures, eau, public), `pacenotes.py` (notes), `stage.py` et `glb.py` (écriture).
5. `export/` : copie d'un projet libre (voir `export/ORIGINE.txt`) qui transforme le Stage IR en fichiers du jeu. Format : `export/docs/stage-ir.md`.
6. Installation dans `…/acr/Content/Paks/~mods`, fichiers `zz_g2r_*` seulement.

#### `projet.json`

`route` (lat, lon), `distances` (m), `depart`, `arrivee`, `segments` (revêtements), `marquage` (auto, aucun, axe, complet),
`glissieres` (auto, ponts, aucune), `murs` (auto, aucun), `public` (normal, aucun, nombreux), `parc` (auto, aucun), `bosses` (reelles, aucune, accentuees), `corrections` (copilote), `bords` (`de`, `a`, `cote`, `genre`).
Toute autre clé est conservée si le tracé ne change pas.

#### Ce PC, un autre PC

- `src/gpx2rally/game.py` : dossier du jeu, dossier de travail, `settings.json` (propre au PC, jamais copié).
- Le dossier de travail doit être sur le disque du jeu (liens NTFS). Si le logiciel est ailleurs, `build.ps1` y copie `work/bin`.
  Les cartes et points téléchargés restent dans `work/lidar`, `ign` et `osm` du logiciel.
- `src/gpx2rally/portable_copy.py` : zip pour un autre PC. Jamais dedans : routes, réglages, fichiers du jeu, bibliothèque Oodle (propriétaire ; chaque outil la télécharge).
- Si le port 8765 est pris, l'application essaie les neuf suivants.

#### Largeur de la route

`point_cloud.tarmac` cherche, par profil, où l'intensité laser du sol passe du goudron (sombre) à l'herbe (claire). `terrain.visible_road` lisse
le résultat et recentre l'axe sur le goudron. Repli sans contraste : le relief, borné par la largeur de la BD TOPO + `EXTRA_WIDTH`.
Ne pas revenir au relief seul : un accotement plat y passe pour de la route (6,5 m au lieu de 4,8 m à l'essai).

#### Glissières et murs réels

`point_cloud.py` lit, par morceaux, les fichiers COPC du LiDAR HD de l'IGN (laspy, lazrs ; une demande par seconde au plus) à 8 m de l'axe.
Glissière : points non classés, à 0,4–1,3 m du sol, sur une ligne étroite et continue, sans feuillage autour. Plus épais que 0,3 m : muret.
Mur : le sol monte d'au moins 1 m presque à la verticale ; une paroi rocheuse compte aussi. Rien n'est supposé, sauf sur un pont sans relevé.
`routes/<nom>/sans-parc.txt` retient qu'un tracé est trop pentu pour le parc d'assistance (plus de 6 m de terrassement).

#### Versions du jeu

- `work/mappings/<version>.usmap` : description des types du jeu, lue dans le jeu ouvert par `acr-mappings.exe`, puis validée. On peut aussi y déposer un fichier obtenu autrement.
- `work/acr/version-extraite.txt` : version des fichiers extraits. `work/acr/versions.json` : version pour laquelle chaque route est construite. Une route en retard est refaite à l'installation suivante.
- `work/acr` est entièrement refait s'il manque.

#### Réglages utiles

- `point_cloud.py` : `HALF_WIDTH`, `POINT_SPACING`, et les seuils de `detect_edges`. `details.py` : `SPECTATORS`, `REACH`, `POSTS`.
- `terrain.py` : `*_WIDTH`, `START_SEARCH` (de combien le départ peut avancer).
- `scenery.py` : `*REACH`, `MAX_*` (quantité de décor).

#### Pièges connus

- Un modèle sans collision doit avoir `decor: true`, sinon il n'est pas dessiné.
- Un code de surface inconnu fait échouer la construction : voir `SURFACES` dans `stage.py`.
- Le jeu fermé est obligatoire pour installer.

</details>

## Soutenir le projet

L'outil est gratuit et le restera. Si vous voulez aider, un don est bienvenu ; il ne donne accès à rien de plus.

[![Soutenir le projet](https://img.shields.io/badge/%E2%99%A5_Soutenir_le_projet-ffb224?style=for-the-badge)](https://ko-fi.com/cycy24/tip)

## Licences et crédits

- **GPX2Rally** : [MIT](LICENSE).
- **`export/`** : copie modifiée d'une partie d'[ACR Map Generator](https://github.com/icq4ever/ACRMapGenerator), fondé sur
  [ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages), sous licence MIT ou Apache 2.0. Voir
  [l'origine exacte](export/ORIGINE.txt) et les [licences tierces](export/THIRD_PARTY_NOTICES.md).
- **Carte** : [Leaflet](https://leafletjs.com), [BSD 2 clauses](src/web/leaflet-LICENSE.txt).
- **Données** : © IGN (LiDAR HD, BD TOPO, BD Forêt), RPG © ASP/IGN, Licence Ouverte Etalab 2.0 ;
  © les contributeurs d'[OpenStreetMap](https://www.openstreetmap.org/copyright), ODbL.

Si vous partagez une spéciale créée avec l'outil, gardez la mention de ces sources de données.

Assetto Corsa Rally et les autres marques citées appartiennent à leurs propriétaires.
