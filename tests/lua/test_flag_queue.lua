-- Run: luajit tests/lua/test_flag_queue.lua <lovegame dir> <empty save dir>
-- Exercises Api:set_flag / flush / fetch_due against a stub love.filesystem.
local game_dir, save = arg[1], arg[2]
package.path = game_dir .. '/?.lua;' .. package.path

local function full(p) return save .. '/' .. p end
local function exists(p) local f = io.open(full(p), 'rb'); if f then f:close() return true end return false end
local function write(p, data) local f = assert(io.open(full(p), 'wb')); f:write(data); f:close() end
local function read(p) local f = io.open(full(p), 'rb'); local d = f:read('*a'); f:close(); return d end

love = {
  filesystem = {
    getSaveDirectory = function() return save end,
    createDirectory = function(p) os.execute("mkdir -p '" .. full(p) .. "'") end,
    getInfo = function(p) return exists(p) and { type = 'file' } or nil end,
    read = read,
    write = function(p, d) write(p, d); return true end,
    remove = function(p) return os.remove(full(p)) ~= nil end,
    getDirectoryItems = function() return {} end,
  },
}

local json = require('json')
local Api = require('api')

local failures = 0
local function check(cond, msg)
  if not cond then failures = failures + 1; print('FAIL: ' .. msg) else print('ok   ' .. msg) end
end

write('decks.json', json.encode({ __all__ = { { card_uuid = 'c1', flagged = false }, { card_uuid = 'c2' } } }))

local api = setmetatable({ queue = {}, api_key = 'k', tags = '', limit = 20, image_state = {} }, Api)
local sent, held = {}, {}
local reply_status = 0
function api:request(method, path, body, callback)
  sent[#sent + 1] = { method = method, path = path, body = body }
  if reply_status == 'hold' then held[#held + 1] = callback; return end
  callback(reply_status, reply_status == 200 and { cards = {} } or nil, nil)
end

-- 1. Offline: the change is queued, persisted, and written to the cached deck.
api:set_flag('c1', true)
check(sent[1].method == 'PATCH' and sent[1].path == '/api/v1/cards/c1.json', 'flag sent as PATCH to the card')
check(sent[1].body.flagged == true, 'PATCH body carries flagged=true')
check(#api.queue == 1 and api.queue[1].kind == 'flag', 'failed send stays queued')
check(json.decode(read('queue.json'))[1].flagged == true, 'queue persisted to disk')
check(json.decode(read('decks.json')).__all__[1].flagged == true, 'cached deck shows the new flag')

-- 2. Toggling again replaces the unsent change instead of piling up.
api:set_flag('c1', false)
check(#api.queue == 1 and api.queue[1].flagged == false, 'second toggle replaces the queued change')

-- 3. A deck fetched from the server keeps the unsent local flag.
api.flushing = true  -- keep the fetch from flushing the queue in this step
local fetched
function api:request(_, _, _, callback)
  callback(200, { cards = { { card_uuid = 'c1', flagged = true }, { card_uuid = 'c2', flagged = true } } })
end
api:fetch_due(function(cards) fetched = cards end, '')
check(fetched[1].flagged == false, 'pending flag overrides the server copy')
check(fetched[2].flagged == true, 'other cards keep the server flag')
api.flushing = false

-- 4. A change in flight is not replaced; the new one queues behind it.
function api:request(method, path, body, callback)
  sent[#sent + 1] = { method = method, path = path, body = body }
  held[#held + 1] = callback
end
api:flush()
api:set_flag('c1', true)
check(#api.queue == 2, 'in-flight change kept, new one queued behind it')

-- 5. Delivery drains the queue in order.
held[1](200)
check(#api.queue == 1 and api.queue[1].flagged == true, 'delivered change removed')
check(sent[#sent].body.flagged == true, 'next change sent after delivery')
held[2](200)
check(#api.queue == 0, 'queue empty after both deliveries')

if failures > 0 then os.exit(1) end
print('all flag-queue checks passed')
