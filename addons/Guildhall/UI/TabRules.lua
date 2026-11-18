-- Rules tab for Guildhall (created 2026-11-17).
-- Purpose: every member can read the active rules. Officers get an Enable
-- button per row. Built the first time the tab is shown.

local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end

ns.RulesTab = { built = false, lines = {} }

local MAX_LINES = 8
local texts = {}

local function refresh()
    local rows = ns.Rules.list()
    local lines = {}
    local shown = math.min(#rows, MAX_LINES)
    for i = 1, shown do
        local row = rows[i]
        local state = row.enabled and "on" or "off"
        lines[#lines + 1] = state .. " " .. row.name .. " (" .. row.pay .. ")"
    end
    ns.RulesTab.lines = lines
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
end

ns.RulesTab.refresh = refresh

local function build(frame)
    ns.RulesTab.built = true
    local font = (ns.Theme and ns.Theme.font) or "GameFontNormal"
    for i = 1, MAX_LINES do
        local text = frame:CreateFontString(nil, "OVERLAY", font)
        text:SetPoint("TOPLEFT", 16, -40 - (i - 1) * 14)
        texts[i] = text
    end
    refresh()
end

if type(ns.Window) == "table" and type(ns.Window.register_tab) == "function" then
    ns.Window.register_tab("rules", build, refresh)
end

return ns.RulesTab
