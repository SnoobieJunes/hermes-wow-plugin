-- Wishlist tab for Guildhall (created 2026-11-17, rebuilt 2026-11-18).
-- Purpose: the controls a player actually uses sit at the top of the tab.
-- Paste or shift-click an item, pick BIS or upgrade, or search the journal
-- and click a result. The search waits on EJ_IsSearchFinished and re-reads
-- with Wishlist.poll, which does not call EJ_SetSearch again.
-- Invariants: loading this file creates no frames.

local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end

ns.WishlistTab = {
    built = false,
    lines = {},
    note = "",
    priority = "upgrade",
    feedback = "",
}

local MAX_LINES = 8
local texts = {}
local result_buttons = {}
local polls = 0

local HUMAN = {
    searching = "Searching the journal...",
    ["journal returned nothing"] = "No journal rows for that name.",
    ["journal rows have no item link yet"] = "Found rows. Waiting on item links.",
    ["journal search did not finish"] = "Journal search timed out. Try again.",
}

local function dress_edit(edit)
    pcall(edit.SetAutoFocus, edit, false)
    pcall(edit.SetFontObject, edit, "GameFontHighlight")
    pcall(edit.SetTextInsets, edit, 8, 6, 0, 0)
    pcall(edit.SetMaxLetters, edit, 120)
    pcall(edit.EnableMouse, edit, true)
    local parent = edit:GetParent()
    if parent ~= nil and type(parent.CreateTexture) == "function" then
        local bg = parent:CreateTexture(nil, "BACKGROUND")
        pcall(bg.SetColorTexture, bg, 0, 0, 0, 0.65)
        bg:SetPoint("TOPLEFT", edit, "TOPLEFT", -6, 4)
        bg:SetPoint("BOTTOMRIGHT", edit, "BOTTOMRIGHT", 4, -4)
    end
end

local function refresh()
    local rows = ns.Wishlist.mine()
    local lines = {}
    local shown = math.min(#rows, MAX_LINES)
    for i = 1, shown do
        local row = rows[i]
        local label = row.name or ("item " .. row.item)
        if row.pending then
            label = label .. " (loading)"
        end
        if row.looted then
            label = label .. " (looted)"
        end
        lines[#lines + 1] = row.priority .. "  " .. label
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
        local raw = ns.WishlistTab.note
        local shown_note = HUMAN[raw] or raw
        if shown_note == "" and #rows == 0 then
            shown_note = "Nothing on this character yet."
        end
        ns.WishlistTab.note_text:SetText(shown_note)
    end
    if ns.WishlistTab.feedback_text ~= nil then
        local mark = ns.WishlistTab.priority == "BIS" and "Next add: BIS" or "Next add: upgrade"
        local extra = ns.WishlistTab.feedback or ""
        if extra ~= "" then
            mark = mark .. "  —  " .. extra
        end
        ns.WishlistTab.feedback_text:SetText(mark)
    end
    local found = ns.Wishlist._rows or {}
    for i = 1, #result_buttons do
        local button = result_buttons[i]
        local row = found[i]
        if row ~= nil then
            local name = row.name or ("item " .. row.item)
            button:SetText(name:sub(1, 22))
            button:Show()
        else
            button:Hide()
        end
    end
end

ns.WishlistTab.refresh = refresh

local function say(text)
    ns.WishlistTab.feedback = text or ""
    refresh()
end

function ns.WishlistTab.add_text(text, priority)
    if type(priority) == "string" then
        ns.WishlistTab.priority = priority
    end
    local id, err
    if type(text) == "string" and text:find("item:", 1, true) then
        id, err = ns.Wishlist.add_link(text, ns.WishlistTab.priority)
    else
        id, err = ns.Wishlist.add_id(text, ns.WishlistTab.priority)
    end
    if id == nil then
        if err == "unknown-id" then
            say("That item id is not in this client.")
        elseif err == "cap" then
            say("Wishlist is full (40).")
        elseif err == "bad-id" or err == "bad-link" then
            say("Paste an item link or a number.")
        else
            say(err or "Could not add that.")
        end
        return nil, err
    end
    say("Added.")
    return id
end

local function poll_search()
    if ns.Wishlist.note ~= "searching" then
        refresh()
        return
    end
    polls = polls + 1
    if polls > 12 then
        ns.Wishlist.note = "journal search did not finish"
        refresh()
        return
    end
    ns.Wishlist.poll()
    refresh()
    if ns.Wishlist.note == "searching" and type(C_Timer) == "table" and type(C_Timer.After) == "function" then
        C_Timer.After(0.25, poll_search)
    end
end

function ns.WishlistTab.run_search(query)
    if type(query) ~= "string" or query:gsub("%s+", "") == "" then
        say("Type an item name, then Search.")
        return
    end
    polls = 0
    ns.Wishlist.search(query)
    refresh()
    if ns.Wishlist.note == "searching" and type(C_Timer) == "table" and type(C_Timer.After) == "function" then
        C_Timer.After(0.25, poll_search)
    end
end

-- [2026-11-18 T-067] This client inserts links through ChatFrameUtil.InsertLink.
-- ChatEdit_InsertLink is not in the 1.60.1 index. rawget so a missing
-- utility is nil here and in the headless VM, instead of an unknown-global
-- error. Without the hook, shift-click goes to chat and the box stays empty.
local function hook_links()
    if ns.WishlistTab._hooked then
        return
    end
    local util = rawget(_G, "ChatFrameUtil")
    if type(util) ~= "table" or type(util.InsertLink) ~= "function" then
        return
    end
    ns.WishlistTab._hooked = true
    local previous = util.InsertLink
    function util.InsertLink(...)
        local link = ...
        if link == util then
            link = select(2, ...)
        end
        local id_box = ns.WishlistTab.id_box
        if id_box ~= nil and id_box:IsVisible() and id_box:HasFocus() and type(link) == "string" then
            id_box:Insert(link)
            return true
        end
        local search = ns.WishlistTab.search_box
        if search ~= nil and search:IsVisible() and search:HasFocus() and type(link) == "string" then
            search:Insert(link:match("%[(.-)%]") or link)
            return true
        end
        return previous(...)
    end
end

local function label(frame, text, x, y)
    local font = (ns.Theme and ns.Theme.font) or "GameFontNormal"
    local line = frame:CreateFontString(nil, "OVERLAY", font)
    line:SetPoint("TOPLEFT", x, y)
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

local function build(frame)
    ns.WishlistTab.built = true
    local font = (ns.Theme and ns.Theme.font) or "GameFontNormal"
    label(frame, "Item link or id", 8, -8)
    local id_box = CreateFrame("EditBox", nil, frame, "InputBoxTemplate")
    id_box:SetSize(280, 24)
    id_box:SetPoint("TOPLEFT", 12, -28)
    dress_edit(id_box)
    local add = button(frame, "Add", 64)
    add:SetPoint("LEFT", id_box, "RIGHT", 8, 0)
    local function submit_id()
        ns.WishlistTab.add_text(id_box:GetText() or "", ns.WishlistTab.priority)
        id_box:SetText("")
        pcall(id_box.ClearFocus, id_box)
    end
    add:SetScript("OnClick", submit_id)
    id_box:SetScript("OnEnterPressed", submit_id)
    ns.WishlistTab.id_box = id_box
    ns.WishlistTab.add_button = add

    local bis = button(frame, "BIS", 48)
    bis:SetPoint("LEFT", add, "RIGHT", 8, 0)
    bis:SetScript("OnClick", function()
        ns.WishlistTab.priority = "BIS"
        say("Marked. Add or shift-click an item.")
    end)
    local up = button(frame, "Upgrade", 80)
    up:SetPoint("LEFT", bis, "RIGHT", 4, 0)
    up:SetScript("OnClick", function()
        ns.WishlistTab.priority = "upgrade"
        say("Marked. Add or shift-click an item.")
    end)

    label(frame, "Journal search", 8, -64)
    local search = CreateFrame("EditBox", nil, frame, "InputBoxTemplate")
    search:SetSize(280, 24)
    search:SetPoint("TOPLEFT", 12, -84)
    dress_edit(search)
    local search_button = button(frame, "Search", 72)
    search_button:SetPoint("LEFT", search, "RIGHT", 8, 0)
    search_button:SetScript("OnClick", function()
        ns.WishlistTab.run_search(search:GetText() or "")
    end)
    search:SetScript("OnEnterPressed", function()
        ns.WishlistTab.run_search(search:GetText() or "")
    end)
    ns.WishlistTab.search_box = search
    for i = 1, 4 do
        local result = button(frame, "Add", 168)
        result:SetPoint("TOPLEFT", 8 + (i - 1) * 176, -116)
        result:Hide()
        result:SetScript("OnClick", function()
            local added, err = ns.Wishlist.add_result(i, ns.WishlistTab.priority)
            if added == nil then
                say(err or "No result to add.")
            else
                say("Added from the journal.")
            end
        end)
        result_buttons[i] = result
    end

    local feedback = frame:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
    feedback:SetPoint("TOPLEFT", 8, -146)
    feedback:SetWidth(680)
    feedback:SetJustifyH("LEFT")
    ns.WishlistTab.feedback_text = feedback
    local note = frame:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
    note:SetPoint("TOPLEFT", 8, -164)
    note:SetWidth(680)
    note:SetJustifyH("LEFT")
    ns.WishlistTab.note_text = note

    label(frame, "Your wishes", 8, -188)
    for i = 1, MAX_LINES do
        local text = frame:CreateFontString(nil, "OVERLAY", font)
        text:SetPoint("TOPLEFT", 8, -208 - (i - 1) * 16)
        text:SetWidth(680)
        text:SetJustifyH("LEFT")
        texts[i] = text
    end
    hook_links()
    refresh()
end

if type(ns.Window) == "table" and type(ns.Window.register_tab) == "function" then
    ns.Window.register_tab("wishlist", build, refresh)
end

return ns.WishlistTab
