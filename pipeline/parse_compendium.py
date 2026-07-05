"""Parser for Destiny_Data_Compendium.xlsx.

Each sheet has its own hand-made layout, so we route per sheet:
  * Exotic Armor        -> 3 fixed class blocks (Hunter/Titan/Warlock)
  * <Element> Subclasses-> fragments (by naming convention) + aspects (by class column block)
  * Gear Perks & Mods   -> weapon traits / mods
  * Armor Set Bonuses   -> set bonus 'items'
  * Artifact Perks(+Archive) -> artifact perks (current vs legacy)
  * Exotic Class Perks  -> Spirit-of-X perks
  * Exotic Weapons      -> exotic weapon names + notes (best-effort)
"""
import os
import re
import sys
import openpyxl
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from . import common as C
from . import store as S

COMPENDIUM_PATH_DEFAULT = config.COMPENDIUM_PATH

# Element -> fragment name prefix (subclass sheets abbreviate to the distinctive word)
ELEMENT_FRAG_PREFIX = {
    "Solar": "Ember of", "Arc": "Spark of", "Void": "Echo of",
    "Stasis": "Whisper of", "Strand": "Thread of", "Prismatic": "Facet of",
}
SUBCLASS_SHEETS = ["Arc Subclasses", "Solar Subclasses", "Void Subclasses",
                   "Stasis Subclasses", "Strand Subclasses", "Prismatic Subclasses"]
SECTION_HEADERS = {"Glossary", "Fragments", "Grenade Abilities", "Class Abilities",
                   "Melee Abilities", "Aspects", "Aspect", "Supers", "Super"}
ASPECT_CLASS_ORDER = ["Hunter", "Titan", "Warlock"]  # 3 Aspects sections appear in this order


def _first_line(cell):
    """Names are the first physical line of a newline-crammed cell."""
    if cell is None:
        return None
    return str(cell).split("\n")[0].strip()


def _rows(path, sheet):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet]
    data = [list(r) for r in ws.iter_rows(values_only=True)]
    wb.close()
    return data


# ---------------------------------------------------------------- Exotic Armor
def parse_exotic_armor(conn, maps, source_id, path):
    rows = _rows(path, "Exotic Armor")
    blocks = [("Hunter", 0, 2), ("Titan", 3, 5), ("Warlock", 6, 8)]  # (class, name_col, notes_col)
    n = 0
    for i, r in enumerate(rows):
        if i < 5:
            continue
        for cls, nc, dc in blocks:
            name = _first_line(r[nc]) if len(r) > nc and r[nc] else None
            notes = C.clean(r[dc]) if len(r) > dc and r[dc] else None
            # A genuine exotic row has a name AND a substantial effect description.
            if not name or C.is_noise(name) or not C.looks_like_name(name):
                continue
            if not notes or len(notes) < 20:
                continue
            item_id = S.upsert_item(
                conn, maps, name=name, type_name="armor", class_name=cls,
                is_exotic=1, description=notes,
                source_id=source_id, locator=f"Exotic Armor!{cls} row{i+1}", quote=notes)
            S.set_armor(conn, item_id, exotic_perk_desc=notes)
            n += 1
    return n


# ----------------------------------------------------------- Subclass sheets
def parse_subclass_sheet(conn, maps, source_id, path, sheet):
    """Section-driven vertical parse: names in col1, descriptions in col3, stat
    changes in col13. Extracts Glossary verbs, element-gated Fragments, and
    per-class Aspects (the 3 'Aspects' sections map to Hunter/Titan/Warlock)."""
    element = C.detect_element(sheet)
    rows = _rows(path, sheet)
    frags = aspects = tags = 0
    section = None
    aspect_idx = -1
    frag_prefix = ELEMENT_FRAG_PREFIX.get(element, "")

    for i, r in enumerate(rows):
        c1 = _first_line(r[1]) if len(r) > 1 and r[1] else None
        if c1 in SECTION_HEADERS:
            section = "Aspects" if c1 in ("Aspects", "Aspect") else c1  # normalize sing/plural
            if section == "Aspects":
                aspect_idx += 1
            continue
        if not c1 or C.is_noise(c1):
            continue
        desc = C.clean(r[3]) if len(r) > 3 and r[3] else None
        stat = C.clean(r[13]) if len(r) > 13 and r[13] else None

        if section == "Glossary" and element:
            # element verbs / keywords (Scorch, Ignition, Radiant, Jolt, Woven Mail...)
            S.upsert_synergy_tag(conn, maps, name=c1, category="verb", element_name=element)
            tags += 1
        elif section == "Fragments" and element and frag_prefix:
            full = f"{frag_prefix} {c1}"
            fid = S.upsert_fragment(conn, maps, name=full, element_name=element,
                                    description=desc, source_id=source_id,
                                    locator=f"{sheet}!row{i+1}", quote=desc)
            if stat:
                conn.execute("UPDATE fragments SET stat_mods_json=? WHERE fragment_id=?",
                             (f'{{"raw":"{stat}"}}', fid))
            frags += 1
        elif section == "Aspects" and element and desc and C.looks_like_name(c1, max_words=6):
            cls = ASPECT_CLASS_ORDER[aspect_idx] if 0 <= aspect_idx < 3 else None
            S.upsert_aspect(conn, maps, name=c1, class_name=cls, element_name=element,
                            description=desc, source_id=source_id,
                            locator=f"{sheet}!row{i+1}", quote=desc)
            aspects += 1
    return frags, aspects, tags


# --------------------------------------------------------- Gear Perks & Mods
def parse_gear_perks(conn, maps, source_id, path):
    rows = _rows(path, "Gear Perks & Mods")
    n = 0
    for i, r in enumerate(rows):
        if i < 4:
            continue
        name = C.clean(r[0]) if r and r[0] else None
        desc = C.clean(r[2]) if len(r) > 2 and r[2] else None
        if not name or C.is_noise(name) or not C.looks_like_name(name):
            continue
        kind = "weapon_trait"
        S.upsert_perk(conn, name=name, kind=kind, description=desc,
                      source_id=source_id, locator=f"Gear Perks & Mods!row{i+1}", quote=desc)
        n += 1
    return n


# --------------------------------------------------------- Armor Set Bonuses
def parse_set_bonuses(conn, maps, source_id, path):
    rows = _rows(path, "Armor Set Bonuses")
    n = 0
    for i, r in enumerate(rows):
        if i < 4:
            continue
        name = C.clean(r[0]) if r and r[0] else None
        desc = C.clean(r[2]) if len(r) > 2 and r[2] else None
        if not name or C.is_noise(name) or not C.looks_like_name(name):
            continue
        S.upsert_item(conn, maps, name=name, type_name="mod", subtype="Armor Set Bonus",
                      description=desc, source_id=source_id,
                      locator=f"Armor Set Bonuses!row{i+1}", quote=desc)
        n += 1
    return n


# ------------------------------------------------------------- Artifact Perks
def parse_artifact(conn, maps, source_id, path, sheet, current):
    rows = _rows(path, sheet)
    n = 0
    for i, r in enumerate(rows):
        for ci, cell in enumerate(r):
            name = C.clean(cell)
            if not name or C.is_noise(name) or not C.looks_like_name(name, max_words=4):
                continue
            desc = None
            for j in range(ci + 1, min(ci + 4, len(r))):
                if r[j] and not C.is_noise(r[j]) and len(C.clean(r[j])) > 20:
                    desc = C.clean(r[j]); break
            if not desc:
                continue
            iid = S.upsert_item(conn, maps, name=name, type_name="artifact_perk",
                                description=desc, source_id=source_id,
                                locator=f"{sheet}!row{i+1}", quote=desc)
            conn.execute("UPDATE items SET is_current=? WHERE item_id=?", (1 if current else 0, iid))
            n += 1
    return n


# --------------------------------------------------------- Exotic Class Perks
def parse_exotic_class_perks(conn, maps, source_id, path):
    rows = _rows(path, "Exotic Class Perks")
    n = 0
    for i, r in enumerate(rows):
        for ci, cell in enumerate(r):
            name = C.clean(cell)
            if not name or not name.lower().startswith("spirit of"):
                continue
            desc = None
            for j in range(ci + 1, min(ci + 3, len(r))):
                if r[j] and not C.is_noise(r[j]):
                    desc = C.clean(r[j]); break
            S.upsert_item(conn, maps, name=name, type_name="exotic_class_perk",
                          is_exotic=1, description=desc, source_id=source_id,
                          locator=f"Exotic Class Perks!row{i+1}", quote=desc)
            n += 1
    return n


# ------------------------------------------------------------ Exotic Weapons
def parse_exotic_weapons(conn, maps, source_id, path):
    """col0 = 'Name\\nPerk\\n...' (name is first line); col3 = 'Element Frame Type\\n...desc'."""
    rows = _rows(path, "Exotic Weapons")
    slot = None
    n = 0
    for i, r in enumerate(rows):
        if i < 5 or not r or not r[0]:
            continue
        head = _first_line(r[0])
        if head and head.lower().endswith("weapons"):     # section header e.g. 'Kinetic Slot Weapons'
            slot = head.replace("Slot", "").replace("Weapons", "").strip() or slot
            continue
        name = head
        col3 = C.clean(r[3]) if len(r) > 3 and r[3] else None
        if not name or C.is_noise(name) or not C.looks_like_name(name, max_words=5) or not col3:
            continue
        element = C.detect_element(col3)
        S.upsert_item(conn, maps, name=name, type_name="weapon", subtype=slot,
                      element_name=element, is_exotic=1, description=col3,
                      source_id=source_id, locator=f"Exotic Weapons!row{i+1}", quote=col3)
        n += 1
    return n


def parse(conn, maps, source_id, path=COMPENDIUM_PATH_DEFAULT):
    counts = {}
    counts["exotic_armor"] = parse_exotic_armor(conn, maps, source_id, path)
    counts["exotic_weapons"] = parse_exotic_weapons(conn, maps, source_id, path)
    counts["exotic_class_perks"] = parse_exotic_class_perks(conn, maps, source_id, path)
    counts["gear_perks"] = parse_gear_perks(conn, maps, source_id, path)
    counts["set_bonuses"] = parse_set_bonuses(conn, maps, source_id, path)
    counts["artifact_current"] = parse_artifact(conn, maps, source_id, path, "Artifact Perks", True)
    counts["artifact_archive"] = parse_artifact(conn, maps, source_id, path, "Artifact Perks Archive", False)
    frags = aspects = tags = 0
    for sheet in SUBCLASS_SHEETS:
        f, a, t = parse_subclass_sheet(conn, maps, source_id, path, sheet)
        frags += f; aspects += a; tags += t
    counts["fragments"] = frags
    counts["aspects"] = aspects
    counts["synergy_tags"] = tags
    return counts
