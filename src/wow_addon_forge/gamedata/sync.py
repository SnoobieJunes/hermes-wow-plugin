"""Sync orchestration and the on-disk cache layout (created 2026-11-19, T-070).

Invariants owned by this file:
- The cache is keyed by region / served namespace version / client build, because
  T-069 proved the static namespace lags the client (70399 vs 70959). A pack always
  stamps both versions so the addon can surface staleness.
- sync is the only network path; build rewrites Lua packs from the cached JSON with
  zero requests; install writes only Data/*.lua into an installed addon.
- The cache lives under the active Hermes profile (hermes_home_dir), never in the
  game folder and never in the repo.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from wow_addon_forge.env import hermes_home_dir
from wow_addon_forge.gamedata.client import BattleNetClient, GameDataError
from wow_addon_forge.gamedata.enumerate import crawl_items, enumerate_items
from wow_addon_forge.gamedata.packs import (
    fetch_creatures,
    fetch_quests,
    fetch_recipes,
    write_pack,
)

Progress = Callable[[str], None]
KINDS: tuple[str, ...] = ("items", "recipes", "creatures", "quests")
# [2026-11-19 T-070] The dense classic id range. T-069: classic items sit low (Worn
# Shortsword 25, Thunderfury 19019); new Forever items live at 250000+ and are already
# collected by the partition walk. The crawl completes the 11 identical-field residual
# slices, which are all classic ilvl-1 quest/junk families.
DEFAULT_CRAWL_RANGE: tuple[int, int] = (1, 25000)


def default_gamedata_dir() -> Path:
    """The plugin's gamedata cache root under the active Hermes profile."""
    return hermes_home_dir() / "cache" / "wow-addon-forge" / "gamedata"


def _key_dir(out_root: Path, region: str, namespace: str, build: str) -> Path:
    return out_root / region / namespace / build


def latest_cache(out_root: Path, region: str) -> Path | None:
    """The most recently generated cache key dir for a region, or None."""
    region_dir = out_root / region
    if not region_dir.is_dir():
        return None
    candidates: list[tuple[float, Path]] = []
    for meta_path in region_dir.glob("*/*/meta.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            candidates.append((float(meta.get("generated_epoch", 0)), meta_path.parent))
        except (ValueError, OSError):
            continue
    if not candidates:
        return None
    return max(candidates, key=lambda pair: pair[0])[1]


def build_packs(cache_dir: Path, pack_dir: Path | None = None) -> dict[str, Any]:
    """Rewrite the Lua packs from cached JSON — zero network requests.

    Returns a summary with the written paths and byte sizes. A missing cache is an
    error result the tool layer reports, never a silent empty pack.
    """
    meta_path = cache_dir / "meta.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"No gamedata cache at {cache_dir}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    target = pack_dir if pack_dir is not None else cache_dir / "pack"
    written: dict[str, int] = {}
    for kind in KINDS:
        data_path = cache_dir / f"{kind}.json"
        if not data_path.is_file():
            continue
        rows_raw = json.loads(data_path.read_text(encoding="utf-8"))
        rows = {int(key): value for key, value in rows_raw.items()}
        path = write_pack(target, kind, rows, meta)
        written[kind] = path.stat().st_size
    return {
        "cache_dir": str(cache_dir),
        "pack_dir": str(target),
        "namespace": meta.get("namespace"),
        "build": meta.get("build"),
        "pack_bytes": written,
    }


def sync_gamedata(
    client: BattleNetClient,
    out_root: Path,
    build: str,
    *,
    crawl_range: tuple[int, int] | None = DEFAULT_CRAWL_RANGE,
    workers: int = 8,
    kinds: Sequence[str] = KINDS,
    progress: Progress | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Fetch the static indexes, merge the residual crawl, write cache + packs.

    [2026-11-19 T-070] Resumable: each kind persists to its own JSON the moment
    its phase completes, and a later sync skips kinds already cached under the
    same region/namespace/build key (force re-fetches). The first live run died
    on a late 429 and lost the whole walk; per-kind persistence means a failure
    costs one phase, not the run. A phase that raises is reported and skipped,
    never aborting the kinds after it. Residual slices stay named in the report.
    """
    started = time.time()
    probe = client.get("/data/wow/item-class/index", client.static_namespace())
    namespace = str(probe.headers.get("battlenet-namespace") or client.static_namespace())
    key_dir = _key_dir(out_root, client.region, namespace, build or "unknown")
    key_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    reports: dict[str, Any] = {}

    def cached(kind: str) -> dict[int, dict[str, Any]] | None:
        path = key_dir / f"{kind}.json"
        if force or not path.is_file():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {int(key): value for key, value in raw.items()}

    def persist(kind: str, rows: dict[int, dict[str, Any]]) -> None:
        (key_dir / f"{kind}.json").write_text(
            json.dumps({str(k): v for k, v in rows.items()}), encoding="utf-8"
        )

    if "items" in kinds:
        resumed = cached("items")
        if resumed is not None:
            counts["items"] = len(resumed)
            reports["items"] = {"resumed": True, "count": len(resumed)}
        else:
            try:
                items, item_report = enumerate_items(client, workers=workers, progress=progress)
                if crawl_range is not None:
                    crawled, crawl_report = crawl_items(
                        client,
                        crawl_range[0],
                        crawl_range[1],
                        workers=workers,
                        progress=progress,
                    )
                    items.update(crawled)
                    reports["crawl"] = crawl_report
                reports["items"] = item_report
                persist("items", items)
                counts["items"] = len(items)
            except GameDataError as exc:
                reports["items"] = {"error": exc.code, "message": exc.message}
    if "recipes" in kinds:
        resumed = cached("recipes")
        if resumed is not None:
            counts["recipes"] = len(resumed)
            reports["recipes"] = {"resumed": True, "count": len(resumed)}
        else:
            try:
                recipes, recipe_report = fetch_recipes(client, workers=workers, progress=progress)
                reports["recipes"] = recipe_report
                persist("recipes", recipes)
                counts["recipes"] = len(recipes)
            except GameDataError as exc:
                reports["recipes"] = {"error": exc.code, "message": exc.message}
    if "creatures" in kinds:
        resumed = cached("creatures")
        if resumed is not None:
            counts["creatures"] = len(resumed)
            reports["creatures"] = {"resumed": True, "count": len(resumed)}
        else:
            try:
                creatures, creature_report = fetch_creatures(client, workers=workers)
                reports["creatures"] = creature_report
                persist("creatures", creatures)
                counts["creatures"] = len(creatures)
            except GameDataError as exc:
                reports["creatures"] = {"error": exc.code, "message": exc.message}
    if "quests" in kinds:
        resumed = cached("quests")
        if resumed is not None:
            counts["quests"] = len(resumed)
            reports["quests"] = {"resumed": True, "count": len(resumed)}
        else:
            try:
                quests, quest_report = fetch_quests(client, workers=workers)
                reports["quests"] = quest_report
                persist("quests", quests)
                counts["quests"] = len(quests)
            except GameDataError as exc:
                reports["quests"] = {"error": exc.code, "message": exc.message}
    generated = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    meta = {
        "region": client.region,
        "namespace": namespace,
        "build": build or "unknown",
        "generated": generated,
        "generated_epoch": time.time(),
        "version": f"{namespace}@{generated}",
    }
    (key_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    packs = build_packs(key_dir)
    return {
        "ok": True,
        "region": client.region,
        "namespace": namespace,
        "build": build or "unknown",
        "cache_dir": str(key_dir),
        "counts": counts,
        "pack_bytes": packs["pack_bytes"],
        "reports": reports,
        "seconds": round(time.time() - started, 1),
    }
