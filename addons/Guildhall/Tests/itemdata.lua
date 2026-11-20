-- Item-data seam checks for Guildhall (created 2026-11-19, T-071).
-- Purpose: prove SPEC-GUILDHALL §8.9/§11 headlessly: lazy chunked load,
-- search + filters, staleness surfacing, journal fallback note, and that
-- pack bytes never enter Sync. Fresh World per case.
-- Note: ann:eval is the headless test client's sandboxed Lua seam (the same
-- API every Tests/*.lua file uses), not Python eval; it runs only in the VM.

test('empty_pack_degrades_to_journal', function(ctx)
    local ann = ctx.world:client('Ann', 1)
    assert_eq(ann:eval('return Guildhall.ItemData.available()'), false, 'no pack shipped')
    ann:eval('Guildhall.ItemData.load()')
    assert_eq(ann:eval('return Guildhall.ItemData.state'), 'empty', 'empty state')
    local note = ann:eval('return Guildhall.ItemData.note()')
    assert_true(string.find(note, 'journal', 1, true), 'the note names the journal fallback')
end)

test('injected_pack_loads_and_searches', function(ctx)
    local ann = ctx.world:client('Ann', 1)
    ann:eval([[
        Guildhall.ItemPacks.items = {
            version = 'test', namespace = 'static-test', build = '1.60.1.70888',
            generated = '2026-11-19', count = 2,
            chunks = { function() return {
                [19019] = {n = 'Thunderfury, Blessed Blade of the Windseeker',
                           l = 60, r = 60, q = 4, c = 2, s = 7, t = 'WEAPONMAINHAND'},
                [1282] = {n = 'Sparkmetal Coif', l = 33, r = 28, q = 2, c = 4, s = 3, t = 'HEAD'},
            } end },
        }
    ]])
    ann:eval('Guildhall.ItemData.load()')
    ctx.world:advance(1)
    assert_eq(ann:eval('return Guildhall.ItemData.state'), 'ready', 'loaded')
    local total = ann:eval('return select(2, Guildhall.ItemData.search("thunder"))')
    assert_eq(total, 1, 'substring search finds Thunderfury')
    local row = ann:eval('return Guildhall.ItemData.get(19019)')
    assert_eq(row.q, 4, 'the row carries quality')
    -- ItemData authors no records: no pack byte can reach the sync wire.
    assert_eq(ann:eval('return #Guildhall.Sync.authored'), 0, 'no authored records')
    assert_eq(ann:eval('return Guildhall.Sync.log.count'), 0, 'the log stays empty')
end)