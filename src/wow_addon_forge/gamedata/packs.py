"""Recipe/creature/quest fetchers and the Lua pack writer (created 2026-11-19, T-070).

Invariants owned by this file:
- Pack files are generated artifacts: a header says DO NOT EDIT, and the data tables
  live inside chunk loader FUNCTIONS so the table constructors run on first browser
  use, not at login (SPEC-GUILDHALL §11; Lua compiles the chunk eagerly but executes
  a function body only when called).
- Lua string literals are escaped for Lua 5.1 (no JSON \\u escapes); UTF-8 passes
  through as bytes, which the client's Lua handles.
- Creature coverage is partial by nature (T-069: the static creature search is
  sparse); the report says so instead of pretending completeness.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from wow_addon_forge.gamedata.client import BattleNetClient, GameDataError

Progress = Callable[[str], None]


def fetch_recipes(
    client: BattleNetClient, *, workers: int = 8, progress: Progress | None = None
) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """Every profession recipe with its crafted item and reagents.

    Path proven in T-069: profession/index -> profession/{id}.skill_tiers ->
    skill-tier/{tid}.categories[].recipes[] -> recipe/{id} (crafted_item, reagents).
    The skill-tier INDEX path is 404 in this build; the profession document lists
    the tiers.
    """
    ns = client.static_namespace()
    index = client.get("/data/wow/profession/index", ns)
    professions = (index.data or {}).get("professions", []) if index.data else []
    refs: list[dict[str, Any]] = []
    for prof in professions:
        pid = prof.get("id")
        if not isinstance(pid, int):
            continue
        doc = client.get(f"/data/wow/profession/{pid}", ns)
        for tier in (doc.data or {}).get("skill_tiers", []) if doc.data else []:
            tid = tier.get("id")
            if not isinstance(tid, int):
                continue
            tier_doc = client.get(f"/data/wow/profession/{pid}/skill-tier/{tid}", ns)
            categories = (tier_doc.data or {}).get("categories", []) if tier_doc.data else []
            for category in categories:
                for recipe in category.get("recipes", []):
                    rid = recipe.get("id")
                    if isinstance(rid, int):
                        refs.append(
                            {
                                "id": rid,
                                "name": recipe.get("name", ""),
                                "profession": pid,
                                "tier": tid,
                                "category": category.get("name", ""),
                            }
                        )
    recipes: dict[int, dict[str, Any]] = {}
    errors = 0
    lock = threading.Lock()

    def worker(ref: dict[str, Any]) -> None:
        nonlocal errors
        try:
            reply = client.get(f"/data/wow/recipe/{ref['id']}", ns)
        except GameDataError:
            with lock:
                errors += 1
            return
        data = reply.data
        if data is None:
            with lock:
                errors += 1
            return
        crafted = data.get("crafted_item") or {}
        reagents = []
        for reagent in data.get("reagents", []):
            item = reagent.get("reagent") or {}
            if isinstance(item.get("id"), int):
                reagents.append({"item": item["id"], "quantity": reagent.get("quantity", 1)})
        row = {
            "id": ref["id"],
            "name": data.get("name") or ref["name"],
            "crafted": crafted.get("id"),
            "profession": ref["profession"],
            "tier": ref["tier"],
            "category": ref["category"],
            "reagents": reagents,
        }
        with lock:
            recipes[int(ref["id"])] = row
            if progress is not None and len(recipes) % 500 == 0:
                progress(f"recipes: {len(recipes)} fetched")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(worker, refs))
    return recipes, {"refs": len(refs), "count": len(recipes), "errors": errors}


def fetch_creatures(
    client: BattleNetClient, *, workers: int = 8
) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """Creature index via type partitions, with a verified-filter fallback.

    T-069 proved the creature search is sparse (Tyr's Hand Scarlet humanoids are
    absent). This collects what the static API has; QuestieDB's runtime read (T-075)
    is the kill picker's real zone/area source. The report names the coverage limit.
    """
    ns = client.static_namespace()
    types_reply = client.get("/data/wow/creature-type/index", ns)
    types = (types_reply.data or {}).get("creature_types", []) if types_reply.data else []
    creatures: dict[int, dict[str, Any]] = {}
    errors = 0
    lock = threading.Lock()
    filters_verified = False

    def collect(rows: list[dict[str, Any]]) -> None:
        with lock:
            for row in rows:
                data = row.get("data") or {}
                cid = data.get("id")
                if not isinstance(cid, int):
                    continue
                ctype = data.get("type") or {}
                family = data.get("family") or {}
                creatures[cid] = {
                    "id": cid,
                    "name": (data.get("name") or {}).get("en_US", ""),
                    "type": ctype.get("id"),
                    "family": family.get("id"),
                }

    def worker(creature_type: dict[str, Any]) -> None:
        nonlocal filters_verified, errors
        tid = creature_type.get("id")
        if not isinstance(tid, int):
            return
        try:
            reply = client.get(
                "/data/wow/search/creature", ns, {"orderby": "id", "creature_type.id": str(tid)}
            )
        except GameDataError:
            with lock:
                errors += 1
            return
        rows = (reply.data or {}).get("results", []) if reply.data else []
        if rows:
            first = rows[0].get("data") or {}
            if (first.get("type") or {}).get("id") == tid:
                with lock:
                    filters_verified = True
            collect(rows)

    if types:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            list(pool.map(worker, types))
    if not creatures:
        reply = client.get("/data/wow/search/creature", ns, {"orderby": "id"})
        collect((reply.data or {}).get("results", []) if reply.data else [])
    return creatures, {
        "count": len(creatures),
        "errors": errors,
        "type_filters_verified": filters_verified,
        "note": "static creature coverage is partial (T-069); QuestieDB (T-075) supplies "
        "zone/area spawn data when installed",
    }


def fetch_quests(
    client: BattleNetClient, *, workers: int = 8
) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """Quest id/name index by zone: quest/area/index -> quest/area/{id}.quests[].

    Proven in T-069 (Dun Morogh -> Frostmane Hold). Enough for the turnin picker;
    full quest documents are not fetched (the picker needs id + name + zone).
    """
    ns = client.static_namespace()
    index = client.get("/data/wow/quest/area/index", ns)
    areas = (index.data or {}).get("areas", []) if index.data else []
    quests: dict[int, dict[str, Any]] = {}
    errors = 0
    lock = threading.Lock()

    def worker(area: dict[str, Any]) -> None:
        nonlocal errors
        aid = area.get("id")
        if not isinstance(aid, int):
            return
        try:
            reply = client.get(f"/data/wow/quest/area/{aid}", ns)
        except GameDataError:
            with lock:
                errors += 1
            return
        for quest in (reply.data or {}).get("quests", []) if reply.data else []:
            qid = quest.get("id")
            if isinstance(qid, int):
                with lock:
                    quests[qid] = {"id": qid, "name": quest.get("name", ""), "area": aid}

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(worker, areas))
    return quests, {"areas": len(areas), "count": len(quests), "errors": errors}


def lua_str(value: str) -> str:
    """A Lua 5.1 double-quoted string literal (no JSON \\u escapes; UTF-8 as bytes)."""
    out: list[str] = ['"']
    for char in value:
        if char == '"':
            out.append('\\"')
        elif char == "\\":
            out.append("\\\\")
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif ord(char) < 32 or ord(char) == 127:
            out.append(f"\\{ord(char)}")
        else:
            out.append(char)
    out.append('"')
    return "".join(out)


def _lua_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    if isinstance(value, str):
        return lua_str(value)
    if isinstance(value, list):
        return "{" + ",".join(_lua_value(item) for item in value) + "}"
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            if item is None:
                continue
            parts.append(f"{key}={_lua_value(item)}")
        return "{" + ",".join(parts) + "}"
    raise GameDataError(
        "internal-error",
        f"Pack writer cannot encode {type(value).__name__}.",
        "This is a bug in wow-addon-forge; please report it.",
    )


# [2026-11-19 T-070] Short pack keys keep the index near the measured 123 B/item.
# The addon's ItemData module (T-071) is the only reader and shares this mapping.
_FIELD_KEYS: dict[str, dict[str, str]] = {
    "items": {
        "name": "n",
        "level": "l",
        "required_level": "r",
        "quality": "q",
        "class": "c",
        "subclass": "s",
        "slot": "t",
        "stackable": "k",
        "equippable": "e",
    },
    "recipes": {
        "name": "n",
        "crafted": "i",
        "profession": "p",
        "tier": "d",
        "category": "g",
        "reagents": "r",
    },
    "creatures": {"name": "n", "type": "t", "family": "f"},
    "quests": {"name": "n", "area": "a"},
}


def write_pack(
    directory: Path,
    kind: str,
    rows: Mapping[int, Mapping[str, Any]],
    meta: Mapping[str, Any],
    *,
    chunk_size: int = 2000,
) -> Path:
    """Write one generated Data/<Kind>.lua pack with chunked lazy loaders.

    The metadata table is eager; each chunk is a function returning its slice of the
    id-keyed map, so login compiles the file but constructs no rows until the browser
    asks (SPEC-GUILDHALL §11). Returns the written path.
    """
    if kind not in _FIELD_KEYS:
        raise GameDataError(
            "bad-argument",
            f"Unknown pack kind {kind!r}.",
            "Pass items, recipes, creatures or quests.",
        )
    keys = _FIELD_KEYS[kind]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{kind.capitalize()}.lua"
    ids = sorted(rows)
    lines: list[str] = [
        "-- Generated by wow_data (T-070). DO NOT EDIT; replacement updates only.",
        f"-- source: {meta.get('namespace', '?')}; client build {meta.get('build', '?')}; "
        f"generated {meta.get('generated', '?')}; rows={len(ids)}",
        "local ADDON_NAME, ns = ...",
        'if type(ns) ~= "table" then ns = {} end',
        "ns.ItemPacks = ns.ItemPacks or {}",
        f"ns.ItemPacks.{kind} = {{",
        f"  version = {lua_str(str(meta.get('version', '?')))},",
        f"  namespace = {lua_str(str(meta.get('namespace', '?')))},",
        f"  build = {lua_str(str(meta.get('build', '?')))},",
        f"  generated = {lua_str(str(meta.get('generated', '?')))},",
        f"  count = {len(ids)},",
        "  chunks = {",
    ]
    for start in range(0, len(ids), chunk_size):
        chunk = ids[start : start + chunk_size]
        parts = []
        for item_id in chunk:
            row = rows[item_id]
            fields = []
            for field, short in keys.items():
                value = row.get(field)
                if value is None:
                    continue
                if field == "reagents" and isinstance(value, list):
                    value = [
                        {"i": reagent.get("item"), "q": reagent.get("quantity", 1)}
                        for reagent in value
                    ]
                fields.append(f"{short}={_lua_value(value)}")
            parts.append(f"[{item_id}]={{{','.join(fields)}}}")
        lines.append("    function() return {" + ",".join(parts) + "} end,")
    lines.extend(["  },", "}", f"return ns.ItemPacks.{kind}"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
