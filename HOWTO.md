# GPX2Rally : mode d'emploi

**Français** | [English](HOWTO.en.md)

De l'installation à la première spéciale. Pour la présentation du projet et la partie technique, voir [README.md](README.md).

- [Installer](#installer)
- [Créer sa première route](#créer-sa-première-route)
- [Corriger une route](#corriger-une-route)
- [Retirer une route](#retirer-une-route)
- [Après une mise à jour du jeu](#après-une-mise-à-jour-du-jeu)
- [En cas de problème](#en-cas-de-problème)
- [Sauvegarder, changer de PC](#sauvegarder-changer-de-pc)

## Installer

Il faut Windows, Assetto Corsa Rally (Steam), une connexion internet et au moins 3 Go libres sur le disque du jeu. Rien d'autre
à installer, aucun abonnement.

1. Téléchargez `GPX2Rally.zip` dans les [Releases](../../releases). Le bouton « Code > Download ZIP » de GitHub ne suffit
   pas : il ne contient pas les outils nécessaires.
2. Clic droit sur le zip > Propriétés > cochez « Débloquer » si la case existe.
3. Décompressez-le dans un dossier court, par exemple `D:\GPX2Rally` (ni OneDrive, ni Program Files).
4. Double-cliquez `GPX2Rally.cmd`. Une fenêtre noire s'ouvre, puis la page dans le navigateur. Laissez la fenêtre noire ouverte.
5. L'onglet « Configuration » vérifie tout. Si le jeu n'est pas trouvé, collez l'adresse de son dossier.

Si le logiciel et le jeu sont sur deux disques, un dossier `GPX2Rally-work` est créé sur le disque du jeu : gardez-le.

## Créer sa première route

1. **Tracez-la.** « Dessiner » : cliquez des points le long de la route. « Importer » : déposez un fichier GPX, enregistré par
   exemple avec votre téléphone.
2. **Réglez** le départ et l'arrivée, et donnez un nom.
3. **Fermez le jeu**, puis cliquez « Installer dans le jeu ». Comptez de une à une quinzaine de minutes selon la longueur. La
   première fois est la plus longue : les relevés laser sont téléchargés, puis gardés.
4. **Lancez le jeu** : la route est dans la liste des spéciales.

À la toute première installation, le jeu s'ouvre une fois tout seul puis se ferme : c'est normal, n'y touchez pas.

Pour rouvrir une route : « Mes routes ».

## Corriger une route

Chaque changement arrive dans le jeu à l'installation suivante.

- **Notes de copilote** : cliquez une annonce sur la carte.
- **Glissières et murs** : ce sont les vrais, vus par le laser de l'IGN. Un arbre peut en cacher un morceau, et une paroi rocheuse
  devient un mur. Un pont où rien n'est visible reçoit des glissières. Pour corriger : « Glissières et murs » (distances en mètres
  depuis le départ).
- **Marquage au sol, revêtement, spectateurs, parc d'assistance** : dans les réglages de la route. Le parc n'est pas posé si le
  terrain est trop pentu.
- **Un stop, un lampadaire ou une clôture manque** : la carte ne l'a pas. On peut l'ajouter sur
  [openstreetmap.org](https://www.openstreetmap.org).

## Retirer une route

- **Une seule** : ouvrez-la, puis « Retirer cette route du jeu ».
- **Toutes** : « Configuration > Retirer toutes les routes du jeu ».

Vos tracés restent enregistrés dans l'application.

## Après une mise à jour du jeu

L'application l'affiche en haut : cliquez « Remettre les routes à jour ». Le jeu s'ouvre une fois tout seul puis se ferme.

Si elle dit que les fichiers du jeu « ne se lisent plus », la mise à jour a changé le jeu en profondeur. Vos routes ne sont pas
perdues :

1. « Configuration > Retirer toutes les routes du jeu ». Le jeu remarche.
2. Regardez s'il existe une version plus récente de GPX2Rally. Sinon, cherchez-en une
   d'[ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages), le projet libre d'où vient l'outil de lecture, et
   remplacez `work\bin\bin\acr-mappings.exe` par le sien.
3. Recommencez l'installation.

## En cas de problème

Commencez par « Configuration > Vérifier que tout fonctionne ».

| Problème | Solution |
|---|---|
| Le jeu ne démarre plus | Fermez-le, puis double-cliquez `Uninstall-stages.cmd`. Il ne touche pas aux fichiers d'origine du jeu |
| Le compte à rebours ne démarre pas | Déplacez le départ vers un endroit plus droit et plus plat, puis réinstallez |
| « ne répond pas » | Le service de cartes est en panne. Réessayez plus tard |
| Une route est abîmée ou incomplète | « Configuration > Tout refaire et réinstaller » |

Pour demander de l'aide : « Configuration > Créer un rapport de problème ». Il contient les versions et les derniers journaux, pas
vos trajets.

## Sauvegarder, changer de PC

- **Vos routes** : copiez le dossier `routes`.
- **Le logiciel** : copiez tout le dossier sauf `work\acr`, qui paraît énorme et se refait tout seul. Ne supprimez ni `work\bin` ni
  `tools` : le logiciel en a besoin.
- **Un autre PC** : « Configuration > Créer une copie pour un autre PC » crée `GPX2Rally.zip`, sans vos routes ni vos
  réglages. Suivez ensuite [Installer](#installer), et copiez aussi le dossier `routes` si vous voulez les emporter.
