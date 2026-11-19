# Forever Battle.net API — live verification (T-069)

Dated 2026-11-18. Region `us`. Probe scripts and raw JSON:
`~/.hermes/cache/scratch/wow-armory-spike/` (throwaway; this file is the record).

Credential: the owner's free develop.battle.net client, read from
`BATTLENET_CLIENT_ID` / `BATTLENET_CLIENT_SECRET` in the environment
(`~/.hermes/.env`). Values were never printed, logged, or committed. Token:
OAuth client-credentials via `https://oauth.battle.net/token`, `expires_in`
86399 s (~24 h), held in process memory only.

Served static namespace: `static-1.60.1_70399-forever-us` (the alias
`static-forever-us` resolves to it; `battlenet-namespace` header). The live
client is **1.60.1.70959** — the static namespace lags the client build.

## Verified endpoints

All requests `https://us.api.blizzard.com`, `locale=en_US`, Bearer token.

| Endpoint | Namespace | Status | Evidence |
|---|---|---|---|
| `/data/wow/item/1282` | static | 200 | Sparkmetal Coif, 2383 B: name, quality, level, required_level, stats, armor, binding, item_class/subclass, inventory_type, sell_price |
| `/data/wow/media/item/1282` | static | 200 | icon asset `render.worldofwarcraft.com/forever-us/icons/56/133070.jpg` |
| `/data/wow/item-class/index` | static | 200 | 13 classes. Subclasses live in the class document (`item-class/{id}` → `item_subclasses`); `item-class/{id}/item-subclass/index` is **404** |
| `/data/wow/search/item` | static | 200 | name search case-insensitive, token/substring: `Sparkmetal`→1 (1282), `Coif`→19, `Thunderfury`→2 (19019 and 289294), `Iron Grenade`→100+ (pageCount 2). Filters verified against returned rows: `item_class.id`, `item_subclass.id`, `quality.type`, `level`, `required_level`, `is_stackable`, `is_equippable` |
| `/data/wow/profession/index` | static | 200 | 12 professions + a test profession |
| `/data/wow/profession/202` | static | 200 | `skill_tiers: [2941]` only (1–75). The live armory shows Engineering 119/150 — the 150 tier is absent from the static namespace (build lag). `profession/202/skill-tier/index` is **404**; use `profession/{id}.skill_tiers` |
| `/data/wow/profession/202/skill-tier/2941` | static | 200 | 43.9 KB, 16 categories, recipes as `{id, name, key}` |
| `/data/wow/recipe/2413` | static | 200 | Rough Blasting Powder: `crafted_item` 4357, `reagents: [{reagent 2835 Rough Stone, quantity 1}]`, `crafted_quantity` 1 — **reagent filters are buildable** |
| `/data/wow/search/creature` | static | 200 | **sparse**: `Scarlet`→2 hounds only (10979 Scarlet Hound, 4304 Scarlet Tracking Hound); Scarlet Defender/Cavalier/Curate absent. `creature/10979`: name, type, family, displays — no zone field |
| `/data/wow/quest/index` | static | 200 | links categories/areas/types under `/data/wow/quest/…` |
| `/data/wow/quest/area/index` | static | 200 | zones (Dun Morogh id 1, …); flat `quest-area/index` is **404** |
| `/data/wow/quest/area/1` | static | 200 | quest list per zone (287 Frostmane Hold, …) — **turnin picker: zone → quest works** |
| `/data/wow/quest/2641` | static | 200 | quest document |
| `/data/wow/guild/stratholme-supply-co` | profile | 200 | guild document |
| `/data/wow/guild/stratholme-supply-co/roster` | profile | 200 | 44.5 KB, **84 members** |
| `/profile/wow/character/friar-baggins` | profile | 200 | level 26 dwarf paladin, guild, ruleset |
| `/profile/wow/character/friar-baggins/equipment` | profile | 200 | 23.8 KB, full gear with item ids |
| `/profile/wow/character/friar-baggins/character-media` | profile | 200 | render URLs |
| `/data/wow/ruleset/index`, `/data/wow/region/index` | dynamic | 200 | rulesets 1/2/3/15; region 91 |
| `/data/wow/item/289294` | static | 200 | new Forever id range exists (Thunderfury variant); `item/999999`, `item/250000` → 404 (sparse id space) |

## Search pagination is broken in this build (measured)

Envelope: `{page: 1, pageSize: 100, maxPageSize: 100, pageCount, resultCountCapped}`.

- `page=0`, `page=1`, `page=2`, `page=10` → **0 rows** (even for a 28-result query).
- `_page` is ignored (returns page 1); `offset` → 0 rows.
- `resultCountCapped=True` only when matches exceed 1000. Queries matching
  101–1000 items report `pageCount>1` but **silently return only the first 100**.

Consequence: any full-catalog enumeration must partition the filter space until
every slice returns `pageCount≤1` and collect each slice's ≤100 rows. Name-prefix
enumeration is not viable (`co`→7, `st`/`ir`/`th`→0 — search is token-based, not
substring-prefix).

## Catalog enumeration (measured)

Method: adaptive filter partitioning — class → subclass (from the class doc) →
quality → `required_level` (0–80) → `level` (0–150) → `is_stackable` →
`is_equippable`; subdivide whenever `pageCount>1` OR `resultCountCapped`; leaves
collect ≤100 rows; dedupe by item id. 12 workers, ~30 req/s (documented limit
100/s). Zero HTTP errors across all rounds.

- Round 6 (budget 6000 queries): **11,589 unique items**, 5883 complete leaves,
  368 s — a lower bound; budget hit with slices still queued. Pack candidate
  1.42 MB at 123 B/item.
- Round 7 (final, budget 20000, two extra boolean axes): see
  `r7_enumeration_final.json` — final count, query total, residual gaps and
  measured pack size recorded below once the run lands.

**FINAL (round 7):** **13,501 unique items enumerated exactly** — 8,401 queries,
283.9 s, 8,255 complete leaves, 146 subdivisions, **0 HTTP errors**, 12 workers
(~30 req/s). Pack candidate: **1,668,237 bytes (1.67 MB) at 123.6 B/item**.
Per-class: Armor 5,517; Recipe 1,972; Weapon 1,638; Consumable 1,483;
Miscellaneous 1,076; Quest 917; Trade Goods 586; Container 111; Key 107;
Reagent 46; Projectile 26; Quiver 20; WoW Token 2.

**Residual (round 8, proven):** 11 slices remain capped at max subdivision
depth — all ilvl-1 COMMON/POOR/RARE quest/junk/consumable families, each >100
items (pageCount 10, capped). Round 8 probes on the worst slice
(Quest/Quest/COMMON/rl0/il1, >1000 items incl. Garrick's Head id 182):
`binding=null` (no enum value matches), `max_count=1`, `sell_price=0`,
`purchase_price=0` for all — identical on every filterable field. Filter
partitioning provably cannot enumerate them; name search is token-based, not an
exhaustive axis. **Catalog bounds: ≥14,612 (13,501 + 11×101), ≤24,501
(13,501 + 11×1000).** Completeness owed to T-070: a bounded `item/{id}` crawl
(direct item documents work; classic quest items sit in the dense low id range)
or the T-077 client-DB2 path.

Pack candidate fields: `id, name, level, required_level, quality, class,
subclass, slot`. Icons are intentionally absent: in-game icons come from
`C_Item.GetItemInfoInstant` (the client's own fileID); media URLs matter only
for web/Discord previews.

## Consequences for the pipeline (T-070)

1. Enumeration is a partition walk, not pagination. Cache slices; a refresh
   re-walks when the served namespace version changes.
2. The static namespace lags the client (70399 vs 70959): the pack stamps
   namespace version + client build; the addon surfaces staleness. The profile
   namespace is current for characters (updated on logout).
3. Creature/zone coverage is partial — the Tyr's Hand Scarlet humanoids are not
   in the static creature search. QuestieDB's runtime NPC/zone data is the kill
   picker's source (T-075 elevated from polish to required-for-zone-picking).
4. Recipe reagents confirmed (`crafted_item` + `reagents`) — profession and
   reagent filters are buildable from recipe documents.
5. No new dependency: stdlib `urllib` + `ThreadPoolExecutor` suffices.

## wow_api index re-sync (Accept strand)

`wow_api sync` (auto → mirror; no local export on disk): build **1.60.1.70959**,
642 documentation files, 12,961 functions / 1,816 events / 967 enums / 4,060
templates / 2,597 widget methods. One pre-existing warning
(`LFGConstantsDocumentation.lua:152` — `LFGRoleMeta` nil). The index now matches
the live client.

## Repro

```bash
# token (values stay in the environment; never echo them)
curl -s -u "$BATTLENET_CLIENT_ID:$BATTLENET_CLIENT_SECRET" \
  -d grant_type=client_credentials https://oauth.battle.net/token
# then, with the access_token in $TOKEN:
curl -s -H "Authorization: Bearer $TOKEN" \
  "https://us.api.blizzard.com/data/wow/search/item?namespace=static-forever-us&locale=en_US&name.en_US=Sparkmetal"
```

Probe scripts: `probe_forever_api.py`, `probe_round2.py` … `probe_round7.py`
in the scratch dir above; raw responses `probe_*.json`, `r*_*.json`.

## Gaps → board

- T-070 Accept amended: partition-walk enumeration; namespace-version stamping;
  resolution of the 11 residual identical-field slices (bounded id crawl or the
  T-077 DB2 path) so the pack is complete, or a surfaced coverage caveat.
- T-075 Why amended: API creature search proven sparse; QuestieDB is the
  kill-picker's zone/area source.
- T-077 filed: evaluate client DB2 (CASC `ItemSparse`) extraction as the
  build-exact pack ground truth (static lag + walk cost motivate it).