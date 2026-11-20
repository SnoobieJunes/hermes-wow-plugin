"""Item catalog enumeration for the Forever API (created 2026-11-19, T-070).

Invariants owned by this file:
- Search pagination is broken in the served build (T-069): a slice is complete only
  when pageCount<=1 AND resultCountCapped is falsy. Anything else is subdivided.
- The subdivision axes are exhaustive bounded fields: class, subclass, quality,
  required_level (0-80), level (0-150), is_stackable, is_equippable. Slices still
  capped at max depth are reported as residuals, never silently dropped.
- Residuals are resolved by a bounded item/{id} crawl over the dense classic range;
  404s are expected misses, not errors.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from wow_addon_forge.gamedata.client import ApiReply, BattleNetClient, GameDataError

# [2026-11-19 T-070] Quality enum -> compact numeric id for the pack. The order is
# Blizzard's ItemQuality enum; the pack writer and the addon share this mapping.
QUALITY_IDS: dict[str, int] = {
    "POOR": 0,
    "COMMON": 1,
    "UNCOMMON": 2,
    "RARE": 3,
    "EPIC": 4,
    "LEGENDARY": 5,
    "ARTIFACT": 6,
    "HEIRLOOM": 7,
}
_QUALITIES: tuple[str, ...] = tuple(QUALITY_IDS)
_MAX_DEPTH = 6
Progress = Callable[[str], None]


def compact_item(data: Mapping[str, Any]) -> dict[str, Any]:
    """Reduce one search/item or item/{id} document to the pack's index fields.

    Why this exists: the full document is ~1.7 KB; the browser's search index needs
    ~120 B. Icons are deliberately absent — the client supplies its own icon fileID
    via C_Item.GetItemInfoInstant (T-069).
    """
    name = data.get("name")
    name_text = name.get("en_US") if isinstance(name, dict) else name
    quality = data.get("quality")
    quality_type = quality.get("type") if isinstance(quality, dict) else None
    item_class = data.get("item_class")
    subclass = data.get("item_subclass")
    slot = data.get("inventory_type")
    return {
        "id": data.get("id"),
        "name": name_text if isinstance(name_text, str) else "",
        "level": data.get("level"),
        "required_level": data.get("required_level"),
        "quality": QUALITY_IDS.get(str(quality_type), 1),
        "class": item_class.get("id") if isinstance(item_class, dict) else None,
        "subclass": subclass.get("id") if isinstance(subclass, dict) else None,
        "slot": slot.get("type") if isinstance(slot, dict) else None,
        "stackable": bool(data.get("is_stackable")),
        "equippable": bool(data.get("is_equippable")),
    }


def _slice_complete(reply: ApiReply) -> bool:
    data = reply.data or {}
    pages = data.get("pageCount") or 1
    return not data.get("resultCountCapped") and int(pages) <= 1


def _children(
    client: BattleNetClient,
    filters: dict[str, str],
    depth: int,
    sub_cache: dict[str, list[dict[str, Any]]],
    cache_lock: threading.Lock,
) -> list[tuple[dict[str, str], int]]:
    """Subdivision slices for an incomplete slice; axes are exhaustive bounded fields."""
    out: list[tuple[dict[str, str], int]] = []
    if depth == 0:
        class_id = filters["item_class.id"]
        with cache_lock:
            cached = sub_cache.get(class_id)
        if cached is None:
            reply = client.get(f"/data/wow/item-class/{class_id}", client.static_namespace())
            cached = (reply.data or {}).get("item_subclasses", []) if reply.data else []
            with cache_lock:
                sub_cache[class_id] = cached
        if cached:
            for sub in cached:
                out.append(({**filters, "item_subclass.id": str(sub["id"])}, 1))
            return out
        depth = 1  # no subclass source: fall through to quality
    if depth == 1:
        for quality in _QUALITIES:
            out.append(({**filters, "quality.type": quality}, 2))
    elif depth == 2:
        for level in range(81):
            out.append(({**filters, "required_level": str(level)}, 3))
    elif depth == 3:
        for level in range(151):
            out.append(({**filters, "level": str(level)}, 4))
    elif depth == 4:
        for value in ("true", "false"):
            out.append(({**filters, "is_stackable": value}, 5))
    elif depth == 5:
        for value in ("true", "false"):
            out.append(({**filters, "is_equippable": value}, 6))
    return out


def enumerate_items(
    client: BattleNetClient,
    *,
    workers: int = 8,
    budget: int = 20000,
    progress: Progress | None = None,
) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """Enumerate the item catalog by adaptive filter partitioning.

    Returns ``(items_by_id, report)``. The report carries queries, leaves,
    subdivisions, errors and the residual slices that resisted every axis; a
    residual is a named coverage gap, never a silent truncation.
    """
    reply = client.get("/data/wow/item-class/index", client.static_namespace())
    classes = (reply.data or {}).get("item_classes", []) if reply.data else []
    if not classes:
        raise GameDataError(
            "api-error",
            "The item-class index returned no classes.",
            "The Forever API may have changed; see docs/gate/forever-api-verify.md.",
        )
    items: dict[int, dict[str, Any]] = {}
    residuals: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    stats = {"queries": 0, "leaves": 0, "subdivided": 0}
    lock = threading.Lock()
    sub_cache: dict[str, list[dict[str, Any]]] = {}
    served = reply.headers.get("battlenet-namespace", client.static_namespace())

    def worker(slice_: tuple[dict[str, str], int]) -> list[tuple[dict[str, str], int]]:
        filters, depth = slice_
        with lock:
            if stats["queries"] >= budget:
                return []
            stats["queries"] += 1
            count = stats["queries"]
        if progress is not None and count % 1000 == 0:
            progress(f"items: {count} queries, {len(items)} collected")
        try:
            result = client.search_items(filters)
        except GameDataError as exc:
            with lock:
                errors.append({"filters": filters, "code": exc.code})
            return []
        if not _slice_complete(result):
            with lock:
                stats["subdivided"] += 1
            if depth >= _MAX_DEPTH:
                rows = (result.data or {}).get("results", [])
                with lock:
                    residuals.append({"filters": filters, "lower_bound": len(rows)})
                return []
            return _children(client, filters, depth, sub_cache, lock)
        rows = (result.data or {}).get("results", [])
        with lock:
            stats["leaves"] += 1
            for row in rows:
                data = row.get("data") or {}
                item = compact_item(data)
                if isinstance(item.get("id"), int):
                    items[int(item["id"])] = item
        return []

    slices: list[tuple[dict[str, str], int]] = [
        ({"item_class.id": str(cl["id"])}, 0) for cl in classes
    ]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        while slices:
            batch = slices[:240]
            slices = slices[240:]
            for new in pool.map(worker, batch):
                slices.extend(new)
            with lock:
                if stats["queries"] >= budget:
                    errors.append({"code": "budget-hit"})
                    break
    report = {
        "method": "adaptive filter partitioning (no pagination in the served build)",
        "served_namespace": served,
        "queries": stats["queries"],
        "leaves": stats["leaves"],
        "subdivided": stats["subdivided"],
        "residuals": residuals,
        "errors": errors,
        "count": len(items),
    }
    return items, report


def crawl_items(
    client: BattleNetClient,
    start: int,
    end: int,
    *,
    workers: int = 8,
    progress: Progress | None = None,
) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """Fetch item/{id} across a dense id range, merging every hit.

    Why this exists: T-069 proved 11 ilvl-1 quest/junk slices are identical on every
    filterable field, so partitioning cannot enumerate them. Direct item documents
    have no cap; the classic range is dense, so a bounded crawl completes the pack.
    404s are expected misses.
    """
    items: dict[int, dict[str, Any]] = {}
    stats = {"hits": 0, "misses": 0, "errors": 0}
    lock = threading.Lock()

    def worker(item_id: int) -> None:
        try:
            reply = client.get(f"/data/wow/item/{item_id}", client.static_namespace())
        except GameDataError:
            with lock:
                stats["errors"] += 1
            return
        if reply.data is None:
            with lock:
                stats["misses"] += 1
            return
        item = compact_item(reply.data)
        with lock:
            stats["hits"] += 1
            if isinstance(item.get("id"), int):
                items[int(item["id"])] = item
            if progress is not None and stats["hits"] % 2000 == 0:
                progress(f"crawl: {stats['hits']} hits at id {item_id}")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(worker, range(start, end + 1)))
    return items, {"range": [start, end], **stats, "count": len(items)}
