# Source documents

Place the three source documents here (they are **git-ignored** so the repo
never redistributes community-owned content):

| File | What it provides |
|------|------------------|
| `Destiny_Data_Compendium.xlsx` | exotics, perks, fragments, aspects, set bonuses, artifact perks |
| `Destiny2_Glaive_Compendium.xlsx` | glaive stats + curated perks, weapon/aspect/mod interactions |
| `Destiny 2_ Endgame Analysis(1).pdf` | endgame meta analysis (feeds baseline viability scoring) |

The pipeline resolves paths in this order (see `config.py`):

1. Environment override (`D2_COMPENDIUM_PATH`, `D2_GLAIVE_PATH`, `D2_PDF_PATH`)
2. This `sources/` folder
3. Fallback: your `~/Downloads/` folder

So you can either drop the files here, or point the env vars at wherever they
live. Once in place:

```bash
python cli.py all
```

**Don't have the documents?** You can still populate a large, authoritative
catalog straight from the Bungie manifest instead:

```bash
# set BUNGIE_API_KEY in .env first (see ../docs/BUNGIE_API_SETUP.md)
python cli.py bungie --all
```
