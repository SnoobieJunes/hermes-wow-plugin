# INGAME-CHECKLIST.md — live-client acceptance

Dated 2026-11-11. Normative. Only a run in the real WoW: Forever client fills a
`Result:` line. A headless pass is never recorded here.

Format of a result: `Result: PASS | FAIL | NOT RUN — <date> <build> — <what was seen>`.

## A. Probe (required; about 3 minutes)

1. Install ForgeProbe (`wow_install`), start the client, enable it on the
   character screen, log in on a guilded character.
   Result: PASS — 2026-11-11 1.60.1.70888 — ForgeProbe and Guildhall installed, enabled and ticked on a guilded character; neither flagged out of date (owner addon-list screenshot)
2. Type `/forge probe`, wait for "probe complete", then `/reload`.
   Result: PASS — 2026-11-11 1.60.1.70888 — manual `/forge probe` completed (token probe:1794431227:2) and the probe table returned via wow_errors after /reload; the probe also auto-ran at login — that auto-run is removed as of T-052
3. `wow_errors` returns the probe table: build `1.60.1`, Interface `16001`.
   Result: PASS — 2026-11-11 1.60.1.70888 — build version 1.60.1, build 70888, date Nov 9 2026, Interface 16001
4. Recorded by the probe — event validity and registration for
   `ENCOUNTER_END`, `BOSS_KILL`, `PLAYER_PVP_KILLS_CHANGED`, `PARTY_KILL`,
   `UNIT_DIED`, `PVP_MATCH_COMPLETE`, `GROUP_ROSTER_UPDATE`.
   Result: PASS — 2026-11-11 1.60.1.70888 — all 11 probed events valid (incl. COMBAT_LOG_EVENT_UNFILTERED); registration recorded true pre-T-052, BUT one attempt per run was blocked (ADDON_ACTION_FORBIDDEN; count 8 over the day's runs — corrected 13:40, the first reading said 4 per run); the T-052 retest names it exactly: COMBAT_LOG_EVENT_UNFILTERED valid=true registered=false, the other 10 register fine; T-058 stops attempting it
5. Recorded by the probe — guild addon-message echo and its result enum.
   Result: PASS — 2026-11-11 1.60.1.70888 — guild echo sent=true, send_result=0, echo_received=true; sender arrived as "Friar Baggins" (space, no -Realm suffix) — identity-format risk filed as T-054

## B. Guildhall loads (required)

6. Guildhall is listed in AddOns, not flagged out of date, and loads with no
   Lua error (`wow_errors` shows none for it).
   Result: PASS — 2026-11-11 1.60.1.70888 — listed, not out of date; wow_errors shows no Guildhall Lua errors (the only entries are ForgeProbe's own ADDON_ACTION_FORBIDDEN records)
7. `/gh` opens the window; every tab opens without an error.
   Result: PASS — 2026-11-19 1.60.1.70959 — /gh opens the window with the left tab rail; all five tabs render (owner screenshots: Wishlist controls, Rules "What pays Marks"); the id path resolves Thunderfury (19019); the flushed error ring holds no Guildhall errors. T-053/T-067 fixes confirmed live
8. A board post survives `/reload`.
   Result: NOT RUN — 2026-11-19 — owner pinned board work; a post cannot survive /reload until T-050 persists the log (proven live: a wishlist record was lost on the 20:21 reload)

## C. Sync (required for the demo)

9. A second guildmate with Guildhall sees a board post within 10 seconds.
   Result: NOT RUN — 2026-11-19 — needs a second guildmate running Guildhall; the release zip (T-076) is the distribution path
10. A guildmate who logs in afterwards receives it.
    Result: NOT RUN — 2026-11-19 — same prerequisite as line 9

## D. Discord bridge (required for the demo)

11. A board post made in game appears in the Discord channel after `/reload`.
    Result: NOT RUN — 2026-11-19 — needs the guild Discord webhook ($GUILDHALL_DISCORD_WEBHOOK, owner-held); T-059 owns the round trip
12. A post pushed from Discord appears on the board after `/reload`.
    Result: NOT RUN — 2026-11-19 — same prerequisite as line 11

## E. Tracker (optional; needs play time)

13. A dungeon run with a guildmate produces a Marks claim after leaving the
    instance.
    Result: NOT RUN
14. A battleground produces a claim.
    Result: NOT RUN
15. Nothing is sent and no error is raised during combat or inside an instance.
    Result: PASS — 2026-11-19 1.60.1.70959 — after a kill session, /forge probe and /reload, the ring holds only the two pre-existing 2026-11-11 entries: no Guildhall errors, no ADDON_ACTION_FORBIDDEN on 70959; status "sync 0 queue 0 bridge idle"; fresh probe token probe:1795148502:1 (build 70959, all 11 events valid, CLEU registered=false as designed)

## F. Wishlist and journal (T-066, T-062 retest; added 2026-11-19)

16. Journal search returns loot for Blackmaw Hold, Shaper's Terrace, or the
    2026-12-09 raids.
    Result: FAIL — 2026-11-19 1.60.1.70959 — journal search "Shaper" timed out (EJ_IsSearchFinished never true within the 3 s poll; owner screenshot). Blackmaw and the raid names were not tried this session. The search path does not complete on this build, so the item pack (T-070/T-073) is the search source and the journal stays a labeled fallback.
17. The id path and shift-click accept items outside the journal.
    Result: PASS (id path) — 2026-11-19 1.60.1.70959 — pasted id 19019 resolved to "Thunderfury, Blessed Blade of the Windseeker" and displayed as an upgrade wish (owner screenshot). Shift-click: NOT RUN this session — one live test still owed.
18. Wishes survive `/reload`.
    Result: PASS — 2026-11-19 1.60.1.70959 — retest after T-050: the owner re-added Thunderfury (19019), /reload, and the wish remained (owner report "Still there"); wow_savedvars confirms GuildhallDB.log.count=1 with the wish.upsert record (item 19019, pending=false, class PALADIN) persisted on disk. The 20:21 wipe (T-050 gap) is closed.

## G. Kill-GUID readability (T-065; added 2026-11-19)

19. Open-world PARTY_KILL / UNIT_DIED GUIDs arrive non-secret.
    Result: PASS — 2026-11-19 1.60.1.70959 — /forge killwatch recorded a Desolace kill (t=1795156292): PARTY_KILL and UNIT_DIED both secret=false with the readable GUID "Creature-0-6824-1-2-4632-48F29CE2DE" (creature id 4632 extractable); both events registered=true; no ADDON_ACTION_FORBIDDEN; restrictions inactive. Kill auto-count (SPEC-GUILDHALL §8.8) can run natively in the open world with no user input.
20. Instance PARTY_KILL / UNIT_DIED GUIDs arrive non-secret.
    Result: NOT RUN — 2026-11-19 — the owner deferred the instance run to a later session. Kill auto-count inside instances stays off until this line carries a dated result; the open-world PASS does not extend to instances.
