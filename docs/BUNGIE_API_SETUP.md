# Getting a Bungie API key (and wiring it up)

This app only needs Bungie's **public game manifest** (item/perk/stat/element
definitions). That means a **plain application API key** — **no OAuth, no user
login, no scopes**. Below is exactly what to select on Bungie's form and why.

---

## 1. Create the application

1. Sign in at <https://www.bungie.net> with your Bungie account.
2. Go to **<https://www.bungie.net/en/Application>** → **Create New App**.
3. Fill the form as follows:

| Field | What to enter | Why |
|-------|---------------|-----|
| **Application name** | `Destiny 2 Build Optimizer` (must be unique — add your handle if taken) | Display name. |
| **Website** | Your GitHub repo URL, e.g. `https://github.com/<you>/destiny2-build-optimizer` | Bungie asks where the app lives. |
| **Application Status** | **Private** | It's a personal tool. You can raise this later. |
| **OAuth Client Type** | **Not Applicable** | We read only public manifest data — no user auth needed. |
| **Redirect URL** | *(leave blank)* | Only used for OAuth login flows, which we don't do. |
| **Scope** | *(leave everything unchecked)* | Scopes grant access to user data; the manifest needs none. |
| **Origin Header** | `*` (or leave blank) | Only matters for browser-side calls with CORS. Our calls are server-side (Python), so this is not used. |
| **Application description** | Paste the block below ⬇️ | Bungie wants a short description of what the app does. |

4. Agree to the **API Terms of Use** and submit.
5. On the app's page, copy the **API Key** value.

> ⚠️ The **API Key** is the secret. There's also an "OAuth client_id/secret" —
> you do **not** need those for this app. Only the API Key.

---

## 2. Paste-ready application description

> **Destiny 2 Build Optimizer** — a personal, non-commercial fan tool that helps
> players assemble and evaluate Destiny 2 loadouts. It reads the public Destiny 2
> manifest (`DestinyInventoryItemDefinition`, `DestinyDamageTypeDefinition`,
> `DestinyStatDefinition`, `DestinySandboxPerkDefinition`, `DestinyEnergyTypeDefinition`)
> to obtain authoritative item names, icons, damage/energy types, class
> restrictions, and stats. This data is normalized into a local database and
> combined with community theorycrafting to score builds for subclass/element
> synergy, activity role (DPS, add-clear, survivability, etc.), and current-season
> relevance. The app makes read-only requests to public manifest endpoints, does
> not use OAuth, does not access any user account data, and caches the manifest
> locally to minimize API calls.

---

## 3. Wire the key into the app

```bash
cp .env.example .env
```

Edit `.env`:

```ini
BUNGIE_API_KEY=paste_your_api_key_here
D2_CURRENT_SEASON=27
```

Verify it works (prints the current manifest version):

```bash
python -m bungie.client
```

Then enrich the database with authoritative Bungie data, or build the full
catalog from scratch:

```bash
python cli.py bungie          # match & enrich existing document-sourced items
python cli.py bungie --all    # also insert every weapon/armor/mod from the manifest
```

The manifest downloads (a few hundred MB uncompressed for the item table) are
cached under `data/manifest_cache/` and keyed by manifest version, so subsequent
runs are instant until Bungie ships a game update.

---

## 4. Good-citizen notes (Bungie API Terms)

- **Keep the key private.** It's git-ignored via `.env`; never commit it.
- **Cache, don't hammer.** The client already caches by manifest version and
  retries with backoff on 429/5xx.
- **Attribute Bungie.** Item names/icons/data are Bungie's; this tool is
  unaffiliated (see `LICENSE`).
- If you ever add user-account features (e.g. reading a player's inventory),
  that's when you'd switch **OAuth Client Type** to *Confidential*, set a
  **Redirect URL**, and request scopes like `ReadDestinyInventoryAndVault`.
