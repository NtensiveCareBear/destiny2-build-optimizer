"""Build scoring + color-coding engine.

Score model (documented, tunable via WEIGHTS):
    build_score = clamp(
        base_viability(components, context)          # 0..100 weighted avg
      + element_alignment_bonus                      # kit aligned to subclass element
      + synergy_bonus                                # tag-overlap + explicit item_synergies
      - conflict_penalty                             # explicit anti-synergies
      - rule_violation_penalty                       # hard-gate breaches
    , 0, 100)

Every item AND the overall build get a colour band. Individual items are scored
in-context (activity/role/season) via a fallback chain, so the UI can colour a
picker before a full build exists.
"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db as DB
import config

# ---- colour bands ------------------------------------------------------
BANDS = [
    (0,  20, "red",    "#e5484d", "Poor / not recommended"),
    (20, 40, "orange", "#f2820a", "Situational or weak"),
    (40, 60, "yellow", "#f5d90a", "Usable"),
    (60, 85, "green",  "#46a758", "Strong"),
    (85, 101, "purple", "#8e4ec6", "Excellent / meta-defining"),
]

WEIGHTS = {
    "default_viability": 50,
    "element_align_each": 4,     # per component whose element matches subclass
    "element_mismatch_each": -3, # per element-locked component that mismatches (also a violation)
    "tag_synergy_each": 3,       # per item that shares a verb with the subclass element
    "explicit_synergy_scale": 1, # multiplier on item_synergies.weight (can be +/-)
    "violation_penalty": 15,     # per hard-rule error
}


def color_band(score):
    for lo, hi, name, _hex, _lbl in BANDS:
        if lo <= score < hi:
            return name
    return "red"


def band_meta(score):
    for lo, hi, name, hexcode, label in BANDS:
        if lo <= score < hi:
            return {"tier": name, "hex": hexcode, "label": label}
    return {"tier": "red", "hex": "#e5484d", "label": "Poor"}


# ---- per-item viability with context fallback --------------------------
def item_viability(conn, item_id, activity_id=None, role_id=None, season=None):
    season = season if season is not None else config.CURRENT_SEASON
    chain = [
        (activity_id, role_id, season),
        (None, role_id, season),
        (activity_id, None, season),
        (None, None, season),
        (None, None, None),
    ]
    for a, r, s in chain:
        row = conn.execute(
            "SELECT score,tier,rationale FROM viability_scores WHERE item_id=?"
            " AND IFNULL(activity_id,0)=IFNULL(?,0) AND IFNULL(role_id,0)=IFNULL(?,0)"
            " AND IFNULL(season,0)=IFNULL(?,0)", (item_id, a, r, s)).fetchone()
        if row:
            return {"score": row["score"], "tier": row["tier"], "rationale": row["rationale"],
                    "source": "scored"}
    d = WEIGHTS["default_viability"]
    return {"score": d, "tier": color_band(d), "rationale": "no data — neutral default",
            "source": "default"}


# ---- hard rule validation ---------------------------------------------
def _subclass(conn, subclass_id):
    return conn.execute(
        "SELECT s.subclass_id,s.class_id,s.element_id,c.name cls,e.name elem "
        "FROM subclasses s JOIN classes c ON c.class_id=s.class_id "
        "JOIN elements e ON e.element_id=s.element_id WHERE s.subclass_id=?",
        (subclass_id,)).fetchone()


def validate(conn, class_id, element_id, is_prismatic, components):
    """components: list of {kind:item|fragment|aspect, id:int, slot:str}.
    Returns (violations, warnings)."""
    violations, warnings = [], []
    counts = {"aspect": 0, "exotic_armor": 0, "exotic_weapon": 0}

    for comp in components:
        kind, cid = comp["kind"], comp["id"]
        if kind == "fragment":
            row = conn.execute("SELECT name,element_id,prismatic_ok FROM fragments WHERE fragment_id=?",
                               (cid,)).fetchone()
            if row and element_id and row["element_id"] != element_id and not (is_prismatic and row["prismatic_ok"]):
                violations.append(f"Fragment '{row['name']}' is not valid on this subclass element.")
        elif kind == "aspect":
            counts["aspect"] += 1
            row = conn.execute("SELECT name,class_id,element_id FROM aspects WHERE aspect_id=?",
                               (cid,)).fetchone()
            if row and not is_prismatic:
                if element_id and row["element_id"] != element_id:
                    violations.append(f"Aspect '{row['name']}' does not match the subclass element.")
                if class_id and row["class_id"] and row["class_id"] != class_id:
                    violations.append(f"Aspect '{row['name']}' belongs to another class.")
        elif kind == "item":
            row = conn.execute(
                "SELECT i.name,i.is_exotic,i.class_id,it.name typ FROM items i "
                "JOIN item_types it ON it.type_id=i.type_id WHERE i.item_id=?", (cid,)).fetchone()
            if not row:
                continue
            if row["typ"] == "armor" and row["is_exotic"]:
                counts["exotic_armor"] += 1
                if class_id and row["class_id"] and row["class_id"] != class_id:
                    violations.append(f"Exotic armor '{row['name']}' cannot be used by this class.")
            if row["typ"] == "weapon" and row["is_exotic"]:
                counts["exotic_weapon"] += 1

    if counts["aspect"] > 2:
        violations.append("Too many Aspects (max 2).")
    if counts["exotic_armor"] > 1:
        violations.append("Too many Exotic armor pieces (max 1).")
    if counts["exotic_weapon"] > 1:
        violations.append("Too many Exotic weapons (max 1).")
    return violations, warnings


# ---- synergy ----------------------------------------------------------
def _element_tag_ids(conn, element_id):
    return {r["tag_id"] for r in conn.execute(
        "SELECT tag_id FROM synergy_tags WHERE element_id=?", (element_id,))}


def synergy(conn, element_id, item_ids):
    breakdown = []
    total = 0
    etags = _element_tag_ids(conn, element_id) if element_id else set()
    # tag-overlap synergy: item produces a verb belonging to the subclass element
    for iid in item_ids:
        itags = {r["tag_id"] for r in conn.execute(
            "SELECT tag_id FROM item_tags WHERE item_id=?", (iid,))}
        shared = itags & etags
        if shared:
            names = [r["name"] for r in conn.execute(
                f"SELECT name FROM synergy_tags WHERE tag_id IN ({','.join('?'*len(shared))})",
                tuple(shared))]
            pts = WEIGHTS["tag_synergy_each"]
            total += pts
            nm = conn.execute("SELECT name FROM items WHERE item_id=?", (iid,)).fetchone()["name"]
            breakdown.append({"factor": f"synergy:{nm}", "points": pts,
                              "note": f"aligns with element verbs: {', '.join(names)}"})
    # explicit pair synergies/conflicts
    if item_ids:
        ph = ",".join("?" * len(item_ids))
        for r in conn.execute(
            f"SELECT a_item_id,b_item_id,weight,reason FROM item_synergies "
            f"WHERE a_item_id IN ({ph}) AND b_item_id IN ({ph})",
            tuple(item_ids) + tuple(item_ids)):
            pts = r["weight"] * WEIGHTS["explicit_synergy_scale"]
            total += pts
            breakdown.append({"factor": "pair", "points": pts, "note": r["reason"]})
    return total, breakdown


# ---- top-level scoring -------------------------------------------------
def score_build(conn, spec):
    """spec = {subclass_id, activity_id?, role_id?, season?, components:[{kind,id,slot}]}"""
    sc = _subclass(conn, spec["subclass_id"]) if spec.get("subclass_id") else None
    class_id = sc["class_id"] if sc else spec.get("class_id")
    element_id = sc["element_id"] if sc else spec.get("element_id")
    is_prismatic = bool(sc and sc["elem"] == "Prismatic")
    activity_id = spec.get("activity_id")
    role_id = spec.get("role_id")
    season = spec.get("season", config.CURRENT_SEASON)
    components = spec.get("components", [])

    breakdown = []

    # 1. base viability = weighted average of component viabilities
    item_ids = [c["id"] for c in components if c["kind"] == "item"]
    per_item = []
    for iid in item_ids:
        v = item_viability(conn, iid, activity_id, role_id, season)
        per_item.append(v["score"])
        nm = conn.execute("SELECT name FROM items WHERE item_id=?", (iid,)).fetchone()["name"]
        breakdown.append({"factor": f"base:{nm}", "points": v["score"], "note": v["rationale"]})
    base = sum(per_item) / len(per_item) if per_item else WEIGHTS["default_viability"]

    # 2. element alignment
    align = 0
    for iid in item_ids:
        el = conn.execute("SELECT element_id FROM items WHERE item_id=?", (iid,)).fetchone()["element_id"]
        if element_id and el == element_id:
            align += WEIGHTS["element_align_each"]
    if align:
        breakdown.append({"factor": "element_alignment", "points": align,
                          "note": "weapons/gear matched to subclass element"})

    # 3. synergy
    syn, syn_bd = synergy(conn, element_id, item_ids)
    breakdown.extend(syn_bd)

    # 4. hard-rule validation -> penalties
    violations, warnings = validate(conn, class_id, element_id, is_prismatic, components)
    penalty = len(violations) * WEIGHTS["violation_penalty"]
    if penalty:
        breakdown.append({"factor": "rule_violations", "points": -penalty,
                          "note": "; ".join(violations)})

    total = int(max(0, min(100, round(base + align + syn - penalty))))
    return {
        "score": total,
        **band_meta(total),
        "base": round(base, 1),
        "violations": violations,
        "warnings": warnings,
        "breakdown": breakdown,
        "context": {"class_id": class_id, "element_id": element_id,
                    "activity_id": activity_id, "role_id": role_id, "season": season},
    }


if __name__ == "__main__":
    for s in (10, 30, 55, 75, 95):
        print(s, "->", band_meta(s))
