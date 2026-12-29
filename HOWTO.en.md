# GPX2Rally: user guide

[Français](HOWTO.md) | **English**

From installation to your first stage. For an overview of the project and the technical part, see [README.en.md](README.en.md).

The application is in French. This guide gives each button as it appears on screen, followed by its meaning. Your browser's page
translation can help too, but the buttons will then no longer match the names below.

- [Install](#install)
- [Create your first road](#create-your-first-road)
- [Correct a road](#correct-a-road)
- [Remove a road](#remove-a-road)
- [After a game update](#after-a-game-update)
- [Troubleshooting](#troubleshooting)
- [Back up, change PC](#back-up-change-pc)

## Install

You need Windows, Assetto Corsa Rally (Steam), an internet connection and at least 3 GB free on the game's disk. Nothing else to
install, no subscription.

1. Download `GPX2Rally.zip` from the [Releases](../../releases). GitHub's "Code > Download ZIP" button is not enough: it does not
   contain the tools you need.
2. Right-click the zip > Properties > tick "Unblock" if the box is there.
3. Unzip it into a folder with a short path, for example `D:\GPX2Rally` (not OneDrive, not Program Files).
4. Double-click `GPX2Rally.cmd`. A black window opens, then the page in your browser. Leave the black window open.
5. The « Configuration » tab checks everything. If the game is not found, paste the path of its folder.

If the software and the game are on two different disks, a `GPX2Rally-work` folder is created on the game's disk: keep it.

## Create your first road

1. **Draw it.** « Dessiner » (draw): click points along the road. « Importer » (import): drop in a GPX file, recorded with your
   phone for example. The road must be in mainland France or Corsica.
2. **Set** the start (« départ ») and the finish (« arrivée »), and give it a name.
3. **Close the game**, then click « Installer dans le jeu » (install in the game). Allow from one to about fifteen minutes depending
   on the length. The first time is the longest: the laser surveys are downloaded, then kept.
4. **Start the game**: the road is in the list of stages.

During the very first installation, the game opens once by itself and then closes: this is normal, leave it alone.

To reopen a road: « Mes routes » (my roads).

## Correct a road

Each change reaches the game at the next installation.

- **Pace notes**: click a call on the map.
- **Guardrails and walls**: these are the real ones, seen by the IGN's laser. A tree can hide a piece of one, and a rock face becomes
  a wall. A bridge where nothing is visible gets guardrails. To correct them: « Glissières et murs » (guardrails and walls; distances
  in metres from the start).
- **Road markings, surface, spectators, service park**: in the settings of the road. The service park is not placed if the ground is
  too steep.
- **A stop sign, a street lamp or a fence is missing**: the map does not have it. You can add it on
  [openstreetmap.org](https://www.openstreetmap.org).

## Remove a road

- **Just one**: open it, then « Retirer cette route du jeu » (remove this road from the game).
- **All of them**: « Configuration > Retirer toutes les routes du jeu » (remove all roads from the game).

Your routes stay saved in the application.

## After a game update

The application tells you at the top: click « Remettre les routes à jour » (update the roads). The game opens once by itself and then
closes.

If it says that the game files « ne se lisent plus » (can no longer be read), the update changed the game in depth. Your roads are
not lost:

1. « Configuration > Retirer toutes les routes du jeu » (remove all roads from the game). The game works again.
2. Check whether there is a newer version of GPX2Rally. If not, look for one of
   [ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages), the open source project the reading tool comes from, and
   replace `work\bin\bin\acr-mappings.exe` with theirs.
3. Run the installation again.

## Troubleshooting

Start with « Configuration > Vérifier que tout fonctionne » (check that everything works).

| Problem | Solution |
|---|---|
| The game no longer starts | Close it, then double-click `Uninstall-stages.cmd`. It does not touch the game's original files |
| The countdown does not start | Move the start to a straighter, flatter place, then reinstall |
| « ne répond pas » (not responding) | The map service is down. Try again later |
| A road is damaged or incomplete | « Configuration > Tout refaire et réinstaller » (rebuild and reinstall everything) |

To ask for help: « Configuration > Créer un rapport de problème » (create a problem report). It contains the versions and the latest
logs, not your routes.

## Back up, change PC

- **Your roads**: copy the `routes` folder.
- **The software**: copy the whole folder except `work\acr`, which looks huge and is rebuilt automatically. Do not delete `work\bin`
  or `tools`: the software needs them.
- **Another PC**: « Configuration > Créer une copie pour un autre PC » (create a copy for another PC) creates `GPX2Rally.zip`, without
  your roads or your settings. Then follow [Install](#install), and also copy the `routes` folder if you want to take them with you.
