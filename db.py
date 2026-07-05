"""Database connection, initialization, and reference-data seeding."""
import sqlite3
import os
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "data", "destiny2.db")
SCHEMA_PATH = os.path.join(HERE, "schema.sql")

# Canonical enums ------------------------------------------------------
CLASSES = ["Hunter", "Titan", "Warlock"]

# (name, is_light, is_darkness)
ELEMENTS = [
    ("Kinetic", 0, 0),
    ("Arc", 1, 0),
    ("Solar", 1, 0),
    ("Void", 1, 0),
    ("Stasis", 0, 1),
    ("Strand", 0, 1),
    ("Prismatic", 1, 1),
]

ITEM_TYPES = [
    "weapon", "armor", "mod", "aspect", "fragment",
    "subclass", "artifact_perk", "exotic_class_perk",
]

ROLES = [
    ("DPS", "Sustained damage output"),
    ("Boss-DPS", "Burst/boss damage phases"),
    ("Add-clear", "Clearing groups of minor enemies"),
    ("Survivability", "Staying alive / tanking"),
    ("Support", "Buffing/healing allies, debuffing enemies"),
    ("Ability-spam", "Rapid ability regeneration/uptime"),
    ("Melee", "Melee-focused playstyle"),
    ("PvP", "Crucible / competitive"),
]

ACTIVITIES = [
    ("Raid", "PvE"), ("Dungeon", "PvE"), ("GM Nightfall", "PvE"),
    ("Legend/Expert", "PvE"), ("Onslaught", "PvE"), ("Open World", "PvE"),
    ("Trials of Osiris", "PvP"), ("Competitive", "PvP"), ("Control", "PvP"),
    ("General PvE", "PvE"), ("General PvP", "PvP"),
]

# Fixed roster: (class, element, subclass name, super). Prismatic added per class.
SUBCLASSES = [
    ("Hunter", "Arc", "Arcstrider", "Gathering Storm"),
    ("Hunter", "Solar", "Gunslinger", "Golden Gun"),
    ("Hunter", "Void", "Nightstalker", "Shadowshot"),
    ("Hunter", "Stasis", "Revenant", "Silence and Squall"),
    ("Hunter", "Strand", "Threadrunner", "Silkstrike"),
    ("Hunter", "Prismatic", "Prismatic Hunter", "Storm's Edge"),
    ("Titan", "Arc", "Striker", "Thundercrash"),
    ("Titan", "Solar", "Sunbreaker", "Hammer of Sol"),
    ("Titan", "Void", "Sentinel", "Ward of Dawn"),
    ("Titan", "Stasis", "Behemoth", "Glacial Quake"),
    ("Titan", "Strand", "Berserker", "Bladefury"),
    ("Titan", "Prismatic", "Prismatic Titan", "Twilight Arsenal"),
    ("Warlock", "Arc", "Stormcaller", "Stormtrance"),
    ("Warlock", "Solar", "Dawnblade", "Well of Radiance"),
    ("Warlock", "Void", "Voidwalker", "Nova Bomb"),
    ("Warlock", "Stasis", "Shadebinder", "Winter's Wrath"),
    ("Warlock", "Strand", "Broodweaver", "Needlestorm"),
    ("Warlock", "Prismatic", "Prismatic Warlock", "Song of Flame"),
]


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def connect(path=DB_PATH):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path=DB_PATH, reset=False):
    """Create schema and seed reference tables. Idempotent unless reset=True."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if reset and os.path.exists(path):
        os.remove(path)
    conn = connect(path)
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    _seed(conn)
    conn.commit()
    return conn


def _seed(conn):
    c = conn.cursor()
    for i, name in enumerate(CLASSES, 1):
        c.execute("INSERT OR IGNORE INTO classes(class_id,name) VALUES(?,?)", (i, name))
    for i, (name, lt, dk) in enumerate(ELEMENTS, 1):
        c.execute("INSERT OR IGNORE INTO elements(element_id,name,is_light,is_darkness) VALUES(?,?,?,?)",
                  (i, name, lt, dk))
    for i, name in enumerate(ITEM_TYPES, 1):
        c.execute("INSERT OR IGNORE INTO item_types(type_id,name) VALUES(?,?)", (i, name))
    for i, (name, desc) in enumerate(ROLES, 1):
        c.execute("INSERT OR IGNORE INTO roles(role_id,name,description) VALUES(?,?,?)", (i, name, desc))
    for i, (name, mode) in enumerate(ACTIVITIES, 1):
        c.execute("INSERT OR IGNORE INTO activities(activity_id,name,mode) VALUES(?,?,?)", (i, name, mode))
    cls_map = {r["name"]: r["class_id"] for r in c.execute("SELECT * FROM classes")}
    el_map = {r["name"]: r["element_id"] for r in c.execute("SELECT * FROM elements")}
    for cls, el, name, sup in SUBCLASSES:
        c.execute("INSERT OR IGNORE INTO subclasses(class_id,element_id,name,super_name)"
                  " VALUES(?,?,?,?)", (cls_map[cls], el_map[el], name, sup))


# Convenience lookups (cached per-connection) --------------------------
def lookup_maps(conn):
    m = {}
    m["class"] = {r["name"].lower(): r["class_id"] for r in conn.execute("SELECT * FROM classes")}
    m["element"] = {r["name"].lower(): r["element_id"] for r in conn.execute("SELECT * FROM elements")}
    m["type"] = {r["name"].lower(): r["type_id"] for r in conn.execute("SELECT * FROM item_types")}
    m["role"] = {r["name"].lower(): r["role_id"] for r in conn.execute("SELECT * FROM roles")}
    m["activity"] = {r["name"].lower(): r["activity_id"] for r in conn.execute("SELECT * FROM activities")}
    return m


def register_source(conn, name, kind, version=None):
    cur = conn.execute(
        "INSERT INTO sources(name,kind,version,imported_at) VALUES(?,?,?,?)",
        (name, kind, version, now_iso()),
    )
    return cur.lastrowid


def add_ref(conn, source_id, target_table, target_id, locator=None, quote=None, confidence=1.0):
    conn.execute(
        "INSERT INTO source_refs(source_id,target_table,target_id,locator,quote,confidence)"
        " VALUES(?,?,?,?,?,?)",
        (source_id, target_table, target_id, locator, (quote or "")[:2000], confidence),
    )


if __name__ == "__main__":
    import sys
    reset = "--reset" in sys.argv
    conn = init_db(reset=reset)
    print("Initialized DB at", DB_PATH, "(reset)" if reset else "")
    for t in ["classes", "elements", "item_types", "roles", "activities"]:
        n = conn.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
        print(f"  {t}: {n}")
