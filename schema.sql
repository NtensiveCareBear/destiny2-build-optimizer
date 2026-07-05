-- =====================================================================
-- Destiny 2 Build Optimizer — normalized schema
-- Target: SQLite 3.35+
-- Design goals:
--   * Typed, related game entities (not text blobs)
--   * Element/class gating enforceable by FK + junction tables  (see build_rules)
--   * Every enriched fact carries provenance back to a source
--   * Scoring is data-driven (viability_scores + item_synergies)
-- =====================================================================
PRAGMA foreign_keys = ON;

-- ----------------------------------------------------------------------
-- 1. REFERENCE / ENUM TABLES
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS classes (
    class_id   INTEGER PRIMARY KEY,
    name       TEXT UNIQUE NOT NULL          -- Hunter, Titan, Warlock
);

CREATE TABLE IF NOT EXISTS elements (
    element_id INTEGER PRIMARY KEY,
    name       TEXT UNIQUE NOT NULL,         -- Kinetic, Arc, Solar, Void, Stasis, Strand, Prismatic
    is_light   INTEGER NOT NULL DEFAULT 0,   -- Arc/Solar/Void = light, Stasis/Strand = dark
    is_darkness INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS item_types (
    type_id    INTEGER PRIMARY KEY,
    name       TEXT UNIQUE NOT NULL          -- weapon, armor, mod, aspect, fragment, subclass, artifact_perk, exotic_class_perk
);

CREATE TABLE IF NOT EXISTS roles (
    role_id    INTEGER PRIMARY KEY,
    name       TEXT UNIQUE NOT NULL,         -- DPS, Boss-DPS, Add-clear, Survivability, Support, Ability-spam, Melee, PvP
    description TEXT
);

CREATE TABLE IF NOT EXISTS activities (
    activity_id INTEGER PRIMARY KEY,
    name        TEXT UNIQUE NOT NULL,        -- Raid, Dungeon, GM Nightfall, Trials, Onslaught, Open World...
    mode        TEXT NOT NULL CHECK (mode IN ('PvE','PvP','Both'))
);

-- ----------------------------------------------------------------------
-- 2. PROVENANCE  (keeps the original documents as the cited evidence layer)
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sources (
    source_id   INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,              -- filename or 'Bungie Manifest'
    kind        TEXT NOT NULL,              -- pdf | xlsx | bungie_api
    version     TEXT,                       -- manifest version / doc date
    imported_at TEXT NOT NULL
);

-- A fact-level citation: which source (page/sheet/row) backs a given row in a given table.
CREATE TABLE IF NOT EXISTS source_refs (
    ref_id       INTEGER PRIMARY KEY,
    source_id    INTEGER NOT NULL REFERENCES sources(source_id),
    target_table TEXT NOT NULL,             -- e.g. 'items', 'item_synergies'
    target_id    INTEGER NOT NULL,
    locator      TEXT,                      -- 'p.34' | 'Exotic Armor!A5' | manifest hash
    quote        TEXT,                      -- the raw supporting text
    confidence   REAL DEFAULT 1.0           -- 0..1 (LLM-extracted facts < 1.0)
);
CREATE INDEX IF NOT EXISTS idx_source_refs_target ON source_refs(target_table, target_id);

-- ----------------------------------------------------------------------
-- 3. CORE CATALOG
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS items (
    item_id       INTEGER PRIMARY KEY,
    bungie_hash   INTEGER UNIQUE,           -- authoritative id from Bungie manifest (nullable until synced)
    name          TEXT NOT NULL,
    type_id       INTEGER NOT NULL REFERENCES item_types(type_id),
    subtype       TEXT,                     -- Glaive, Hand Cannon, Helmet, Class Item, Grenade...
    class_id      INTEGER REFERENCES classes(class_id),   -- NULL = any class
    element_id    INTEGER REFERENCES elements(element_id),-- NULL = none/kinetic-agnostic
    is_exotic     INTEGER NOT NULL DEFAULT 0,
    description   TEXT,
    icon_url      TEXT,
    season_added  INTEGER,
    is_current    INTEGER NOT NULL DEFAULT 1,-- still obtainable / relevant this season
    last_updated  TEXT,
    UNIQUE (name, type_id, class_id)
);
CREATE INDEX IF NOT EXISTS idx_items_type   ON items(type_id);
CREATE INDEX IF NOT EXISTS idx_items_class  ON items(class_id);
CREATE INDEX IF NOT EXISTS idx_items_elem   ON items(element_id);
CREATE INDEX IF NOT EXISTS idx_items_exotic ON items(is_exotic);

-- Weapon-specific stats (1:1 extension of items where type=weapon)
CREATE TABLE IF NOT EXISTS weapons (
    item_id     INTEGER PRIMARY KEY REFERENCES items(item_id) ON DELETE CASCADE,
    ammo_type   TEXT,                       -- Primary, Special, Heavy
    slot        TEXT,                       -- Kinetic, Energy, Power
    frame       TEXT,                       -- Aggressive, Adaptive, Lightweight...
    rpm         REAL,
    range_stat  REAL,
    handling    REAL,
    reload      REAL,
    shot_dmg    REAL,                        -- from glaive compendium; nullable
    melee_dmg   REAL,
    shield_duration REAL
);

-- Armor-specific (exotic perk text etc.)
CREATE TABLE IF NOT EXISTS armor (
    item_id     INTEGER PRIMARY KEY REFERENCES items(item_id) ON DELETE CASCADE,
    slot        TEXT,                       -- Helmet, Arms, Chest, Legs, Class Item
    exotic_perk_name TEXT,
    exotic_perk_desc TEXT
);

-- ----------------------------------------------------------------------
-- 4. SUBCLASS SYSTEM  (element gating enforced structurally)
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS subclasses (
    subclass_id INTEGER PRIMARY KEY,
    class_id    INTEGER NOT NULL REFERENCES classes(class_id),
    element_id  INTEGER NOT NULL REFERENCES elements(element_id),
    name        TEXT NOT NULL,              -- Gunslinger, Sentinel, Broodweaver, Prismatic...
    super_name  TEXT,
    UNIQUE (class_id, element_id, name)
);

-- Aspects belong to a (class, element) — i.e. a subclass family.
CREATE TABLE IF NOT EXISTS aspects (
    aspect_id     INTEGER PRIMARY KEY,
    class_id      INTEGER NOT NULL REFERENCES classes(class_id),
    element_id    INTEGER NOT NULL REFERENCES elements(element_id),
    name          TEXT NOT NULL,
    description   TEXT,
    fragment_slots INTEGER DEFAULT 0,
    UNIQUE (class_id, element_id, name)
);

-- Fragments are element-gated (class-agnostic in D2). Prismatic can borrow across elements,
-- handled via fragment_prismatic flag rather than duplicating rows.
CREATE TABLE IF NOT EXISTS fragments (
    fragment_id   INTEGER PRIMARY KEY,
    element_id    INTEGER NOT NULL REFERENCES elements(element_id),
    name          TEXT NOT NULL,
    description   TEXT,
    stat_mods_json TEXT,                    -- {"Recovery": -10, "Discipline": +10}
    prismatic_ok  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (element_id, name)
);

-- ----------------------------------------------------------------------
-- 5. PERKS / MODS  (with valid-target resolution)
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS perks (
    perk_id     INTEGER PRIMARY KEY,
    bungie_hash INTEGER UNIQUE,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL,              -- weapon_trait, origin_trait, intrinsic, armor_mod, weapon_mod
    column_slot INTEGER,                    -- weapon perk column (3/4) where applicable
    description TEXT,
    is_enhanced INTEGER NOT NULL DEFAULT 0,
    UNIQUE (name, kind, is_enhanced)
);

-- Resolves "which perk is valid on which weapon / weapon-type" (fixes the glaive-perk problem).
-- Exactly one of (item_id, applies_to_subtype) should be set.
CREATE TABLE IF NOT EXISTS perk_assignments (
    assignment_id      INTEGER PRIMARY KEY,
    perk_id            INTEGER NOT NULL REFERENCES perks(perk_id),
    item_id            INTEGER REFERENCES items(item_id),   -- specific weapon
    applies_to_subtype TEXT,                                -- OR a weapon subtype ('Glaive')
    is_curated         INTEGER NOT NULL DEFAULT 0           -- god-roll / recommended
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_perk_assign
    ON perk_assignments(perk_id, IFNULL(item_id,0), IFNULL(applies_to_subtype,''));

-- ----------------------------------------------------------------------
-- 6. SYNERGY / SCORING
-- ----------------------------------------------------------------------
-- Keyword verbs & buffs (Restoration, Ignition, Bolt Charge, Invisibility, Jolt, Woven Mail...)
CREATE TABLE IF NOT EXISTS synergy_tags (
    tag_id     INTEGER PRIMARY KEY,
    name       TEXT UNIQUE NOT NULL,
    category   TEXT,                        -- buff | debuff | verb | keyword | archetype
    element_id INTEGER REFERENCES elements(element_id)  -- NULL if element-agnostic
);

-- What each item produces/consumes/requires — lets synergy be computed, not only hand-authored.
CREATE TABLE IF NOT EXISTS item_tags (
    item_id  INTEGER NOT NULL REFERENCES items(item_id),
    tag_id   INTEGER NOT NULL REFERENCES synergy_tags(tag_id),
    relation TEXT NOT NULL CHECK (relation IN ('produces','consumes','buffs','requires','grants')),
    PRIMARY KEY (item_id, tag_id, relation)
);

-- Explicit directed pair synergy / anti-synergy. weight<0 == conflict/penalty.
CREATE TABLE IF NOT EXISTS item_synergies (
    a_item_id INTEGER NOT NULL REFERENCES items(item_id),
    b_item_id INTEGER NOT NULL REFERENCES items(item_id),
    weight    INTEGER NOT NULL,             -- -5..+5
    reason    TEXT,
    PRIMARY KEY (a_item_id, b_item_id)
);

-- Per item, per context viability. NULL activity/role/season = general baseline.
CREATE TABLE IF NOT EXISTS viability_scores (
    score_id    INTEGER PRIMARY KEY,
    item_id     INTEGER NOT NULL REFERENCES items(item_id),
    activity_id INTEGER REFERENCES activities(activity_id),
    role_id     INTEGER REFERENCES roles(role_id),
    season      INTEGER,
    score       INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
    tier        TEXT,                        -- computed band: red/orange/yellow/green/purple
    rationale   TEXT,
    updated_at  TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_viability
    ON viability_scores(item_id, IFNULL(activity_id,0), IFNULL(role_id,0), IFNULL(season,0));

-- Hard constraints the UI/scorer enforce (element locks, class locks, slot limits).
CREATE TABLE IF NOT EXISTS build_rules (
    rule_id    INTEGER PRIMARY KEY,
    rule_type  TEXT NOT NULL,               -- element_lock | class_lock | slot_limit | requires | conflicts
    scope_json TEXT NOT NULL,               -- machine-readable predicate
    message    TEXT NOT NULL,               -- human explanation when violated
    severity   TEXT NOT NULL DEFAULT 'error' CHECK (severity IN ('error','warn'))
);

-- ----------------------------------------------------------------------
-- 7. BUILDS  (user-assembled loadouts + score audit trail)
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS builds (
    build_id    INTEGER PRIMARY KEY,
    name        TEXT,
    class_id    INTEGER REFERENCES classes(class_id),
    subclass_id INTEGER REFERENCES subclasses(subclass_id),
    activity_id INTEGER REFERENCES activities(activity_id),
    role_id     INTEGER REFERENCES roles(role_id),
    created_at  TEXT
);

CREATE TABLE IF NOT EXISTS build_components (
    build_id INTEGER NOT NULL REFERENCES builds(build_id) ON DELETE CASCADE,
    slot     TEXT NOT NULL,                 -- kinetic/energy/power/helmet/.../aspect1/fragment1...
    item_id  INTEGER REFERENCES items(item_id),
    fragment_id INTEGER REFERENCES fragments(fragment_id),
    aspect_id   INTEGER REFERENCES aspects(aspect_id),
    perk_id     INTEGER REFERENCES perks(perk_id),
    PRIMARY KEY (build_id, slot)
);

CREATE TABLE IF NOT EXISTS build_score_breakdown (
    build_id INTEGER NOT NULL REFERENCES builds(build_id) ON DELETE CASCADE,
    factor   TEXT NOT NULL,                 -- 'base:Assassins Cowl', 'synergy:Cowl+Void', 'penalty:...'
    points   REAL NOT NULL,
    note     TEXT
);

-- ----------------------------------------------------------------------
-- 8. FULL-TEXT SEARCH over item descriptions (search UI helper)
-- ----------------------------------------------------------------------
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    name, subtype, description, content=''
);
