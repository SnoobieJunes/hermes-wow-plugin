-- Browser tab for Guildhall (created 2026-11-19, T-073).
-- Purpose: the hero surface (SPEC-GUILDHALL §8.9 as amended by T-068; mockup
-- docs/mockups/item-browser.html): search the installed item pack by name,
-- filter it, see icon rows with quality borders and game tooltips, add a
-- wish in one click. The journal stays the labeled fallback when no pack is
-- installed.
-- Invariants owned by this file:
-- - Loading this file creates no frames; the tab builds on first show.
-- - Rows are a fixed pool of PAGE_SIZE buttons reused across pages: frame
--   count is bounded and nothing uses OnUpdate.
-- - The model (query/filters/page/rows/total/feedback) is plain data the
--   headless tests drive; widget calls are guarded so a bare VM still loads.

local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end

ns.BrowserTab = {
    built = false,
    query = "",
    filters = { slot = "any", quality = "any", level = "any", profession = "any" },
    page = 1,
    rows = {},
    total = 0,
    feedback = "",
    priority = "upgrade",
    row_frames = {},
}

local PAGE_SIZE = 50

-- [2026-11-19 T-073] Quality enum -> border color (Blizzard's ItemQuality).
local QUALITY_COLORS = {
    [0] = { 0.62, 0.62, 0.62 },
    [1] = { 1.0, 1.0, 1.0 },
    [2] = { 0.12, 1.0, 0.0 },
    [3] = { 0.0, 0.44, 0.87 },
    [4] = { 0.64, 0.21, 0.93 },
    [5] = { 1.0, 0.5, 0.0 },
    [6] = { 0.9, 0.8, 0.5 },
    [7] = { 0.9, 0.8, 0.5 },
}

local SLOT_CYCLE = {
    "any", "HEAD", "NECK", "SHOULDER", "BACK", "CHEST", "SHIRT", "TABARD",
    "WRIST", "HANDS", "WAIST", "LEGS", "FEET", "FINGER", "TRINKET",
    "WEAPONMAINHAND", "WEAPONOFFHAND", "RANGED",
}
local QUALITY_CYCLE = { "any", 0, 1, 2, 3, 4, 5 }
local LEVEL_CYCLE = { "any", { 1, 20 }, { 21, 40 }, { 41, 60 }, { 61, 80 } }
local PROFESSION_CYCLE = {
    "any", { 202, "Engineering" }, { 164, "Blacksmithing" }, { 171, "Alchemy" },
    { 165, "Leatherworking" }, { 197, "Tailoring" }, { 333, "Enchanting" },
}
local CYCLES = {
    slot = SLOT_CYCLE,
    quality = QUALITY_CYCLE,
    level = LEVEL_CYCLE,
    profession = PROFESSION_CYCLE,
}

local function cycle_label(name, value)
    if value == "any" then
        return name:sub(1, 1):upper() .. name:sub(2) .. ": any"
    end
    if name == "quality" then
        local names = { [0] = "Poor", [1] = "Common", [2] = "Uncommon", [3] = "Rare", [4] = "Epic", [5] = "Legendary" }
        return "Quality: " .. (names[value] or tostring(value))
    end
    if type(value) == "table" then
        if name == "profession" then
            return "Prof: " .. value[2]
        end
        return "Level: " .. value[1] .. "–" .. value[2]
    end
    return name:sub(1, 1):upper() .. name:sub(2) .. ": " .. tostring(value)
end

local function build_filters()
    local f = {}
    local slot = ns.BrowserTab.filters.slot
    if slot ~= "any" then
        f.slot = slot
    end
    local quality = ns.BrowserTab.filters.quality
    if quality ~= "any" then
        f.quality = quality
    end
    local level = ns.BrowserTab.filters.level
    if type(level) == "table" then
        f.req_min = level[1]
        f.req_max = level[2]
    end
    local profession = ns.BrowserTab.filters.profession
    if type(profession) == "table" then
        f.profession = profession[1]
    end
    return f
end

function ns.BrowserTab.refresh_results()
    local model = ns.BrowserTab
    if type(ns.ItemData) ~= "table" then
        model.rows = {}
        model.total = 0
        model.feedback = "Item data unavailable."
        return
    end
    if ns.ItemData.state == "empty" then
        model.rows = {}
        model.total = 0
        model.feedback = ns.ItemData.note()
        return
    end
    if ns.ItemData.state ~= "ready" then
        model.feedback = "Loading catalog…"
        ns.ItemData.load(function()
            ns.BrowserTab.refresh_results()
            if type(ns.BrowserTab.refresh) == "function" then
                ns.BrowserTab.refresh()
            end
        end)
        return
    end
    local results, total = ns.ItemData.page(model.query, build_filters(), model.page, PAGE_SIZE)
    if results == nil then
        model.rows = {}
        model.total = 0
        model.feedback = "Catalog not loaded yet."
        return
    end
    model.total = total
    model.rows = results
    local max_page = math.max(1, math.ceil(total / PAGE_SIZE))
    if model.page > max_page then
        model.page = max_page
    end
    model.feedback = ""
end

function ns.BrowserTab.run_search(query)
    ns.BrowserTab.query = type(query) == "string" and query or ""
    ns.BrowserTab.page = 1
    ns.BrowserTab.refresh_results()
end

function ns.BrowserTab.cycle_filter(name)
    local cycle = CYCLES[name]
    if cycle == nil then
        return
    end
    local current = ns.BrowserTab.filters[name]
    local index = 1
    for i = 1, #cycle do
        if cycle[i] == current then
            index = i
            break
        end
    end
    ns.BrowserTab.filters[name] = cycle[(index % #cycle) + 1]
    ns.BrowserTab.page = 1
    ns.BrowserTab.refresh_results()
end

function ns.BrowserTab.set_page(page)
    local max_page = math.max(1, math.ceil(ns.BrowserTab.total / PAGE_SIZE))
    local p = type(page) == "number" and math.floor(page) or 1
    ns.BrowserTab.page = math.min(math.max(1, p), max_page)
    ns.BrowserTab.refresh_results()
end

function ns.BrowserTab.add_wish(index)
    local row = ns.BrowserTab.rows[index]
    if row == nil or type(ns.Wishlist) ~= "table" then
        ns.BrowserTab.feedback = "No row to add."
        return nil
    end
    local id, err = ns.Wishlist.add_id(row.id, ns.BrowserTab.priority)
    if id == nil then
        if err == "cap" then
            ns.BrowserTab.feedback = "Wishlist is full (40)."
        elseif err == "unknown-id" then
            ns.BrowserTab.feedback = "That item id is not in this client."
        else
            ns.BrowserTab.feedback = err or "Could not add that."
        end
        return nil, err
    end
    ns.BrowserTab.feedback = "Added to wishlist."
    return id
end

-- [2026-11-19 T-073] Tooltip from C_TooltipInfo.GetItemByID (indexed,
-- unrestricted) rendered through the indexed GameTooltip_* helpers. Every
-- global is rawget'd: the minimal headless index has none of them, and a
-- bare read would trip the strict guard (the T-067 ChatFrameUtil pattern).
local function show_item_tooltip(row, anchor)
    local tooltip = rawget(_G, "GameTooltip")
    local tooltip_info = rawget(_G, "C_TooltipInfo")
    if type(tooltip) ~= "table" or type(tooltip_info) ~= "table" then
        return
    end
    if type(tooltip_info.GetItemByID) ~= "function" then
        return
    end
    local ok, data = pcall(tooltip_info.GetItemByID, row.id)
    if not ok or type(data) ~= "table" then
        return
    end
    local set_anchor = rawget(_G, "GameTooltip_SetDefaultAnchor")
    local set_title = rawget(_G, "GameTooltip_SetTitle")
    local add_colored = rawget(_G, "GameTooltip_AddColoredLine")
    local add_normal = rawget(_G, "GameTooltip_AddNormalLine")
    pcall(function()
        if type(set_anchor) == "function" then
            set_anchor(tooltip, anchor)
        end
        if type(set_title) == "function" and type(data.name) == "string" then
            local c = data.nameColor or {}
            set_title(tooltip, data.name, c.r or 1, c.g or 1, c.b or 1)
        end
        for _, line in ipairs(data.lines or {}) do
            local text = line.leftText
            if type(text) == "string" and text ~= "" then
                local c = line.leftColor or {}
                if type(add_colored) == "function" then
                    add_colored(tooltip, text, c.r or 1, c.g or 0.82, c.b or 0, line.wrapText == true)
                elseif type(add_normal) == "function" then
                    add_normal(tooltip, text)
                end
            end
        end
        tooltip:Show()
    end)
end

local function hide_tooltip()
    local hide = rawget(_G, "GameTooltip_Hide")
    if type(hide) == "function" then
        pcall(hide)
    end
end

-- [2026-11-19 T-073] Icon fileID from the client itself (C_Item.GetItemInfoInstant,
-- indexed): no icon download, the pack carries no textures.
local function item_icon(id)
    local item_api = rawget(_G, "C_Item")
    if type(item_api) ~= "table" or type(item_api.GetItemInfoInstant) ~= "function" then
        return nil
    end
    local ok, _item_id, _type, _sub, _loc, icon = pcall(item_api.GetItemInfoInstant, id)
    if ok then
        return icon
    end
    return nil
end

local function dress_edit(edit)
    pcall(edit.SetAutoFocus, edit, false)
    pcall(edit.SetFontObject, edit, "GameFontHighlight")
    pcall(edit.SetTextInsets, edit, 8, 6, 0, 0)
    pcall(edit.SetMaxLetters, edit, 120)
    pcall(edit.EnableMouse, edit, true)
end

local function label(frame, text, x, y, width)
    local font = (ns.Theme and ns.Theme.font) or "GameFontNormal"
    local line = frame:CreateFontString(nil, "OVERLAY", font)
    line:SetPoint("TOPLEFT", x, y)
    if width then
        line:SetWidth(width)
        line:SetJustifyH("LEFT")
    end
    line:SetText(text)
    return line
end

local function button(frame, text, width)
    local theme = ns.Theme or {}
    local templates = theme.templates or {}
    local widget = CreateFrame("Button", nil, frame, templates.button or "UIPanelButtonTemplate")
    widget:SetSize(width, 22)
    widget:SetText(text)
    return widget
end

local refresh

local function build_row(frame, index)
    local row = CreateFrame("Button", nil, frame)
    row:SetSize(660, 38)
    row:SetPoint("TOPLEFT", 8, -118 - (index - 1) * 40)
    row:Hide()
    local border = row:CreateTexture(nil, "BACKGROUND")
    border:SetSize(36, 36)
    border:SetPoint("LEFT", 2, 0)
    border:SetColorTexture(1, 1, 1, 1)
    local icon = row:CreateTexture(nil, "ARTWORK")
    icon:SetSize(32, 32)
    icon:SetPoint("LEFT", 4, 0)
    icon:SetColorTexture(0.2, 0.18, 0.15, 1)
    local name = row:CreateFontString(nil, "OVERLAY", "GameFontNormal")
    name:SetPoint("LEFT", 46, 6)
    name:SetWidth(380)
    name:SetJustifyH("LEFT")
    local meta = row:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
    meta:SetPoint("LEFT", 46, -8)
    meta:SetWidth(380)
    meta:SetJustifyH("LEFT")
    local wish = button(row, "+ Wish", 64)
    wish:SetPoint("RIGHT", -6, 0)
    wish:SetScript("OnClick", function()
        ns.BrowserTab.add_wish(index)
        refresh()
    end)
    row:SetScript("OnEnter", function(self)
        local data = ns.BrowserTab.rows[index]
        if data then
            show_item_tooltip(data, self)
        end
    end)
    row:SetScript("OnLeave", function()
        hide_tooltip()
    end)
    row.border = border
    row.icon = icon
    row.name = name
    row.meta = meta
    return row
end

local function build(frame)
    ns.BrowserTab.built = true
    local search = CreateFrame("EditBox", nil, frame, "InputBoxTemplate")
    search:SetSize(300, 24)
    search:SetPoint("TOPLEFT", 12, -8)
    dress_edit(search)
    ns.BrowserTab.search_box = search
    local go = button(frame, "Search", 72)
    go:SetPoint("LEFT", search, "RIGHT", 8, 0)
    local function submit()
        ns.BrowserTab.run_search(search:GetText() or "")
        refresh()
    end
    go:SetScript("OnClick", submit)
    search:SetScript("OnEnterPressed", submit)

    local x = 12
    for _, name in ipairs({ "slot", "quality", "level", "profession" }) do
        local filter = button(frame, cycle_label(name, "any"), 128)
        filter:SetPoint("TOPLEFT", x, -42)
        filter:SetScript("OnClick", function()
            ns.BrowserTab.cycle_filter(name)
            refresh()
        end)
        ns.BrowserTab["filter_" .. name] = filter
        x = x + 134
    end

    ns.BrowserTab.status_text = label(frame, "", 12, -72, 660)
    ns.BrowserTab.feedback_text = label(frame, "", 12, -90, 660)

    for i = 1, PAGE_SIZE do
        ns.BrowserTab.row_frames[i] = build_row(frame, i)
    end

    local prev = button(frame, "◀ Prev", 70)
    prev:SetPoint("BOTTOMLEFT", 12, 26)
    prev:SetScript("OnClick", function()
        ns.BrowserTab.set_page(ns.BrowserTab.page - 1)
        refresh()
    end)
    local next_btn = button(frame, "Next ▶", 70)
    next_btn:SetPoint("LEFT", prev, "RIGHT", 8, 0)
    next_btn:SetScript("OnClick", function()
        ns.BrowserTab.set_page(ns.BrowserTab.page + 1)
        refresh()
    end)
    ns.BrowserTab.page_text = label(frame, "", 170, 0, 300)
    ns.BrowserTab.page_text:ClearAllPoints()
    ns.BrowserTab.page_text:SetPoint("LEFT", next_btn, "RIGHT", 10, 0)

    -- [2026-11-20 T-081] No-pack fallback points at the id/link path (the
    -- journal search was removed); the Browser note explains wow_data.
    local fallback = button(frame, "Add by id / link (Wishlist)", 220)
    fallback:SetPoint("TOPLEFT", 12, -118)
    fallback:Hide()
    fallback:SetScript("OnClick", function()
        if type(ns.Window) == "table" and type(ns.Window.show_tab) == "function" then
            ns.Window.show_tab("wishlist")
        end
    end)
    ns.BrowserTab.fallback_button = fallback

    -- [2026-11-19 T-073] Shift-click an item link while the search box has
    -- focus: add it straight to the wishlist (the T-067 InsertLink pattern,
    -- rawget so a missing utility is nil here and in the headless VM).
    local util = rawget(_G, "ChatFrameUtil")
    if type(util) == "table" and type(util.InsertLink) == "function" and not ns.BrowserTab._hooked then
        ns.BrowserTab._hooked = true
        local previous = util.InsertLink
        function util.InsertLink(...)
            local link = ...
            if link == util then
                link = select(2, ...)
            end
            local box = ns.BrowserTab.search_box
            if box ~= nil and box:IsVisible() and box:HasFocus() and type(link) == "string" then
                local id = tonumber(link:match("item:(%d+)"))
                if id ~= nil and type(ns.Wishlist) == "table" then
                    local added, err = ns.Wishlist.add_id(id, ns.BrowserTab.priority)
                    ns.BrowserTab.feedback = added and "Added from link." or (err or "Could not add that.")
                    refresh()
                    return true
                end
            end
            return previous(...)
        end
    end
    refresh()
end

refresh = function()
    local model = ns.BrowserTab
    if not model.built then
        return
    end
    for _, name in ipairs({ "slot", "quality", "level", "profession" }) do
        local widget = model["filter_" .. name]
        if widget then
            widget:SetText(cycle_label(name, model.filters[name]))
        end
    end
    local version = ns.ItemData and ns.ItemData.version and ns.ItemData.version()
    local pack_line = ""
    if type(version) == "table" and type(version.version) == "string" and version.version ~= "placeholder" then
        pack_line = " · pack " .. version.version
        if ns.ItemData.stale() then
            pack_line = pack_line .. " (STALE — refresh with wow_data sync)"
        end
    end
    model.status_text:SetText(model.total .. " matches" .. pack_line)
    model.feedback_text:SetText(model.feedback)
    local empty = ns.ItemData and ns.ItemData.state == "empty"
    model.fallback_button:SetShown(empty)
    for i = 1, PAGE_SIZE do
        local widget = model.row_frames[i]
        local data = model.rows[i]
        if widget == nil then
            -- not built yet (headless model-only path)
        elseif data == nil or empty then
            widget:Hide()
        else
            widget:Show()
            widget.name:SetText(data.n or ("item " .. data.id))
            local color = QUALITY_COLORS[data.q] or QUALITY_COLORS[1]
            widget.name:SetTextColor(color[1], color[2], color[3])
            widget.border:SetVertexColor(color[1], color[2], color[3], 1)
            local meta = "ilvl " .. tostring(data.l or "?") .. " · req " .. tostring(data.r or 0)
            if type(data.t) == "string" and data.t ~= "" then
                meta = meta .. " · " .. data.t
            end
            local recipe = ns.ItemData.recipe_for and ns.ItemData.recipe_for(data.id)
            if recipe then
                meta = meta .. " · crafted"
            end
            widget.meta:SetText(meta)
            local icon = item_icon(data.id)
            if icon then
                pcall(widget.icon.SetTexture, widget.icon, icon)
            end
        end
    end
    local max_page = math.max(1, math.ceil(model.total / PAGE_SIZE))
    model.page_text:SetText("page " .. model.page .. " / " .. max_page)
end

ns.BrowserTab.refresh = refresh

if type(ns.Window) == "table" and type(ns.Window.register_tab) == "function" then
    ns.Window.register_tab("browser", build, refresh)
end

return ns.BrowserTab