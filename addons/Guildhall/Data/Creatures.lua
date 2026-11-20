-- Placeholder creature pack for Guildhall (created 2026-11-19, T-071).
-- Hand-written stub, NOT a generated pack: wow_data install replaces this
-- file. Static creature coverage is partial (T-069); QuestieDB's runtime
-- API (T-075) supplies zone/area spawn data when installed. Ships empty.
local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end
ns.ItemPacks = ns.ItemPacks or {}
ns.ItemPacks.creatures = {
    version = "placeholder",
    namespace = "",
    build = "",
    generated = "",
    count = 0,
    chunks = {},
}
return ns.ItemPacks.creatures