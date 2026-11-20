"""T-071 driver-side checks for the Guildhall item-data seam (created 2026-11-19).

The seam loads the generated packs lazily in bounded chunks, searches and
filters them, surfaces version/staleness, and degrades to the journal when no
pack is installed. Pack bytes never enter Sync. Nothing here opens /Applications.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from wow_addon_forge.headless import World, minimal_api_index

REPO = Path(__file__).resolve().parent.parent
ADDON = REPO / "addons" / "Guildhall"

_INJECT = """
Guildhall.ItemPacks.items = {
    version = "test", namespace = "static-test", build = %s,
    generated = "2026-11-19", count = 3,
    chunks = {
        function() return {
            [19019] = {n = "Thunderfury, Blessed Blade of the Windseeker",
                       l = 60, r = 60, q = 4, c = 2, s = 7, t = "WEAPONMAINHAND"},
            [1282] = {n = "Sparkmetal Coif", l = 33, r = 28, q = 2, c = 4, s = 3, t = "HEAD"},
        } end,
        function() return {
            [4357] = {n = "Rough Blasting Powder", l = 5, r = 0, q = 1, c = 0, s = 0, t = ""},
        } end,
    },
}
Guildhall.ItemPacks.recipes = {
    version = "test", namespace = "static-test", build = %s,
    generated = "2026-11-19", count = 1,
    chunks = {
        function() return {
            [2413] = {n = "Rough Blasting Powder", i = 4357, p = 202, d = 2941,
                      g = "Parts", r = {{i = 2835, q = 1}}},
        } end,
    },
}
return true
"""


def _client(seed: int) -> tuple[Any, Any]:
    world = World(index=minimal_api_index(), rng_seed=seed)
    world.set_network(loss_rate=0, duplicate_rate=0)
    ann = world.client("Ann", rank=1)
    ann.load_addon(ADDON)
    return world, ann


def _build_string(ann: Any) -> str:
    # run_lua returns only the first value; wrap multi-returns in a Lua table.
    info = ann.run_lua("return {GetBuildInfo()}")
    return f"{info[1]}.{info[2]}"


def _search(ann: Any, query: str, filters: str = "") -> tuple[Any, Any]:
    call = f"return {{Guildhall.ItemData.search({query}{filters})}}"
    pair = ann.run_lua(call)
    return pair[1], pair[2]


def test_placeholder_pack_degrades_to_journal_and_says_so() -> None:
    _world, ann = _client(71001)
    assert ann.run_lua("return Guildhall.ItemData.available()") is False
    ann.run_lua("Guildhall.ItemData.load()")
    assert ann.run_lua("return Guildhall.ItemData.state") == "empty"
    note = ann.run_lua("return Guildhall.ItemData.note()")
    assert "wow_data" in note and "Wishlist" in note
    assert ann.errors == []


def test_lazy_load_search_filters_and_cap() -> None:
    world, ann = _client(71002)
    build = _build_string(ann)
    assert ann.run_lua(_INJECT % (f'"{build}"', f'"{build}"'))
    # Loading constructs nothing until load() is called.
    assert ann.run_lua("return Guildhall.ItemData.state") == "idle"
    ann.run_lua("Guildhall.ItemData.load()")
    # Chunks drain one per timer tick: the clock must advance.
    world.advance(1)
    assert ann.run_lua("return Guildhall.ItemData.state") == "ready"
    results, total = _search(ann, "'thunder'")
    assert total == 1 and results[1]["id"] == 19019
    results, total = _search(ann, "'COIF'")
    assert total == 1 and results[1]["id"] == 1282
    results, total = _search(ann, "''", ", {quality = 4}")
    assert total == 1 and results[1]["id"] == 19019
    results, total = _search(ann, "''", ", {slot = 'HEAD'}")
    assert total == 1 and results[1]["id"] == 1282
    results, total = _search(ann, "''", ", {req_min = 20, req_max = 40}")
    assert total == 1 and results[1]["id"] == 1282
    results, total = _search(ann, "''", ", {profession = 202}")
    assert total == 1 and results[1]["id"] == 4357
    results, total = _search(ann, "''", ", {reagent = 2835}")
    assert total == 1 and results[1]["id"] == 4357
    results, total = _search(ann, "''")
    assert total == 3
    assert ann.errors == []


def test_version_staleness_and_no_sync_traffic() -> None:
    world, ann = _client(71003)
    build = _build_string(ann)
    assert ann.run_lua(_INJECT % (f'"{build}"', f'"{build}"'))
    sent_before = ann.run_lua("return Guildhall.Sync.throttle.sent")
    ann.run_lua("Guildhall.ItemData.load()")
    world.advance(1)
    _search(ann, "'thunder'")
    # The heartbeat hello may advance throttle.sent (normal sync traffic);
    # the invariant is that ItemData authors NO records, so no pack byte can
    # reach the wire: the authored list and the log stay empty.
    assert ann.run_lua("return #Guildhall.Sync.authored") == 0
    assert ann.run_lua("return Guildhall.Sync.log.count") == 0
    assert ann.run_lua("return Guildhall.Sync.throttle.sent") >= sent_before
    version = ann.run_lua("return Guildhall.ItemData.version()")
    assert version["version"] == "test" and version["count"] == 3
    assert ann.run_lua("return Guildhall.ItemData.stale()") is False
    assert ann.run_lua("return Guildhall.ItemData.note()") == ""
    # A pack stamped for a different build surfaces staleness.
    ann.run_lua('Guildhall.ItemPacks.items.build = "0.0.0.0"')
    assert ann.run_lua("return Guildhall.ItemData.stale()") is True
    assert "0.0.0.0" in ann.run_lua("return Guildhall.ItemData.note()")
    assert ann.errors == []


def test_search_before_load_is_refused() -> None:
    _world, ann = _client(71004)
    results, err = _search(ann, "'x'")
    assert results is None and err == "not-loaded"
