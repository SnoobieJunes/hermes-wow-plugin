-- Item data seam for Guildhall (created 2026-11-19, T-071).
-- Purpose: lazy access to the generated packs (SPEC-GUILDHALL §8.9, §11):
-- search, filters, version/staleness, recipe lookup — the item browser's
-- only data source, with the journal as the labeled fallback.
-- Invariants owned by this file:
-- - Loading this file creates no frames and constructs no pack rows; rows
--   are built one chunk per timer tick on first use (never OnUpdate).
-- - Pack bytes never enter Sync or SavedVariables: this module holds local
--   state only and authors no records.
-- - A missing/empty pack degrades to the journal picker and says so.

local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end

ns.ItemData = {
    state = "idle", -- idle | loading | ready | empty
    items = {},
    names = {}, -- {id, lower} entries for the substring scan
    recipes = {},
    crafted_index = {}, -- crafted item id -> recipe row
    creatures = {},
    quests = {},
    meta = nil,
}

local RESULT_CAP = 200

local function packs()
    return ns.ItemPacks
end

function ns.ItemData.available()
    local p = packs()
    if type(p) ~= "table" or type(p.items) ~= "table" then
        return false
    end
    return type(p.items.count) == "number" and p.items.count > 0
end

function ns.ItemData.version()
    local p = packs()
    if type(p) == "table" and type(p.items) == "table" then
        return p.items
    end
    return nil
end

-- [2026-11-19 T-071] Staleness: the pack stamps the client build it was
-- synced against; the static namespace lags the client (T-069), so a mismatch
-- is surfaced, never hidden. GetBuildInfo is guarded: an unreadable build
-- means "cannot tell", not "stale".
function ns.ItemData.stale()
    local v = ns.ItemData.version()
    if v == nil or type(v.build) ~= "string" or v.build == "" then
        return false
    end
    local ok, version, build = pcall(GetBuildInfo)
    if not ok or type(version) ~= "string" or type(build) ~= "string" then
        return false
    end
    return v.build ~= version .. "." .. build
end

function ns.ItemData.note()
    if ns.ItemData.state == "empty" then
        -- [2026-11-20 T-081] The journal is no longer a fallback (removed by
        -- owner direction); an empty pack points at wow_data and the id/link
        -- path in Wishlist, which still works without a pack.
        return "No item pack installed — run wow_data install to fill the catalog. Wishlist still adds items by id or link."
    end
    if ns.ItemData.stale() then
        local v = ns.ItemData.version()
        return "Item pack is for build " .. tostring(v and v.build or "?") .. " — refresh with wow_data sync."
    end
    return ""
end

local function absorb(kind, rows)
    for id, row in pairs(rows) do
        if kind == "items" then
            ns.ItemData.items[id] = row
            if type(row.n) == "string" then
                ns.ItemData.names[#ns.ItemData.names + 1] = { id = id, lower = string.lower(row.n) }
            end
        elseif kind == "recipes" then
            ns.ItemData.recipes[id] = row
            if type(row.i) == "number" then
                ns.ItemData.crafted_index[row.i] = row
            end
        elseif kind == "creatures" then
            ns.ItemData.creatures[id] = row
        elseif kind == "quests" then
            ns.ItemData.quests[id] = row
        end
    end
end

-- [2026-11-19 T-071] Progressive load: one chunk per C_Timer.After(0) tick,
-- so login compiles the Data files but constructs nothing until the browser
-- asks, and no single tick builds the whole catalog. Without timers (a bare
-- VM) the queue drains synchronously — still chunk-by-chunk, never one fold.
function ns.ItemData.load(on_done)
    local state = ns.ItemData.state
    if state == "ready" or state == "empty" then
        if type(on_done) == "function" then
            on_done(state)
        end
        return
    end
    if state == "loading" then
        return
    end
    if not ns.ItemData.available() then
        ns.ItemData.state = "empty"
        if type(on_done) == "function" then
            on_done("empty")
        end
        return
    end
    ns.ItemData.state = "loading"
    local p = packs()
    ns.ItemData.meta = p.items
    local queue = {}
    for _, kind in ipairs({ "items", "recipes", "creatures", "quests" }) do
        local pack = p[kind]
        if type(pack) == "table" and type(pack.chunks) == "table" then
            for i = 1, #pack.chunks do
                queue[#queue + 1] = { kind = kind, fn = pack.chunks[i] }
            end
        end
    end
    local function step()
        local job = table.remove(queue, 1)
        if job == nil then
            ns.ItemData.state = "ready"
            if type(on_done) == "function" then
                on_done("ready")
            end
            return
        end
        local ok, rows = pcall(job.fn)
        if ok and type(rows) == "table" then
            absorb(job.kind, rows)
        end
        if type(C_Timer) == "table" and type(C_Timer.After) == "function" then
            C_Timer.After(0, step)
        else
            step()
        end
    end
    step()
end

local function matches(row, id, f)
    if f.slot ~= nil and row.t ~= f.slot then
        return false
    end
    if f.quality ~= nil and row.q ~= f.quality then
        return false
    end
    if f.class ~= nil and row.c ~= f.class then
        return false
    end
    if f.subclass ~= nil and row.s ~= f.subclass then
        return false
    end
    if f.req_min ~= nil and (type(row.r) ~= "number" or row.r < f.req_min) then
        return false
    end
    if f.req_max ~= nil and (type(row.r) ~= "number" or row.r > f.req_max) then
        return false
    end
    if f.ilvl_min ~= nil and (type(row.l) ~= "number" or row.l < f.ilvl_min) then
        return false
    end
    if f.ilvl_max ~= nil and (type(row.l) ~= "number" or row.l > f.ilvl_max) then
        return false
    end
    if f.profession ~= nil or f.reagent ~= nil then
        local recipe = ns.ItemData.crafted_index[id]
        if recipe == nil then
            return false
        end
        if f.profession ~= nil and recipe.p ~= f.profession then
            return false
        end
        if f.reagent ~= nil then
            local found = false
            for _, reagent in ipairs(recipe.r or {}) do
                if reagent.i == f.reagent then
                    found = true
                    break
                end
            end
            if not found then
                return false
            end
        end
    end
    return true
end

-- Substring search over the loaded names (plain find, case-insensitive),
-- then filters. Returns (results, total): results are capped at RESULT_CAP
-- rows, total is the full match count — the cap is never silent.
function ns.ItemData.search(query, filters)
    if ns.ItemData.state ~= "ready" then
        return nil, "not-loaded"
    end
    local q = type(query) == "string" and string.lower(query) or ""
    local f = type(filters) == "table" and filters or {}
    local results = {}
    local total = 0
    for i = 1, #ns.ItemData.names do
        local entry = ns.ItemData.names[i]
        if q == "" or string.find(entry.lower, q, 1, true) then
            local row = ns.ItemData.items[entry.id]
            if row ~= nil and matches(row, entry.id, f) then
                total = total + 1
                if #results < RESULT_CAP then
                    results[#results + 1] = {
                        id = entry.id,
                        n = row.n,
                        l = row.l,
                        r = row.r,
                        q = row.q,
                        c = row.c,
                        s = row.s,
                        t = row.t,
                    }
                end
            end
        end
    end
    return results, total
end

function ns.ItemData.get(id)
    return ns.ItemData.items[id]
end

-- [2026-11-19 T-073] Paged search for the browser: an offset slice with the
-- true total, so pages past the picker's 200-row cap still work. Additive —
-- search() keeps its contract for the wishlist picker.
function ns.ItemData.page(query, filters, page, page_size)
    if ns.ItemData.state ~= "ready" then
        return nil, "not-loaded"
    end
    local q = type(query) == "string" and string.lower(query) or ""
    local f = type(filters) == "table" and filters or {}
    local size = type(page_size) == "number" and page_size > 0 and math.floor(page_size) or 50
    local p = type(page) == "number" and page > 0 and math.floor(page) or 1
    local offset = (p - 1) * size
    local results = {}
    local total = 0
    for i = 1, #ns.ItemData.names do
        local entry = ns.ItemData.names[i]
        if q == "" or string.find(entry.lower, q, 1, true) then
            local row = ns.ItemData.items[entry.id]
            if row ~= nil and matches(row, entry.id, f) then
                total = total + 1
                if total > offset and #results < size then
                    results[#results + 1] = {
                        id = entry.id,
                        n = row.n,
                        l = row.l,
                        r = row.r,
                        q = row.q,
                        c = row.c,
                        s = row.s,
                        t = row.t,
                    }
                end
            end
        end
    end
    return results, total
end

function ns.ItemData.recipe_for(item_id)
    return ns.ItemData.crafted_index[item_id]
end

return ns.ItemData