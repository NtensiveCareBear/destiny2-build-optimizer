# 🛡️ Destiny 2 Build Optimizer

A full-stack tool for assembling and **scoring Destiny 2 loadouts**. It ingests
community theorycrafting documents into a normalized, provenance-tracked SQLite
database, enriches them with authoritative data from the **official Bungie API**,
scores any build for synergy / role fit / current-season relevance, and serves it
all through a REST API and a **DaisyUI + Tailwind web UI**.

> Built as a from-scratch rebuild of a raw document dump (`destiny2_knowledge_base.sqlite`)
> that had no queryable game structure. This project turns that raw material into a
> real, relational, scored game model.

### What it does

- **Normalizes** ~410 items — weapons, armor, mods, aspects, fragments, artifact
  perks — with correct element/class typing, so illegal combinations (e.g. a Solar
  fragment on a Void subclass) are *structurally impossible*, not just discouraged.
- **Scores builds** on a 0–100 scale with a documented, tunable model (base
  viability + element alignment + synergy − conflicts − rule violations) and maps
  the result to a **red→orange→yellow→green→purple** colour band.
- **Enforces the selection hierarchy** — the UI's fragment/aspect/exotic pickers
  repopulate to only the legal options for the chosen subclass.
- **Cites its sources** — every fact links back to the exact spreadsheet cell or
  PDF page it came from, so recommendations are explainable and auditable.
- **Integrates the Bungie API** — pulls the public game manifest (item names,
  icons, damage/energy types, classes, stats) to enrich or fully populate the
  catalog. See **[docs/BUNGIE_API_SETUP.md](docs/BUNGIE_API_SETUP.md)** for how to
  get a key (no OAuth needed).

**Stack:** Python · SQLite · FastAPI · openpyxl / pdfplumber · DaisyUI + Tailwind

---

## Quick start

```bash
pip install -r requirements.txt

python cli.py all          # parse the 3 docs -> data/destiny2.db, then enrich
python cli.py stats        # show table counts
python cli.py serve        # web UI + REST API at http://127.0.0.1:8000
                           #   UI:   http://127.0.0.1:8000/
                           #   docs: http://127.0.0.1:8000/docs

# optional, once you have a key (see .env.example):
cp .env.example .env       # add BUNGIE_API_KEY
python cli.py bungie --all # enrich items + insert the full manifest catalog
```

Source documents are read from `C:\Users\703074752\Downloads\` by default
(paths in `pipeline/parse_*.py` and overridable per call).

---

## What you get (typical counts)

| Entity | Count | Notes |
|---|---|---|
| items (weapons/armor/mods/artifact/exotic perks) | ~410 | element/class typed, provenance-linked |
| exotic armor | 138 | 46 per class |
| exotic weapons | ~145 | element-tagged |
| glaives (with real stats + curated perks) | ~22 | from the clean Glaive List sheet |
| fragments | 101 | **element-gated** (Ember of…, Echo of…, Spark of…) |
| aspects | 41 | class+element attributed |
| synergy_tags (element verbs) | 36 | Scorch, Ignition, Devour, Woven Mail… |
| item_tags (derived) | ~240 | item → verb links mined from descriptions |
| viability_scores | ~400+ | seeded from the endgame-analysis PDF |
| source_refs | ~1500 | **every item is traceable to a document line** |

---

## Architecture

```
schema.sql            normalized DDL (see §Schema)
db.py                 connection, schema init, reference-data seeding
config.py / .env      season number + Bungie key (env-driven, no secrets in code)

pipeline/
  common.py           text cleaning / element+class detection helpers
  store.py            upsert helpers (dedup + FK resolution + provenance in one place)
  parse_compendium.py Destiny_Data_Compendium.xlsx (per-sheet parsers)
  parse_glaive.py     Destiny2_Glaive_Compendium.xlsx
  parse_pdf.py        Endgame Analysis PDF -> meta-relevance signal
  enrich.py           derive item_tags, seed viability, install build_rules
  build_db.py         orchestrator

bungie/
  client.py           manifest download + caching (X-API-Key)
  sync.py             map DestinyInventoryItemDefinition -> items (pure, unit-tested)

scoring/
  engine.py           color bands + build scoring (documented model)

api/
  main.py             FastAPI: reference data, filtered items, gating, /score, serves the UI
web/
  index.html          DaisyUI + Tailwind single-page UI (no build step)
cli.py                single entry point
```

## Web UI

Served at `/` by the same FastAPI process. Built with **DaisyUI + Tailwind**
(loaded via CDN — no npm build needed). Two tabs:

- **Build Optimizer** — pick class → subclass and the fragment/aspect/exotic
  pickers repopulate to only the *legal* options for that subclass (calls
  `/subclasses/{id}/options`, so Solar fragments literally never appear under a
  Void subclass). Selecting gear live-scores the build with a colour-coded radial
  gauge, tier badge, factor-by-factor breakdown, and red alerts for any rule
  violations.
- **Item Browser** — filter by type/class/element/exotic/search with per-item
  colour-coded viability badges; click any item for a detail modal showing stats,
  derived synergy tags, and **full source citations** (which document + cell/page).

> The Tailwind *Play CDN* runs a JIT at runtime — fine for this local tool, but
> for a deployed build run a real Tailwind CLI build and swap the two `<head>`
> CDN tags for the compiled stylesheet.

---

## Schema (highlights)

Full DDL in [`schema.sql`](schema.sql). Key design decisions:

- **Element/class gating is structural.** `fragments.element_id`,
  `aspects.(class_id, element_id)`, and `items.class_id` make illegal
  combinations *unrepresentable in a valid build*, rather than relying on app
  code. The `/subclasses/{id}/options` endpoint returns only legal fragments,
  aspects, and exotics for a chosen subclass — this is how the UI filters
  selectors (satisfies the "Solar fragments only under Solar subclasses" rule).
- **Provenance everywhere.** `source_refs(target_table, target_id, locator, quote,
  confidence)` cites the exact sheet cell / PDF page behind each row, so the app
  can *explain* a recommendation and flag low-confidence data.
- **Scoring is data-driven.** `viability_scores` (per item × activity × role ×
  season), `synergy_tags` + `item_tags` (computable synergy), and
  `item_synergies` (hand-authored pair bonuses/conflicts).
- **Bungie-ready.** `items.bungie_hash` + `perks.bungie_hash` let the manifest
  sync fill authoritative names, icons, elements, and classes without disturbing
  the document-sourced enrichment.

---

## Scoring model

`scoring/engine.py`, tunable via `WEIGHTS`:

```
build_score = clamp(
      base_viability        # weighted avg of component viabilities, in context
    + element_alignment      # +4 per component matching the subclass element
    + synergy                # +3 per item sharing a verb with the subclass element
                             #   + explicit item_synergies pair weights
    - conflict_penalty       # negative item_synergies weights
    - rule_violations*15     # hard-gate breaches (wrong element/class, slot limits)
, 0, 100)
```

**Color bands** (per item *and* per build):

| Range | Tier | Meaning |
|---|---|---|
| 0–19 | 🔴 red | Poor / not recommended |
| 20–39 | 🟠 orange | Situational or weak |
| 40–59 | 🟡 yellow | Usable |
| 60–84 | 🟢 green | Strong |
| 85–100 | 🟣 purple | Excellent / meta-defining |

Per-item viability uses a **context fallback chain**
(activity+role+season → role+season → season → global → neutral default 50), so a
picker can be colored before a full build exists, and un-scored items show a
neutral default instead of a misleading red/green.

---

## Bungie API integration

Manifest-only access needs just a static **API key** (header `X-API-Key`) — no
OAuth. `bungie/sync.py::map_item_def` maps `DestinyInventoryItemDefinition`
(classType, defaultDamageType, tierType, icon, itemType) into the normalized
schema, matching existing document items by name and inserting any the docs
missed. Definitions are cached under `data/manifest_cache/` by manifest version.

Run offline self-test (no key): `python -m bungie.sync`.

---

## Seasonal updates

1. Bump `D2_CURRENT_SEASON` in `.env`.
2. `python cli.py bungie --all` — pull the new manifest (new exotics, artifact).
3. Re-run `python cli.py enrich` against an updated endgame-analysis PDF to
   refresh `viability_scores` for the new season. Old-season rows are retained
   (scores are season-tagged), so you keep history and can diff the meta.

---

## Known gaps / next steps

- ~~Arc/Stasis/Strand aspects~~ **fixed** — those sheets use a singular "Aspect"
  header; the parser now normalizes both. All six elements now yield 12 aspects
  each (Prismatic 17).
- **Weapon perk → specific weapon** mapping is complete for glaives (curated) but
  type-level elsewhere; the manifest `sockets` data can make this exhaustive.
- **viability_scores** are a defensible *baseline* from PDF mention-frequency, not
  hand-tuned tier lists. Replace/augment with curated values as desired — the
  schema and API already support per-activity/role/season overrides.
- **item_synergies** starts empty (computed synergy via tags works out of the
  box); add curated pair rows for high-value combos and conflicts.
```
