"""T-065 headless checks for the ForgeProbe kill-GUID watch (created 2026-11-19).

The watch records whether PARTY_KILL / UNIT_DIED GUIDs arrive readable or
secret, tagged open-world vs instance — the live data the kill auto-count
decision (SPEC-GUILDHALL §8.8) rests on. Nothing here opens /Applications.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from wow_addon_forge.headless import World, minimal_api_index

REPO = Path(__file__).resolve().parent.parent
ADDON = REPO / "addons" / "ForgeProbe"


def _client(seed: int) -> Any:
    # The default minimal index deliberately omits PARTY_KILL/UNIT_DIED (the
    # ForgeProbe validity tests rely on that); the watch needs them valid.
    world = World(
        index=minimal_api_index(extra_events=("PARTY_KILL", "UNIT_DIED")),
        rng_seed=seed,
    )
    world.set_network(loss_rate=0, duplicate_rate=0)
    ann = world.client("Ann", rank=1)
    ann.load_addon(ADDON)
    return ann


def _kw(ann: Any) -> Any:
    return ann.run_lua("return ForgeProbeDB.probe.killwatch")


def test_killwatch_arms_unit_events_and_records_readable_and_secret() -> None:
    ann = _client(65001)
    ann.slash("/forge killwatch")
    kw = _kw(ann)
    assert kw["active"] is True
    assert kw["registered"]["PARTY_KILL"] is True
    assert kw["registered"]["UNIT_DIED"] is True
    ann.fire("PARTY_KILL", "Player-1", "Creature-0-0-1234")
    # The secret marker must be a Lua-created table: the runtime's issecretvalue
    # recognizes {__forge_secret = true} built in-VM (the Rules test pattern).
    ann.fire("UNIT_DIED", ann.run_lua("return {__forge_secret = true}"))
    entries = _kw(ann)["entries"]
    assert len(entries) == 2
    # The watch registers only the two unit events — never the combat log.
    cleu_registered = ann.run_lua(
        "return ForgeProbeDB.probe.killwatch.registered.COMBAT_LOG_EVENT_UNFILTERED"
    )
    assert cleu_registered is None
    assert entries[1]["event"] == "PARTY_KILL"
    assert entries[1]["secret"] is False
    assert entries[1]["guid"] == "Creature-0-0-1234"
    assert entries[1]["in_instance"] is False
    assert entries[2]["event"] == "UNIT_DIED"
    assert entries[2]["secret"] is True
    assert entries[2]["guid"] is None
    assert ann.errors == []


def test_instance_kills_are_tagged() -> None:
    ann = _client(65002)
    ann.slash("/forge killwatch")
    ann.set_instance(in_instance=True, instance_type="party", name="Stockade", instance_id=1)
    ann.fire("UNIT_DIED", "Creature-0-0-999")
    entry = _kw(ann)["entries"][1]
    assert entry["in_instance"] is True
    assert entry["instance_type"] == "party"
    assert entry["secret"] is False


def test_ring_is_bounded() -> None:
    ann = _client(65003)
    ann.slash("/forge killwatch")
    for i in range(45):
        ann.fire("UNIT_DIED", f"Creature-0-0-{i}")
    assert len(_kw(ann)["entries"]) == 40


def test_probe_run_preserves_killwatch() -> None:
    ann = _client(65004)
    ann.slash("/forge killwatch")
    ann.fire("UNIT_DIED", "Creature-0-0-1")
    ann.slash("/forge probe")
    kw = _kw(ann)
    assert kw["active"] is True
    assert len(kw["entries"]) == 1
    assert ann.errors == []


def test_reload_rearms_active_killwatch() -> None:
    ann = _client(65005)
    ann.slash("/forge killwatch")
    ann.fire("UNIT_DIED", "Creature-0-0-1")
    ann.reload()
    assert ann.errors == []
    kw = _kw(ann)
    assert kw["active"] is True
    assert kw["registered"]["UNIT_DIED"] is True
    ann.fire("UNIT_DIED", "Creature-0-0-2")
    assert len(_kw(ann)["entries"]) == 2


def test_killwatch_toggles_off() -> None:
    ann = _client(65006)
    ann.slash("/forge killwatch")
    ann.slash("/forge killwatch")
    assert _kw(ann)["active"] is False
    ann.fire("UNIT_DIED", "Creature-0-0-1")
    assert len(_kw(ann)["entries"]) == 0
