-- Wishlist tab for Guildhall (created 2026-11-17).
-- Purpose: the window's wishlist tab. It lists the character's wishes, the
-- journal note, and two boxes: search the Encounter Journal, or paste an item
-- id. Frames are built the first time the tab is shown.
-- Invariants: loading this file creates no frames. refresh() repaints from
-- the fold every time the window shows the tab again.

local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end

ns.WishlistTab = {
    built = false,
    lines = {},
    note = "",
}

local MAX_LINES = 8
local texts = {}

local function refresh()
    local rows = ns.Wishlist.mine()
    local lines = {}
    local shown = math.min(#rows, MAX_LINES)
    for i = 1, shown do
        local row = rows[i]
        local label = row.name or ("item " .. row.item)
        if row.pending then
            label = label .. " (pending)"
        end
        if row.looted then
            label = label .. " (looted)"
        end
        lines[#lines + 1] = row.priority .. " " .. label
    end
    ns.WishlistTab.lines = lines
    ns.WishlistTab.note = ns.Wishlist.note or ""
    for i = 1, MAX_LINES do
        local text = texts[i]
        if text ~= nil then
            if lines[i] ~= nil then
                text:SetText(lines[i])
                text:Show()
            else
                text:Hide()
            end
        end
    end
    if ns.WishlistTab.note_text ~= nil then
        ns.WishlistTab.note_text:SetText(ns.WishlistTab.note)
    end
end

ns.WishlistTab.refresh = refresh

local function build(frame)
    ns.WishlistTab.built = true
    local font = (ns.Theme and ns.Theme.font) or "GameFontNormal"
    local theme = ns.Theme or {}
    local templates = theme.templates or {}
    for i = 1, MAX_LINES do
        local text = frame:CreateFontString(nil, "OVERLAY", font)
        text:SetPoint("TOPLEFT", 16, -40 - (i - 1) * 14)
        texts[i] = text
    end
    local note = frame:CreateFontString(nil, "OVERLAY", font)
    note:SetPoint("TOPLEFT", 16, -40 - MAX_LINES * 14 - 8)
    ns.WishlistTab.note_text = note
    local search = CreateFrame("EditBox", nil, frame, "InputBoxTemplate")
    search:SetSize(220, 24)
    search:SetPoint("TOPLEFT", 20, -40 - MAX_LINES * 14 - 28)
    pcall(search.SetAutoFocus, search, false)
    local search_button = CreateFrame("Button", nil, frame, templates.button or "UIPanelButtonTemplate")
    search_button:SetSize(70, 24)
    search_button:SetPoint("LEFT", search, "RIGHT", 8, 0)
    search_button:SetText("Search")
    search_button:SetScript("OnClick", function()
        ns.Wishlist.search(search:GetText() or "")
        refresh()
    end)
    local add_result = CreateFrame("Button", nil, frame, templates.button or "UIPanelButtonTemplate")
    add_result:SetSize(90, 24)
    add_result:SetPoint("LEFT", search_button, "RIGHT", 8, 0)
    add_result:SetText("Add result")
    add_result:SetScript("OnClick", function()
        ns.Wishlist.add_result(1)
        refresh()
    end)
    local id_box = CreateFrame("EditBox", nil, frame, "InputBoxTemplate")
    id_box:SetSize(120, 24)
    id_box:SetPoint("TOPLEFT", 20, -40 - MAX_LINES * 14 - 58)
    pcall(id_box.SetAutoFocus, id_box, false)
    local add = CreateFrame("Button", nil, frame, templates.button or "UIPanelButtonTemplate")
    add:SetSize(70, 24)
    add:SetPoint("LEFT", id_box, "RIGHT", 8, 0)
    add:SetText("Add id")
    local function submit_id()
        local text = id_box:GetText() or ""
        if text:find("item:", 1, true) then
            ns.Wishlist.add_link(text)
        else
            ns.Wishlist.add_id(text)
        end
        refresh()
    end
    add:SetScript("OnClick", submit_id)
    id_box:SetScript("OnEnterPressed", submit_id)
    ns.WishlistTab.id_box = id_box
    refresh()
end

if type(ns.Window) == "table" and type(ns.Window.register_tab) == "function" then
    ns.Window.register_tab("wishlist", build, refresh)
end

return ns.WishlistTab
