"""T-062 driver-side checks for the Guildhall wishlist (created 2026-11-17).

The cases run the SPEC-GUILDHALL §8.9 acceptance behaviors against the real
scaffolded folder. Nothing here opens the live World of Warcraft install.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from wow_addon_forge.headless import World, minimal_api_index

REPO = Path(__file__).resolve().parent.parent
ADDON = REPO / "addons" / "Guildhall"


def _world(seed: int) -> tuple[Any, Any, Any]:
    world = World(index=minimal_api_index(), rng_seed=seed)
    world.set_network(loss_rate=0, duplicate_rate=0)
    ann = world.client("Ann", rank=2)
    bob = world.client("Bob", rank=2)
    ann.load_addon(ADDON)
    bob.load_addon(ADDON)
    return world, ann, bob


def _mine(client: Any) -> str:
    return str(
        client.run_lua(
            "return (function() local rows = Guildhall.Wishlist.mine(); "
            "local parts = {}; for i = 1, #rows do local row = rows[i]; "
            'parts[#parts + 1] = row.item .. ":" .. row.priority .. ":" '
            '.. (row.pending and "p" or "r") .. ":" .. (row.looted and "l" or "o") '
            'end; return table.concat(parts, "|") end)()'
        )
    )


def test_upsert_replaces_clears_and_caps() -> None:
    _world_unused, ann, bob = _world(62001)
    assert ann.run_lua("return Guildhall.Wishlist.add_id(19019)")
    assert ann.run_lua(
        'return Guildhall.Wishlist.upsert({item = 19019, priority = "BIS", note = "main hand"})'
    )
    assert _mine(ann) == "19019:BIS:p:o"
    assert ann.run_lua("return Guildhall.Wishlist.clear(19019)") is True
    assert _mine(ann) == ""
    for item_id in range(1, 41):
        assert ann.run_lua(f"return Guildhall.Wishlist.add_id({item_id})")
    refused = ann.run_lua("return Guildhall.Wishlist.add_id(41)")
    assert refused is None
    assert ann.run_lua("return select(2, Guildhall.Wishlist.add_id(41))") == "cap"
    assert ann.run_lua('return Guildhall.Wishlist.upsert({item = 1, who = "Bob-Test"})') is None
    assert (
        ann.run_lua('return select(2, Guildhall.Wishlist.upsert({item = 1, who = "Bob-Test"}))')
        == "not-self"
    )
    assert ann.errors == [] and bob.errors == []


def test_unresolved_id_stays_pending_and_unknown_id_is_refused() -> None:
    _, ann, _bob = _world(62002)
    assert ann.run_lua("return Guildhall.Wishlist.add_id(4242)")
    assert _mine(ann) == "4242:upgrade:p:o"
    ann.run_lua("C_Item.DoesItemExistByID = function(id) return id ~= 999 end")
    assert ann.run_lua("return Guildhall.Wishlist.add_id(999)") is None
    assert ann.run_lua("return select(2, Guildhall.Wishlist.add_id(999))") == "unknown-id"


def test_two_bis_wishes_conflict_and_replicate() -> None:
    world, ann, bob = _world(62003)
    assert ann.run_lua('return Guildhall.Wishlist.upsert({item = 19019, priority = "BIS"})')
    assert bob.run_lua('return Guildhall.Wishlist.upsert({item = 19019, priority = "BIS"})')
    world.advance(8)
    assert ann.run_lua("return #Guildhall.Wishlist.conflicts()") == 1
    assert bob.run_lua("return Guildhall.Wishlist.conflicts()[1].item") == 19019
    assert ann.errors == [] and bob.errors == []


def test_wishlist_tab_add_and_rules_toggle() -> None:
    world = World(index=minimal_api_index(), rng_seed=64001)
    world.set_network(loss_rate=0, duplicate_rate=0)
    officer = world.client("Off", rank=1)
    officer.load_addon(ADDON)
    assert officer.run_lua('return Guildhall.Window.show_tab("wishlist")') is True
    assert officer.run_lua('return Guildhall.WishlistTab.add_text("19019", "BIS")')
    assert _mine(officer).startswith("19019:BIS:")
    assert officer.run_lua('return Guildhall.Window.show_tab("rules")') is True
    assert officer.run_lua('return Guildhall.RulesTab.toggle("quest_crew", false)') is True
    assert officer.run_lua('return Guildhall.Rules.allows("quest_crew")') is True
    member = world.client("Ann", rank=2)
    member.load_addon(ADDON)
    assert member.run_lua('return Guildhall.Window.show_tab("rules")') is True
    assert member.run_lua('return Guildhall.RulesTab.toggle("quest_crew", false)') is None
    assert member.run_lua("return Guildhall.RulesTab.feedback") == (
        "Only an officer can change rules."
    )


def test_journal_search_path_is_gone() -> None:
    # T-081 regression: fails against the pre-removal tree, where search /
    # poll / add_result / browse / run_search all existed. The id path must
    # still work with no pack installed.
    _, ann, _bob = _world(62004)
    assert ann.run_lua('return Guildhall.Window.show_tab("wishlist")') is True
    assert ann.run_lua("return Guildhall.Wishlist.search") is None
    assert ann.run_lua("return Guildhall.Wishlist.poll") is None
    assert ann.run_lua("return Guildhall.Wishlist.add_result") is None
    assert ann.run_lua("return Guildhall.Wishlist.browse") is None
    assert ann.run_lua("return Guildhall.WishlistTab.run_search") is None
    assert ann.run_lua("return Guildhall.WishlistTab.search_box") is None
    assert ann.run_lua("return Guildhall.Wishlist.add_id(77)")
    assert _mine(ann) == "77:upgrade:p:o"


def test_own_loot_chat_marks_the_wish() -> None:
    _, ann, _bob = _world(62006)
    assert ann.run_lua("return Guildhall.Wishlist.add_id(19019)")
    ann.fire(
        "CHAT_MSG_LOOT",
        "You receive loot: |Hitem:19019:|h[Thunderfury]|h",
    )
    assert _mine(ann) == "19019:upgrade:p:l"
    ann.fire("CHAT_MSG_LOOT", "Bob receives loot: |Hitem:19019:|h[Thunderfury]|h")
    assert _mine(ann) == "19019:upgrade:p:l"
    assert ann.errors == []
