"""Deterministic fog alert levels.

The alert level for every corridor and airport is computed here, from the
model's calibrated probabilities, never by the language model. The agents
only write the human-readable advisory around a level they cannot change.
"""
from __future__ import annotations

LEVELS = ("GREEN", "YELLOW", "ORANGE", "RED")

# Probability cut-offs. RED/ORANGE use dense-fog (<200 m) probability,
# YELLOW uses fog (<1 km) probability. Chosen to sit near the CSI-optimal
# thresholds found on the validation winter (see models/meta.json).
RED_P_DENSE = 0.5
ORANGE_P_DENSE = 0.25
YELLOW_P_FOG = 0.4


def level_from_probs(p_fog: float | None, p_dense: float | None) -> str:
    if p_fog is None and p_dense is None:
        return "UNKNOWN"
    p_fog = p_fog or 0.0
    p_dense = p_dense or 0.0
    if p_dense >= RED_P_DENSE:
        return "RED"
    if p_dense >= ORANGE_P_DENSE:
        return "ORANGE"
    if p_fog >= YELLOW_P_FOG:
        return "YELLOW"
    return "GREEN"


def worst_level(levels) -> str:
    known = [lv for lv in levels if lv in LEVELS]
    return max(known, key=LEVELS.index) if known else "UNKNOWN"


def corridor_levels(snapshot: dict, group: str) -> dict[str, dict]:
    """Per corridor: level for each horizon and the overall (worst) level."""
    out = {}
    for rid, info in snapshot.get(group, {}).items():
        per_h = {}
        for h in snapshot["horizons"]:
            r = info.get(f"h{h}", {})
            if not r or r.get("coverage", 0) == 0:
                per_h[f"h{h}"] = "UNKNOWN"
            else:
                per_h[f"h{h}"] = level_from_probs(r.get("max_p_fog"), r.get("max_p_dense"))
        out[rid] = {"name": info["name"], "levels": per_h, "overall": worst_level(per_h.values())}
    return out


def airport_levels(snapshot: dict) -> dict[str, dict]:
    out = {}
    for s in snapshot.get("stations", []):
        per_h = {k: level_from_probs(v["p_fog"], v["p_dense"]) for k, v in s["forecast"].items()}
        out[s["icao"]] = {"name": s["name"], "levels": per_h, "overall": worst_level(per_h.values())}
    return out


ACTIONS = {
    "road": {
        "RED": "Avoid night and early-morning travel if possible. If you must drive: low beam and fog lamps on, "
               "keep a large gap, no overtaking, stop only at designated places off the carriageway.",
        "ORANGE": "Drive slowly with low beam and fog lamps, increase following distance, avoid overtaking.",
        "YELLOW": "Patches of fog possible. Keep headlights on low beam and slow down where visibility drops.",
        "GREEN": "No significant fog expected.",
    },
    "rail": {
        "RED": "Expect fog-related slow running and delays. Check running status before leaving for the station.",
        "ORANGE": "Delays possible in fog-affected sections. Check running status before travel.",
        "YELLOW": "Minor fog-related delays possible.",
        "GREEN": "No significant fog expected.",
    },
    "air": {
        "RED": "Dense fog (below 200 m) likely: only CAT-III equipped flights can operate. Expect delays and diversions; check with your airline.",
        "ORANGE": "Low-visibility procedures likely. Delays possible; check flight status.",
        "YELLOW": "Reduced visibility possible.",
        "GREEN": "No significant fog expected.",
    },
}


def rule_based_bulletin(snapshot: dict) -> dict:
    """A complete bulletin without any LLM. Used as fallback and as the ground truth the agent text must match."""
    bulletin = {"issued_at": snapshot["issued_at"], "sectors": {}}
    for sector, group in (("road", "roads"), ("rail", "rail")):
        items = []
        for rid, lv in corridor_levels(snapshot, group).items():
            info = snapshot[group][rid]
            worst_h = next((f"h{h}" for h in snapshot["horizons"] if lv["levels"][f"h{h}"] == lv["overall"]), None)
            items.append({
                "id": rid, "name": lv["name"], "level": lv["overall"], "levels": lv["levels"],
                "worst_near": info.get(worst_h, {}).get("worst_near") if worst_h else None,
                "action": ACTIONS[sector].get(lv["overall"], "Data unavailable."),
            })
        bulletin["sectors"][sector] = sorted(items, key=lambda x: -LEVELS.index(x["level"]) if x["level"] in LEVELS else 1)
    air = []
    for icao, lv in airport_levels(snapshot).items():
        air.append({"id": icao, "name": lv["name"], "level": lv["overall"], "levels": lv["levels"],
                    "action": ACTIONS["air"][lv["overall"]]})
    bulletin["sectors"]["air"] = sorted(air, key=lambda x: -LEVELS.index(x["level"]))
    return bulletin
