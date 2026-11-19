# SPEC-GUILDHALL.md — the Guildhall guild addon

Dated 2026-11-11. Amended 2026-11-17 (T-061): §2.2, §2.5, §7, §8.4, §8.8, §8.9.
Amended 2026-11-18 (T-068): §1, §2.8, §3, §8.6, §8.8, §8.9, §9, §11, §12 —
the owner-approved armory-data plan.
Normative. Governed by `docs/PLAN.md`.
Working title `Guildhall`; slash commands `/guildhall` and `/gh`.

Guildhall is built only through the `wow-addon-forge` plugin's tools, and only
after the plugin-done gate (PLAN §5). `Core/`, `UI/Theme.lua` and `UI/Window.lua`
are not written here by hand: `wow_new` instantiates them from the plugin's
building blocks. Sections 4–6 describe the behaviour those blocks must have.

## 1. What it is

One addon that gives a guild its own space inside the game: a board, events with
sign-ups, an internal currency earned by playing together under officer-written
rules, a gear wishlist, an item browser over the game's catalog, work orders,
an armory-style roster, a shared history, guild-made quests, and a mirror to
Discord.
It needs no server and no companion app for members. Guildmates who run it sync
with each other over the guild addon channel.

## 2. Platform rules (WoW: Forever)

These are constraints, not preferences. Code that breaks one is wrong.

1. `## Interface: 16001`. Lua 5.1. Retail 12.1.5 API. Every API call and event
   name is looked up in the API index before it is written.
2. No combat data. No combat-log events, no unit health or aura reads, no
   arithmetic on anything a unit or combat API returned. Where an event payload
   might be secret, test it with `issecretvalue` and drop it. A kill rule or
   kill objective whose creature GUID is secret does not count.
3. No sends while an addon restriction is active. Before every addon message,
   ask `C_RestrictedActions.IsAddOnRestrictionActive` for each regime; if any is
   active, queue and flush on `ADDON_RESTRICTION_STATE_CHANGED`.
4. No protected actions, no secure frames, no taint: Guildhall creates plain
   frames only and never touches Blizzard's secure UI.
5. No gold handling. The addon never trades, mails, bids, or attaches gold.
   A quest may display a gold amount as an IOU. Clearing it is two self-reports
   (`rp.paid_gold`, `rp.got_gold`) and never a call to `SendMail`,
   `SetSendMailMoney`, `TakeInboxMoney`, or `C_SecureTransfer.SendMail`.
6. Free, readable, no advertising, no donation prompts.
7. Events are registered only when `C_EventUtils.IsEventValid(name)` is true.
   A missing event disables the feature that needs it and says so in the UI.
8. No grey-area automation (owner rule, 2026-11-18: "if it's a grey area we
   don't use it"). Passive reads of the player's own state — inbox headers,
   loot chat, unit-death events — may write records. Every effect that changes
   game state (a mail send, a trade, a purchase) is the player's own hardware
   action on Blizzard's UI; addon code prepares a display and never executes
   the action. A call the client protects, the API index marks restricted, or
   Blizzard policy forbids is not used: the feature falls back to a read-only
   slip and says so.

## 3. Files

```
Guildhall.toc            Interface 16001; SavedVariables: GuildhallDB;
                         SavedVariablesPerCharacter: GuildhallCharDB;
                         X-Forge-Bridge: 1
Inbox.lua                data written by the bridge; ships empty
Data/*.lua               generated packs (Items, Recipes, Creatures, Quests)
                         from wow_data; TOC-listed; replacement updates so
                         /reload suffices; never hand-edited, never synced
Core/Namespace.lua       addon table, module registry, version
Core/Dispatch.lua        one frame, event fan-out, internal message bus
Core/Clock.lua           server-time seam
Core/Codec.lua           serialiser and safe decoder
Core/Chunker.lua         split and reassemble payloads
Core/Throttle.lua        token bucket and send queue
Core/Restrict.lua        restriction regimes, deferred sends
Core/Log.lua             the record log
Core/Reduce.lua          reducers and derived state
Core/Sync.lua            replication protocol
Core/Trust.lua           roles and record acceptance
Core/Store.lua           SavedVariables schema and migrations
Core/Bridge.lua          outbox and inbox
Core/Slash.lua           /gh commands
UI/Theme.lua             theme tokens (Classic, Modern, Nous)
UI/Widgets.lua           shared row, card, chip, button builders
UI/Window.lua            the window and tab rail, built lazily
UI/Tab<Name>.lua         one file per tab
Modules/<Name>.lua       one file per module (§8)
Tests/*.lua              headless tests; not listed in the TOC
```

Each module registers itself with the namespace and touches other modules only
through the dispatcher and the derived state. Deleting a module file and its TOC
line removes the feature and nothing else.

## 4. Data model: one replicated record log

Everything a guild shares is a **record**:

```
{ a = "Name-Realm",   -- author key, normalised
  s = 17,             -- author's sequence number, starts at 1, no gaps
  t = 1794384000,     -- server time
  k = "board.post",   -- kind
  p = { … },          -- payload, kind-specific, plain data only
  v = 1 }             -- payload schema version
```

- Identity is `(a, s)`. A record is immutable once authored.
- The log is a set. Merging is union; applying a record twice is a no-op.
- Derived state is a pure function of the set: reducers fold records in the
  total order `(t, a, s)`. Entities use last-writer-wins on that order plus
  tombstones; balances are sums over ledger records. Any two members holding
  the same set compute the same state, whatever order records arrived in.
- Storage: `GuildhallDB.guilds[guildKey] = { log = {[a] = {[s] = record}},
  heads = {[a] = highest contiguous s}, checkpoint, settings }`.
- Compaction: an officer-authored `log.checkpoint` record carries the derived
  balances and a cut-off time. Records older than the cut-off that the
  checkpoint covers are dropped. Per-kind retention is a setting.
- A record whose kind or schema version is unknown is stored and replicated but
  not reduced, so older versions never destroy newer data.

Payloads are plain tables of strings, numbers and booleans. The decoder never
executes received text.

## 5. Sync protocol

Channel: `C_ChatInfo.SendAddonMessage(prefix, message, "GUILD")` for broadcast,
`"WHISPER"` for targeted catch-up. One registered prefix. Messages are at most
255 bytes; payloads are chunked as `<id>:<i>/<n>:<bytes>`.

| Message | Sent when | Carries |
|---|---|---|
| `A` announce | A record is authored | The record |
| `H` hello | Login, and at a slow jittered interval | Protocol version, a hash of the sender's heads |
| `V` vector | A received `H` hash differs from mine | My heads, paged |
| `Q` request | A `V` shows records I lack | Author and sequence range |
| `D` data | Answering a `Q`, by whisper | Records |

Rules:

- Sustained send rate at most 1 message per second; bursts within the client's
  per-prefix allowance. The send result enum is honoured: a throttled send is
  re-queued, never dropped.
- Anti-stampede: a member waits a random 0–3 s before answering a `Q` and stays
  silent if someone else answered first.
- Nothing is sent while restricted (§2.3). The queue is bounded; overflow drops
  the oldest catch-up traffic, never an authored record.
- A member who was offline converges after one hello exchange with any member
  who has the records.

## 6. Trust

There are no signatures. Trust comes from two things the game guarantees: the
sender name on an addon message, and guild rank in the roster.

- **Roles.** Guild master = rank 0. Officers = rank index at or below the
  `officerRank` setting (default 1). Everyone else in the roster is a member.
  Non-members are ignored entirely.
- **Verified records.** A record is verified when it arrived directly from its
  author (sender = `a`), or was relayed by an officer. Unverified records are
  stored and shown marked, and never affect the ledger or settings.
- **Who may author what.** Each kind names its minimum role and whether the
  record may only concern its own author (a sign-up signs up the author, no one
  else). Settings records need the guild master. The table lives in
  `Core/Trust.lua` and each module adds its kinds to it.
- **Re-evaluation.** Roles are read from the roster at reduce time, so a
  demotion stops a member's later officer-kind records from applying.
- **Stated limit.** A member with officer rank can forge within that rank's
  powers. Guildhall is built for guilds whose officers are trusted.

## 7. Marks: the guild currency

Marks are an internal, non-tradeable count per character (rolled up per account
alias when a member links alts). The name is a setting. Marks are earned by
taking part, automatically.

**Earning rules** (the default rule set of §8.4; each row is disabled until an
officer enables it, and each has a daily cap):

| Activity | Condition | Marks |
|---|---|---|
| Dungeon boss kill | At least half the group are guildmates | 5 |
| Dungeon completed | Same | 15 |
| Raid boss kill | Same | 10 |
| Battleground completed | Same; +2 for a win | 5 |
| World PvP | Per 5 honourable kills while grouped with guildmates | 1 |
| Scheduled guild event attended | In the event's group inside its time window | 10 |
| Work order crafted | Requester confirms receipt | 10 |
| RP quest completed | Stake transferred, or a pool grant inside the weekly cap | as posted |
| Officer grant or deduction | Any, with a reason | any |

**How it stays automatic and honest:**

1. Each participant's own client detects the activity (Tracker, §8.4) and
   authors a `marks.claim` with a dedupe key (activity, instance, boss or match,
   day) and the guildmates it saw in the group.
2. Claims with the same key from at least half of the guildmates named in them
   attest each other. An attested claim is approved with no officer involved.
3. A claim that cannot be attested (only one member runs the addon) waits in
   the officer queue for a one-click approval.
4. `marks.grant`, `marks.deduct` and `marks.spend` are officer kinds.
5. Balance = approved claims + grants − deductions − spends, per §4.
6. A gold IOU is not a balance. It is display state on an RP quest (§8.8)
   and never a spend, a grant, or a mail.
7. An officer pool grant on an RP quest creates Marks. It is not taken from
   the officer's balance, and it is capped by `rpPoolWeekly` (default 0).

Members may stake their own Marks as the per-slot reward on an RP quest (§8.8).
Staking is a spend that is refunded for each slot the quest never fills.

## 8. Modules

Each module lists its record kinds, its tab and its headless acceptance tests.

### 8.1 Board
Posts, pins and comments. Kinds: `board.post` (officer; setting can open it to
members), `board.pin`, `board.comment` (member), `board.remove` (author or
officer). Tab: pinned first, then newest; a post box for those allowed.

### 8.2 Calendar
Guild events with roles and sign-ups. Kinds: `event.create` (officer),
`event.edit`, `event.cancel`, `event.signup` (member, self only: role, status
yes/maybe/no, note). Tab: upcoming list, detail with role counts, one-button
sign-up, a reminder at login and 15 minutes before. Start times are stored as
server time and shown in local time.

### 8.3 Marks
The ledger of §7. Kinds: `marks.claim`, `marks.approve`, `marks.grant`,
`marks.deduct`, `marks.spend`, `marks.rules` (guild master). Tab: balance,
history, guild leaderboard, the officer approval queue.

### 8.4 Tracker
Turns play into claims; has no tab of its own. Detection uses only events that
`IsEventValid` confirms, read outside restrictions:

- Group share: on `GROUP_ROSTER_UPDATE` and at activity start and end, count
  units for which `UnitIsInMyGuild` is true.
- Instance runs: `PLAYER_ENTERING_WORLD` + `GetInstanceInfo`; boss kills from
  `ENCOUNTER_END` / `BOSS_KILL` when usable, otherwise run duration alone.
- Battlegrounds: `PVP_MATCH_COMPLETE`.
- World PvP: `PLAYER_PVP_KILLS_CHANGED` and the change in
  `GetPVPLifetimeStats`. Counts only; no victim identity.
- Event attendance: being in the event's group inside its window.

Claims made while restricted are queued locally and authored when the
restriction lifts. What the live client actually delivers for each event is
recorded by ForgeProbe; a detection the probe shows unusable is switched off and
its activity falls back to officer grants.

Officers edit what those detections pay. The rules live in their own module
(deleting it removes the feature and leaves Tracker's built-in detectors).
Kinds: `rule.set` and `rule.clear` (officer). A rule names a trigger from a
closed set — `quest_turnin`, `loot`, `bag`, `kill`, `encounter`, `instance`,
`bg`, `event`, `button` — an optional subject (creature id, item id, quest id,
or any), a count, a group predicate, a Marks amount, a daily cap, and a dedupe
(day, instance, or once). The group predicate is a minimum guildmate count
and/or majority, where majority means guildmates ≥ ceil(party / 2): 2 of 3,
3 of 5. The snapshot is `UnitIsInMyGuild` at the event, the same call Tracker
already uses. There is no combat-log trigger and no scripting box.

The §7 table is that default set, present and disabled until an officer
enables each row, so a guild is not paid before it opts in. Two further
defaults ship the same way: any `QUEST_TURNED_IN` with 3 or more guildmates
pays 1, and any `QUEST_TURNED_IN` with a majority of the party pays 1. A fired
rule authors the existing `marks.claim` with the rule id in the dedupe key.
It does not open a second payout path. Attestation stays §7: half the named
guildmates, otherwise the officer queue.

`button` has no detector. The member clicks, and the claim still needs
attestation or an officer. Kill triggers use `PARTY_KILL` or `UNIT_DIED` only
when the GUID is not secret and `C_CreatureInfo.GetCreatureID` matches the
subject. A secret GUID is dropped. Kill rules stay disabled until a live probe
records a readable GUID; the other triggers do not wait on that probe. An item
subject uses the wishlist picker (§8.9). A creature subject is the player's
current target, dropped if the GUID is secret.

Every member can read the active rules. Only officers edit. The tab is Rules.
The battleground win bonus and the dungeon-completed row stay the open
detection gap (T-048); making the table editable does not close that gap.

### 8.5 Orders
Request-a-craft with tracked phases: `ordered → materials sent → materials
received → in progress → complete → shipped → received`. Kinds:
`order.request` (member: item, quantity, note, wanted crafter or open),
`order.accept`, `order.phase` (requester or crafter, only the next legal phase),
`order.cancel`. Mail events may suggest the next phase; the member confirms it.
Completing an order produces the crafter's Marks claim.

### 8.6 Roster
A self-published profile per character: level, class, professions and skill,
equipped item links, last seen, alt link. Kind: `roster.profile` (member, self
only, last-writer-wins, size-capped). Recipes known are published as a compact
id list when the profession window is opened: `roster.recipes`.

The profile card is armory-style (T-026, amended 2026-11-18): a paper doll
with one item button per slot (icon and quality border from the item pack,
tooltip via `C_TooltipInfo.GetItemByID`), base stats, professions with skill
bars, and specializations — the official armory layout inside the client.
Live profiles come from the record log; the item pack supplies names and
icons the client has not loaded.

An optional bridge-pushed snapshot fills offline guildmates: the plugin parses
the public armory page's embedded profile JSON and pushes `roster.snapshot`
through the inbox. A snapshot names its subject, carries the armory's
last-updated timestamp, is applied only on an officer's load, and is
display-only: it never overrides a live `roster.profile` and never feeds a
privileged effect (§6). Tab: searchable roster, armory-style profile card,
"who can craft X".

### 8.7 Chronicle
A timeline of milestones: level-ups, first mount, first epic, profession
milestones, first boss kills, guild anniversaries. Kinds: `chron.entry`
(member, self only). Private by default per character, shared by a toggle.
Tab: personal and guild timelines.

### 8.8 RP quests
Guild-made quests with a letter for a hand-in. This section replaces the
five-type quest list (help-run, donation, craft, custom, bounty). Rewards are
Marks from a stake or from the weekly pool, an optional item reward, and an
optional gold IOU. The addon never sends the gold or the items.

A quest: title (at most 80 characters), flavor (at most 500), one to four
objectives, a slot count, an optional expiry as server time, Marks per slot,
an optional item reward (item id and count per slot), and an optional gold
IOU in copper plus a note. The gold number is display only. It never enters
the Marks reducer.

Objective kinds, closed: `kill` (creature id and a stored name), `collect`
(item id), `mailin` (item id, count, and the giver as recipient), `turnin`
(a Blizzard quest id), `custom` (text, no detector).

The picker (T-064, amended 2026-11-18): objectives are chosen through the item
browser (§8.9) and the pack's creature and quest indexes, not typed ids. A
kill objective picks its creature by zone and area — the pack's creature
index, with zone and spawn data from the optional QuestieDB runtime read
(T-075) when present. A collect or mailin objective picks its item by name
with the browser's filters. A turnin objective picks its quest by name from
the pack's quest index. Typed ids remain accepted and are validated the same
way. A creature subject is the current target, dropped if the GUID is secret.

Stake. A member post locks `stake × slots` up front and cannot exceed the
author's balance. Each accepted `rp.resolve` transfers that slot's stake to
the completer. `rp.cancel` (author or officer) and `rp.expire` refund unfilled
slots to the poster. `rp.expire` is authored once by the poster's client when
server time passes expiry; a duplicate is a no-op. The refund is a record,
not each client noticing the clock on its own.

Pool. An officer post does not touch the officer's balance. `rp.pool` (guild
master) sets `rpPoolWeekly`. The default is 0, which refuses every pool post.
A post whose per-slot grant times the slot count exceeds the week's remaining
pool is refused. An accepted resolve of a pool quest grants Marks. That is
inflationary, which is why the cap exists and why the default is off. The
week's grants are a sum over resolve records, so every client agrees.

Lifecycle: posted, accepted (one live accept per character per quest),
submitted, resolved — or cancelled. The quest's author resolves submissions
on that quest. An officer may resolve or void any. Nobody resolves their own
submission.

Progress is counted on the completer's client and replicated only on
`rp.submit`. A per-kill tick is not a record. Kill progress uses `PARTY_KILL`
or `UNIT_DIED` only when the GUID is not secret and the creature id matches:
where T-065's live result shows the GUID readable, a matching death increments
progress with no user input; a secret GUID leaves the objective on attestation
and says so. The combat log is never registered (§2.2). Collect progress
tallies the completer's own `CHAT_MSG_LOOT` lines; the number on the slip is
`C_Item.GetItemCount` at submit. The addon does not take the items. Turn-in
progress is `QUEST_TURNED_IN`. Custom progress is an assertion the giver
approves.

Mail-in progress is credited on the giver's client from passive inbox reads:
while the giver's mailbox is open, `GetInboxHeaderInfo` and `GetInboxItem`
(index: present, unrestricted) match sender, item and count against open
`mailin` objectives and write one `rp.credit` per matched mail, deduped by
the mail's index and timestamp. Reading is passive: nothing is taken from the
mailbox and no send is executed (§2.8). If the live client refuses these
reads, the objective falls back to attestation and says so. The completer
still mails the items through Blizzard's own mail UI.

Pay. Marks move when at least half of the guildmates named on the submit have
a matching submit or an existing Tracker claim for the same objective. A solo
submit, or a secret detector, waits in the giver's inbox. A `mailin` objective
is the exception: the giver's own `rp.credit` is its witness — the items are
physically in the giver's mailbox — so the half-group rule does not apply to
it. Gold never auto-clears. `rp.paid_gold` (giver) and `rp.got_gold`
(completer) are visible self-reports. A mismatch stays open. Neither changes
a balance.

Item rewards. An item reward is a ledger promise, not a send: the giver
fulfills it by real mail. At the mailbox the addon shows a read-only mail
slip — recipient, item, count, one row per unresolved slot — and the player
sends. `rp.paid_item` (giver) and `rp.got_item` (completer) are visible
self-reports; neither changes a Marks balance. A click-fill assistant (one
player click prepares one mail through the mail-frame APIs; the player presses
Blizzard's Send) ships only after T-074's live probe and policy ruling say it
is clean; until then the slip is the only send path, and addon code never
calls `SendMail` (§2.5).

The completer's send screen is a letter: To is the giver, subject is the
quest title, body is the progress plus an optional note, attachments are item
links and counts. Send writes `rp.submit`. It does not open the mailbox and
does not call `SendMail`. A read-only slip may be shown for the player to
type into real mail. For collect and custom objectives that mail is not read
back and is not proof; a `mailin` objective is the exception — the giver's
passive inbox read is its witness.

Cap: 20 open quests per author. Kinds: `rp.post` (member if staking, officer
if pool), `rp.cancel`, `rp.expire`, `rp.accept` (member, self only),
`rp.submit` (member, self only), `rp.resolve` (quest author or officer, never
the submitter), `rp.credit` (quest author only, names the completer),
`rp.paid_gold`, `rp.got_gold`, `rp.paid_item`, `rp.got_item`, `rp.pool`
(guild master). Tab: open quests, the objective pickers, the letter, the
giver's inbox, and the mail slip at the mailbox.

Headless: a stake over balance is rejected; cancel refunds unfilled slots; a
self-resolve is rejected; a pool post is refused at cap 0 and when it would
exceed the remaining cap; a pool resolve does not change the officer's
balance; gold records do not change any Marks balance; item-reward records do
not change any Marks balance; a kill tick does not author a record; a readable
matching death increments a kill objective and a secret one does not; a fake
inbox read credits a mailin objective once and a duplicate mail credits
nothing; no code path calls SendMail.

### 8.9 Wishlist
A character's gear plan, and the guild's view of who wants the same item.
Not a loot system: no roll, no bid, no assignment, and no Marks spent to
reserve a drop.

Many wishes per character, cap 40. The unique key is the item id, not the
slot — three weapons is legal. Each wish carries an item id, an optional slot
filled once `C_Item` resolves the item, a priority (`BIS`, `upgrade`, `alt`,
`transmog`, `bank`), a short note, the author's class copied onto the record
so the guild view does not wait on Roster, and a source tag when it came from
the journal (instance id, encounter id). An id the client cannot resolve yet
is stored and shown pending. Kinds: `wish.upsert` and `wish.clear` (member,
self only, last-writer-wins per item id).

The picker, in this order (amended 2026-11-18, T-068):

- The installed item pack is the source. `ItemData.search` runs over the
  pack's name index (§3, T-071); the Browser tab (§9) shows icon rows with
  quality borders and `C_TooltipInfo.GetItemByID` tooltips. Filters: slot,
  quality, armor subclass, required-level range, item-level range,
  profession/recipe; source filters (zone, drops-from, vendor, quest reward)
  come from the optional QuestieDB runtime read (T-075) and hide when it is
  absent. The pack is a dictionary, not guild state: it never enters Sync.
- The Encounter Journal is the fallback when no pack is installed, and stays
  available as a source toggle: search uses `EJ_SetSearch` and
  `EJ_GetSearchResult`; browse is tier, instance, encounter, loot via
  `EJ_SelectTier`, `EJ_SelectInstance`, `EJ_SelectEncounter`, and
  `C_EncounterJournal.GetLootInfoByIndex`. The default browse is the current
  endgame tier; a toggle shows the rest. An empty journal is a recorded
  result (T-066), not a silent pass; the tab says the journal returned
  nothing, and the pack or a pasted id still works.
- A row stays "loading" until `C_Item.GetItemInfoInstant` returns a name. A
  blank name is not success.
- Shift-click of an item link accepts any item the client can parse.
- An id field calls `C_Item.DoesItemExistByID` and
  `C_Item.RequestLoadItemDataByID`. An id that does not exist is refused
  with a reason.

The guild view groups members by item. Filters: instance, slot, priority,
name. A conflict chip shows when two or more characters want the same item
at `BIS`. If `CHAT_MSG_LOOT` says the player received an item on their own
list, that wish is marked looted. That is chat text, not the combat log.

Tab: my list, and the guild conflicts. Headless: the cap holds; a second
upsert of the same id replaces; clear removes one; a wish naming another
character is rejected; two `BIS` wishes on one id are flagged; an unresolved
id is kept pending; an empty journal still accepts a pasted id and says the
journal returned nothing; a pack search returns matches without OnUpdate; a
missing pack falls back to the journal and says so.

### 8.10 Plans
Personal improvement plans that replace parse-chasing. Kinds: `plan.set`
(member self, or officer for a member), `plan.checkin`. Goals are self-reported
or measured from Guildhall's own non-combat data: attendance, events joined,
orders crafted, quests done. Never combat performance.

### 8.11 Availability
A weekly grid of when each member plays, with roles and interests. Kind:
`avail.set` (member, self only). Tab: "who is on" for a chosen slot, filterable
by role and activity.

### 8.12 PvP
Guild leaderboard from honourable-kill deltas and battleground results that
Tracker already records. No new kinds beyond a weekly `pvp.snapshot`.

### 8.13 Tabard
Design proposals and a vote. Kinds: `tabard.propose`, `tabard.vote` (member, one
live vote each). Rendering uses the game's emblem textures when the probe shows
them reachable; otherwise proposals are described and colour-swatched.

## 9. Interface

One movable window (about 900×560), closed with Escape, opened by `/gh` and the
addon compartment button. A left tab rail; each tab's frames are built the first
time it is shown. Lists use the client's scroll box. All colours, fonts and
textures come from `UI/Theme.lua`; a theme is one table. The theme is
Classic, built on the stock frame templates (the owner's choice, 2026-11-11).
A status line shows guildmates in sync, queued sends, bridge state, and the
item pack's version — with a staleness note when the pack's client build
differs from the running client (T-071). The Browser tab (T-073) is the item
search surface: a search box, a filter row, and paged icon rows; the Roster
profile card is armory-style (§8.6).

## 10. Bridge

Guildhall follows the bridge contract in SPEC-PLUGIN §7.

- Outbox: new board posts, events, sign-up summaries, order requests and Marks
  milestones are written as text ready for Discord.
- Inbox: commands (`post`, `event`, `grant`, `approve`) become records authored
  by the character that loads them, tagged with their Discord origin. Officer
  kinds need that character to be an officer; otherwise the command is listed
  as refused in the next outbox.

## 11. Performance budget

- No `OnUpdate`. Timers only while a queue is non-empty.
- At most 1 addon message per second sustained.
- Derived state is cached and updated incrementally; a full re-reduce happens
  only at load and after compaction.
- Frames are created lazily and reused.
- SavedVariables are bounded by retention and checkpoints.
- Pack indexes load in bounded chunks on first browser use, never at login;
  search and filters run over cached arrays, never per-frame. Pack bytes never
  enter Sync or SavedVariables.

## 12. Tests

- Codec: round-trip property tests; malformed input is rejected without error.
- Log and reducers: shuffled application yields one state hash.
- Sync: 5 simulated clients converge under 30% loss, reordering, duplication
  and a late joiner, with no message over 255 bytes and nothing sent while
  restricted.
- Trust: forged and out-of-role records never reach the ledger or settings.
- Marks: attestation thresholds, caps, refunds, checkpoint equivalence.
- Every module: its kinds, its reducer, its tab model, loaded headless.
- ItemData: chunked load, version stamp, staleness line, missing-pack fallback;
  no pack byte enters Sync. Browser: search and filters without OnUpdate.
- The whole addon: `wow_check` verdict `pass`.
- In game: `docs/INGAME-CHECKLIST.md`.
