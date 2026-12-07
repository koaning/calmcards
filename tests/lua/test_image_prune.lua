-- Run: luajit tests/lua/test_image_prune.lua <lovegame dir> <empty save dir>
-- Exercises Api:fetch_due's image-cache pruning against a stub love.filesystem.
local game_dir, save = arg[1], arg[2]
package.path = game_dir .. '/?.lua;' .. package.path

local function full(p) return save .. '/' .. p end
local function exists(p) local f = io.open(full(p), 'rb'); if f then f:close() return true end return false end
local function write(p, data) local f = assert(io.open(full(p), 'wb')); f:write(data); f:close() end

love = {
  filesystem = {
    getSaveDirectory = function() return save end,
    createDirectory = function(p) os.execute("mkdir -p '" .. full(p) .. "'") end,
    getInfo = function(p) return exists(p) and { type = 'file' } or nil end,
    read = function(p) local f = io.open(full(p), 'rb'); local d = f:read('*a'); f:close(); return d end,
    write = function(p, d) write(p, d); return true end,
    remove = function(p) return os.remove(full(p)) ~= nil end,
    getDirectoryItems = function(p)
      local items, pipe = {}, io.popen("ls -A '" .. full(p) .. "' 2>/dev/null")
      for line in pipe:lines() do items[#items + 1] = line end
      pipe:close()
      return items
    end,
  },
}

local json = require('json')
local Api = require('api')

local function h(c) return string.rep(c, 64) end
local A, B, C, E, F = h('a'), h('b'), h('c'), h('e'), h('f')
local function card(hash) return { card_uuid = hash:sub(1, 4), images = { { side = 'front', hash = hash } } } end

love.filesystem.createDirectory('images')
write('decks.json', json.encode({ python = { card(A) } }))  -- another tag's offline deck
write('cards.json', json.encode({ card(C) }))                -- legacy offline cache
for _, name in ipairs({ A, B, C, F, h('d') .. '.part', E .. '.part', 'not-a-hash' }) do
  write('images/' .. name, 'x')
end

local api = setmetatable({ image_state = { [E] = 'loading', [B] = 'failed' }, queue = {}, api_key = 'k', tags = '', limit = 20 }, Api)
local downloads = {}
local next_status, next_data = 0, nil
function api:request(_, path, _, callback, _, out)
  if out then downloads[#downloads + 1] = path; return end
  callback(next_status, next_data, next_status == 0 and 'offline' or nil)
end

local failures = 0
local function check(cond, msg)
  if not cond then failures = failures + 1; print('FAIL: ' .. msg) else print('ok   ' .. msg) end
end

-- 1. Offline load (served from cache): nothing is pruned.
next_status = 0
api:fetch_due(function() end, 'python')
check(exists('images/' .. B) and exists('images/' .. h('d') .. '.part') and exists('images/not-a-hash'),
  'offline load prunes nothing')

-- 2. Successful online load of the "all" deck, which references F only.
next_status, next_data = 200, { cards = { card(F) } }
api:fetch_due(function() end, '')
check(exists('images/' .. F), 'image of the new deck kept')
check(exists('images/' .. A), 'image of another cached deck (decks.json) kept')
check(exists('images/' .. C), 'image of legacy cards.json deck kept')
check(not exists('images/' .. B), 'unreferenced image removed')
check(api.image_state[B] == nil, 'failed state of pruned image forgotten')
check(not exists('images/' .. h('d') .. '.part'), 'stray .part from interrupted download removed')
check(exists('images/' .. E .. '.part'), '.part of a download still in flight kept')
check(not exists('images/not-a-hash'), 'junk file removed')
check(#downloads == 0, 'cached image of the new deck is not downloaded again')

-- 3. Cards that need a browser are asked to be skipped, and dropped if they arrive.
local paths = {}
local plain_request = api.request
function api:request(method, path, body, callback, ...)
  paths[#paths + 1] = path
  return plain_request(self, method, path, body, callback, ...)
end
local got
next_status, next_data = 200, { cards = { card(F), { card_uuid = 'chord', needs_browser = true } } }
api:fetch_due(function(cards) got = cards end, '')
check(paths[1]:find('skip_browser=1', 1, true) ~= nil, 'asks the server to skip browser cards')
check(#got == 1 and got[1].card_uuid == F:sub(1, 4), 'drops browser cards the server still sends')

write('decks.json', json.encode({ python = { card(A), { card_uuid = 'chord', needs_browser = true } } }))
next_status = 0
api:fetch_due(function(cards) got = cards end, 'python')
check(#got == 1 and got[1].card_uuid == A:sub(1, 4), 'drops browser cards from an older cached deck')

if failures > 0 then os.exit(1) end
print('all image-prune checks passed')
