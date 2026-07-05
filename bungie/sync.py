"""Map Bungie manifest definitions into the normalized DB.

Two responsibilities:
  1. Enrich existing (document-sourced) items with authoritative fields:
     bungie_hash, icon_url, element, class, exotic flag.
  2. Insert canonical items the documents missed (full weapon/armor catalog).

`map_item_def` is a pure function so it can be unit-tested without a network
call or API key (see the __main__ self-test).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db as DB
import config
from db import now_iso

# Bungie enums (https://bungie-net.github.io/multi/schema_Destiny-DestinyClass.html)
CLASS_BY_TYPE = {0: "Titan", 1: "Hunter", 2: "Warlock"}       # 3 = any/none
TIER_EXOTIC = 6
ITEMTYPE = {2: "armor", 3: "weapon", 19: "mod"}                # DestinyItemType (subset)


def map_item_def(idef, damage_names):
    """Convert one DestinyInventoryItemDefinition into our normalized dict.
    Returns None for items we don't catalog (dummies, currencies, no name)."""
    dp = idef.get("displayProperties", {})
    name = (dp.get("name") or "").strip()
    if not name or idef.get("redacted"):
        return None
    itype = ITEMTYPE.get(idef.get("itemType"))
    if itype is None:
        return None  # not a weapon/armor/mod

    class_id_type = idef.get("classType", 3)
    cls = CLASS_BY_TYPE.get(class_id_type)  # None => any

    # element: prefer defaultDamageType (weapons); armor has no damage type
    elem = None
    dhash = idef.get("defaultDamageTypeHash")
    if dhash and dhash in damage_names:
        elem = damage_names[dhash]

    tier = idef.get("inventory", {}).get("tierType")
    is_exotic = 1 if tier == TIER_EXOTIC else 0

    icon = dp.get("icon")
    icon_url = (config.BUNGIE_ROOT + icon) if icon else None

    return {
        "bungie_hash": idef.get("hash"),
        "name": name,
        "type_name": itype,
        "subtype": idef.get("itemTypeDisplayName"),
        "class_name": cls,
        "element_name": elem,
        "is_exotic": is_exotic,
        "description": (dp.get("description") or "").strip() or None,
        "icon_url": icon_url,
    }


def sync(conn, defs, insert_missing=True, only_exotic=False):
    """Apply manifest definitions. `defs` is the dict from BungieClient.download_wanted."""
    maps = DB.lookup_maps(conn)
    items = defs["DestinyInventoryItemDefinition"]
    damage_defs = defs.get("DestinyDamageTypeDefinition", {})
    damage_names = {int(h): d["displayProperties"]["name"]
                    for h, d in damage_defs.items()
                    if d.get("displayProperties", {}).get("name")}

    enriched = inserted = 0
    for h, idef in items.items():
        m = map_item_def(idef, damage_names)
        if not m:
            continue
        if only_exotic and not m["is_exotic"]:
            continue
        type_id = maps["type"].get(m["type_name"])
        class_id = maps["class"].get((m["class_name"] or "").lower())
        element_id = maps["element"].get((m["element_name"] or "").lower())

        # try to match an existing document-sourced item by (name, type[, class])
        row = conn.execute(
            "SELECT item_id FROM items WHERE name=? AND type_id=? AND IFNULL(class_id,0)=IFNULL(?,0)",
            (m["name"], type_id, class_id)).fetchone()
        if row:
            conn.execute(
                "UPDATE items SET bungie_hash=COALESCE(bungie_hash,?),"
                " icon_url=COALESCE(icon_url,?), element_id=COALESCE(element_id,?),"
                " subtype=COALESCE(subtype,?), is_exotic=MAX(is_exotic,?),"
                " description=COALESCE(description,?), last_updated=? WHERE item_id=?",
                (m["bungie_hash"], m["icon_url"], element_id, m["subtype"],
                 m["is_exotic"], m["description"], now_iso(), row["item_id"]))
            enriched += 1
        elif insert_missing:
            cur = conn.execute(
                "INSERT OR IGNORE INTO items(bungie_hash,name,type_id,subtype,class_id,"
                "element_id,is_exotic,description,icon_url,last_updated)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (m["bungie_hash"], m["name"], type_id, m["subtype"], class_id,
                 element_id, m["is_exotic"], m["description"], m["icon_url"], now_iso()))
            if cur.rowcount:
                inserted += 1
    conn.commit()
    return {"enriched": enriched, "inserted": inserted}


def run(insert_missing=True, only_exotic=False, force=False):
    """End-to-end: download manifest + sync. Requires BUNGIE_API_KEY."""
    from bungie.client import BungieClient
    conn = DB.connect()
    sid = DB.register_source(conn, "Bungie Manifest", "bungie_api")
    cl = BungieClient()
    defs, version = cl.download_wanted(force=force)
    conn.execute("UPDATE sources SET version=? WHERE source_id=?", (version, sid))
    result = sync(conn, defs, insert_missing, only_exotic)
    conn.commit()
    result["manifest_version"] = version
    return result


if __name__ == "__main__":
    # Offline self-test of the pure mapping (no key / network needed).
    fake_damage = {111: "Void", 222: "Solar"}
    fake_item = {
        "hash": 999, "itemType": 2, "classType": 1, "redacted": False,
        "defaultDamageTypeHash": 111,
        "inventory": {"tierType": 6},
        "itemTypeDisplayName": "Hunter Helmet",
        "displayProperties": {"name": "Assassin's Cowl", "description": "…", "icon": "/img/x.png"},
    }
    out = map_item_def(fake_item, fake_damage)
    assert out["name"] == "Assassin's Cowl" and out["class_name"] == "Hunter"
    assert out["is_exotic"] == 1 and out["type_name"] == "armor"
    assert out["icon_url"].endswith("/img/x.png")
    print("map_item_def self-test OK:", out)
    print("\nTo run a live sync: set BUNGIE_API_KEY in .env, then")
    print("  python -c \"import bungie.sync as s; print(s.run(only_exotic=True))\"")
