"""T-050 driver-side checks: the replicated log survives a solo reload.

Created 2026-11-19. The live failure this pins: the owner's Thunderfury wish
was visible at 20:16 and gone after the 20:21 /reload (GuildhallDB.applied
empty, no log persisted). Nothing here opens /Applications or the network.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from wow_addon_forge.headless import World, minimal_api_index

REPO = Path(__file__).resolve().parent.parent
ADDON = REPO / "addons" / "Guildhall"

_ROWS = (
    "local r = Guildhall.Board.rows(); local parts = {}; "
    "for i, row in ipairs(r) do "
    'parts[#parts + 1] = row.text end; return table.concat(parts, "|")'
)


def _solo(seed: int) -> tuple[Any, Any]:
    world = World(index=minimal_api_index(), rng_seed=seed)
    world.set_network(loss_rate=0, duplicate_rate=0)
    ann = world.client("Ann", rank=1)
    ann.load_addon(ADDON)
    return world, ann


def test_solo_reload_preserves_board_wish_event_and_hash() -> None:
    _world, ann = _solo(50001)
    assert ann.run_lua('return Guildhall.Board.post("Raid Friday")')
    assert ann.run_lua("return Guildhall.Wishlist.add_id(19019)")
    now = ann.run_lua("return GetTime()")
    assert ann.run_lua(f'return Guildhall.Calendar.create("Raid Night", {now} + 3600)')
    before_hash = ann.run_lua("return Guildhall.Sync.hash()")
    before_rows = ann.run_lua(f"return (function() {_ROWS} end)()")
    ann.reload()
    assert ann.errors == []
    assert ann.run_lua("return Guildhall.Sync.hash()") == before_hash
    assert ann.run_lua(f"return (function() {_ROWS} end)()") == before_rows
    wishes = ann.run_lua("return Guildhall.Wishlist.mine()")
    # run_lua returns a raw Lua table for table results: 1-based numeric keys.
    assert len(wishes) == 1 and wishes[1]["item"] == 19019


def test_corrupt_saved_log_is_skipped_not_fatal() -> None:
    _world, ann = _solo(50002)
    assert ann.run_lua('return Guildhall.Board.post("Survivor")')
    # Garbage in the live (aliased) log rides the flush; restore must skip it.
    ann.run_lua('GuildhallDB.log.by["Ghost-Test"] = "garbage"')
    ann.run_lua(
        'GuildhallDB.log.by["Ghost-Test"] = nil; GuildhallDB.log.by[123] = "bad-author-map"'
    )
    ann.reload()
    assert ann.errors == []
    assert ann.run_lua(f"return (function() {_ROWS} end)()") == "Survivor"
    assert ann.run_lua('return Guildhall.Log.heads(Guildhall.Sync.log)["Ghost-Test"]') is None


def test_non_table_saved_log_starts_empty() -> None:
    _world, ann = _solo(50003)
    assert ann.run_lua('return Guildhall.Board.post("Before")')
    # Corrupt the LIVE aliased log: reload flushes _G again, so corrupting only
    # the Python store would be overwritten before restore ever sees it.
    ann.run_lua('GuildhallDB.log = "corrupt"')
    ann.reload()
    assert ann.errors == []
    assert ann.run_lua("return Guildhall.Sync.log.count") == 0


def test_compaction_bounds_the_persisted_form() -> None:
    _world, ann = _solo(50004)
    name = ann.full_name
    ann.run_lua(
        "for i = 1, 30 do Guildhall.Sync.author({"
        f'a = "{name}", s = i, t = 100 + i, k = "note", p = {{text = "x"}}, v = 1'
        "}) end"
    )
    ann.run_lua(
        "Guildhall.Sync.author({"
        f'a = "{name}", s = 31, t = 2000, k = "log.checkpoint", '
        "p = {cutoff = 2000, balances = {}}, v = 1})"
    )
    before = ann.run_lua("return Guildhall.Sync.hash()")
    dropped = ann.run_lua("return Guildhall.Log.compact(Guildhall.Sync.log, 2000)")
    assert dropped == 30
    ann.reload()
    assert ann.errors == []
    assert ann.run_lua("return Guildhall.Sync.hash()") == before
    assert ann.run_lua("return GuildhallDB.log.count") == 1
    assert ann.run_lua("return Guildhall.Sync.log.count") == 1
