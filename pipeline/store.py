"""Upsert helpers that write normalized rows and record provenance.

All parsers go through these so that dedup, FK resolution, and source_refs
are handled consistently in one place.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db import add_ref, now_iso


def _id(maps, kind, name):
    if name is None:
        return None
    return maps[kind].get(str(name).lower())


def upsert_item(conn, maps, *, name, type_name, subtype=None, class_name=None,
                element_name=None, is_exotic=0, description=None, season=None,
                source_id=None, locator=None, quote=None, confidence=1.0):
    """Insert or fetch an item; returns item_id. Dedup key = (name,type,class)."""
    type_id = _id(maps, "type", type_name)
    class_id = _id(maps, "class", class_name)
    element_id = _id(maps, "element", element_name)
    if type_id is None:
        raise ValueError(f"unknown item type {type_name!r}")

    row = conn.execute(
        "SELECT item_id FROM items WHERE name=? AND type_id=? AND IFNULL(class_id,0)=IFNULL(?,0)",
        (name, type_id, class_id),
    ).fetchone()
    if row:
        item_id = row["item_id"]
        # fill in description/element if we now have better data
        conn.execute(
            "UPDATE items SET description=COALESCE(?,description),"
            " element_id=COALESCE(element_id,?), subtype=COALESCE(subtype,?),"
            " is_exotic=MAX(is_exotic,?), last_updated=? WHERE item_id=?",
            (description, element_id, subtype, is_exotic, now_iso(), item_id),
        )
    else:
        cur = conn.execute(
            "INSERT INTO items(name,type_id,subtype,class_id,element_id,is_exotic,"
            "description,season_added,last_updated) VALUES(?,?,?,?,?,?,?,?,?)",
            (name, type_id, subtype, class_id, element_id, is_exotic, description, season, now_iso()),
        )
        item_id = cur.lastrowid
        conn.execute("INSERT INTO items_fts(rowid,name,subtype,description) VALUES(?,?,?,?)",
                     (item_id, name, subtype or "", description or ""))
    if source_id:
        add_ref(conn, source_id, "items", item_id, locator, quote, confidence)
    return item_id


def set_weapon(conn, item_id, **stats):
    cols = ["ammo_type", "slot", "frame", "rpm", "range_stat", "handling",
            "reload", "shot_dmg", "melee_dmg", "shield_duration"]
    vals = {k: stats.get(k) for k in cols}
    conn.execute(
        f"INSERT INTO weapons(item_id,{','.join(cols)}) VALUES(?,{','.join('?'*len(cols))})"
        f" ON CONFLICT(item_id) DO UPDATE SET " + ",".join(f"{c}=COALESCE(excluded.{c},{c})" for c in cols),
        (item_id, *[vals[c] for c in cols]),
    )


def set_armor(conn, item_id, slot=None, exotic_perk_name=None, exotic_perk_desc=None):
    conn.execute(
        "INSERT INTO armor(item_id,slot,exotic_perk_name,exotic_perk_desc) VALUES(?,?,?,?)"
        " ON CONFLICT(item_id) DO UPDATE SET slot=COALESCE(excluded.slot,slot),"
        " exotic_perk_name=COALESCE(excluded.exotic_perk_name,exotic_perk_name),"
        " exotic_perk_desc=COALESCE(excluded.exotic_perk_desc,exotic_perk_desc)",
        (item_id, slot, exotic_perk_name, exotic_perk_desc),
    )


def upsert_perk(conn, *, name, kind, description=None, column_slot=None, is_enhanced=0,
                source_id=None, locator=None, quote=None):
    row = conn.execute(
        "SELECT perk_id FROM perks WHERE name=? AND kind=? AND is_enhanced=?",
        (name, kind, is_enhanced),
    ).fetchone()
    if row:
        perk_id = row["perk_id"]
        conn.execute("UPDATE perks SET description=COALESCE(?,description),"
                     " column_slot=COALESCE(column_slot,?) WHERE perk_id=?",
                     (description, column_slot, perk_id))
    else:
        cur = conn.execute(
            "INSERT INTO perks(name,kind,column_slot,description,is_enhanced) VALUES(?,?,?,?,?)",
            (name, kind, column_slot, description, is_enhanced),
        )
        perk_id = cur.lastrowid
    if source_id:
        add_ref(conn, source_id, "perks", perk_id, locator, quote)
    return perk_id


def assign_perk(conn, perk_id, item_id=None, subtype=None, curated=0):
    conn.execute(
        "INSERT OR IGNORE INTO perk_assignments(perk_id,item_id,applies_to_subtype,is_curated)"
        " VALUES(?,?,?,?)", (perk_id, item_id, subtype, curated),
    )


def upsert_fragment(conn, maps, *, name, element_name, description=None,
                    source_id=None, locator=None, quote=None):
    element_id = _id(maps, "element", element_name)
    row = conn.execute("SELECT fragment_id FROM fragments WHERE name=? AND element_id=?",
                       (name, element_id)).fetchone()
    if row:
        return row["fragment_id"]
    cur = conn.execute("INSERT INTO fragments(element_id,name,description) VALUES(?,?,?)",
                       (element_id, name, description))
    fid = cur.lastrowid
    if source_id:
        add_ref(conn, source_id, "fragments", fid, locator, quote)
    return fid


def upsert_synergy_tag(conn, maps, *, name, category=None, element_name=None):
    element_id = _id(maps, "element", element_name)
    row = conn.execute("SELECT tag_id FROM synergy_tags WHERE name=?", (name,)).fetchone()
    if row:
        return row["tag_id"]
    cur = conn.execute(
        "INSERT INTO synergy_tags(name,category,element_id) VALUES(?,?,?)",
        (name, category, element_id))
    return cur.lastrowid


def upsert_aspect(conn, maps, *, name, class_name, element_name, description=None,
                  source_id=None, locator=None, quote=None):
    class_id = _id(maps, "class", class_name)
    element_id = _id(maps, "element", element_name)
    row = conn.execute(
        "SELECT aspect_id FROM aspects WHERE name=? AND class_id=? AND element_id=?",
        (name, class_id, element_id)).fetchone()
    if row:
        return row["aspect_id"]
    cur = conn.execute(
        "INSERT INTO aspects(class_id,element_id,name,description) VALUES(?,?,?,?)",
        (class_id, element_id, name, description))
    aid = cur.lastrowid
    if source_id:
        add_ref(conn, source_id, "aspects", aid, locator, quote)
    return aid
