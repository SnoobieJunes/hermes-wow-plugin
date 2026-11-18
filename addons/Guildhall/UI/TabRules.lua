-- Rules tab for Guildhall (created 2026-11-17, rebuilt 2026-11-18).
-- Purpose: a player can see what pays Marks, and an officer can turn a row
-- on or off. The previous tab printed "off" and had no control.
-- Invariants: loading this file creates no frames.

local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end

ns.RulesTab = {
    built = false,
    lines = {},
    feedback = "",
}

local MAX_LINES = 8
local texts = {}
local buttons = {}

local function refresh()
    local rows = ns.Rules.list()
    local lines = {}
    local shown = math.min(#rows, MAX_LINES)
    for i = 1, shown do
        local row = rows[i]
        local state = row.enabled and "ON" or "off"
        lines[#lines + 1] = state .. "  " .. row.name .. "  (" .. row.pay .. ")"
        local button = buttons[i]
        if button ~= nil then
            button:SetText(row.enabled and "Turn off" or "Turn on")
            button:Show()
            button.rule_id = row.id
            button.rule_on = row.enabled
        end
    end
    for i = shown + 1, #buttons do
        buttons[i]:Hide()
    end
    ns.RulesTab.lines = lines
    if ns.RulesTab.feedback_text ~= nil then
        ns.RulesTab.feedback_text:SetText(ns.RulesTab.feedback or "")
    end
end

ns.RulesTab.refresh = refresh

-- [2026-11-18 T-067] The button and a test call the same function, so a
-- click is not a hidden path.
function ns.RulesTab.toggle(id, is_on)
    local ok, err
    if is_on then
        ok, err = ns.Rules.disable(id)
    else
        ok, err = ns.Rules.enable(id)
    end
    if ok == nil then
        if err == "not-allowed" then
            ns.RulesTab.feedback = "Only an officer can change rules."
        else
            ns.RulesTab.feedback = err or "Could not change that rule."
        end
    else
        ns.RulesTab.feedback = ""
    end
    refresh()
    return ok, err
end

local function build(frame)
    ns.RulesTab.built = true
    local font = (ns.Theme and ns.Theme.font) or "GameFontNormal"
    local theme = ns.Theme or {}
    local templates = theme.templates or {}
    local title = frame:CreateFontString(nil, "OVERLAY", font)
    title:SetPoint("TOPLEFT", 8, -8)
    title:SetText("What pays Marks")
    local hint = frame:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
    hint:SetPoint("TOPLEFT", 8, -26)
    hint:SetWidth(520)
    hint:SetJustifyH("LEFT")
    hint:SetText("Off until an officer turns a row on. Dungeon and battleground pay nothing until then.")
    for i = 1, MAX_LINES do
        local text = frame:CreateFontString(nil, "OVERLAY", font)
        text:SetPoint("TOPLEFT", 8, -52 - (i - 1) * 26)
        text:SetWidth(360)
        text:SetJustifyH("LEFT")
        texts[i] = text
        local button = CreateFrame("Button", nil, frame, templates.button or "UIPanelButtonTemplate")
        button:SetSize(88, 22)
        button:SetPoint("TOPLEFT", 380, -50 - (i - 1) * 26)
        button:SetText("Turn on")
        button:SetScript("OnClick", function(self)
            ns.RulesTab.toggle(self.rule_id, self.rule_on)
        end)
        buttons[i] = button
    end
    local feedback = frame:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
    feedback:SetPoint("BOTTOMLEFT", 8, 8)
    feedback:SetWidth(520)
    feedback:SetJustifyH("LEFT")
    ns.RulesTab.feedback_text = feedback
    refresh()
end

if type(ns.Window) == "table" and type(ns.Window.register_tab) == "function" then
    ns.Window.register_tab("rules", build, refresh)
end

return ns.RulesTab
