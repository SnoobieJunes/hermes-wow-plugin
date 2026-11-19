# PLAN.md — hermes-wow-plugin normative plan

Dated 2026-11-11. Amended 2026-11-17 (T-061): §5 phase 6 order, §6 gold IOU.
Amended 2026-11-18 (T-068): §3 API ground truth, §4 gamedata seam, §5 phase 6a,
§6 distribution, §7 API risk.
Every goose-deuce.md `Plan:` field measures against this file.
The two product specs it points at are normative as well:
`docs/SPEC-PLUGIN.md` (the Hermes plugin) and `docs/SPEC-GUILDHALL.md` (the guild
addon). Where this file and a spec disagree, this file wins and the spec is fixed.

## 1. Goal

Ship **`wow-addon-forge`**, a Hermes Agent plugin that lets a non-programmer ask
for a World of Warcraft: Forever addon and get one that has already been checked
against the real client API, loaded and run headless, and installed. Prove it
with **Guildhall**, a full guild-management addon built with the plugin.

Hard deadline: the Hermes Agent Plugin Hackathon closes **2026-11-11 14:00 PST**.
Entry = a catalog pull request pinned to a 40-character commit, a demo video
under 90 seconds posted on X, and the entry form.

## 2. Users and observable success

| User | What they do | Success they can observe |
|---|---|---|
| A WoW player who cannot code | "Build me an addon that …" in Hermes | The addon appears in the game's AddOns list and loads with no Lua error |
| A guild officer | Runs a guild from inside the game | Board, events, sign-ups, the Marks ledger and work orders sync between guildmates |
| A guild's Discord | Reads and steers the guild from Discord | A post or sign-up made in game shows up in Discord; a Discord command shows up in game after `/reload` |
| An addon author | Uses the tools directly | `wow_check` names every unknown, deprecated or restricted API call by file and line |

The plan is met when all of these are true and evidenced:

1. `hermes plugins validate . --install-deps` passes at the pinned commit.
2. `wow_check` on `addons/Guildhall` reports 0 unknown API names, 0 unguarded
   restricted calls and a passing headless load.
3. The headless simulation converges: 5 simulated guild members reach the same
   state hash under 30% message loss, reordering and a late joiner.
4. Every line of `docs/INGAME-CHECKLIST.md` marked required carries a recorded
   in-game result from the live WoW: Forever client.
5. A 90-second demo shows prompt → verified addon → in game → Discord round trip.

Items 1–3 are provable by a loop. Items 4–5 need the owner at the game.

## 3. Ground truth this plan is built on

Verified 2026-11-11 against the `forever` branches of `Gethe/wow-ui-source`
(build 1.60.1.70888, 643 API documentation files) and
`Ketho/BlizzardInterfaceResources`, and against the owner's install:

- WoW: Forever is client 1.60.1, `## Interface: 16001`. It runs the retail
  12.1.5 ("Midnight") API, not Classic's. Lua is 5.1.
- Old global names are gone from the C API: `GetItemInfo`, `SendChatMessage` and
  `ReloadUI` are absent; `C_Item.GetItemInfo`, `C_ChatInfo.SendChatMessage` and
  `C_UI.Reload` exist. A model writing from memory produces code that fails.
- The combat log is closed to addons: `C_CombatLog` is filter and retention
  controls only. Guildhall reads no combat data.
- Present in the client: `C_ChatInfo.SendAddonMessage` (returns a
  `SendAddonMessageResult`), `C_RestrictedActions.IsAddOnRestrictionActive`,
  `C_EventUtils.IsEventValid`, `issecretvalue`, `UnitIsInMyGuild`,
  `GetGuildRosterInfo`, `GetPVPLifetimeStats`, `C_Calendar`, `C_TradeSkillUI`,
  and the events `ENCOUNTER_END`, `BOSS_KILL`, `PLAYER_PVP_KILLS_CHANGED`,
  `PVP_MATCH_COMPLETE`, `GROUP_ROSTER_UPDATE`, `NEW_MOUNT_ADDED`,
  `ADDON_RESTRICTION_STATE_CHANGED`. Present does not mean unrestricted: what
  actually fires, and with readable payloads, is what the in-game probe records.
- Addons have no network and no file I/O. Game → outside is SavedVariables
  (written on `/reload` or logout). Outside → game is a data `.lua` file in the
  addon folder that the TOC already lists.
- Reported by community documentation, not verified here: addons cannot message
  other players inside instances; GDKP is not allowed in Forever. Both are
  treated as true: sends queue while restricted, and no gold-bid loot system is
  built.
- Reported by community documentation (2026-11-05/13), token-verification
  pending here (T-069): Blizzard's Battle.net API serves Forever namespaces
  `static-forever-{region}`, `dynamic-forever-{region}`,
  `profile-forever-{region}` — item search (1000-result pages), item/media
  documents, every profession recipe, creatures, quests, character profiles
  and guild rosters, with a free client-credentials token. The official armory
  page embeds the full profile JSON in public HTML (extracted live 2026-11-18);
  its internal partner API host is not public. The Forever API is undocumented
  by Blizzard and may change without notice.

## 4. Architecture

```
Hermes session ──► wow-addon-forge (Python, src/wow_addon_forge/)
                   ├─ env        find installs, flavors, Interface, addons
                   ├─ apidocs    build + query the API index for a build
                   ├─ luacheck   Lua 5.1 syntax, global-access analysis, TOC lint
                   ├─ headless   strict stub of the WoW runtime in a Lua 5.1 VM
                   ├─ install    copy/link into Interface/AddOns with backup
                   ├─ savedvars  SavedVariables ⇄ JSON, ForgeProbe results
                   ├─ gamedata   Battle.net Forever API → static data packs
                   └─ bridge     outbox pull / inbox push (the Discord seam)
                         │ files only: AddOns/<name>/, WTF/**/SavedVariables/
                         ▼
WoW: Forever client ──► addons/Guildhall (Lua 5.1)
                        Core: codec, record log, sync, trust, store, bridge
                        Modules: Board, Calendar, Marks, Tracker, Orders, …
                        UI: one window, lazy tabs, theme tokens
                   └──► addons/ForgeProbe  capability probe + error catcher
```

Seams (injected, so tests stay hermetic): filesystem root, HTTP fetcher, clock,
randomness, and the Lua VM factory. Nothing in the suite touches the real WoW
install, the network or `~/.hermes`.

Reusable addon code lives in the plugin as building blocks
(`src/wow_addon_forge/blocks/`). Guildhall is scaffolded from them by `wow_new`;
it is the blocks' first consumer, not their source.

The plugin talks to the game only through files the game itself reads and
writes. It never automates input and never reads game memory. The gamedata
seam (T-070) reads Blizzard's public Battle.net API with the user's own free
credential and writes compact Lua packs into the addon's `Data/` folder; the
addon reads them lazily and never replicates them (SPEC-GUILDHALL §8.9, §11).

## 5. Phases

Two products, strictly in order. The owner's rule (2026-11-11): the plugin is
built first, inside Hermes; the addon is then built only through the plugin's
tools; the addon is the test that the plugin is real.

| Phase | Tasks | Outcome |
|---|---|---|
| 0 Setup | T-000..T-003 | Process files, plan, toolchain, walking skeleton (done) |
| 1 Plugin: tools | T-005..T-010, T-012 | API index, Lua analysis, headless runtime, check, test, probe, saved variables, install, bridge |
| 2 Plugin: building blocks | T-015..T-019, T-011 | Tested Lua blocks (core, log, sync, trust, window, bridge) and `wow_new`, which scaffolds an addon from them |
| 3 Plugin: shippable | T-013, T-039, T-014 | Skill, `/wow`, `hermes wow`, settings, catalog-ready baseline. **From here every commit is pinnable.** |
| 4 The gate | T-041 | The plugin, enabled in Hermes, builds a throwaway addon end to end through its own tools, from a fresh session |
| 5 Guildhall through the plugin | T-042, T-043, T-020..T-023 | Scaffolded by `wow_new`; Board; events and sign-ups; Marks with automatic tracking; Discord mirror |
| 6a Armory data | T-068..T-073 (T-069, T-065 owner-gated) | The owner-approved 2026-11-18 plan: spec amendment, live API verification, the `wow_data` pipeline, the addon data seam, the approved browser mockup, the item browser tab. Leads phase 6. |
| 6 Polish and breadth | T-024 (done), T-062/T-063 (done), T-064 (re-scoped), then T-025..T-027, T-030..T-034, T-074..T-076 | Desktop pane, wishlist and participation rules done. T-064 is the Tyr's Hand RP-quest model, behind the data layer. T-026 is the armory-style roster. T-028 and T-029 were dropped when the 2026-11-17 plan replaced §8.8 and §8.9. The other modules stay in spec order. |
| 7 Owner | T-035..T-038 | In-game probe and acceptance, push, catalog PR, demo, form |

Rules that make the order real:

- No file under `addons/Guildhall` is created or changed before T-041 closes.
- After it, addon work uses the plugin's tools as called in the session:
  `wow_new` creates, `wow_api` answers every API question, `wow_check` and
  `wow_test` verify. Their verdicts are quoted in each commit.
- A defect or a missing capability found while building the addon is a plugin
  task, filed at the top of the queue and fixed before the addon task resumes.
  Nothing is worked around by hand.
- The demo shows exactly this: the plugin, and the addon it built.

Order is priority. A loop that runs out of time leaves a finished, gated plugin
and as much of Guildhall as it reached.

Schedule for 2026-11-11 (PST). Pace is an estimate from one measured task
(T-003, 23 minutes): the plugin phases close around 08:30 and the gate around
09:00. Loops may keep working Guildhall tasks until 11:00. From 09:30 the owner
runs the in-game probe and acceptance alongside. 11:30–12:30 demo capture.
12:30–13:30 push, catalog PR, X post, form. 30 minutes of slack. At that pace
the Board and events are likely built by 11:00; Marks, automatic tracking and
the Discord mirror are at risk.

## 6. Non-goals

- No GDKP or any gold-bid loot system. Marks are an internal, non-tradeable
  guild currency earned by participation; the addon never moves gold. A gold
  amount on an RP quest is an IOU — two self-reports, never a send
  (SPEC-GUILDHALL §2.5, §8.8). Wishlist does not bid, roll, or assign loot.
- No combat-log parsing, damage meters, or anything that needs combat data.
- No input automation, memory reading, or any channel besides the files the
  game reads and writes.
- No real-time Discord link. Latency is one `/reload` or logout.
- No per-player companion app requirement. Guildmates sync in game; one machine
  running Hermes mirrors to Discord.
- No user-run data generation. Static packs are maintainer-built and baked
  into standalone addon releases (the Questie/Spoken model): one repo, two
  artifacts — the catalog plugin for builders, the addon zip for players.
  Discord is the coordination layer, never a database.
- No vendoring of QuestieDB data (its licensing is unresolved
  GPLv3/all-rights-reserved). Optional runtime reads of its in-game API only,
  graceful when absent.
- No bundling of Blizzard's source. The API index is built on the user's machine
  from their own client export or the public mirrors, and cached.
- No paid tier, advertising or in-game donation prompts (Blizzard addon policy).
- No claim of Classic or retail support. Code is flavor-aware; only Forever is
  tested.
- No cryptographic signatures inside the addon. Trust rests on the game server
  authenticating message senders and on guild rank (see SPEC-GUILDHALL §6).

## 7. Risks

| Risk | Mitigation |
|---|---|
| The live client behaves differently from the docs | ForgeProbe records what really fires; headless results are never reported as in-game results |
| A loop stalls overnight | Per-iteration wall-clock cap, driver failover, stop file, log per iteration |
| Guildhall grows past what one night can test | Strict priority order; modules are independent reducers over one tested sync core |
| Catalog validation breaks late | `hermes plugins validate .` is part of every commit's gate |
| An officer-rank member forges records | Documented limit of the trust model; cooperative guilds are the target |
| The undocumented Forever API changes or disappears | Packs key on region + namespace version + client build; the addon surfaces staleness; the public armory HTML is the profile fallback; T-069 re-verifies on demand |
