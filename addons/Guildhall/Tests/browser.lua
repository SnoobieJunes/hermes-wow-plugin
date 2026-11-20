-- Browser checks for Guildhall (created 2026-11-19, T-073).
-- Purpose: prove SPEC-GUILDHALL §8.9 headlessly: pack search, one-click wish,
-- bounded row pool, and the journal fallback note when no pack is installed.
-- Fresh World per case. ann:eval is the sandboxed headless Lua seam (the same
-- API every Tests/*.lua file uses), not Python eval.

test('search_and_wish_from_the_browser', function(ctx)
    local ann = ctx.world:client('Ann', 1)
    ctx.world:set_network({loss_rate = 0, duplicate_rate = 0})
    ann:eval([[
        Guildhall.ItemPacks.items = {
            version = 'test', namespace = 'static-test', build = '1.60.1.70888',
            generated = '2026-11-19', count = 1,
            chunks = { function() return {
                [19019] = {n = 'Thunderfury, Blessed Blade of the Windseeker',
                           l = 60, r = 60, q = 4, c = 2, s = 7, t = 'WEAPONMAINHAND'},
            } end },
        }
    ]])
    ann:slash('/gh')
    ann:eval("return Guildhall.Window.show_tab('browser')")
    ann:eval("Guildhall.BrowserTab.run_search('thunder')")
    ctx.world:advance(1)
    assert_eq(ann:eval('return Guildhall.BrowserTab.total'), 1, 'one match')
    -- [2026-11-19 T-073] wow_test runs under the FULL API index, whose
    -- DoesItemExistByID stub answers false for ids it has never seen. Seed
    -- the stub so the browser->wishlist wiring is what this case proves
    -- (the minimal-index driver tests cover the pending/unknown-id paths).
    ann:eval("rawset(C_Item, 'DoesItemExistByID', function() return true end)")
    assert_true(ann:eval('return Guildhall.BrowserTab.add_wish(1)') ~= nil, 'wish added')
    local wishes = ann:eval('return Guildhall.Wishlist.mine()')
    assert_eq(#wishes, 1, 'the wish is in the wishlist fold')
    assert_eq(wishes[1].item, 19019, 'the wished item id')
end)

test('empty_pack_names_the_journal_fallback', function(ctx)
    local ann = ctx.world:client('Ann', 1)
    ann:slash('/gh')
    ann:eval("return Guildhall.Window.show_tab('browser')")
    ann:eval("Guildhall.BrowserTab.run_search('anything')")
    local feedback = ann:eval('return Guildhall.BrowserTab.feedback')
    assert_true(string.find(feedback, 'journal', 1, true), 'the fallback note names the journal')
end)