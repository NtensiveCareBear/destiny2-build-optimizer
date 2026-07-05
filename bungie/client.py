"""Bungie.net Destiny 2 API client (manifest + definition download).

Docs: https://bungie-net.github.io/
Auth: a static application API key sent as the `X-API-Key` header is enough for
public manifest data (no OAuth needed for definitions). Get one at
https://www.bungie.net/en/Application  ->  set BUNGIE_API_KEY in .env

This module is import-safe with no key; calls raise a clear error until a key
is configured.
"""
import os
import sys
import json
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

try:
    import requests
except ImportError:  # keep import-safe
    requests = None

CACHE_DIR = os.path.join(config.HERE, "data", "manifest_cache")

# Definition tables we care about for a build optimizer.
WANTED_DEFS = [
    "DestinyInventoryItemDefinition",   # items, weapons, armor, mods, perks (plugs)
    "DestinyDamageTypeDefinition",      # elements
    "DestinyStatDefinition",            # stat names
    "DestinySandboxPerkDefinition",     # perk effect text
    "DestinyEnergyTypeDefinition",      # subclass energy (Arc/Solar/Void/Stasis/Strand)
]


class BungieError(RuntimeError):
    pass


class BungieClient:
    def __init__(self, api_key=None, cache_dir=CACHE_DIR):
        self.api_key = api_key or config.BUNGIE_API_KEY
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)

    # -- low level ------------------------------------------------------
    def _headers(self):
        if not self.api_key:
            raise BungieError(
                "No Bungie API key. Get one at https://www.bungie.net/en/Application "
                "and set BUNGIE_API_KEY in your .env (see .env.example)."
            )
        return {"X-API-Key": self.api_key}

    def _get(self, url, is_platform=True, retries=3):
        if requests is None:
            raise BungieError("The 'requests' package is required (pip install requests).")
        for attempt in range(retries):
            resp = requests.get(url, headers=self._headers(), timeout=60)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in (429, 500, 502, 503):   # transient
                time.sleep(2 * (attempt + 1))
                continue
            raise BungieError(f"GET {url} -> HTTP {resp.status_code}: {resp.text[:200]}")
        raise BungieError(f"GET {url} failed after {retries} retries")

    # -- manifest -------------------------------------------------------
    def get_manifest(self):
        """Return the manifest index (paths + version)."""
        data = self._get(f"{config.BUNGIE_PLATFORM}/Destiny2/Manifest/")
        return data["Response"]

    def download_definition(self, def_name, language="en", force=False):
        """Download one JSON definition table; cache by manifest version."""
        manifest = self.get_manifest()
        version = manifest["version"]
        comp = manifest["jsonWorldComponentContentPaths"][language]
        if def_name not in comp:
            raise BungieError(f"{def_name} not in manifest components")
        cache_path = os.path.join(self.cache_dir, f"{def_name}.{version}.json")
        if os.path.exists(cache_path) and not force:
            with open(cache_path, encoding="utf-8") as f:
                return json.load(f), version
        url = config.BUNGIE_ROOT + comp[def_name]
        data = self._get(url)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return data, version

    def download_wanted(self, language="en", force=False):
        out = {}
        version = None
        for d in WANTED_DEFS:
            out[d], version = self.download_definition(d, language, force)
        return out, version


if __name__ == "__main__":
    # Smoke test: prints manifest version if a key is present, else the guidance.
    try:
        cl = BungieClient()
        m = cl.get_manifest()
        print("Manifest version:", m["version"])
        print("Components available:", len(m["jsonWorldComponentContentPaths"]["en"]))
    except BungieError as e:
        print("Bungie client not runnable yet:", e)
