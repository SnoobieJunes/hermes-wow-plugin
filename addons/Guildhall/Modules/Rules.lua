-- Participation rules for Guildhall (created 2026-11-17).
-- Purpose: officers name what play pays. A fired rule authors the existing
-- marks.claim. It does not open a second payout path (SPEC-GUILDHALL §8.4).
-- Invariants: defaults exist and are disabled until an officer enables them.
-- A kill whose GUID is secret is dropped. There is no combat-log trigger.
-- This file creates no frames.

local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end

ns.Rules = ns.Rules or {}

if type(ns.Trust) == "table" and type(ns.Trust.add_kind) == "function" then
    ns.Trust.add_kind("rule.set", { min = "officer", privileged = true })
    ns.Trust.add_kind("rule.clear", { min = "officer", privileged = true })
end

-- [2026-11-17 T-063] The §7 rows plus the two quest defaults. Present, off.
local DEFAULTS = {
    { id = "dungeon", name = "Dungeon boss", trigger = "encounter", pay = 5 },
    { id = "raid", name = "Raid boss", trigger = "encounter", pay = 10 },
    { id = "bg", name = "Battleground", trigger = "bg", pay = 5 },
    { id = "hk", name = "Honourable kills", trigger = "hk", pay = 1 },
    { id = "attend", name = "Event attendance", trigger = "event", pay = 10 },
    { id = "quest_crew", name = "Questing crew", trigger = "quest_turnin", min_guild = 3, pay = 1 },
    { id = "quest_majority", name = "Majority", trigger = "quest_turnin", majority = true, pay = 1 },
}

local function self_name()
    local ok, name, realm = pcall(UnitName, "player")
    if not ok or type(name) ~= "string" then
        return ""
    end
    local secret_ok, secret = pcall(issecretvalue, name)
    if secret_ok and secret then
        return ""
    end
    if type(realm) ~= "string" or realm == "" then
        realm = ""
        local realm_ok, realm_name = pcall(GetRealmName)
        if realm_ok and type(realm_name) == "string" then
            local realm_secret_ok, realm_secret = pcall(issecretvalue, realm_name)
            if not (realm_secret_ok and realm_secret) then
                realm = realm_name
            end
        end
    end
    if realm ~= "" and not name:find("-", 1, true) then
        return name .. "-" .. realm
    end
    return name
end

local function now()
    if type(ns.Clock) == "table" and type(ns.Clock.now) == "function" then
        return ns.Clock.now()
    end
    return 0
end

local function author(kind, payload)
    local self = self_name()
    local record = {
        a = self,
        s = (ns.Log.heads(ns.Sync.log)[self] or 0) + 1,
        t = now(),
        k = kind,
        p = payload,
        v = 1,
    }
    ns.Sync.author(record)
    return record
end

local function is_officer(who)
    if type(ns.Trust) ~= "table" or type(ns.Trust.role) ~= "function" then
        return false
    end
    local role = ns.Trust.role(who)
    return role == "officer" or role == "gm"
end

local function default_by_id(id)
    for i = 1, #DEFAULTS do
        if DEFAULTS[i].id == id then
            return DEFAULTS[i]
        end
    end
    return nil
end

local function fold()
    local rules = {}
    for i = 1, #DEFAULTS do
        local row = DEFAULTS[i]
        rules[row.id] = {
            id = row.id,
            name = row.name,
            trigger = row.trigger,
            min_guild = row.min_guild or 0,
            majority = row.majority == true,
            pay = row.pay,
            enabled = false,
        }
    end
    local records = ns.Log.list(ns.Sync.log)
    for i = 1, #records do
        local record = records[i]
        local payload = record.p
        if type(payload) == "table" and type(payload.id) == "string" then
            if record.k == "rule.clear" then
                rules[payload.id] = nil
            elseif record.k == "rule.set" then
                rules[payload.id] = {
                    id = payload.id,
                    name = payload.name or payload.id,
                    trigger = payload.trigger,
                    subject = payload.subject or 0,
                    min_guild = payload.min_guild or 0,
                    majority = payload.majority == true,
                    pay = payload.pay or 1,
                    enabled = payload.enabled == true,
                }
            end
        end
    end
    return rules
end

function ns.Rules.list()
    local rules = fold()
    local rows = {}
    for _, row in pairs(rules) do
        rows[#rows + 1] = row
    end
    table.sort(rows, function(left, right)
        return left.id < right.id
    end)
    return rows
end

function ns.Rules.allows(id)
    local row = fold()[id]
    return type(row) == "table" and row.enabled == true
end

function ns.Rules.enable(id)
    local self = self_name()
    if not is_officer(self) then
        return nil, "not-allowed"
    end
    local base = default_by_id(id) or fold()[id]
    if base == nil then
        return nil, "missing"
    end
    author("rule.set", {
        id = id,
        name = base.name,
        trigger = base.trigger,
        min_guild = base.min_guild or 0,
        majority = base.majority == true,
        pay = base.pay or 1,
        enabled = true,
    })
    return true
end

-- [2026-11-18 T-067] The rules tab toggles a row. Same officer gate as enable.
function ns.Rules.disable(id)
    local self = self_name()
    if not is_officer(self) then
        return nil, "not-allowed"
    end
    local base = fold()[id]
    if base == nil then
        return nil, "missing"
    end
    author("rule.set", {
        id = id,
        name = base.name,
        trigger = base.trigger,
        min_guild = base.min_guild or 0,
        majority = base.majority == true,
        pay = base.pay or 1,
        enabled = false,
    })
    return true
end

function ns.Rules.set(spec)
    local self = self_name()
    if not is_officer(self) then
        return nil, "not-allowed"
    end
    if type(spec) ~= "table" or type(spec.id) ~= "string" or spec.id == "" then
        return nil, "bad-rule"
    end
    author("rule.set", {
        id = spec.id,
        name = spec.name or spec.id,
        trigger = spec.trigger or "button",
        subject = spec.subject or 0,
        min_guild = spec.min_guild or 0,
        majority = spec.majority == true,
        pay = spec.pay or 1,
        enabled = spec.enabled ~= false,
    })
    return true
end

-- [2026-11-17 T-063] Majority is guildmates >= ceil(party / 2). The
-- comparison is this file's own integers from Tracker.snapshot, never a
-- unit API result used as an operand beyond the tally Tracker already owns.
local function group_ok(rule, guild_count, total)
    if rule.min_guild > 0 and guild_count < rule.min_guild then
        return false
    end
    if rule.majority and guild_count * 2 < total then
        return false
    end
    if rule.min_guild == 0 and not rule.majority then
        return guild_count >= 1
    end
    return true
end

local function claim_rule(rule, tag, mates)
    if type(ns.Marks) ~= "table" or type(ns.Marks.claim) ~= "function" then
        return nil
    end
    local key = "rule:" .. rule.id .. ":" .. tag
    return ns.Marks.claim(key, rule.pay, mates)
end

local function on_turnin(quest_id)
    if type(ns.Tracker) ~= "table" or type(ns.Tracker.snapshot) ~= "function" then
        return
    end
    local mates, total, guild_count = ns.Tracker.snapshot()
    local rules = fold()
    for _, rule in pairs(rules) do
        if rule.enabled and rule.trigger == "quest_turnin" and group_ok(rule, guild_count, total) then
            claim_rule(rule, "quest:" .. tostring(quest_id), mates)
        end
    end
end

-- [2026-11-17 T-063] A secret GUID is dropped. Kill rules stay unable to
-- count a creature the client will not name.
function ns.Rules.note_kill(guid)
    if guid == nil then
        return nil
    end
    local secret_ok, secret = pcall(issecretvalue, guid)
    if secret_ok and secret then
        return nil
    end
    return false
end

if type(ns.Dispatch) == "table" and type(ns.Dispatch.Register) == "function" then
    if ns.Dispatch:Register("QUEST_TURNED_IN") then
        ns.Dispatch:On("QUEST_TURNED_IN", on_turnin)
    end
    if ns.Dispatch:Register("PARTY_KILL") then
        ns.Dispatch:On("PARTY_KILL", function(guid)
            ns.Rules.note_kill(guid)
        end)
    end
end

return ns.Rules
