-- ForgeProbe: capability probe and Lua error catcher for wow-addon-forge (created 2026-11-11).
-- Purpose: record live client build/event/API/restriction/addon-message facts and capture Lua
-- errors plus ADDON_ACTION_FORBIDDEN / ADDON_ACTION_BLOCKED into a bounded 200-entry SavedVariables
-- ring so Hermes can inspect real WoW: Forever behaviour through `wow_errors`.
-- Invariants owned by this file:
-- - `ForgeProbeDB.errors` never exceeds 200 entries; repeated `(addon, message)` pairs increment
--   `count` and refresh `time` instead of flooding the ring.
-- - Every capability probe step is guarded with `pcall` and `C_EventUtils.IsEventValid`, so an
--   absent or restricted API/event is recorded as data rather than raising a secondary Lua error.
-- - Slash command `/forge` (empty arg, `probe`, `status`, `clear`, `killwatch`) is safe during `wow_check`.

local ADDON_NAME, ns = ...

local MAX_ERRORS = 200
local ECHO_PREFIX = "FORGEPROBE"

-- [2026-11-11 T-009] Events listed in docs/INGAME-CHECKLIST.md section A and docs/PLAN.md §3.
local PROBED_EVENTS = {
    "ENCOUNTER_END",
    "BOSS_KILL",
    "PLAYER_PVP_KILLS_CHANGED",
    "PARTY_KILL",
    "UNIT_DIED",
    "PVP_MATCH_COMPLETE",
    "GROUP_ROSTER_UPDATE",
    "NEW_MOUNT_ADDED",
    "ADDON_RESTRICTION_STATE_CHANGED",
    "CHAT_MSG_ADDON",
    "COMBAT_LOG_EVENT_UNFILTERED",
}

-- [2026-11-11 T-009] Core C API namespaces and globals Guildhall and scaffolded addons rely on.
local PROBED_APIS = {
    "C_ChatInfo.SendAddonMessage",
    "C_ChatInfo.RegisterAddonMessagePrefix",
    "C_RestrictedActions.IsAddOnRestrictionActive",
    "C_RestrictedActions.GetAddOnRestrictionState",
    "C_EventUtils.IsEventValid",
    "issecretvalue",
    "UnitIsInMyGuild",
    "GetGuildRosterInfo",
    "GetPVPLifetimeStats",
    "C_Calendar",
    "C_TradeSkillUI",
    "C_Item.GetItemInfo",
    "C_UI.Reload",
}

local RESTRICTION_NAMES = {
    { key = "Combat", fallback = 0 },
    { key = "Encounter", fallback = 1 },
    { key = "ChallengeMode", fallback = 2 },
    { key = "PvPMatch", fallback = 3 },
    { key = "Map", fallback = 4 },
    { key = "Chat", fallback = 5 },
}

ns.name = ADDON_NAME
ns.echoSeq = 0
ns.pendingEchoToken = nil

local function chatPrint(text)
    if DEFAULT_CHAT_FRAME and DEFAULT_CHAT_FRAME.AddMessage then
        DEFAULT_CHAT_FRAME:AddMessage(text)
    end
end

local function ensureDB()
    if type(ForgeProbeDB) ~= "table" then
        ForgeProbeDB = {}
    end
    if type(ForgeProbeDB.errors) ~= "table" then
        ForgeProbeDB.errors = {}
    end
    if type(ForgeProbeDB.probe) ~= "table" then
        ForgeProbeDB.probe = {}
    end
    return ForgeProbeDB
end

-- Extract the originating addon folder name from a WoW or headless chunk path.
-- Why: both `Interface/AddOns/Foo/Bar.lua:10:` (live client) and `Foo/Bar.lua:10:` (headless VM)
-- appear in error messages and tracebacks; skipping ForgeProbe's own wrapper lines attributes the
-- error to the addon that actually raised it.
local function inferAddon(message, stack)
    local combined = tostring(message or "") .. "\n" .. tostring(stack or "")
    local fallback = nil
    for line in string.gmatch(combined, "[^\r\n]+") do
        local live = string.match(line, "[Aa]dd[Oo]ns[/\\]([^/\\:%s]+)[/\\]")
        local candidate = live or string.match(line, "([A-Za-z0-9_!%-]+)/[^:\r\n]+:%d+:")
        if candidate then
            if candidate ~= ADDON_NAME then
                return candidate
            end
            fallback = fallback or candidate
        end
    end
    return fallback or "unknown"
end

-- Record one error or blocked-action event into the bounded 200-entry ring.
local function recordError(rawText, explicitStack, explicitAddon)
    local db = ensureDB()
    local ring = db.errors
    local full = tostring(rawText or "unknown error")
    local firstNl = string.find(full, "\n", 1, true)
    local message = full
    local stack = tostring(explicitStack or "")
    if firstNl then
        message = string.sub(full, 1, firstNl - 1)
        if stack == "" then
            stack = string.sub(full, firstNl + 1)
        end
    end
    if stack == "" and type(debugstack) == "function" then
        local ok, trace = pcall(debugstack, 3)
        if ok and type(trace) == "string" then
            stack = trace
        end
    end
    local addon = explicitAddon or inferAddon(message, stack)
    local now = GetServerTime()

    for i = #ring, 1, -1 do
        local existing = ring[i]
        if type(existing) == "table"
            and existing.message == message
            and existing.addon == addon then
            existing.count = (tonumber(existing.count) or 1) + 1
            existing.time = now
            if stack ~= "" then
                existing.stack = stack
            end
            table.remove(ring, i)
            ring[#ring + 1] = existing
            return
        end
    end

    ring[#ring + 1] = {
        message = message,
        stack = stack,
        addon = addon,
        count = 1,
        time = now,
    }
    while #ring > MAX_ERRORS do
        table.remove(ring, 1)
    end
end

-- [2026-11-11 T-009] Install the global Lua error hook at file load time so load-time errors in
-- addons listed after ForgeProbe are captured before ADDON_LOADED or PLAYER_LOGIN even fires.
local previousHandler = geterrorhandler()
local inErrorHook = false
seterrorhandler(function(err)
    if not inErrorHook then
        inErrorHook = true
        pcall(recordError, err, nil, nil)
        inErrorHook = false
    end
    if type(previousHandler) == "function" then
        pcall(previousHandler, err)
    end
end)

-- Check whether a dotted (`C_ChatInfo.SendAddonMessage`) or bare (`issecretvalue`) API exists.
-- Guarded with `pcall` so strict `__index` metatables in the headless runtime never raise out.
local function checkApiPresent(apiName)
    local nsName, member = string.match(apiName, "^([^%.]+)%.(.+)$")
    if nsName then
        local ok, exists = pcall(function()
            local tbl = rawget(_G, nsName) or _G[nsName]
            if type(tbl) ~= "table" then
                return false
            end
            local val = tbl[member]
            return val ~= nil
        end)
        return ok and exists == true
    end
    local ok, exists = pcall(function()
        local val = rawget(_G, apiName)
        if val ~= nil then
            return true
        end
        return _G[apiName] ~= nil
    end)
    return ok and exists == true
end

local probeScratchFrame = CreateFrame("Frame")

-- Run the full capability probe and store plain data into `ForgeProbeDB.probe`.
function ns:RunProbe(announce)
    local db = ensureDB()
    local version, buildNum, buildDate, interfaceNum = GetBuildInfo()

    local eventsReport = {}
    for _, evName in ipairs(PROBED_EVENTS) do
        local validOk, isValid = pcall(C_EventUtils.IsEventValid, evName)
        local valid = validOk and isValid == true
        local registered = false
        -- [2026-11-11 T-058] Never attempt to register an event the live
        -- client has proven protected: the attempt itself fires
        -- ADDON_ACTION_FORBIDDEN and the modal. The discovery is already
        -- captured (T-035/T-052 retest: COMBAT_LOG_EVENT_UNFILTERED is the
        -- ONLY blocked one of the 11 — the earlier "4" was one block per
        -- run across four runs, corrected here); recording registered=false
        -- without attempting keeps the evidence and drops the dialog.
        local known_blocked = evName == "COMBAT_LOG_EVENT_UNFILTERED"
        if valid and not known_blocked then
            -- [2026-11-11 T-052] `registered` is the client's own
            -- IsEventRegistered answer after the attempt, never the pcall's
            -- success flag (a blocked registration still lets pcall report
            -- success, which is how the pre-T-052 table lied).
            pcall(probeScratchFrame.RegisterEvent, probeScratchFrame, evName)
            local chkOk, isRegistered = pcall(
                probeScratchFrame.IsEventRegistered, probeScratchFrame, evName
            )
            registered = chkOk and isRegistered == true
        end
        eventsReport[evName] = {
            valid = valid,
            registered = registered,
        }
    end

    local apisReport = {}
    for _, apiName in ipairs(PROBED_APIS) do
        apisReport[apiName] = checkApiPresent(apiName)
    end

    local restrictionsReport = {}
    local enumTbl = rawget(_G, "Enum")
    local restrictionEnum = type(enumTbl) == "table" and rawget(enumTbl, "AddOnRestrictionType") or nil
    for _, item in ipairs(RESTRICTION_NAMES) do
        local regimeId = item.fallback
        if type(restrictionEnum) == "table" and type(restrictionEnum[item.key]) == "number" then
            regimeId = restrictionEnum[item.key]
        end
        local okActive, active = pcall(C_RestrictedActions.IsAddOnRestrictionActive, regimeId)
        local okState, state = pcall(C_RestrictedActions.GetAddOnRestrictionState, regimeId)
        restrictionsReport[item.key] = {
            active = okActive and active == true,
            state = okState and tonumber(state) or 0,
        }
    end

    C_ChatInfo.RegisterAddonMessagePrefix(ECHO_PREFIX)
    ns.echoSeq = ns.echoSeq + 1
    local token = "probe:" .. tostring(GetServerTime()) .. ":" .. tostring(ns.echoSeq)
    local echoReport = {
        prefix = ECHO_PREFIX,
        token = token,
        sent = false,
        send_result = nil,
        echo_received = false,
        echo_sender = nil,
        skipped_reason = nil,
    }
    -- [2026-11-19 T-065] A probe run must not wipe an active killwatch ring.
    local previousKillwatch = db.probe and db.probe.killwatch or nil
    db.probe = {
        probed_at = GetServerTime(),
        killwatch = previousKillwatch,
        build = {
            version = tostring(version or ""),
            build = tostring(buildNum or ""),
            date = tostring(buildDate or ""),
            interface = tonumber(interfaceNum) or 0,
        },
        events = eventsReport,
        apis = apisReport,
        restrictions = restrictionsReport,
        echo = echoReport,
    }

    local anyRestrictedOk, anyRestricted = pcall(C_RestrictedActions.IsAddOnRestrictionActive)
    if not IsInGuild() then
        echoReport.skipped_reason = "not-in-guild"
    elseif anyRestrictedOk and anyRestricted then
        echoReport.skipped_reason = "restricted"
    else
        ns.pendingEchoToken = token
        local sendOk, result = pcall(
            C_ChatInfo.SendAddonMessage, ECHO_PREFIX, token, "GUILD"
        )
        echoReport.sent = sendOk
        echoReport.send_result = sendOk and tonumber(result) or -1
    end

    if announce then
        chatPrint("ForgeProbe: probe complete")
    end
    return db.probe
end

-- [2026-11-19 T-065] Kill-GUID watch: records whether PARTY_KILL / UNIT_DIED
-- GUIDs arrive readable or secret, tagged open-world vs instance, so the kill
-- auto-count decision (SPEC-GUILDHALL §8.8, T-064) rests on live data. Never
-- registers COMBAT_LOG_EVENT_UNFILTERED (client-forbidden, T-058). Entries
-- live in ForgeProbeDB.probe.killwatch so wow_errors surfaces them; the ring
-- is bounded, and only readable GUIDs are stored (a secret one stays opaque —
-- no arithmetic, no concatenation, SPEC-GUILDHALL §2.2).
local KILLWATCH_MAX = 40
local killFrame = CreateFrame("Frame")

local function killwatchTable()
    local db = ensureDB()
    if type(db.probe) ~= "table" then
        db.probe = {}
    end
    if type(db.probe.killwatch) ~= "table" then
        db.probe.killwatch = { active = false, entries = {} }
    end
    if type(db.probe.killwatch.entries) ~= "table" then
        db.probe.killwatch.entries = {}
    end
    return db.probe.killwatch
end

local function recordKill(eventName, guid)
    local kw = killwatchTable()
    -- [2026-11-19 T-065] Read the globals INSIDE the closure: pcall(GetZoneText)
    -- would evaluate the global before pcall runs, and the headless strict guard
    -- raises on an unknown global (GetZoneText is absent from the minimal index).
    local secretOk, secret = pcall(function() return issecretvalue(guid) end)
    local secretFlag = nil
    if secretOk then
        secretFlag = secret == true
    end
    local zone = ""
    -- [2026-11-19 T-065] rawget: GetZoneText is optional (absent from the
    -- minimal headless index); a bare global read would trip the strict guard
    -- and the static unknown-API check (the T-067 ChatFrameUtil pattern).
    local zoneFn = rawget(_G, "GetZoneText")
    if type(zoneFn) == "function" then
        local zoneOk, zoneText = pcall(zoneFn)
        if zoneOk and type(zoneText) == "string" then
            zone = zoneText
        end
    end
    local instOk, inInstance, instanceType = pcall(function() return IsInInstance() end)
    local _, buildNum = GetBuildInfo()
    local entry = {
        event = eventName,
        secret = secretFlag,
        zone = zone,
        in_instance = instOk and inInstance == true or false,
        instance_type = instOk and tostring(instanceType or "none") or "none",
        t = GetServerTime(),
        build = tostring(buildNum or ""),
    }
    if secretFlag == false then
        entry.guid = tostring(guid)
    end
    kw.entries[#kw.entries + 1] = entry
    while #kw.entries > KILLWATCH_MAX do
        table.remove(kw.entries, 1)
    end
end

killFrame:SetScript("OnEvent", function(_, event, ...)
    if event == "PARTY_KILL" then
        local _, targetGUID = ...
        recordKill("PARTY_KILL", targetGUID)
    elseif event == "UNIT_DIED" then
        local unitGUID = ...
        recordKill("UNIT_DIED", unitGUID)
    end
end)

local function armKillwatch()
    local kw = killwatchTable()
    kw.registered = {}
    for _, evName in ipairs({ "PARTY_KILL", "UNIT_DIED" }) do
        local validOk, valid = pcall(C_EventUtils.IsEventValid, evName)
        local registered = false
        if validOk and valid == true then
            pcall(killFrame.RegisterEvent, killFrame, evName)
            local chkOk, isReg = pcall(killFrame.IsEventRegistered, killFrame, evName)
            registered = chkOk and isReg == true
        end
        kw.registered[evName] = registered
    end
end

function ns:StartKillwatch()
    local kw = killwatchTable()
    kw.active = true
    kw.started = GetServerTime()
    armKillwatch()
    chatPrint("ForgeProbe: killwatch on — kill mobs in the open world and in an instance, then /reload")
end

function ns:StopKillwatch()
    pcall(killFrame.UnregisterEvent, killFrame, "PARTY_KILL")
    pcall(killFrame.UnregisterEvent, killFrame, "UNIT_DIED")
    local kw = killwatchTable()
    kw.active = false
    chatPrint("ForgeProbe: killwatch off — " .. tostring(#kw.entries) .. " kill(s) recorded")
end

local eventFrame = CreateFrame("Frame")
eventFrame:RegisterEvent("ADDON_LOADED")
-- [2026-11-11 T-052] No PLAYER_LOGIN registration: the probe used to auto-run
-- at login, and its protected RegisterEvent attempts (see RunProbe) popped a
-- "blocked from an action only available to the Blizzard UI" modal on every
-- login (live evidence, T-035). The probe now runs only when asked:
-- `/forge probe`.
eventFrame:RegisterEvent("CHAT_MSG_ADDON")
eventFrame:RegisterEvent("ADDON_ACTION_FORBIDDEN")
eventFrame:RegisterEvent("ADDON_ACTION_BLOCKED")

eventFrame:SetScript("OnEvent", function(_, event, ...)
    if event == "ADDON_LOADED" then
        local loadedName = ...
        if loadedName == ADDON_NAME then
            ensureDB()
            C_ChatInfo.RegisterAddonMessagePrefix(ECHO_PREFIX)
            -- [2026-11-19 T-065] A reload rebuilds the VM: re-arm an active
            -- killwatch so a hunt can span reloads without retyping the slash.
            if type(ForgeProbeDB.probe) == "table"
                and type(ForgeProbeDB.probe.killwatch) == "table"
                and ForgeProbeDB.probe.killwatch.active == true then
                armKillwatch()
            end
        end
    elseif event == "CHAT_MSG_ADDON" then
        local prefix, text, _, sender = ...
        if prefix == ECHO_PREFIX and ns.pendingEchoToken and text == ns.pendingEchoToken then
            local db = ensureDB()
            if type(db.probe) == "table" and type(db.probe.echo) == "table" then
                db.probe.echo.echo_received = true
                db.probe.echo.echo_sender = tostring(sender or "")
            end
        end
    elseif event == "ADDON_ACTION_FORBIDDEN" or event == "ADDON_ACTION_BLOCKED" then
        local badAddon, badFunc = ...
        local who = tostring(badAddon or "unknown")
        local fn = tostring(badFunc or "unknown")
        recordError(event .. ": " .. who .. " called " .. fn, "", who)
    end
end)

SLASH_FORGEPROBE1 = "/forge"
SlashCmdList["FORGEPROBE"] = function(msg)
    local arg = string.lower(string.match(tostring(msg or ""), "^%s*(%S*)") or "")
    if arg == "probe" then
        ns:RunProbe(true)
    elseif arg == "killwatch" then
        local kw = killwatchTable()
        if kw.active == true then
            ns:StopKillwatch()
        else
            ns:StartKillwatch()
        end
    elseif arg == "clear" then
        local db = ensureDB()
        wipe(db.errors)
        chatPrint("ForgeProbe: cleared captured errors")
    else
        local db = ensureDB()
        chatPrint("ForgeProbe: " .. tostring(#db.errors) .. " error(s) captured")
    end
end
