"""T-073 driver-side checks for the Guildhall item browser (created 2026-11-19).

The hero surface: name search over the installed pack, cycle filters, paged
icon rows (bounded frame pool), one-click wish, journal fallback when no pack
is installed. Nothing here opens /Applications.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from wow_addon_forge.headless import World, minimal_api_index

REPO = Path(__file__).resolve().parent.parent
ADDON = REPO / "addons" / "Guildhall"

_INJECT = """
Guildhall.ItemPacks.items = {
    version = "test", namespace = "static-test", build = "1.60.1.70888",
    generated = "2026-11-19", count = 3,
    chunks = {
        function() return {
            [19019] = {n = "Thunderfury, Blessed Blade of the Windseeker",
                       l = 60, r = 60, q = 4, c = 2, s = 7, t = "WEAPONMAINHAND"},
            [1282] = {n = "Sparkmetal Coif", l = 33, r = 28, q = 2, c = 4, s = 3, t = "HEAD"},
            [4357] = {n = "Rough Blasting Powder", l = 5, r = 0, q = 1, c = 0, s = 0, t = ""},
        } end,
    },
}
Guildhall.ItemPacks.recipes = {
    version = "test", namespace = "static-test", build = "1.60.1.70888",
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

_SIXTY = """
local rows = {}
for i = 1, 60 do
    rows[i] = {n = "Test Item " .. i, l = i, r = 1, q = 1, c = 15, s = 0, t = ""}
end
Guildhall.ItemPacks.items = {
    version = "test", namespace = "static-test", build = "1.60.1.70888",
    generated = "2026-11-19", count = 60,
    chunks = { function() return rows end },
}
return true
"""


def _client(seed: int) -> tuple[Any, Any]:
    world = World(index=minimal_api_index(), rng_seed=seed)
    world.set_network(loss_rate=0, duplicate_rate=0)
    ann = world.client("Ann", rank=1)
    ann.load_addon(ADDON)
    return world, ann


def _open_browser(ann: Any) -> None:
    ann.slash("/gh")
    ann.run_lua("return Guildhall.Window.show_tab('browser')")


def test_search_filters_and_wish() -> None:
    world, ann = _client(73001)
    assert ann.run_lua(_INJECT)
    _open_browser(ann)
    assert ann.run_lua("return Guildhall.BrowserTab.built") is True
    ann.run_lua("Guildhall.BrowserTab.run_search('thunder')")
    world.advance(1)
    assert ann.run_lua("return Guildhall.BrowserTab.total") == 1
    assert ann.run_lua("return Guildhall.BrowserTab.rows[1].id") == 19019
    # quality cycle: any -> 0 -> 1 -> 2 -> 3 -> 4 (five clicks)
    for _ in range(5):
        ann.run_lua("Guildhall.BrowserTab.cycle_filter('quality')")
    assert ann.run_lua("return Guildhall.BrowserTab.filters.quality") == 4
    ann.run_lua("Guildhall.BrowserTab.run_search('')")
    assert ann.run_lua("return Guildhall.BrowserTab.total") == 1
    # back to any (4 -> 5 -> any), then level cycle to 21-40 (two clicks)
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('quality')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('quality')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('level')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('level')")
    ann.run_lua("Guildhall.BrowserTab.run_search('')")
    assert ann.run_lua("return Guildhall.BrowserTab.total") == 1
    assert ann.run_lua("return Guildhall.BrowserTab.rows[1].id") == 1282
    # profession filter finds the crafted powder via the recipe index
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('level')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('level')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('level')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('profession')")
    ann.run_lua("Guildhall.BrowserTab.run_search('')")
    assert ann.run_lua("return Guildhall.BrowserTab.total") == 1
    assert ann.run_lua("return Guildhall.BrowserTab.rows[1].id") == 4357
    # one-click wish writes the same record the Wishlist tab uses
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('profession')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('profession')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('profession')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('profession')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('profession')")
    ann.run_lua("Guildhall.BrowserTab.cycle_filter('profession')")
    ann.run_lua("Guildhall.BrowserTab.run_search('thunder')")
    # add_wish returns the record identity (author:seq), not the item id.
    assert ann.run_lua("return Guildhall.BrowserTab.add_wish(1)") is not None
    wishes = ann.run_lua("return Guildhall.Wishlist.mine()")
    assert len(wishes) == 1 and wishes[1]["item"] == 19019
    assert ann.run_lua("return Guildhall.Sync.log.count") >= 1
    assert ann.errors == []


def test_paging_bounds_the_frame_pool() -> None:
    world, ann = _client(73002)
    assert ann.run_lua(_SIXTY)
    _open_browser(ann)
    ann.run_lua("Guildhall.BrowserTab.run_search('')")
    world.advance(1)
    assert ann.run_lua("return Guildhall.BrowserTab.total") == 60
    assert ann.run_lua("return #Guildhall.BrowserTab.rows") == 50
    assert ann.run_lua("return #Guildhall.BrowserTab.row_frames") == 50
    ann.run_lua("Guildhall.BrowserTab.set_page(2)")
    assert ann.run_lua("return #Guildhall.BrowserTab.rows") == 10
    ann.run_lua("Guildhall.BrowserTab.set_page(99)")
    assert ann.run_lua("return Guildhall.BrowserTab.page") == 2
    assert ann.errors == []


def test_empty_pack_shows_the_install_fallback() -> None:
    _world, ann = _client(73003)
    _open_browser(ann)
    ann.run_lua("Guildhall.BrowserTab.run_search('anything')")
    feedback = ann.run_lua("return Guildhall.BrowserTab.feedback")
    assert "pack" in feedback and "wow_data" in feedback
    assert ann.run_lua("return Guildhall.BrowserTab.fallback_button ~= nil") is True
    assert ann.errors == []
