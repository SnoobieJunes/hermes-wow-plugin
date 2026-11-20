"""gamedata: the Battle.net Forever data pipeline (created 2026-11-19, T-070).

One responsibility per module: client (OAuth + HTTP seam), enumerate (partition
walk + residual crawl), packs (recipe/creature/quest fetchers + Lua writer), sync
(orchestration + cache layout), install (Data-only write rules). Stdlib only — the
plugin keeps its single runtime dependency (lupa).
"""

from wow_addon_forge.gamedata.client import (
    REGIONS,
    BattleNetClient,
    GameDataError,
    HttpTransport,
    RealHttpTransport,
)
from wow_addon_forge.gamedata.install import PackWriter, RealPackWriter, install_pack
from wow_addon_forge.gamedata.sync import (
    DEFAULT_CRAWL_RANGE,
    build_packs,
    default_gamedata_dir,
    latest_cache,
    sync_gamedata,
)

__all__ = [
    "REGIONS",
    "BattleNetClient",
    "GameDataError",
    "HttpTransport",
    "RealHttpTransport",
    "PackWriter",
    "RealPackWriter",
    "install_pack",
    "DEFAULT_CRAWL_RANGE",
    "build_packs",
    "default_gamedata_dir",
    "latest_cache",
    "sync_gamedata",
]
