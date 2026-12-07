-- Talks to the CalmCards /api/v1 review endpoints through the background
-- worker in net_thread.lua, and keeps an offline queue of ratings and flag
-- changes on disk.

local json = require('json')

local QUEUE_FILE = 'queue.json'
local CACHE_FILE = 'cards.json'
local DECKS_CACHE_FILE = 'decks.json'
local TAGS_CACHE_FILE = 'tags.json'
local PAIRING_FILE = 'pairing.json'
-- Server URL (and optional API key) entered on the setup page.
local SERVER_FILE = 'server.json'
-- Card images, cached by content hash (the server never changes them).
local IMAGE_DIR = 'images'

local Api = {}
Api.__index = Api

local function read_json(path, fallback)
  if not love.filesystem.getInfo(path) then return fallback end
  local ok, value = pcall(json.decode, love.filesystem.read(path))
  if ok and value ~= nil then return value end
  return fallback
end

local function write_json(path, value)
  love.filesystem.write(path, json.encode(value))
end

local function read_decks()
  local decks = read_json(DECKS_CACHE_FILE, {})
  return type(decks) == 'table' and decks or {}
end

local function url_encode(s)
  return (s:gsub('[^%w%-_%.~,]', function(c) return string.format('%%%02X', c:byte()) end))
end

local function build_headers(api_key)
  local headers = {
    'Content-Type: application/json',
    'Accept: application/json',
    'User-Agent: calmcards-love2d/1.0',
  }
  if api_key then table.insert(headers, 1, 'Authorization: Bearer ' .. api_key) end
  return table.concat(headers, '\n')
end

local function normalize_url(url)
  return (url:gsub('/+$', ''))
end

-- The key saved by QR pairing, if it was issued by the server at `url`.
function Api.load_saved_key(url)
  local saved = read_json(PAIRING_FILE, nil)
  if type(saved) == 'table' and type(saved.api_key) == 'string' and saved.api_key ~= ''
      and saved.url == normalize_url(url) then
    return saved.api_key
  end
  return nil
end

function Api.save_key(url, api_key)
  write_json(PAIRING_FILE, { url = normalize_url(url), api_key = api_key })
end

-- { url, api_key? } saved by the setup page, or nil.
function Api.load_server()
  local saved = read_json(SERVER_FILE, nil)
  if type(saved) == 'table' and type(saved.url) == 'string' and saved.url ~= '' then
    if type(saved.api_key) ~= 'string' or saved.api_key == '' then saved.api_key = nil end
    return saved
  end
  return nil
end

function Api.save_server(url, api_key)
  write_json(SERVER_FILE, { url = normalize_url(url), api_key = api_key })
end

local function valid_hash(hash)
  return type(hash) == 'string' and #hash == 64 and not hash:find('[^0-9a-f]')
end

local function image_path(hash)
  return IMAGE_DIR .. '/' .. hash
end

-- Forget the paired key plus everything cached for that account.
function Api.forget_saved_key()
  for _, path in ipairs({ PAIRING_FILE, QUEUE_FILE, CACHE_FILE, DECKS_CACHE_FILE, TAGS_CACHE_FILE }) do
    love.filesystem.remove(path)
  end
  for _, name in ipairs(love.filesystem.getDirectoryItems(IMAGE_DIR)) do
    love.filesystem.remove(IMAGE_DIR .. '/' .. name)
  end
end

-- config.api_key may be nil while the device is waiting to be paired.
function Api.new(config)
  local self = setmetatable({}, Api)
  self.base_url = normalize_url(config.url)
  self.api_key = config.api_key
  self.headers = build_headers(config.api_key)
  self.anon_headers = build_headers(nil)
  self.tags = config.tags or ''
  self.limit = tonumber(config.limit) or 20
  self.next_id = 0
  self.callbacks = {}
  self.queue = read_json(QUEUE_FILE, {})
  self.flushing = false
  self.online = nil         -- nil = unknown, true/false after the first request
  self.auth_failed = false
  self.image_state = {}     -- hash -> 'loading' | 'failed' (cached files need no entry)
  love.filesystem.createDirectory(IMAGE_DIR)

  self.requests = love.thread.getChannel('calmcards_req')
  self.responses = love.thread.getChannel('calmcards_resp')
  self.thread = love.thread.newThread('net_thread.lua')
  self.thread:start()
  return self
end

function Api:set_api_key(api_key)
  self.api_key = api_key
  self.headers = build_headers(api_key)
  self.auth_failed = false
end

function Api:clear_local_state()
  self:set_api_key(nil)
  self.queue = {}
  self.callbacks = {}
  self.flushing = false
  self.online = nil
end

-- `out` (optional): save-directory-relative file the body is downloaded to.
function Api:request(method, path, body, callback, anonymous, out)
  self.next_id = self.next_id + 1
  self.callbacks[self.next_id] = callback
  self.requests:push({
    id = self.next_id,
    method = method,
    url = self.base_url .. path,
    headers = anonymous and self.anon_headers or self.headers,
    body = body and json.encode(body) or '',
    out = out and (love.filesystem.getSaveDirectory() .. '/' .. out) or nil,
  })
end

-- Pump finished responses into their callbacks: callback(status, data, err).
function Api:update()
  local err = self.thread:getError()
  if err then error('network thread crashed: ' .. err) end

  while true do
    local resp = self.responses:pop()
    if not resp then break end
    local callback = self.callbacks[resp.id]
    self.callbacks[resp.id] = nil

    local data, problem
    if resp.download then
      -- Image downloads: the body went to disk; only the status matters.
      if resp.status ~= 0 then self.online = true end
    elseif resp.status == 0 then
      self.online = false
      problem = resp.body
    else
      self.online = true
      local ok, decoded = pcall(json.decode, resp.body)
      if ok then data = decoded end
      if resp.status == 401 then
        self.auth_failed = true
        problem = 'API key rejected (401).'
      elseif resp.status >= 400 then
        problem = (data and data.error) or ('HTTP ' .. resp.status)
      end
    end
    if callback then callback(resp.status, data, problem) end
  end
end

-- Ask the server for a pairing code: callback(status, data, problem).
function Api:pair_start(device_name, callback)
  self:request('POST', '/api/v1/pair', { device_name = device_name }, callback, true)
end

-- Poll a pairing request: 202 pending, 200 approved, 403 denied, 410 expired.
function Api:pair_poll(device_token, callback)
  self:request('POST', '/api/v1/pair/poll', { device_token = device_token }, callback, true)
end

function Api:fetch_tags(callback)
  self:request('GET', '/api/v1/tags.json', nil, function(status, data, problem)
    if status == 200 and data and data.tags then
      write_json(TAGS_CACHE_FILE, data.tags)
      callback(data.tags, nil, false)
    else
      local cached = read_json(TAGS_CACHE_FILE, {})
      callback(cached, problem or 'could not load tags', true)
    end
  end)
end

-- Flag changes still in the queue win over what the server (or the cache)
-- says, so a card doesn't flip back while its change is unsent.
function Api:apply_pending_flags(cards)
  if type(cards) ~= 'table' then return end
  local pending = {}
  for _, item in ipairs(self.queue) do
    if item.kind == 'flag' then pending[item.card_uuid] = item.flagged end
  end
  for _, card in ipairs(cards) do
    if type(card) == 'table' and pending[card.card_uuid] ~= nil then
      card.flagged = pending[card.card_uuid]
    end
  end
end

-- Cards that only make sense in a browser (chord diagrams, maths, HTML
-- layouts) are skipped: the server leaves them out when asked, and this also
-- drops any that still arrive (an older server, or a deck cached before).
local function without_browser_cards(cards)
  if type(cards) ~= 'table' then return cards end
  local kept = {}
  for _, card in ipairs(cards) do
    if not (type(card) == 'table' and card.needs_browser == true) then kept[#kept + 1] = card end
  end
  return kept
end

function Api:fetch_due(callback, selected_tag)
  local path = '/api/v1/review/due.json?skip_browser=1&limit=' .. self.limit
  local tags = selected_tag or self.tags
  local cache_key = tags ~= '' and tags or '__all__'
  if tags ~= '' then path = path .. '&tags=' .. url_encode(tags) end
  self:request('GET', path, nil, function(status, data, problem)
    if status == 200 and data and data.cards then
      data.cards = without_browser_cards(data.cards)
      self:apply_pending_flags(data.cards)
      local decks = read_decks()
      decks[cache_key] = data.cards
      write_json(DECKS_CACHE_FILE, decks)
      self:prune_images()
      self:prefetch_images(data.cards)
      callback(data.cards, nil, false)
    else
      local cached = read_decks()[cache_key]
      if not cached and cache_key == '__all__' then
        cached = read_json(CACHE_FILE, nil)
      end
      cached = without_browser_cards(cached)
      self:apply_pending_flags(cached)
      self:prefetch_images(cached)  -- fills gaps if we're only briefly offline
      callback(cached, problem or 'could not load cards', cached ~= nil)
    end
  end)
end

-- Image cache ---------------------------------------------------------------

-- 'ready' (file on disk), 'loading', 'failed', or 'missing' (not requested).
function Api:image_status(hash)
  if not valid_hash(hash) then return 'failed' end
  if love.filesystem.getInfo(image_path(hash), 'file') then return 'ready' end
  return self.image_state[hash] or 'missing'
end

function Api.image_path(hash)
  return image_path(hash)
end

-- Download the device variant of `hash` unless it is cached or in flight.
function Api:fetch_image(hash)
  if self:image_status(hash) ~= 'missing' or not self.api_key then return end
  self.image_state[hash] = 'loading'
  self:request('GET', '/api/v1/media/' .. hash .. '?variant=device', nil, function(status)
    if status == 200 and love.filesystem.getInfo(image_path(hash), 'file') then
      self.image_state[hash] = nil
    elseif status == 0 then
      self.image_state[hash] = nil   -- offline: try again on the next prefetch
    else
      self.image_state[hash] = 'failed'
    end
  end, false, image_path(hash))
end

-- Queue every image of every card so the deck still has them offline.
function Api:prefetch_images(cards)
  for _, card in ipairs(cards or {}) do
    for _, image in ipairs(type(card.images) == 'table' and card.images or {}) do
      if type(image) == 'table' then self:fetch_image(image.hash) end
    end
  end
end

-- Hashes referenced by any deck kept for offline use (decks.json, plus the
-- legacy cards.json), so switching tags offline still has its images.
local function referenced_hashes()
  local keep = {}
  local function add(cards)
    if type(cards) ~= 'table' then return end
    for _, card in ipairs(cards) do
      if type(card) == 'table' and type(card.images) == 'table' then
        for _, image in ipairs(card.images) do
          if type(image) == 'table' and valid_hash(image.hash) then keep[image.hash] = true end
        end
      end
    end
  end
  for _, cards in pairs(read_decks()) do add(cards) end
  add(read_json(CACHE_FILE, nil))
  return keep
end

-- Delete cached images no offline deck references, plus leftovers from
-- interrupted downloads. Call only after a successful online deck load (the
-- new deck must already be in decks.json). Downloads in flight are spared.
function Api:prune_images()
  local keep = referenced_hashes()
  for _, name in ipairs(love.filesystem.getDirectoryItems(IMAGE_DIR)) do
    local hash = name:match('^(%x+)%.part$') or name
    local in_flight = self.image_state[hash] == 'loading'
    if not in_flight and not (keep[name] and valid_hash(name)) then
      love.filesystem.remove(IMAGE_DIR .. '/' .. name)
      if self.image_state[hash] == 'failed' and not keep[hash] then self.image_state[hash] = nil end
    end
  end
end

function Api:forget_cached(card_uuid)
  local decks = read_decks()
  for _, cached in pairs(decks) do
    if type(cached) == 'table' then
      for i = #cached, 1, -1 do
        if cached[i].card_uuid == card_uuid then table.remove(cached, i) end
      end
    end
  end
  write_json(DECKS_CACHE_FILE, decks)
end

-- Flag or unflag a card. Queued like a rating, so it survives going offline;
-- an unsent earlier change to the same card is replaced.
function Api:set_flag(card_uuid, flagged)
  for i = #self.queue, 1, -1 do
    local item = self.queue[i]
    local in_flight = i == 1 and self.flushing
    if item.kind == 'flag' and item.card_uuid == card_uuid and not in_flight then
      table.remove(self.queue, i)
    end
  end
  self.queue[#self.queue + 1] = { kind = 'flag', card_uuid = card_uuid, flagged = flagged }
  write_json(QUEUE_FILE, self.queue)

  local decks = read_decks()
  for _, cached in pairs(decks) do
    if type(cached) == 'table' then
      for _, card in ipairs(cached) do
        if card.card_uuid == card_uuid then card.flagged = flagged end
      end
    end
  end
  write_json(DECKS_CACHE_FILE, decks)
  self:flush()
end

-- Record a rating. It is persisted first, then sent; failures stay queued.
function Api:rate(card_uuid, rating)
  self.queue[#self.queue + 1] = {
    card_uuid = card_uuid,
    rating = rating,
    reviewed_at = os.date('!%Y-%m-%dT%H:%M:%SZ'),
    offline = false,
  }
  write_json(QUEUE_FILE, self.queue)
  self:forget_cached(card_uuid)
  self:flush()
end

-- Send queued changes one at a time, oldest first, so FSRS sees ratings in order.
function Api:flush()
  if self.flushing or self.auth_failed or not self.api_key or #self.queue == 0 then return end
  self.flushing = true
  local item = self.queue[1]

  local method, path, body
  if item.kind == 'flag' then
    method, path = 'PATCH', '/api/v1/cards/' .. url_encode(item.card_uuid) .. '.json'
    body = { flagged = item.flagged }
  else
    -- Ratings sent straight away use the server's clock. Only ratings that were
    -- stuck offline carry the device timestamp (handheld clocks drift).
    method, path = 'POST', '/api/v1/review/' .. url_encode(item.card_uuid) .. '.json'
    body = { rating = item.rating }
    if item.offline then body.reviewed_at = item.reviewed_at end
  end

  self:request(method, path, body, function(status)
    self.flushing = false
    local keep = status == 0 or status == 401 or status == 408 or
      status == 425 or status == 429 or status >= 500
    if keep then
      for _, queued in ipairs(self.queue) do queued.offline = true end
    else
      -- Delivered, or permanently rejected (404 deleted card, 409 stale, 400).
      table.remove(self.queue, 1)
    end
    write_json(QUEUE_FILE, self.queue)
    if not keep then self:flush() end
  end)
end

function Api:pending()
  return #self.queue
end

function Api:shutdown()
  self.requests:push('quit')
end

return Api
