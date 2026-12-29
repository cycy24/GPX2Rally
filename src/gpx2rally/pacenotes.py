"""Pace notes drawn from the shape of the road.

Method and settings from ACR Map Generator (export/pacenotes.py, MIT or Apache-2.0, see export/ORIGINE.txt), tuned by its
author on the calls of the game's stages: a turn is a run of short radii in one direction, rated 1 (slow) to 6 (fast) from
its angle and smallest radius. Added here: "don't cut", "at junction" and "over bridge"."""

import math
from collections.abc import Callable, Iterable, Sequence

import numpy as np
from scipy.ndimage import gaussian_filter1d

from gpx2rally.aliases import Array
from gpx2rally.callouts import EXTRAS, MODIFIERS, WORDS

STEP = 2.0
SMOOTHING, WINDOW = 8.0, 5.0  # m
MAX_RADIUS, MIN_ANGLE, MERGE_GAP = 400.0, 5.0, 10.0
SEVERITY_LIMITS = ((0.716, "1"), (0.208, "2"), (0.091, "3"), (0.036, "4"), (0.017, "5"), (0.010, "6"))
LEAD, LINK, MAX_LINKED, REACH = 90.0, 40.0, 4, 150.0
CREST_SPAN, CREST_GAP, CREST_SLOPE = 15.0, 40.0, 0.015
CRESTS = ((0.65, "OverJump", "Jump"), (0.55, "JumpMaybe", "JumpMaybe"), (0.40, "OverCrest", "Crest"))
GRIP = {"TarmacSmooth": 0.95, "GravelHard": 0.7, "GravelFine": 0.7}


def _angles(p: Array, s: Array) -> tuple[Array, Array, Array]:
    heading = np.unwrap(np.arctan2(np.gradient(p[:, 1]), np.gradient(p[:, 0])))
    a = np.clip(np.searchsorted(s, s - WINDOW), 0, len(s) - 1)
    b = np.clip(np.searchsorted(s, s + WINDOW), 0, len(s) - 1)
    k = (heading[b] - heading[a]) / np.maximum(s[b] - s[a], 1e-9)
    return heading, k, 1 / np.maximum(np.abs(k), 1e-9)


def severity(angle: float, radius: float) -> str:
    if abs(angle) >= 125 and radius < 20:
        return "hairpin"
    v = math.sqrt(abs(angle)) / max(radius, 1.0)
    return next((n for threshold, n in SEVERITY_LIMITS if v >= threshold), "flat")


def find_turns(p: Array, s: Array, i0: int, i1: int) -> list[tuple[int, int, float, float]]:
    """[(begin, end, angle in degrees (+ = left), smallest radius)], indices in s."""
    heading, k, r = _angles(p, s)
    runs, i = [], i0
    while i <= i1:
        if r[i] >= MAX_RADIUS:
            i += 1
            continue
        j = i
        while j + 1 <= i1 and r[j + 1] < MAX_RADIUS and k[j + 1] * k[i] > 0:
            j += 1
        if runs and runs[-1][2] * k[i] > 0 and s[i] - s[runs[-1][1]] < MERGE_GAP:
            runs[-1][1] = j
        else:
            runs.append([i, j, k[i]])
        i = j + 1
    result = []
    for i, j, ki in runs:
        angle = math.degrees(heading[j] - heading[i]) if j > i else math.degrees(ki * 10)
        if abs(angle) >= MIN_ANGLE:
            result.append((i, j, angle, float(r[i : j + 1].min())))
    return result


def find_crests(p: Array, s: Array, z: Array, grip: Array, i0: int, i1: int) -> list[tuple[int, float]]:
    """[(index, share of its weight the car loses)] at an estimated speed."""
    z = gaussian_filter1d(z, 3.0 / STEP, mode="nearest")
    v = np.minimum(45.0, np.sqrt(grip * 9.81 * np.minimum(_angles(p, s)[2], 1e5)))
    v[i0] = 0.0
    for i in range(i0 + 1, len(v)):
        v[i] = min(v[i], math.sqrt(v[i - 1] ** 2 + 2 * 4.0 * STEP))
    for i in range(len(v) - 2, i0, -1):
        v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * 7.0 * STEP))
    drop = (2 * z - np.interp(s - CREST_SPAN, s, z) - np.interp(s + CREST_SPAN, s, z)) / CREST_SPAN
    loss, n, h = v**2 * drop / CREST_SPAN / 9.81, round(CREST_GAP / STEP), math.ceil(CREST_SPAN / STEP)
    return [
        (i, float(loss[i]))
        for i in range(max(i0, h), min(i1, len(s) - 1 - h) + 1)
        if loss[i] >= CRESTS[-1][0] and drop[i] >= CREST_SLOPE and loss[i] == loss[max(i - n, 0) : i + n + 1].max()
    ]


def pace_notes(
    plan: Array,
    s: Array,
    z: Array,
    start: float,
    finish: float,
    grip: Array,
    no_cut: Callable[[float, float, str], bool] | None = None,
    junctions: Iterable[float] = (),
    bridges: Sequence[tuple[float, float]] = (),
    corrections: Sequence[dict] = (),
) -> dict:
    """The "pacenotes" block of a stage (export/docs/stage-ir.md).

    no_cut(begin, end, direction): true if the turn must not be cut; junctions: distances where our road turns at a
    junction; bridges: [(begin, end)]; corrections: see apply_corrections(). All distances in m along the line.
    With corrections, "auto" also gives the pace notes as they would be without them."""
    t = np.arange(0.0, s[-1] + 1e-6, STEP)
    p = np.column_stack(
        [gaussian_filter1d(np.interp(t, s, plan[:, c]), SMOOTHING / STEP, mode="nearest") for c in (0, 1)]
    )
    i0, i1 = int(np.searchsorted(t, start)), int(np.searchsorted(t, finish, side="right") - 1)
    entries, n = [], 0
    found = find_turns(p, t, i0, i1)
    while n < len(found):  # two small opposite bends close together: "kinks"
        m = n
        while (
            m + 1 < len(found)
            and all(abs(v[2]) <= 13 and v[3] >= 90 for v in found[m : m + 2])
            and found[m][2] * found[m + 1][2] < 0
            and t[found[m + 1][0]] - t[found[m][1]] < 20
        ):
            m += 1
        i, j, angle, r = found[n]
        v = {
            "i": i,
            "j": found[m][1],
            "angle": angle,
            "radius": min(x[3] for x in found[n : m + 1]),
            "words": [],
            "modifiers": [],
        }
        v["severity"] = "kinks_starting" if m > n else severity(angle, r)
        if (
            m == n
            and v["severity"] not in ("6", "flat")
            and no_cut
            and no_cut(t[i], t[j], "left" if angle > 0 else "right")
        ):
            v["modifiers"].append("dont_cut")
        entries.append(v)
        n = m + 1

    def add_word(a: float, b: float, within_turn: str, alone: str | None, margin: float = 10.0) -> None:
        """Adds a word to the turn that touches [a, b], otherwise a note of its own."""
        near = min(entries, key=lambda v: max(t[v["i"]] - b, a - t[v["j"]], 0), default=None)
        if near and max(t[near["i"]] - b, a - t[near["j"]], 0) <= margin and "severity" in near:
            if within_turn not in near["words"]:
                near["words"].append(within_turn)
        elif alone:
            entries.append({"i": max(int(a / STEP), i0), "j": min(math.ceil(b / STEP), i1), "words": [alone]})

    for d in junctions:
        add_word(d - 5, d + 5, "AtJunction", None)
    for i, loss in find_crests(p, t, np.interp(t, s, z), np.interp(t, s, grip), i0, i1):
        if any(a - 25 < t[i] < b + 25 for a, b in bridges):
            continue
        within_turn, alone = next((a, b) for threshold, a, b in CRESTS if loss >= threshold)
        add_word(t[i] - 4, t[i] + 4, within_turn, alone, 6.0)
    for a, b in bridges:
        if start < a < finish:
            add_word(a, b, "OverBridge", "OverBridge", 0.0)
    entries.sort(key=lambda v: v["i"])
    result = {
        "source": "route-vers-rally",
        "distance_origin": "start_line",
        "start_gate_distance": round(start, 2),
        "finish_call_distance_m": round(finish - 50 - start, 1),
        "raw": [],
        "tokens": _tokens(apply_corrections(entries, corrections, t, i0, i1), t, start, finish),
    }
    if corrections:
        result["auto"] = _tokens(entries, t, start, finish)
    return result


def apply_corrections(entries: list[dict], corrections: Sequence[dict], t: Array, i0: int, i1: int) -> list[dict]:
    """Applies the corrections made by hand in the application.

    {"distance", "action", "direction", "severity", "modifiers", "extras"}: « modifier » (change) and « supprimer » (delete)
    aim at the nearest note (within MAX_GAP: beyond, the road has changed and the correction is ignored), « ajouter » adds one.
    Without a severity, the note is made of its words only (extras)."""
    result = [dict(v) for v in entries]
    targeted = {}
    for c in corrections:
        d, added = c["distance"], c["action"] == "ajouter"
        if added:
            if not t[i0] <= d <= t[i1]:
                continue
            v = {
                "i": max(round((d - HALF_ADDED) / STEP), i0),
                "j": min(round((d + HALF_ADDED) / STEP), i1),
                "angle": 1.0,
                "radius": 0.0,
            }
            result.append(v)
        else:
            k = min(
                range(len(entries)),
                default=None,
                key=lambda k: (
                    max(t[entries[k]["i"]] - d, d - t[entries[k]["j"]], 0),
                    abs(t[entries[k]["i"]] + t[entries[k]["j"]] - 2 * d),
                ),
            )
            if k is None or max(t[entries[k]["i"]] - d, d - t[entries[k]["j"]], 0) > MAX_GAP:
                continue
            v = result[k]
            targeted[k] = c["action"]
        if c["action"] == "supprimer":
            continue
        v.pop("severity", None)
        if c.get("severity"):
            v["severity"] = c["severity"]
            v["angle"] = abs(v.get("angle", 1.0)) * (1 if c.get("direction") == "left" else -1)
            v.setdefault("radius", 0.0)
        v["modifiers"] = [m for m in MODIFIERS if m in (c.get("modifiers") or ())]
        v["words"] = [m for m in EXTRAS if m in (c.get("extras") or ())]
    result = [v for k, v in enumerate(result) if targeted.get(k) != "supprimer" and ("severity" in v or v["words"])]
    return sorted(result, key=lambda v: v["i"])


def _tokens(entries: list[dict], t: Array, start: float, finish: float) -> list[dict]:
    """Notes grouped into calls, with the distances between them, in the format of the stage."""
    groups = []
    for v in entries:
        g = groups[-1] if groups else None
        if (
            g
            and t[v["i"]] - t[g[-1]["j"]] < LINK
            and len(g) < MAX_LINKED
            and t[v["i"]] - (t[g[0]["i"]] - LEAD) <= REACH
        ):
            g.append(v)
        else:
            groups.append([v])
    tokens = []
    for gi, g in enumerate(groups):
        spoken_at = max(t[g[0]["i"]] - LEAD, start)
        base = {
            "call": gi + 1,
            "gate_distance": round(float(spoken_at), 2),
            "distance_m": round(float(spoken_at - start), 1),
        }
        for k, v in enumerate(g):
            location = {"corner_start_gate": round(float(t[v["i"]]), 2), "corner_end_gate": round(float(t[v["j"]]), 2)}
            words = {"extras": v["words"]} if v["words"] else {}
            if "severity" in v:
                tokens.append(
                    {
                        **base,
                        "subcall": k + 1,
                        "kind": "corner",
                        "direction": "left" if v["angle"] > 0 else "right",
                        "severity": v["severity"],
                        "modifiers": v["modifiers"],
                        **words,
                        "angle": round(abs(v["angle"])),
                        "min_radius_m": round(v["radius"], 1),
                        **location,
                    }
                )
            else:
                tokens.append({**base, "subcall": k + 1, "kind": "note", "modifiers": [], **words, **location})
        if gi + 1 < len(groups):
            gap = t[groups[gi + 1][0]["i"]] - t[g[-1]["j"]]
            if gap >= 40:
                tokens.append(
                    {
                        **base,
                        "subcall": len(g) + 1,
                        "kind": "distance",
                        "modifiers": [],
                        "distance_call_m": float(round(gap / 10) * 10),
                    }
                )
    tokens.append(
        {
            "call": len(groups) + 1,
            "subcall": 1,
            "kind": "finish",
            "modifiers": [],
            "gate_distance": round(finish - 50, 2),
            "distance_m": round(finish - 50 - start, 1),
        }
    )
    return tokens


MAX_GAP, HALF_ADDED = 25.0, 10.0  # m


def readable(notes: dict, start: float) -> str:
    """Readable pace notes, one line per call: distance from the start, then what is said."""
    lines = {}
    for j in notes["tokens"]:
        if j["kind"] == "distance":
            said = f"{j['distance_call_m']:.0f} m"
        elif j["kind"] == "finish":
            said = "arrivée"
        else:
            said = (
                [f"{WORDS.get(j['severity'], j['severity'])} {'gauche' if j['direction'] == 'left' else 'droite'}"]
                if j["kind"] == "corner"
                else []
            )
            said = " ".join(said + [WORDS[m] for m in j["modifiers"] + j.get("extras", [])])
        d = j.get("corner_start_gate", j["gate_distance"]) - start
        lines.setdefault(j["call"], [d, []])[1].append(said)
    return "\n".join(f"{d:6.0f} m   {', '.join(m)}" for d, m in lines.values()) + "\n"
