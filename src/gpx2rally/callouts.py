"""The co-driver's vocabulary and its French translation (no dependency: the application uses it too)."""

# what can be said (export/config/pacenote-map.toml and the game's vocabulary), in the order the game says it
SEVERITIES = {
    **{str(n): str(n) for n in range(1, 7)},
    "flat": "à fond",
    "square": "équerre",
    "hairpin": "épingle",
    "open_hairpin": "épingle ouverte",
    "acute_hairpin": "épingle fermée",
    "kinks_starting": "petites courbes, d'abord à",
}
MODIFIERS = {
    "plus": "plus",
    "minus": "moins",
    "short": "court",
    "long": "long",
    "very_long": "très long",
    "tightens": "se referme",
    "tightens_late": "se referme tard",
    "opens": "s'ouvre",
    "opens_late": "s'ouvre tard",
    "dont_cut": "ne pas couper",
    "cut": "couper",
    "small_cut": "couper un peu",
}
EXTRAS = {
    "Caution": "attention",
    "Brake": "freiner",
    "Blind": "sans visibilité",
    "BadCamber": "mauvais dévers",
    "Slippery": "glissant",
    "KeepLeft": "rester à gauche",
    "KeepRight": "rester à droite",
    "Narrows": "se rétrécit",
    "Widens": "s'élargit",
    "OverCrest": "sur bosse",
    "Crest": "bosse",
    "JumpMaybe": "saut possible",
    "OverJump": "sur saut",
    "Jump": "saut",
    "Bump": "secousse",
    "Dip": "creux",
    "OnGravel": "sur gravier",
    "OnAsphalt": "sur asphalte",
    "AtJunction": "au croisement",
    "AtTheHouse": "à la maison",
    "OverBridge": "sur le pont",
}
WORDS = {**SEVERITIES, **MODIFIERS, **EXTRAS}
