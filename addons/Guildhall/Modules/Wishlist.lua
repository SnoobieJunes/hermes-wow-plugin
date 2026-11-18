-- Wishlist for Guildhall (created 2026-11-17).
-- Purpose: a character's gear plan, and the guild view of who wants the same
-- item (SPEC-GUILDHALL §8.9). Not a loot system: no roll, no bid, no assignment.
-- Invariants: mine() and by_item() are pure folds of the replicated log, so two
-- clients holding the same records compute the same wishes. A record whose
-- payload names someone other than its author is ignored. This file creates
-- no frames.

local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end

ns.Wishlist = ns.Wishlist or {}

-- [2026-11-17 T-062] Cap and the closed priority set from SPEC-GUILDHALL §8.9.
-- A 41st distinct item is refused at the API; the fold also keeps at most 40
-- so a forged extra cannot grow the view without bound.
local CAP = 40
local PRIORITIES = {
    BIS = true,
    upgrade = true,
    alt = true,
    transmog = true,
    bank = true,
}
local NOTE_CAP = 80

if type(ns.Trust) == "table" and type(ns.Trust.add_kind) == "function" then
    ns.Trust.add_kind("wish.upsert", { min = "member", privileged = true, self_only = true })
    ns.Trust.add_kind("wish.clear", { min = "member", privileged = true, self_only = true })
end

-- [2026-11-17 T-062] Same guarded UnitName shape as Board: the 1.60.1 index
-- marks it restricted and secret-returning, so a secret name is dropped
-- instead of concatenated into an author key.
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

local function next_seq(self)
    local head = ns.Log.heads(ns.Sync.log)[self] or 0
    return head + 1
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
        s = next_seq(self),
        t = now(),
        k = kind,
        p = payload,
        v = 1,
    }
    ns.Sync.author(record)
    return record
end

-- [2026-11-17 T-062] classFilename is the non-secret token (WARRIOR). The
-- localized className is ConditionalSecret, so it is never stored.
local function self_class()
    local ok, class_name, filename = pcall(UnitClass, "player")
    if not ok or type(filename) ~= "string" or filename == "" then
        return nil
    end
    local secret_ok, secret = pcall(issecretvalue, filename)
    if secret_ok and secret then
        return nil
    end
    return filename
end

local function item_id(value)
    local id = tonumber(value)
    if id == nil or id < 1 or id ~= math.floor(id) then
        return nil
    end
    return id
end

-- [2026-11-17 T-062] nil means the client has not said; false means it said
-- the id does not exist. A stub that returns nothing is nil, so an unseen
-- id stays pending instead of being refused.
local function item_exists(id)
    if type(C_Item) ~= "table" or type(C_Item.DoesItemExistByID) ~= "function" then
        return nil
    end
    local ok, exists = pcall(C_Item.DoesItemExistByID, id)
    if not ok then
        return nil
    end
    if exists == false then
        return false
    end
    if exists == true then
        return true
    end
    return nil
end

local function item_name(id)
    if type(C_Item) ~= "table" or type(C_Item.GetItemInfo) ~= "function" then
        return nil
    end
    local ok, name = pcall(C_Item.GetItemInfo, id)
    if ok and type(name) == "string" and name ~= "" then
        local secret_ok, secret = pcall(issecretvalue, name)
        if not (secret_ok and secret) then
            return name
        end
    end
    return nil
end

local function request_item(id)
    if type(C_Item) == "table" and type(C_Item.RequestLoadItemDataByID) == "function" then
        pcall(C_Item.RequestLoadItemDataByID, id)
    end
end

-- [2026-11-17 T-062] Fold order is Log.list's (t, a, s). A clear removes the
-- item. who ~= author is not a wish: Trust rejects that shape on the wire,
-- and the fold ignores it if it was authored locally anyway.
local function fold()
    local by_author = {}
    local records = ns.Log.list(ns.Sync.log)
    for i = 1, #records do
        local record = records[i]
        local payload = record.p
        if type(payload) == "table" and payload.who == record.a then
            local id = item_id(payload.item)
            if id ~= nil then
                local mine = by_author[record.a]
                if mine == nil then
                    mine = {}
                    by_author[record.a] = mine
                end
                if record.k == "wish.clear" then
                    mine[id] = nil
                elseif record.k == "wish.upsert" then
                    mine[id] = {
                        item = id,
                        who = record.a,
                        priority = payload.priority or "upgrade",
                        note = payload.note or "",
                        slot = payload.slot,
                        class = payload.class,
                        instance = payload.instance,
                        encounter = payload.encounter,
                        name = payload.name,
                        pending = payload.pending == true,
                        looted = payload.looted == true,
                        t = record.t,
                        s = record.s,
                    }
                end
            end
        end
    end
    return by_author
end

local function rows_for(who)
    local mine = fold()[who] or {}
    local rows = {}
    for _, row in pairs(mine) do
        rows[#rows + 1] = row
    end
    table.sort(rows, function(left, right)
        return left.item < right.item
    end)
    if #rows > CAP then
        table.sort(rows, function(left, right)
            if left.t ~= right.t then
                return left.t > right.t
            end
            return left.s > right.s
        end)
        local kept = {}
        for i = 1, CAP do
            kept[#kept + 1] = rows[i]
        end
        rows = kept
        table.sort(rows, function(left, right)
            return left.item < right.item
        end)
    end
    return rows
end

function ns.Wishlist.mine()
    return rows_for(self_name())
end

-- [2026-11-17 T-062] Guild view: one group per item id. conflict is two or
-- more BIS wishes on that id, which is the loot-council chip.
function ns.Wishlist.by_item()
    local groups = {}
    local folded = fold()
    for _, mine in pairs(folded) do
        for id, row in pairs(mine) do
            local group = groups[id]
            if group == nil then
                group = { item = id, wishes = {}, conflict = false }
                groups[id] = group
            end
            group.wishes[#group.wishes + 1] = row
        end
    end
    local list = {}
    for _, group in pairs(groups) do
        local bis = 0
        for i = 1, #group.wishes do
            if group.wishes[i].priority == "BIS" then
                bis = bis + 1
            end
        end
        group.conflict = bis >= 2
        list[#list + 1] = group
    end
    table.sort(list, function(left, right)
        return left.item < right.item
    end)
    return list
end

function ns.Wishlist.conflicts()
    local groups = ns.Wishlist.by_item()
    local found = {}
    for i = 1, #groups do
        if groups[i].conflict then
            found[#found + 1] = groups[i]
        end
    end
    return found
end

local function count_mine(self)
    return #rows_for(self)
end

local function held(self, id)
    local rows = rows_for(self)
    for i = 1, #rows do
        if rows[i].item == id then
            return rows[i]
        end
    end
    return nil
end

-- [2026-11-17 T-062] spec is a plain table: item (required), optional
-- priority, note, slot, instance, encounter, name, looted, who. who other
-- than the author is refused. A new item past the cap is refused; replacing
-- an existing id is not.
function ns.Wishlist.upsert(spec)
    if type(spec) ~= "table" then
        return nil, "bad-wish"
    end
    local self = self_name()
    if self == "" then
        return nil, "no-self"
    end
    if spec.who ~= nil and spec.who ~= self then
        return nil, "not-self"
    end
    local id = item_id(spec.item)
    if id == nil then
        return nil, "bad-item"
    end
    local priority = spec.priority or "upgrade"
    if PRIORITIES[priority] ~= true then
        return nil, "bad-priority"
    end
    local note = spec.note or ""
    if type(note) ~= "string" or #note > NOTE_CAP then
        return nil, "bad-note"
    end
    if held(self, id) == nil and count_mine(self) >= CAP then
        return nil, "cap"
    end
    local name = spec.name
    if type(name) ~= "string" or name == "" then
        name = item_name(id)
    end
    local pending = name == nil
    if spec.pending == true and name == nil then
        pending = true
    end
    local record = author("wish.upsert", {
        who = self,
        item = id,
        priority = priority,
        note = note,
        slot = spec.slot,
        class = spec.class or self_class(),
        instance = spec.instance,
        encounter = spec.encounter,
        name = name,
        pending = pending,
        looted = spec.looted == true,
    })
    return record.a .. ":" .. record.s
end

function ns.Wishlist.clear(item)
    local self = self_name()
    if self == "" then
        return nil, "no-self"
    end
    local id = item_id(item)
    if id == nil then
        return nil, "bad-item"
    end
    if held(self, id) == nil then
        return nil, "missing"
    end
    author("wish.clear", { who = self, item = id })
    return true
end

-- [2026-11-17 T-062] Paste or shift-click. An id the client says does not
-- exist is refused. An id it cannot resolve yet is stored pending.
function ns.Wishlist.add_id(item, priority)
    local id = item_id(item)
    if id == nil then
        return nil, "bad-id"
    end
    local exists = item_exists(id)
    if exists == false then
        return nil, "unknown-id"
    end
    request_item(id)
    return ns.Wishlist.upsert({
        item = id,
        priority = priority,
        pending = item_name(id) == nil,
    })
end

function ns.Wishlist.add_link(link, priority)
    if type(link) ~= "string" then
        return nil, "bad-link"
    end
    local id = tonumber(link:match("item:(%d+)"))
    if id == nil then
        return nil, "bad-link"
    end
    return ns.Wishlist.add_id(id, priority)
end

-- [2026-11-18 T-067] Only an item link is an item id. The first number from
-- EJ_GetSearchResult is a journal loot id, not an item id (Warcraft Wiki,
-- Forever 1.60.1). A row with no link is not added.
ns.Wishlist._rows = {}
ns.Wishlist.note = ""
ns.Wishlist._query = ""
local function journal_item(...)
    local n = select("#", ...)
    for i = 1, n do
        local value = select(i, ...)
        if type(value) == "string" then
            local id = tonumber(value:match("item:(%d+)"))
            if id ~= nil then
                return id, value
            end
        end
    end
    return nil, nil
end

local function collect_results()
    local count = 0
    if type(EJ_GetNumSearchResults) == "function" then
        local count_ok, n = pcall(EJ_GetNumSearchResults)
        if count_ok and type(n) == "number" then
            count = n
        end
    end
    ns.Wishlist._rows = {}
    if count < 1 then
        ns.Wishlist.note = "journal returned nothing"
        return ns.Wishlist._rows, ns.Wishlist.note
    end
    local cap = count
    if cap > 40 then
        cap = 40
    end
    for i = 1, cap do
        local ok, a, b, c, d, e, f = pcall(EJ_GetSearchResult, i)
        if ok then
            local id, link = journal_item(a, b, c, d, e, f)
            if id ~= nil then
                ns.Wishlist._rows[#ns.Wishlist._rows + 1] = {
                    item = id,
                    name = type(link) == "string" and link:match("%[(.-)%]") or nil,
                    instance = type(d) == "number" and d or nil,
                    encounter = type(e) == "number" and e or nil,
                }
            end
        end
    end
    if #ns.Wishlist._rows == 0 then
        ns.Wishlist.note = "journal rows have no item link yet"
    else
        ns.Wishlist.note = ""
    end
    return ns.Wishlist._rows, ns.Wishlist.note
end

function ns.Wishlist.search(query)
    ns.Wishlist._rows = {}
    if type(query) ~= "string" then
        query = ""
    end
    if type(EJ_SetSearch) ~= "function" or type(EJ_GetSearchResult) ~= "function" then
        ns.Wishlist.note = "journal returned nothing"
        return ns.Wishlist._rows, ns.Wishlist.note
    end
    local set_ok = pcall(EJ_SetSearch, query)
    if not set_ok then
        ns.Wishlist.note = "journal returned nothing"
        return ns.Wishlist._rows, ns.Wishlist.note
    end
    ns.Wishlist._query = query
    -- [2026-11-18 T-067] Blizzard's journal finishes on EJ_IsSearchFinished,
    -- not in the same call as EJ_SetSearch. A false answer means keep waiting.
    -- A missing function or a nil stub is treated as already finished so the
    -- headless empty-journal case still reports nothing.
    if type(EJ_IsSearchFinished) == "function" then
        local done_ok, done = pcall(EJ_IsSearchFinished)
        if done_ok and done == false then
            ns.Wishlist.note = "searching"
            return ns.Wishlist._rows, ns.Wishlist.note
        end
    end
    return collect_results()
end

-- [2026-11-18 T-067] Re-read the journal without calling EJ_SetSearch again.
-- Calling SetSearch on every poll restarts the search, so it never finishes.
function ns.Wishlist.poll()
    if type(EJ_IsSearchFinished) == "function" then
        local done_ok, done = pcall(EJ_IsSearchFinished)
        if done_ok and done == false then
            ns.Wishlist.note = "searching"
            return ns.Wishlist._rows, ns.Wishlist.note
        end
    end
    if type(EJ_GetSearchResult) ~= "function" then
        ns.Wishlist.note = "journal returned nothing"
        return ns.Wishlist._rows, ns.Wishlist.note
    end
    return collect_results()
end

function ns.Wishlist.add_result(index, priority)
    local row = ns.Wishlist._rows[index]
    if type(row) ~= "table" then
        return nil, "missing"
    end
    return ns.Wishlist.upsert({
        item = row.item,
        name = row.name,
        instance = row.instance,
        encounter = row.encounter,
        priority = priority,
    })
end

-- [2026-11-17 T-062] Browse is tier, instance, encounter, then loot. The
-- journal item info table is not fully documented in the index, so an item
-- id is taken from itemID or from an item link, and a nil row ends the walk.
function ns.Wishlist.browse(tier, instance, encounter)
    ns.Wishlist._rows = {}
    if type(EJ_SelectTier) ~= "function" then
        ns.Wishlist.note = "journal returned nothing"
        return ns.Wishlist._rows, ns.Wishlist.note
    end
    if tier ~= nil then
        pcall(EJ_SelectTier, tier)
    end
    if instance ~= nil and type(EJ_SelectInstance) == "function" then
        pcall(EJ_SelectInstance, instance)
    end
    if encounter ~= nil and type(EJ_SelectEncounter) == "function" then
        pcall(EJ_SelectEncounter, encounter)
    end
    local getter = nil
    if type(C_EncounterJournal) == "table" then
        getter = C_EncounterJournal.GetLootInfoByIndex
    end
    if type(getter) ~= "function" then
        ns.Wishlist.note = "journal returned nothing"
        return ns.Wishlist._rows, ns.Wishlist.note
    end
    for i = 1, 40 do
        local ok, info = pcall(getter, i, encounter)
        if not ok or info == nil then
            break
        end
        local id = nil
        local name = nil
        if type(info) == "table" then
            id = item_id(info.itemID)
            name = info.name
            if id == nil and type(info.link) == "string" then
                id = tonumber(info.link:match("item:(%d+)"))
                name = name or info.link:match("%[(.-)%]")
            end
            if id == nil and type(info.itemLink) == "string" then
                id = tonumber(info.itemLink:match("item:(%d+)"))
                name = name or info.itemLink:match("%[(.-)%]")
            end
        elseif type(info) == "number" then
            id = item_id(info)
        end
        if id == nil then
            break
        end
        ns.Wishlist._rows[#ns.Wishlist._rows + 1] = {
            item = id,
            name = name,
            instance = instance,
            encounter = encounter,
        }
    end
    if #ns.Wishlist._rows == 0 then
        ns.Wishlist.note = "journal returned nothing"
    else
        ns.Wishlist.note = ""
    end
    return ns.Wishlist._rows, ns.Wishlist.note
end

-- [2026-11-17 T-062] Own loot only. "You receive" / "You loot" is the
-- personal chat line; another player's line is not a mark. The new record
-- copies the existing wish so last-writer-wins does not drop its priority.
local function on_loot(text)
    if type(text) ~= "string" then
        return
    end
    if not text:find("You receive", 1, true) and not text:find("You loot", 1, true) then
        return
    end
    local id = tonumber(text:match("item:(%d+)"))
    if id == nil then
        return
    end
    local existing = held(self_name(), id)
    if existing == nil or existing.looted then
        return
    end
    ns.Wishlist.upsert({
        item = id,
        priority = existing.priority,
        note = existing.note,
        slot = existing.slot,
        class = existing.class,
        instance = existing.instance,
        encounter = existing.encounter,
        name = existing.name,
        looted = true,
        pending = existing.pending,
    })
end

if type(ns.Dispatch) == "table" and type(ns.Dispatch.Register) == "function" then
    if ns.Dispatch:Register("CHAT_MSG_LOOT") and type(ns.Dispatch.On) == "function" then
        ns.Dispatch:On("CHAT_MSG_LOOT", on_loot)
    end
    -- [2026-11-18 T-067] RequestLoadItemDataByID is async. Without this
    -- event a pasted id stays pending after the client has the name.
    if ns.Dispatch:Register("ITEM_DATA_LOAD_RESULT") then
        ns.Dispatch:On("ITEM_DATA_LOAD_RESULT", function(loaded_id, success)
            if success ~= true then
                return
            end
            local id = item_id(loaded_id)
            if id == nil then
                return
            end
            local existing = held(self_name(), id)
            if existing == nil or not existing.pending then
                return
            end
            local name = item_name(id)
            if name == nil then
                return
            end
            ns.Wishlist.upsert({
                item = id,
                priority = existing.priority,
                note = existing.note,
                slot = existing.slot,
                class = existing.class,
                instance = existing.instance,
                encounter = existing.encounter,
                name = name,
                looted = existing.looted,
                pending = false,
            })
        end)
    end
    if ns.Dispatch:Register("EJ_LOOT_DATA_RECIEVED") then
        ns.Dispatch:On("EJ_LOOT_DATA_RECIEVED", function()
            if ns.Wishlist.note == "journal rows have no item link yet" then
                ns.Wishlist.poll()
            end
        end)
    end
end

return ns.Wishlist
