# export

Transforme la description d'une spéciale (« Stage IR ») en fichiers pour Assetto Corsa Rally.

Ce dossier est une copie modifiée d'une partie d'[ACR Map Generator](https://github.com/icq4ever/ACRMapGenerator), fondé sur
[ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages). La version exacte et les changements sont dans
[ORIGINE.txt](ORIGINE.txt). Les projets d'origine convertissent des spéciales de DiRT Rally 2.0 ; GPX2Rally n'utilise pas cette
partie, qui a été retirée. Des commentaires et des documents en parlent encore (« DR2 »).

Le code source des programmes compilés (`tools/…` dans les documents) n'est pas ici non plus : voir « Les programmes compilés » dans
le [README principal](../README.md).

| Dossier | Contenu |
|---|---|
| `mods`, `scripts` | construction, menus du jeu et installation, appelés par `build.ps1` à la racine |
| `config` | réglages : sols, décor, ciel, annonces |
| `docs` | documentation d'origine, en anglais ; le format d'entrée est décrit dans [stage-ir.md](docs/stage-ir.md) |

Licence MIT ou Apache 2.0, au choix : [LICENSE-MIT](LICENSE-MIT), [LICENSE-APACHE](LICENSE-APACHE),
[licences tierces](THIRD_PARTY_NOTICES.md).
