-- Persistence checks for Guildhall (created 2026-11-19, T-050).
-- Purpose: prove SPEC-GUILDHALL §4/§11: a solo reload keeps the log's folds
-- (the live 2026-11-19 failure: a wishlist record vanished on /reload).
-- Invariant: every case runs in a fresh World with no peer traffic.
-- Note: ann:eval is the headless test client's sandboxed Lua seam (the same
-- API every Tests/*.lua file uses), not Python eval; it runs only in the VM.

test('wish_survives_solo_reload', function(ctx)
    local ann = ctx.world:client('Ann', 1)
    ctx.world:set_network({loss_rate = 0, duplicate_rate = 0})
    -- [2026-11-19 T-050] Author the wish record directly: wow_test runs under
    -- the FULL API index, whose item-existence stub refuses ids the minimal
    -- index leaves pending, so add_id is the driver tests' job (they cover it).
    -- This case proves the persistence seam: the record survives the reload.
    local now = ann:eval('return GetTime()')
    ann:eval(string.format(
        'Guildhall.Sync.author({a = "%s", s = 1, t = %d, '
        .. 'k = "wish.upsert", p = {who = "%s", item = 19019, priority = "upgrade"}, v = 1})',
        ann.full_name, now, ann.full_name))
    ann:reload()
    local rows = ann:eval('return Guildhall.Wishlist.mine()')
    assert_eq(#rows, 1, 'the wish survived the solo reload')
    assert_eq(rows[1].item, 19019, 'the persisted item id')
end)

test('board_and_event_survive_solo_reload', function(ctx)
    local ann = ctx.world:client('Ann', 1)
    ctx.world:set_network({loss_rate = 0, duplicate_rate = 0})
    local id = ann:eval('return Guildhall.Board.post("Raid Friday")')
    assert_true(id, 'the post returned an id')
    local now = ann:eval('return GetTime()')
    local event_id = ann:eval(string.format(
        'return Guildhall.Calendar.create("Raid Night", %d + 3600)', now))
    assert_true(event_id, 'the event returned an id')
    local before = ann:eval('return Guildhall.Sync.hash()')
    ann:reload()
    assert_eq(ann:eval('return Guildhall.Sync.hash()'), before,
        'the state hash is identical after a solo reload')
    local rows = ann:eval('return Guildhall.Board.rows()')
    assert_eq(#rows, 1, 'the post survived')
    assert_eq(rows[1].text, 'Raid Friday', 'the post text')
end)

test('log_is_aliased_into_the_saved_db', function(ctx)
    local ann = ctx.world:client('Ann', 1)
    assert_true(ann:eval('return GuildhallDB.log == Guildhall.Sync.log'),
        'the live log is the saved log, so the client flush carries it')
end)