"""T-063 checks for officer participation rules (created 2026-11-17)."""

from __future__ import annotations

from typing import Any

from wow_addon_forge.headless import World, minimal_api_index

REPO_ADDON = __import__("pathlib").Path(__file__).resolve().parent.parent / "addons" / "Guildhall"


def _pair(seed: int, names: list[str]) -> tuple[Any, list[Any]]:
    world = World(index=minimal_api_index(), rng_seed=seed)
    world.set_network(loss_rate=0, duplicate_rate=0)
    clients = [world.client(name, rank=2) for name in names]
    officer = world.client("Off", rank=1)
    for client in [*clients, officer]:
        client.load_addon(REPO_ADDON)
    world.set_group(["Off", *names])
    return world, [officer, *clients]


def test_disabled_dungeon_row_authors_nothing() -> None:
    world, clients = _pair(63001, ["Ann", "Bob", "Cid"])
    for client in clients:
        client.set_instance(in_instance=True, instance_type="party", name="Pit", instance_id=42)
        client.fire("BOSS_KILL", 99, "Boss")
    world.advance(5)
    for client in clients:
        assert client.run_lua(f'return Guildhall.Marks.balance("{client.full_name}")') == 0


def test_quest_crew_pays_at_three_not_two() -> None:
    world, clients = _pair(63002, ["Ann", "Bob"])
    officer = clients[0]
    ann = clients[1]
    assert officer.run_lua('return Guildhall.Rules.enable("quest_crew")') is True
    world.advance(5)
    world.set_group(["Ann", "Bob"])
    ann.fire("QUEST_TURNED_IN", 100, 0, 0)
    world.advance(3)
    assert ann.run_lua("return #Guildhall.Marks.pending()") == 0
    world.set_group(["Off", "Ann", "Bob"])
    ann.fire("QUEST_TURNED_IN", 101, 0, 0)
    world.advance(3)
    assert ann.run_lua("return #Guildhall.Marks.pending()") == 1


def test_majority_pays_two_of_three_and_three_of_five_not_two_of_five() -> None:
    world, clients = _pair(63003, ["Ann", "Bob"])
    officer = clients[0]
    ann = clients[1]
    assert officer.run_lua('return Guildhall.Rules.enable("quest_majority")') is True
    world.advance(5)
    world.client("Pug1", rank=None)
    world.set_group(["Ann", "Bob", "Pug1"])
    ann.fire("QUEST_TURNED_IN", 1, 0, 0)
    world.advance(3)
    assert ann.run_lua(f'return Guildhall.Marks.balance("{ann.full_name}")') == 1
    for name in ("Pug2", "Pug3"):
        world.client(name, rank=None)
    world.set_group(["Ann", "Bob", "Pug1", "Pug2", "Pug3"])
    ann.fire("QUEST_TURNED_IN", 2, 0, 0)
    world.advance(3)
    assert ann.run_lua(f'return Guildhall.Marks.balance("{ann.full_name}")') == 1


def test_member_cannot_set_a_rule_and_secret_kill_does_not_count() -> None:
    world = World(index=minimal_api_index(), rng_seed=63004)
    member = world.client("Ann", rank=2)
    member.load_addon(REPO_ADDON)
    assert member.run_lua('return Guildhall.Rules.enable("quest_crew")') is None
    assert member.run_lua('return select(2, Guildhall.Rules.enable("quest_crew"))') == "not-allowed"
    assert member.run_lua("return Guildhall.Rules.note_kill({__forge_secret = true})") is None
    assert member.run_lua('return Guildhall.Rules.note_kill("Creature-0-1")') is False
    assert member.errors == []
