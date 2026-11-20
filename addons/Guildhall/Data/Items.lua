-- Placeholder item pack for Guildhall (created 2026-11-19, T-071).
-- Hand-written stub, NOT a generated pack: wow_data install replaces this
-- file with the real catalog. TOC-listed, so a replacement needs only /reload.
-- Ships empty so the TOC is valid before the first sync; ItemData.available()
-- is false and the wishlist picker degrades to the journal and says so.
local _, ns = ...
if type(ns) ~= "table" then
    ns = {}
end
ns.ItemPacks = ns.ItemPacks or {}
ns.ItemPacks.items = {
    version = "placeholder",
    namespace = "",
    build = "",
    generated = "",
    count = 0,
    chunks = {},
}
return ns.ItemPacks.items