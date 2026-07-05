"""Parser for Destiny2_Glaive_Compendium.xlsx.

High-value sheet: 'Glaive List' is a clean stat table with curated best perks.
We also mine the interaction sheets for weapon/aspect/armor-mod perk names.
"""
import os
import re
import sys
import openpyxl
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from . import common as C
from . import store as S

GLAIVE_PATH_DEFAULT = config.GLAIVE_PATH

# roll-test / variant rows we don't want as catalog weapons
VARIANT_RE = re.compile(r"\{|\bv\d+\s*T\d+\b|\bhold\b", re.I)


def _rows(path, sheet):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet]
    data = [list(r) for r in ws.iter_rows(values_only=True)]
    wb.close()
    return data


def parse_glaive_list(conn, maps, source_id, path):
    rows = _rows(path, "Glaive List")
    # header at row index 1
    added = 0
    seen = set()
    for i, r in enumerate(rows):
        if i < 4:
            continue
        name = C.clean(r[1]) if len(r) > 1 else None
        if not name or C.is_noise(name):
            continue
        # skip commentary / non-weapon rows (e.g. "Combat notes:", "Best in slot:")
        if name.endswith(":") or "notes" in name.lower() or not C.looks_like_name(name):
            continue
        if VARIANT_RE.search(name):
            continue
        base = name.split("{")[0].strip()
        if base.lower() in seen:
            continue
        seen.add(base.lower())

        slotframe = C.clean(r[2]) if len(r) > 2 else ""
        slot, frame = None, None
        if slotframe:
            parts = slotframe.split()
            slot = parts[0] if parts else None
            frame = " ".join(parts[1:]) if len(parts) > 1 else None
        affinity = C.detect_element(r[3]) if len(r) > 3 else None

        item_id = S.upsert_item(
            conn, maps, name=base, type_name="weapon", subtype="Glaive",
            element_name=affinity, is_exotic=0,
            description=f"Glaive. Traits: {C.clean(r[4])}" if len(r) > 4 and r[4] else "Glaive.",
            source_id=source_id, locator=f"Glaive List!row{i+1}", quote=slotframe,
        )
        S.set_weapon(
            conn, item_id, slot=slot, frame=frame, ammo_type="Special",
            rpm=C.norm_num(r[5]) if len(r) > 5 else None,
            shot_dmg=C.norm_num(r[6]) if len(r) > 6 else None,
            melee_dmg=C.norm_num(r[7]) if len(r) > 7 else None,
            range_stat=C.norm_num(r[9]) if len(r) > 9 else None,
            shield_duration=C.norm_num(r[10]) if len(r) > 10 else None,
            handling=C.norm_num(r[11]) if len(r) > 11 else None,
            reload=C.norm_num(r[12]) if len(r) > 12 else None,
        )
        # curated best perks (cols 14 & 15) -> perks + assignments to this glaive
        for col, slot_no in ((14, 3), (15, 4)):
            if len(r) > col and r[col]:
                for pname in C.split_perk_list(r[col]):
                    pid = S.upsert_perk(conn, name=pname, kind="weapon_trait",
                                        column_slot=slot_no, source_id=source_id,
                                        locator=f"Glaive List!row{i+1}")
                    S.assign_perk(conn, pid, item_id=item_id, curated=1)
        added += 1
    return added


def parse_interaction_sheet(conn, maps, source_id, path, sheet, perk_kind):
    """Interaction sheets: col1 holds an entity name, remaining cols are notes.
    We register the named entities as perks/tags with their interaction note."""
    rows = _rows(path, sheet)
    added = 0
    for i, r in enumerate(rows):
        if i < 2 or len(r) < 2:
            continue
        name = C.clean(r[1])
        note = C.clean(r[-2]) if len(r) >= 2 else None  # Notes usually 2nd-last col
        if not name or C.is_noise(name) or not C.looks_like_name(name):
            continue
        S.upsert_perk(conn, name=name, kind=perk_kind, description=note,
                      source_id=source_id, locator=f"{sheet}!row{i+1}", quote=note)
        added += 1
    return added


def parse(conn, maps, source_id, path=GLAIVE_PATH_DEFAULT):
    counts = {}
    counts["glaives"] = parse_glaive_list(conn, maps, source_id, path)
    counts["weapon_perk_interactions"] = parse_interaction_sheet(
        conn, maps, source_id, path, "Weapon Perk Interactions", "weapon_trait")
    counts["aspect_interactions"] = parse_interaction_sheet(
        conn, maps, source_id, path, "Aspect Interactions", "aspect_interaction")
    counts["armor_mod_interactions"] = parse_interaction_sheet(
        conn, maps, source_id, path, "Armor Mod Interactions", "armor_mod")
    return counts
