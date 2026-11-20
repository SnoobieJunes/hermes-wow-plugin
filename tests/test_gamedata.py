"""Hermetic tests for the gamedata pipeline (created 2026-11-19, T-070).

Invariants pinned here:
- No test reaches the network: every HTTP call goes through FakeTransport, and the
  credential environment is faked or removed with monkeypatch.
- The secret never appears in a result, an error message, or a progress line.
- Pack files compile and load in the embedded Lua 5.1 VM, and their chunk loaders
  construct rows only when called (the lazy-login contract).
- install_pack writes only Data/*.lua inside an installed addon, backs up replaced
  files into the plugin data dir, and refuses traversal / uninstalled addons.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

import pytest

import wow_addon_forge.gamedata.sync as syncmod
from wow_addon_forge.env import RealFileSystem
from wow_addon_forge.gamedata.client import (
    BattleNetClient,
    GameDataError,
    RealHttpTransport,
)
from wow_addon_forge.gamedata.enumerate import compact_item, enumerate_items
from wow_addon_forge.gamedata.install import RealPackWriter, install_pack
from wow_addon_forge.gamedata.packs import lua_str, write_pack
from wow_addon_forge.luavm import check_syntax, lua_to_python, new_runtime, run_chunk_value
from wow_addon_forge.tools import ForgeTools

FAKE_ID = "fake-client-id"
FAKE_SECRET = "fake-client-secret"
SERVED_NS = "static-1.60.1_70399-forever-us"


def _item(
    iid: int,
    cls: int,
    sub: int,
    quality: str,
    rl: int = 1,
    lvl: int = 1,
    name: str | None = None,
) -> dict[str, Any]:
    return {
        "id": iid,
        "name": {"en_US": name or f"Item {iid}"},
        "level": lvl,
        "required_level": rl,
        "quality": {"type": quality},
        "item_class": {"id": cls},
        "item_subclass": {"id": sub},
        "inventory_type": {"type": "HEAD"},
        "is_stackable": False,
        "is_equippable": True,
    }


CATALOG = [
    _item(10, 0, 0, "COMMON"),
    _item(11, 0, 0, "COMMON"),
    _item(20, 2, 7, "COMMON"),
    _item(21, 2, 7, "EPIC"),
]
CRAWL_DOCS = {
    1: _item(1, 12, 0, "COMMON", rl=0, name="Garrick's Head"),
    3: _item(3, 15, 0, "POOR", rl=0, name="Junk Stone"),
}


def _matches(it: dict[str, Any], params: dict[str, str]) -> bool:
    checks = (
        ("item_class.id", it["item_class"]["id"]),
        ("item_subclass.id", it["item_subclass"]["id"]),
        ("required_level", it["required_level"]),
        ("level", it["level"]),
    )
    for key, value in checks:
        if key in params and int(params[key]) != value:
            return False
    if "quality.type" in params and params["quality.type"] != it["quality"]["type"]:
        return False
    return True


def _envelope(params: dict[str, str]) -> dict[str, Any]:
    rows = [it for it in CATALOG if _matches(it, params)]
    wrapped = [{"data": it} for it in rows]
    # [2026-11-19 T-070] The two truncation shapes T-069 proved: pageCount>1 without
    # the cap flag (101-1000 matches), and the hard 1000 cap. Both must subdivide.
    if params.get("item_class.id") == "2" and "item_subclass.id" not in params:
        return {"page": 1, "pageSize": 100, "pageCount": 2, "results": wrapped}
    if (
        params.get("item_class.id") == "2"
        and params.get("item_subclass.id") == "7"
        and "quality.type" not in params
    ):
        return {
            "page": 1,
            "pageSize": 100,
            "pageCount": 10,
            "resultCountCapped": True,
            "results": wrapped,
        }
    if (
        params.get("item_class.id") == "2"
        and params.get("item_subclass.id") == "7"
        and params.get("quality.type") == "EPIC"
        and "required_level" not in params
    ):
        return {
            "page": 1,
            "pageSize": 100,
            "pageCount": 10,
            "resultCountCapped": True,
            "results": wrapped,
        }
    return {"page": 1, "pageSize": 100, "pageCount": 1 if rows else 0, "results": wrapped}


def universe(path: str, params: dict[str, str]) -> tuple[int, dict[str, str], Any]:
    headers = {"battlenet-namespace": SERVED_NS}
    if path == "/data/wow/item-class/index":
        return (
            200,
            headers,
            {"item_classes": [{"id": 0, "name": "Consumable"}, {"id": 2, "name": "Weapon"}]},
        )
    if path == "/data/wow/item-class/2":
        return 200, headers, {"item_subclasses": [{"id": 7, "name": "Sword"}]}
    if path == "/data/wow/search/item":
        return 200, headers, _envelope(params)
    match = re.match(r"/data/wow/item/(\d+)$", path)
    if match:
        doc = CRAWL_DOCS.get(int(match.group(1)))
        return (200, headers, doc) if doc else (404, headers, None)
    if path == "/data/wow/profession/index":
        return 200, headers, {"professions": [{"id": 202, "name": "Engineering"}]}
    if path == "/data/wow/profession/202":
        return 200, headers, {"skill_tiers": [{"id": 2941}]}
    if path == "/data/wow/profession/202/skill-tier/2941":
        return (
            200,
            headers,
            {
                "categories": [
                    {"name": "Parts", "recipes": [{"id": 2413, "name": "Rough Blasting Powder"}]}
                ]
            },
        )
    if path == "/data/wow/recipe/2413":
        return (
            200,
            headers,
            {
                "id": 2413,
                "name": "Rough Blasting Powder",
                "crafted_item": {"id": 4357},
                "reagents": [{"reagent": {"id": 2835, "name": "Rough Stone"}, "quantity": 1}],
            },
        )
    if path == "/data/wow/creature-type/index":
        return 200, headers, {"creature_types": [{"id": 1, "name": "Beast"}]}
    if path == "/data/wow/search/creature":
        return (
            200,
            headers,
            {
                "results": [
                    {
                        "data": {
                            "id": 10979,
                            "name": {"en_US": "Scarlet Hound"},
                            "type": {"id": 1},
                            "family": {"id": 25},
                        }
                    }
                ]
            },
        )
    if path == "/data/wow/quest/area/index":
        return 200, headers, {"areas": [{"id": 1, "name": "Dun Morogh"}]}
    if path == "/data/wow/quest/area/1":
        return 200, headers, {"quests": [{"id": 287, "name": "Frostmane Hold"}]}
    return 404, headers, None


class FakeTransport:
    """In-memory HTTP seam: routes through the fixture universe, records every call."""

    def __init__(self, router: Any = universe) -> None:
        self.router = router
        self.calls: list[tuple[str, str, dict[str, str]]] = []
        self.token_requests = 0

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Any,
        body: bytes | None,
    ) -> tuple[int, dict[str, str], bytes]:
        self.calls.append((method, url, dict(headers)))
        if method == "POST" and url == "https://oauth.battle.net/token":
            self.token_requests += 1
            payload = {"access_token": "fake-token", "expires_in": 86399}
            return 200, {}, json.dumps(payload).encode()
        parsed = urllib.parse.urlsplit(url)
        params = dict(urllib.parse.parse_qsl(parsed.query))
        status, resp_headers, data = self.router(parsed.path, params)
        return status, resp_headers, json.dumps(data).encode() if data is not None else b""


@pytest.fixture()
def fake_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BATTLENET_CLIENT_ID", FAKE_ID)
    monkeypatch.setenv("BATTLENET_CLIENT_SECRET", FAKE_SECRET)


@pytest.fixture()
def small_crawl(monkeypatch: pytest.MonkeyPatch) -> None:
    real = syncmod.crawl_items
    monkeypatch.setattr(syncmod, "crawl_items", lambda client, s, e, **kw: real(client, 1, 3, **kw))


def _tools(tmp_path: Path, transport: FakeTransport) -> ForgeTools:
    return ForgeTools(
        default_roots=[],
        gamedata_transport=transport,
        gamedata_dir=tmp_path / "gd",
        configured_battlenet_id=FAKE_ID,
        gamedata_pace_interval=0,
    )


def test_sync_end_to_end_hermetic(tmp_path: Path, fake_env: None, small_crawl: None) -> None:
    transport = FakeTransport()
    result = _tools(tmp_path, transport).data_result({"action": "sync"})
    assert result["ok"] is True
    assert result["namespace"] == SERVED_NS
    assert result["counts"] == {"items": 6, "recipes": 1, "creatures": 1, "quests": 1}
    assert result["reports"]["crawl"]["hits"] == 2
    assert result["reports"]["crawl"]["misses"] == 1
    pack_dir = Path(result["cache_dir"]) / "pack"
    for kind in ("Items", "Recipes", "Creatures", "Quests"):
        assert (pack_dir / f"{kind}.lua").is_file()
    # every HTTP call stayed on the allow-listed hosts
    for _method, url, _headers in transport.calls:
        assert url.startswith(("https://oauth.battle.net/", "https://us.api.blizzard.com/"))


def test_pack_loads_lazy_in_lua51(tmp_path: Path, fake_env: None, small_crawl: None) -> None:
    result = _tools(tmp_path, FakeTransport()).data_result({"action": "sync"})
    source = (Path(result["cache_dir"]) / "pack" / "Items.lua").read_text(encoding="utf-8")
    runtime = new_runtime()
    assert check_syntax(runtime, source, "Data/Items.lua") is None
    pack = run_chunk_value(runtime, source, "Data/Items.lua")
    assert pack.count == 6
    assert pack.namespace == SERVED_NS
    rows = lua_to_python(pack.chunks[1]())
    # lua_to_python renders Lua table keys as strings; the pack keys are item ids.
    by_id = {int(key): row for key, row in rows.items()}
    assert by_id[1]["n"] == "Garrick's Head"
    assert by_id[21]["q"] == 4  # EPIC
    recipe_src = (Path(result["cache_dir"]) / "pack" / "Recipes.lua").read_text(encoding="utf-8")
    recipes = run_chunk_value(runtime, recipe_src, "Data/Recipes.lua")
    recipe_rows = lua_to_python(recipes.chunks[1]())
    recipe = recipe_rows["2413"]
    assert recipe["i"] == 4357
    reagents = recipe["r"]
    values = reagents.values() if isinstance(reagents, dict) else reagents
    assert any(reagent["i"] == 2835 for reagent in values)


def test_secret_never_in_results(tmp_path: Path, fake_env: None, small_crawl: None) -> None:
    transport = FakeTransport()
    result = _tools(tmp_path, transport).data_result({"action": "sync"})
    text = json.dumps(result)
    assert FAKE_SECRET not in text
    assert "fake-token" not in text
    status = _tools(tmp_path, transport).data_result({"action": "status"})
    assert FAKE_SECRET not in json.dumps(status)


def test_missing_credentials_names_vars_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BATTLENET_CLIENT_ID", raising=False)
    monkeypatch.delenv("BATTLENET_CLIENT_SECRET", raising=False)
    result = _tools(tmp_path, FakeTransport()).data_result({"action": "sync"})
    assert result["ok"] is False
    assert result["error"]["code"] == "missing-credentials"
    assert "BATTLENET_CLIENT_ID" in result["error"]["message"]
    assert "BATTLENET_CLIENT_SECRET" in result["error"]["message"]


def test_url_allowlist_refuses_before_socket() -> None:
    with pytest.raises(GameDataError) as exc:
        RealHttpTransport().request("GET", "https://evil.example/steal", headers={}, body=None)
    assert exc.value.code == "fetch-refused"


def test_bad_region_refused() -> None:
    with pytest.raises(GameDataError) as exc:
        BattleNetClient("xx", transport=FakeTransport(), env={})
    assert exc.value.code == "bad-argument"


def test_401_refreshes_token_once(fake_env: None) -> None:
    state = {"unauthorized": True}

    def router(path: str, params: dict[str, str]) -> tuple[int, dict[str, str], Any]:
        if state["unauthorized"]:
            state["unauthorized"] = False
            return 401, {}, None
        return universe(path, params)

    transport = FakeTransport(router)
    client = BattleNetClient("us", transport=transport)
    reply = client.get("/data/wow/item-class/index", client.static_namespace())
    assert reply.status == 200
    assert transport.token_requests == 2


def test_429_retries_with_backoff(fake_env: None) -> None:
    state = {"throttled": True}
    sleeps: list[float] = []

    def router(path: str, params: dict[str, str]) -> tuple[int, dict[str, str], Any]:
        if state["throttled"]:
            state["throttled"] = False
            return 429, {"retry-after": "0"}, None
        return universe(path, params)

    client = BattleNetClient("us", transport=FakeTransport(router), clock=sleeps.append)
    reply = client.get("/data/wow/item-class/index", client.static_namespace())
    assert reply.status == 200
    assert sleeps


def test_transport_failure_is_retryable(fake_env: None) -> None:
    # [2026-11-19 T-070] Regression for the first live sync crash: a transport
    # failure (converted to fetch-failed by RealHttpTransport) must be retried by
    # client.get instead of aborting a long crawl. The IncompleteRead -> fetch-failed
    # conversion itself is pinned in test_incompleteread_converts_to_fetch_failed.
    state = {"flaky": True}

    class FlakyTransport(FakeTransport):
        def request(self, method: str, url: str, *, headers: Any, body: bytes | None) -> Any:
            if method == "GET" and state["flaky"]:
                state["flaky"] = False
                raise GameDataError("fetch-failed", "simulated flaky response", "retry")
            return super().request(method, url, headers=headers, body=body)

    sleeps: list[float] = []
    client = BattleNetClient("us", transport=FlakyTransport(), clock=sleeps.append)
    reply = client.get("/data/wow/item-class/index", client.static_namespace())
    assert reply.status == 200
    assert sleeps


def test_incompleteread_converts_to_fetch_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    import http.client

    import wow_addon_forge.gamedata.client as clientmod

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise http.client.IncompleteRead(b"")

    monkeypatch.setattr(clientmod, "_urlopen_raw", boom)
    with pytest.raises(GameDataError) as exc:
        RealHttpTransport().request(
            "GET", "https://us.api.blizzard.com/data/wow/item/1", headers={}, body=None
        )
    assert exc.value.code == "fetch-failed"


def test_residual_slices_are_reported(fake_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("wow_addon_forge.gamedata.enumerate._MAX_DEPTH", 1)
    client = BattleNetClient("us", transport=FakeTransport())
    _items, report = enumerate_items(client, workers=2)
    assert report["residuals"]
    assert report["residuals"][0]["lower_bound"] >= 1


def test_budget_hit_is_reported(fake_env: None) -> None:
    client = BattleNetClient("us", transport=FakeTransport())
    _items, report = enumerate_items(client, workers=2, budget=1)
    assert any(err.get("code") == "budget-hit" for err in report["errors"])


def test_compact_item_quality_mapping() -> None:
    row = compact_item(_item(99, 2, 7, "LEGENDARY"))
    assert row["quality"] == 5
    assert row["name"] == "Item 99"
    assert compact_item({"id": 1, "quality": {"type": "WEIRD"}})["quality"] == 1


def test_lua_str_escaping() -> None:
    assert lua_str('a"b\\c\nd\te\x01f') == '"a\\"b\\\\c\\nd\\te\\1f"'
    assert lua_str("é") == '"é"'


def test_write_pack_chunking(tmp_path: Path) -> None:
    rows = {i: {"name": f"n{i}"} for i in range(5)}
    path = write_pack(tmp_path, "items", rows, {"version": "v"}, chunk_size=2)
    source = path.read_text(encoding="utf-8")
    assert source.count("function() return {") == 3
    with pytest.raises(GameDataError):
        write_pack(tmp_path, "bogus", rows, {})


def _install_tree(tmp_path: Path) -> tuple[Path, Path]:
    addons = tmp_path / "AddOns"
    gh = addons / "Guildhall"
    (gh / "Data").mkdir(parents=True)
    (gh / "Guildhall.toc").write_text("## Interface: 16001\nData/Items.lua\n", encoding="utf-8")
    (gh / "Data" / "Items.lua").write_text("-- old\n", encoding="utf-8")
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "Items.lua").write_text("-- new items\n", encoding="utf-8")
    (pack / "Recipes.lua").write_text("-- recipes\n", encoding="utf-8")
    return addons, pack


def test_install_pack_reload_restart_and_backup(tmp_path: Path) -> None:
    addons, pack = _install_tree(tmp_path)
    result = install_pack(
        RealFileSystem(),
        RealPackWriter(),
        pack_dir=str(pack),
        addons_dir=str(addons),
        addon="Guildhall",
        data_dir=str(tmp_path / "backups"),
        clock=lambda: 1795000000.0,
        dry_run=False,
    )
    assert result["action"] == "restart"  # Recipes.lua is new to the TOC
    by_file = {row["file"]: row for row in result["files"]}
    assert by_file["Data/Items.lua"]["action"] == "reload"
    assert by_file["Data/Recipes.lua"]["action"] == "restart"
    assert (addons / "Guildhall" / "Data" / "Items.lua").read_text() == "-- new items\n"
    backup = Path(result["backup"]) / "Items.lua"
    assert backup.read_text() == "-- old\n"
    assert "backups" in result["backup"]


def test_install_pack_dry_run_writes_nothing(tmp_path: Path) -> None:
    addons, pack = _install_tree(tmp_path)
    result = install_pack(
        RealFileSystem(),
        RealPackWriter(),
        pack_dir=str(pack),
        addons_dir=str(addons),
        addon="Guildhall",
        data_dir=str(tmp_path / "backups"),
        clock=lambda: 1795000000.0,
        dry_run=True,
    )
    assert result["dry_run"] is True
    assert (addons / "Guildhall" / "Data" / "Items.lua").read_text() == "-- old\n"
    assert not (addons / "Guildhall" / "Data" / "Recipes.lua").exists()


def test_install_pack_refuses_traversal_and_uninstalled(tmp_path: Path) -> None:
    addons, pack = _install_tree(tmp_path)
    kwargs: dict[str, Any] = {
        "pack_dir": str(pack),
        "addons_dir": str(addons),
        "data_dir": str(tmp_path / "backups"),
        "clock": lambda: 0.0,
        "dry_run": False,
    }
    with pytest.raises(GameDataError) as exc:
        install_pack(RealFileSystem(), RealPackWriter(), addon="../evil", **kwargs)
    assert exc.value.code == "bad-argument"
    with pytest.raises(GameDataError) as exc:
        install_pack(RealFileSystem(), RealPackWriter(), addon="Missing", **kwargs)
    assert exc.value.code == "not-installed"


def test_data_result_bad_arguments(tmp_path: Path) -> None:
    tools = _tools(tmp_path, FakeTransport())
    assert tools.data_result(None)["error"]["code"] == "bad-argument"
    assert tools.data_result({"action": "bogus"})["error"]["code"] == "bad-argument"
    assert (
        tools.data_result({"action": "status", "region": "xx"})["error"]["code"] == "bad-argument"
    )
    assert tools.data_result({"action": "build"})["error"]["code"] == "no-cache"
    status = tools.data_result({"action": "status"})
    assert status["ok"] is True and status["cache_dir"] is None


def test_cli_data_status(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from wow_addon_forge.__main__ import main

    code = main(["data", "status"], tools=_tools(tmp_path, FakeTransport()))
    assert code == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_sync_resumes_cached_kinds(tmp_path: Path, fake_env: None, small_crawl: None) -> None:
    # [2026-11-19 T-070] A late failure must cost one phase, not the run: the
    # second sync resumes every cached kind with only the namespace probe anew.
    transport = FakeTransport()
    tools = _tools(tmp_path, transport)
    first = tools.data_result({"action": "sync"})
    assert first["ok"] is True
    gets_after_first = sum(1 for m, _u, _h in transport.calls if m == "GET")
    second = tools.data_result({"action": "sync"})
    assert second["ok"] is True
    assert second["counts"] == first["counts"]
    for kind in ("items", "recipes", "creatures", "quests"):
        assert second["reports"][kind]["resumed"] is True
    # only the item-class/index namespace probe ran again (each sync re-tokens)
    gets_second = sum(1 for m, _u, _h in transport.calls if m == "GET")
    assert gets_second == gets_after_first + 1
    forced = tools.data_result({"action": "sync", "force": True})
    assert forced["ok"] is True
    assert forced["reports"]["items"].get("resumed") is not True
    gets_forced = sum(1 for m, _u, _h in transport.calls if m == "GET")
    assert gets_forced > gets_second + 1


def test_429_honors_retry_after(fake_env: None) -> None:
    state = {"throttled": 2}
    sleeps: list[float] = []

    def router(path: str, params: dict[str, str]) -> tuple[int, dict[str, str], Any]:
        if state["throttled"] > 0:
            state["throttled"] -= 1
            return 429, {"retry-after": "3"}, None
        return universe(path, params)

    client = BattleNetClient(
        "us", transport=FakeTransport(router), clock=sleeps.append, pace_interval=0
    )
    reply = client.get("/data/wow/item-class/index", client.static_namespace())
    assert reply.status == 200
    assert len(sleeps) == 2
    assert all(delay >= 3.0 for delay in sleeps)


def test_sync_phase_error_does_not_abort(tmp_path: Path, fake_env: None, small_crawl: None) -> None:
    # [2026-11-19 T-070] A failing phase is reported and skipped; later kinds
    # still run, and the completed kinds stay cached for the next resume.
    def router(path: str, params: dict[str, str]) -> tuple[int, dict[str, str], Any]:
        if path == "/data/wow/quest/area/index":
            raise GameDataError("api-error", "simulated quest failure", "retry")
        return universe(path, params)

    transport = FakeTransport(router)
    result = _tools(tmp_path, transport).data_result({"action": "sync"})
    assert result["ok"] is True
    assert result["reports"]["quests"]["error"] == "api-error"
    assert result["counts"]["items"] == 6
    assert result["counts"]["recipes"] == 1
    assert "quests" not in result["counts"]
    cache = Path(result["cache_dir"])
    assert (cache / "items.json").is_file()
    assert not (cache / "quests.json").exists()
