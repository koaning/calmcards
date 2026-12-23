-- CalmCards for LÖVE: review due cards from a CalmCards server on a handheld.
--
-- Controls (gamepad / keyboard):
--   A / Space / Enter      show answer, then confirm the selected rating
--   D-pad left/right       pick a rating        (or keys 1-4 to rate directly)
--   D-pad up/down          scroll long cards
--   (the D-pad also works when a pad sends it as the left stick or a hat)
--   R1 / F                 flag or unflag the card
--   Start / R              choose a practice tag
--   B / Backspace          back (settings, unpair confirmation)
--   Select / Escape        quit
--
-- The server URL comes from CALMCARDS_URL, the setup page (setup_server.lua:
-- a phone on the same Wi-Fi scans a QR code and types it in), or `url = ...`
-- in config.txt; there is no built-in default. Without an API key the app
-- pairs itself: it shows a QR code for the server's /pair page and polls until
-- the user approves it on their phone.

local Api = require('api')
local UI = require('menu_ui')
local qr = require('qr')
local socket_ok, socket = pcall(require, 'socket')
local RichText = require('rich_text')
local PadDirs = require('pad_dirs')

local RATINGS = { 'Again', 'Hard', 'Good', 'Easy' }
local FONT_SIZES = { 28, 24, 21, 18, 15 }
local RESYNC_SECONDS = 30
local PLACEHOLDER_KEY = 'rc_replace_with_your_api_key'
local OFFLINE_RETRY_SECONDS = 5
local TAG_DOT_COLORS = {
  UI.COLORS.mario_blue,
  UI.COLORS.mario_green,
  UI.COLORS.mario_orange,
  UI.COLORS.mario_red,
}

local state = {
  mode = 'loading',   -- loading | setup | pair | settings | unpair_confirm | tag_select | front | back | done | error
  deck = {},
  card = nil,
  tag_options = {},
  tag_index = 1,
  active_tag = '',
  selected = 3,       -- index into RATINGS, defaults to Good
  scroll = 0,
  max_scroll = 0,
  message = nil,
  offline_deck = false,
  reviewed = 0,
  deck_total = 0, -- distinct cards in the loaded deck
  deck_done = 0,  -- of those, cards rated something other than Again
}
local api
local bold_fonts = {}
local reg_fonts = {}
local title_font, menu_font, body_font, sub_font, badge_font, small_font, key_font
local resync_timer = 0
local initial_tag = ''
local elapsed = 0
local pointer_y_anim = nil
local config
-- QR pairing progress. status: requesting | waiting | expired | denied | offline
local pair = nil
-- Decoded card images: hash -> love Image, or false if the file won't decode.
local loaded_images = {}
-- Laid-out card text, keyed by size, width and text; cleared per card.
local layout_cache = {}
local IMAGE_GAP = 10

local function trim(s) return (s:gsub('^%s+', ''):gsub('%s+$', '')) end

local function present(value)
  return value ~= nil and value ~= '' and value ~= PLACEHOLDER_KEY
end

local function read_config_file()
  if not love.filesystem.getInfo('config.txt') then return nil end
  local values = {}
  for line in love.filesystem.lines('config.txt') do
    line = trim(line)
    if line ~= '' and not line:match('^#') then
      local key, value = line:match('^([%w_]+)%s*=%s*(.-)$')
      if key then values[key:lower()] = value end
    end
  end
  return values
end

-- Resolve url + key. The URL comes from the environment, then the setup page
-- (server.json), then config.txt; url_source says which. Explicit keys win;
-- otherwise use the key saved by QR pairing. key_source is 'demo', 'env',
-- 'setup', 'file', 'paired', or nil when the device still needs to pair.
local function load_config()
  local demo_url = os.getenv('CALMCARDS_DEMO_URL')
  if present(demo_url) then
    return { url = demo_url, api_key = 'demo', limit = '20', key_source = 'demo' }
  end

  local result
  local live_url = os.getenv('CALMCARDS_URL')
  if present(live_url) then
    result = {
      url = live_url,
      tags = os.getenv('CALMCARDS_TAGS') or '',
      limit = os.getenv('CALMCARDS_LIMIT') or '20',
    }
    result.url_source = 'env'
    local env_key = os.getenv('CALMCARDS_API_KEY')
    if present(env_key) then
      result.api_key, result.key_source = env_key, 'env'
    end
  else
    result = read_config_file() or {}
    local saved = Api.load_server()
    if saved then
      result.url, result.url_source = saved.url, 'setup'
      result.api_key = saved.api_key
      result.key_source = saved.api_key and 'setup' or nil
    elseif present(result.url) then
      result.url_source = 'file'
      if present(result.api_key) then
        result.key_source = 'file'
      else
        result.api_key = nil
      end
    else
      return {}
    end
  end

  if not result.api_key then
    local saved = Api.load_saved_key(result.url)
    if saved then result.api_key, result.key_source = saved, 'paired' end
  end
  return result
end

local function device_name()
  local name = os.getenv('CALMCARDS_DEVICE_NAME')
  if present(name) then return name end
  return 'CalmCards for LÖVE (' .. love.system.getOS() .. ')'
end

local function font_bold(size)
  if not bold_fonts[size] then
    if love.filesystem.getInfo('font.ttf') then
      bold_fonts[size] = love.graphics.newFont('font.ttf', size)
    else
      bold_fonts[size] = love.graphics.newFont(size)
    end
  end
  return bold_fonts[size]
end

local function font_regular(size)
  if not reg_fonts[size] then
    if love.filesystem.getInfo('font_regular.ttf') then
      reg_fonts[size] = love.graphics.newFont('font_regular.ttf', size)
    elseif love.filesystem.getInfo('font.ttf') then
      reg_fonts[size] = love.graphics.newFont('font.ttf', size)
    else
      reg_fonts[size] = love.graphics.newFont(size)
    end
  end
  return reg_fonts[size]
end

local function card_text(card, side)
  return card[side .. '_text'] or card[side] or ''
end

local function card_images(card, side)
  local out = {}
  if not card or type(card.images) ~= 'table' then return out end
  for _, image in ipairs(card.images) do
    if type(image) == 'table' and image.side == side then out[#out + 1] = image end
  end
  return out
end

-- Keep only the current card's images in GPU memory.
local function release_images(keep_card)
  local keep = {}
  for _, side in ipairs({ 'front', 'back' }) do
    for _, image in ipairs(card_images(keep_card, side)) do keep[image.hash] = true end
  end
  for hash, handle in pairs(loaded_images) do
    if not keep[hash] then
      if handle then handle:release() end
      loaded_images[hash] = nil
    end
  end
end

local function next_card()
  state.card = table.remove(state.deck, 1)
  release_images(state.card)
  layout_cache = {}
  state.scroll = 0
  state.max_scroll = 0
  state.selected = 3
  if state.card then
    state.mode = os.getenv('CALMCARDS_AUTO_REVEAL') and 'back' or 'front'
  else
    state.mode = 'done'
  end
end

local function reload()
  state.mode = 'loading'
  state.message = nil
  api:flush()
  api:fetch_due(function(cards, problem, from_cache)
    if cards and #cards > 0 then
      state.deck = cards
      state.deck_total, state.deck_done = #cards, 0
      state.offline_deck = from_cache
      state.message = from_cache and ('Offline: using cached cards (' .. tostring(problem) .. ')') or nil
      next_card()
    elseif cards then
      state.deck = {}
      state.deck_total, state.deck_done = 0, 0
      state.offline_deck = from_cache
      state.message = from_cache and problem or nil
      next_card()
    else
      state.mode = 'error'
      state.message = problem
    end
  end, state.active_tag)
end

local function show_tag_menu(preserve_message)
  state.card = nil
  state.deck = {}
  state.mode = 'tag_select'
  pointer_y_anim = nil
  if not preserve_message then state.message = nil end
end

-- Device settings live behind their own menu so a destructive action like
-- unpairing can't be hit by scrolling past the last tag.
local open_setup

-- The server can be changed on the device unless CALMCARDS_URL pins it.
local function can_change_server()
  return config.url_source ~= 'env' and config.key_source ~= 'demo'
end

local function settings_options()
  local options = { { label = 'Back', action = 'back' } }
  if can_change_server() then
    options[#options + 1] = { label = 'Change server', action = 'setup' }
  end
  if config.key_source == 'paired' then
    options[#options + 1] = { label = 'Unpair this device', action = 'unpair' }
  end
  return options
end

local function show_settings()
  state.mode = 'settings'
  state.settings_options = settings_options()
  state.settings_index = 1
  pointer_y_anim = nil
end

local function select_setting()
  local option = state.settings_options[state.settings_index]
  if option.action == 'unpair' then
    state.mode = 'unpair_confirm'
  elseif option.action == 'setup' then
    open_setup()
  else
    show_tag_menu()
  end
end

local function select_tag()
  local option = state.tag_options[state.tag_index]
  if not option then return end
  if option.action == 'settings' then
    show_settings()
    return
  end
  state.active_tag = option.value
  reload()
end

local function load_tags()
  state.mode = 'loading'
  api:fetch_tags(function(tags, problem, from_cache)
    state.tag_options = { { label = 'All due cards', value = '' } }
    for _, tag in ipairs(tags or {}) do
      state.tag_options[#state.tag_options + 1] = { label = tag, value = tag }
    end
    if #settings_options() > 1 then
      state.tag_options[#state.tag_options + 1] = { label = 'Settings', action = 'settings' }
    end
    state.tag_index = 1
    for index, option in ipairs(state.tag_options) do
      if option.value ~= nil and option.value == initial_tag then state.tag_index = index end
    end
    state.message = from_cache and problem or nil
    if os.getenv('CALMCARDS_AUTO_START') then
      select_tag()
    else
      show_tag_menu(true)
    end
  end)
end

local pair_poll

local function pair_request()
  pair = { status = 'requesting', elapsed = 0 }
  state.mode = 'pair'
  state.message = nil
  local this = pair
  api:pair_start(device_name(), function(status, data, problem)
    if pair ~= this then return end
    if status == 200 and data and data.code and data.device_token then
      this.status = 'waiting'
      this.code = data.code
      this.token = data.device_token
      this.url = data.pair_url
      this.qr = data.pair_url and qr.encode(data.pair_url) or nil
      this.interval = math.max(1, tonumber(data.interval) or 3)
      this.expires_at = love.timer.getTime() + (tonumber(data.expires_in) or 600)
      this.poll_timer = 0
    else
      this.status = 'offline'
      this.problem = problem or ('HTTP ' .. tostring(status))
      this.retry_timer = 0
    end
  end)
end

local function pair_approved(api_key)
  Api.save_key(config.url, api_key)
  config.api_key, config.key_source = api_key, 'paired'
  api:set_api_key(api_key)
  pair = nil
  load_tags()
end

pair_poll = function()
  local this = pair
  this.polling = true
  api:pair_poll(this.token, function(status, data, problem)
    if pair ~= this then return end
    this.polling = false
    this.poll_timer = 0
    local result = data and data.status
    if status == 200 and result == 'approved' and data.api_key then
      pair_approved(data.api_key)
    elseif status == 403 or result == 'denied' then
      this.status = 'denied'
    elseif status == 410 or result == 'expired' then
      this.status = 'expired'
    elseif status == 0 then
      this.network_problem = problem or 'network error'
    else
      -- 202 pending (or an unexpected reply): keep waiting.
      this.network_problem = nil
    end
  end)
end

local function update_pairing(dt)
  if not pair or state.mode == 'setup' then return end
  if pair.status == 'waiting' then
    if love.timer.getTime() >= pair.expires_at then
      pair.status = 'expired'
      return
    end
    if not pair.polling then
      pair.poll_timer = pair.poll_timer + dt
      if pair.poll_timer >= pair.interval then pair_poll() end
    end
  elseif pair.status == 'offline' then
    pair.retry_timer = pair.retry_timer + dt
    if pair.retry_timer >= OFFLINE_RETRY_SECONDS then pair_request() end
  end
end

-- The server stopped accepting our paired key (revoked on the web): pair again.
local function check_revoked()
  if api.auth_failed and config.key_source == 'paired' and state.mode ~= 'pair' then
    Api.forget_saved_key()
    api:clear_local_state()
    config.api_key, config.key_source = nil, nil
    pair_request()
    pair.notice = 'This device was unpaired on the server.'
  end
end

local function unpair()
  Api.forget_saved_key()
  api:clear_local_state()
  config.api_key, config.key_source = nil, nil
  state.tag_options = {}
  state.deck = {}
  state.card = nil
  state.reviewed = 0
  pair_request()
end

-- Setup screen: a small HTTP server (setup_server.lua) a phone on the same
-- network opens via QR code to enter the server URL and, optionally, a key.
-- Fields: ip, port, url, pin, pin_at, period, qr, err, paired, wrong_pin,
-- back_mode (the mode B returns to, or nil when there is no server yet).
local setup = nil
local setup_thread = nil

-- This device's address on the local network (nil if it has none). Connecting
-- a UDP socket sends nothing; it only makes the system pick an interface.
local function local_ip()
  if socket_ok then
    local u = socket.udp()
    if u and u:setpeername('192.0.2.1', 9) then
      local ip = u:getsockname()
      u:close()
      if ip and ip ~= '0.0.0.0' and not ip:match('^127%.') then return ip end
    end
  end
  local p = io.popen('ip route get 1.1.1.1 2>/dev/null')
  local out = p and p:read('*a') or ''
  if p then p:close() end
  return out:match(' src (%d+%.%d+%.%d+%.%d+)')
end

local function close_setup()
  if setup_thread then
    love.thread.getChannel('setup_ctl'):push('stop')
    setup_thread:wait() -- it stops within a fraction of a second
  end
  setup_thread, setup = nil, nil
end

open_setup = function()
  if setup then return end
  love.thread.getChannel('setup_ctl'):clear()
  love.thread.getChannel('setup_events'):clear()
  setup = { ip = local_ip() or 'localhost', back_mode = config.url and state.mode or nil }
  state.mode = 'setup'
  setup_thread = love.thread.newThread('setup_server.lua')
  setup_thread:start()
end

local function cancel_setup()
  if not setup or not setup.back_mode then return end
  local back = setup.back_mode
  close_setup()
  if back == 'settings' then show_settings() else state.mode = back end
end

-- The phone sent a server: remember it and start over with it.
local function apply_setup(url, api_key)
  if url ~= (config.url or ''):gsub('/+$', '') then
    Api.forget_saved_key() -- keys, queue and caches belong to the old server
  end
  Api.save_server(url, api_key ~= '' and api_key or nil)
  close_setup()
  state.mode = 'loading' -- drawn until the restart event is handled
  love.event.quit('restart')
end

local function setup_event(e)
  if not setup then return end
  if e.kind == 'started' then
    setup.port = e.port
    setup.url = 'http://' .. setup.ip .. ':' .. e.port .. '/'
  elseif e.kind == 'pin' then
    setup.pin, setup.period, setup.pin_at = e.pin, e.period, love.timer.getTime()
  elseif e.kind == 'error' then
    setup.err = e.err
  elseif e.kind == 'paired' then
    setup.paired, setup.wrong_pin = true, false
  elseif e.kind == 'wrong_pin' then
    setup.wrong_pin = true
  elseif e.kind == 'configured' then
    apply_setup(e.url, e.api_key or '')
    return
  end
  -- The QR code carries the PIN, which changes every few seconds; scanning it
  -- skips typing.
  if setup.url and setup.pin and (e.kind == 'started' or e.kind == 'pin') then
    setup.qr = qr.encode(setup.url .. '#pin=' .. setup.pin)
  end
end

local function update_setup()
  local events = love.thread.getChannel('setup_events')
  while setup do
    local e = events:pop()
    if not e then break end
    setup_event(e)
  end
  if setup_thread and setup and not setup.err then
    local err = setup_thread:getError()
    if err then setup.err = 'Setup server crashed: ' .. err end
  end
end

local function rate(index)
  if state.mode ~= 'back' or not state.card then return end
  local rating = RATINGS[index]
  api:rate(state.card.card_uuid, rating)
  state.reviewed = state.reviewed + 1
  if rating == 'Again' then
    state.deck[#state.deck + 1] = state.card
  else
    state.deck_done = state.deck_done + 1
  end
  next_card()
end

local function toggle_flag()
  if (state.mode ~= 'front' and state.mode ~= 'back') or not state.card then return end
  state.card.flagged = not state.card.flagged
  api:set_flag(state.card.card_uuid, state.card.flagged)
end

local function confirm()
  if state.mode == 'tag_select' then
    select_tag()
  elseif state.mode == 'settings' then
    select_setting()
  elseif state.mode == 'front' then
    state.mode = 'back'
    state.scroll = 0
    state.max_scroll = 0
  elseif state.mode == 'back' then
    rate(state.selected)
  elseif state.mode == 'done' then
    -- Re-checking right away almost always lands on this same screen, so A
    -- goes back to the deck menu; picking a deck there fetches it again.
    if #state.tag_options > 0 then show_tag_menu() else reload() end
  elseif state.mode == 'error' then
    reload()
  elseif state.mode == 'pair' and pair then
    if pair.status == 'expired' or pair.status == 'denied' or pair.status == 'offline' then
      pair_request()
    end
  elseif state.mode == 'unpair_confirm' then
    unpair()
  end
end

local function cancel()
  if state.mode == 'setup' then
    cancel_setup()
  elseif state.mode == 'unpair_confirm' then
    show_settings()
  elseif state.mode == 'settings' or (state.mode == 'done' and #state.tag_options > 0) then
    show_tag_menu()
  end
end

local function move(dx, dy)
  if state.mode == 'tag_select' then
    local delta = dy ~= 0 and dy or dx
    state.tag_index = math.max(1, math.min(#state.tag_options, state.tag_index + delta))
  elseif state.mode == 'settings' then
    local delta = dy ~= 0 and dy or dx
    state.settings_index = math.max(1, math.min(#state.settings_options, state.settings_index + delta))
  elseif state.mode == 'back' and dx ~= 0 then
    state.selected = math.max(1, math.min(#RATINGS, state.selected + dx))
  elseif dy ~= 0 then
    state.scroll = math.max(0, math.min(state.max_scroll, state.scroll + dy * 36))
  end
end

local function handle(action)
  if action == 'confirm' then confirm()
  elseif action == 'cancel' then cancel()
  elseif action == 'left' then move(-1, 0)
  elseif action == 'right' then move(1, 0)
  elseif action == 'up' then move(0, -1)
  elseif action == 'down' then move(0, 1)
  elseif action == 'flag' then toggle_flag()
  elseif action == 'menu' and #state.tag_options > 0 and state.mode ~= 'pair' and state.mode ~= 'setup' then
    show_tag_menu()
  elseif action == 'setup' and (state.mode == 'error' or state.mode == 'pair') and can_change_server() then
    open_setup()
  elseif action == 'quit' then love.event.quit()
  elseif action:match('^rate%d$') then rate(tonumber(action:sub(5)))
  end
end

local GAMEPAD = {
  a = 'confirm', b = 'cancel', dpleft = 'left', dpright = 'right', dpup = 'up', dpdown = 'down',
  start = 'menu', back = 'quit', rightshoulder = 'flag', y = 'setup',
}
local KEYS = {
  a = 'confirm', space = 'confirm', ['return'] = 'confirm', kpenter = 'confirm',
  left = 'left', right = 'right', up = 'up', down = 'down',
  r = 'menu', escape = 'quit', backspace = 'cancel', b = 'cancel', f = 'flag', s = 'setup',
  ['1'] = 'rate1', ['2'] = 'rate2', ['3'] = 'rate3', ['4'] = 'rate4',
}

-- Pad directions go through PadDirs: the D-pad may arrive as buttons, the left stick or a hat, and
-- each push moves once however many of them send it.
local DPAD = { dpleft = 'left', dpright = 'right', dpup = 'up', dpdown = 'down' }
local pad_dirs = PadDirs.new(handle)

function love.gamepadpressed(_, button)
  if DPAD[button] then pad_dirs:press(DPAD[button], 'dpad')
  elseif GAMEPAD[button] then handle(GAMEPAD[button]) end
end

function love.gamepadreleased(_, button)
  if DPAD[button] then pad_dirs:release(DPAD[button], 'dpad') end
end

function love.gamepadaxis(_, axis, v)
  if axis == 'leftx' then pad_dirs:axis('stick', 'x', v)
  elseif axis == 'lefty' then pad_dirs:axis('stick', 'y', v) end
end

-- Pads without a gamepad mapping: the first hat and the first two axes (not a tilt sensor's).
local function unmapped(j)
  return not j:isGamepad() and not j:getName():lower():find('accelerometer')
end

function love.joystickhat(j, hat, h)
  if hat == 1 and unmapped(j) then pad_dirs:hat('hat', h) end
end

function love.joystickaxis(j, axis, v)
  if not unmapped(j) then return end
  if axis == 1 then pad_dirs:axis('axis', 'x', v) elseif axis == 2 then pad_dirs:axis('axis', 'y', v) end
end

function love.keypressed(key)
  if KEYS[key] then handle(KEYS[key]) end
end

function love.load()
  UI.init()
  love.graphics.setBackgroundColor(UI.COLORS.sky_top)
  love.keyboard.setKeyRepeat(true)
  title_font = font_bold(24)
  menu_font = font_bold(18)
  body_font = font_regular(17)
  sub_font = font_regular(14)
  badge_font = font_bold(12)
  small_font = font_bold(13)
  key_font = font_bold(11)

  config = load_config()
  if not config.url then
    open_setup()
    return
  end
  api = Api.new(config)
  initial_tag = config.tags or ''
  if config.api_key then
    load_tags()
  else
    pair_request()
  end
end

function love.update(dt)
  elapsed = elapsed + dt
  update_setup()
  if not api then return end
  api:update()
  update_pairing(dt)
  check_revoked()
  resync_timer = resync_timer + dt
  if resync_timer >= RESYNC_SECONDS then
    resync_timer = 0
    api:flush()
  end
end

-- Card text: regular font with **bold** spans (see rich_text.lua).
local function card_layout(text, size, width)
  local key = size .. ':' .. width .. ':' .. text
  local layout = layout_cache[key]
  if not layout then
    layout = RichText.layout(text, font_regular(size), font_bold(size), width)
    layout_cache[key] = layout
  end
  return layout
end

-- The largest card text size that fits in height.
local function fit_layout(text, width, height)
  for _, size in ipairs(FONT_SIZES) do
    local layout = card_layout(text, size, width)
    if layout.height <= height then return layout end
  end
  return card_layout(text, FONT_SIZES[#FONT_SIZES], width)
end

local function text_height(font, text, width)
  local _, lines = font:getWrap(text, width)
  return #lines * font:getHeight()
end

-- Card images ---------------------------------------------------------------

local function image_handle(hash)
  local cached = loaded_images[hash]
  if cached ~= nil then return cached end
  if api:image_status(hash) ~= 'ready' then return nil end
  local ok, handle = pcall(love.graphics.newImage, Api.image_path(hash))
  if not ok then
    -- Corrupt cache entry: drop it so the next deck load downloads it again.
    love.filesystem.remove(Api.image_path(hash))
  end
  loaded_images[hash] = ok and handle or false
  return loaded_images[hash]
end

-- On-screen size: fit within max_w x max_h, never upscaled. The API sends the
-- device variant's size, so the layout doesn't jump when the file arrives.
local function image_failed(image)
  return image_handle(image.hash) == false or api:image_status(image.hash) == 'failed'
end

local function image_box(image, max_w, max_h)
  if image_failed(image) then
    return math.min(max_w, 200), math.min(max_h, 40)  -- small "unavailable" chip
  end
  local iw, ih = tonumber(image.width) or 0, tonumber(image.height) or 0
  local handle = image_handle(image.hash)
  if handle then iw, ih = handle:getDimensions() end
  if iw <= 0 or ih <= 0 then iw, ih = 160, 90 end
  local scale = math.min(1, max_w / iw, max_h / ih)
  return math.max(1, math.floor(iw * scale)), math.max(1, math.floor(ih * scale))
end

local function images_height(images, max_w, max_h)
  local total = 0
  for _, image in ipairs(images) do
    local _, bh = image_box(image, max_w, max_h)
    total = total + bh + IMAGE_GAP
  end
  return total
end

-- Draw images centred on cx, stacked from y; returns the y below the stack.
local function draw_images(images, cx, y, max_w, max_h)
  for _, image in ipairs(images) do
    local bw, bh = image_box(image, max_w, max_h)
    local x = math.floor(cx - bw / 2)
    local handle = image_handle(image.hash)
    if handle then
      love.graphics.setColor(1, 1, 1)
      love.graphics.draw(handle, x, y, 0, bw / handle:getWidth(), bh / handle:getHeight())
    else
      love.graphics.setColor(0.92, 0.95, 0.99)
      love.graphics.rectangle('fill', x, y, bw, bh, 4, 4)
      love.graphics.setColor(0.78, 0.84, 0.92)
      love.graphics.setLineWidth(2)
      love.graphics.rectangle('line', x + 1, y + 1, bw - 2, bh - 2, 4, 4)
      if bh >= 24 then
        local label = image_failed(image) and 'Image unavailable' or 'Loading image...'
        love.graphics.setFont(sub_font)
        love.graphics.setColor(UI.COLORS.ink_soft)
        love.graphics.printf(label, x, y + math.floor((bh - sub_font:getHeight()) / 2), bw, 'center')
      end
    end
    y = y + bh + IMAGE_GAP
  end
  return y
end

-- Top header: the CalmCards brand on the opening screens (setup, pairing, loading,
-- deck menu) plus an offline/sync badge. Review screens draw no header; the
-- card shows progress and status itself to save room.
local function sync_status()
  if api and api.online == false then
    return 'Offline', UI.COLORS.mario_red
  elseif api and api:pending() > 0 then
    return api:pending() .. ' syncing', UI.COLORS.mario_orange
  end
end

local function draw_header(w)
  if state.mode == 'front' or state.mode == 'back' then return end
  local y = 14
  local rx = w - 18

  if state.mode == 'tag_select' or state.mode == 'pair' or state.mode == 'loading' or state.mode == 'setup' then
    love.graphics.setFont(menu_font)
    UI.draw_tile(18, y, 54 + menu_font:getWidth('CalmCards'), 34, {
      radius = 6,
      lip_h = 4,
      fill = UI.COLORS.mario_red,
      lip = UI.COLORS.mario_red_lip,
      gloss = true,
    })
    UI.draw_logo(28, y + 3, 24, 'white')
    UI.print_shadow('CalmCards', 58, y + 5, UI.COLORS.white, UI.COLORS.mario_red_lip, 1.5)
  end

  local status_text, status_bg = sync_status()

  if status_text then
    love.graphics.setFont(badge_font)
    local sw = badge_font:getWidth(status_text) + 24
    local sx = rx - sw
    UI.draw_tile(sx, y + 3, sw, 28, {
      radius = 6,
      lip_h = 3,
      fill = status_bg,
      lip = UI.COLORS.mario_red_lip,
      gloss = true,
    })
    love.graphics.setColor(UI.COLORS.white)
    love.graphics.printf(status_text, sx, y + 9, sw, 'center')
  end
end

-- Clean Nintendo Switch / Mario rounded footer hint pill bar.
local function draw_footer(w, h, items)
  local fh = 32
  local fy = h - fh - 10

  local sep_w = 20
  local widths = {}
  local total_w = 0
  for i, item in ipairs(items) do
    local iw = 0
    if item.kind == 'a' or item.kind == 'dpad' then
      iw = 20 + 7 + small_font:getWidth(item.label)
    elseif item.kind == 'pill' then
      iw = key_font:getWidth(item.key) + 14 + 7 + small_font:getWidth(item.label)
    end
    widths[i] = iw
    total_w = total_w + iw + (i > 1 and sep_w or 0)
  end

  local bar_w = math.min(w - 36, total_w + 36)
  local bar_x = math.floor((w - bar_w) / 2)
  love.graphics.setColor(UI.COLORS.footer_bg)
  love.graphics.rectangle('fill', bar_x, fy, bar_w, fh, 6, 6)

  local cx = math.floor((w - total_w) / 2)
  local icon_y = fy + 6
  local text_y = fy + math.floor((fh - small_font:getHeight()) / 2) - 0.5

  for i, item in ipairs(items) do
    if item.kind == 'a' then
      UI.draw_button_a(cx, icon_y, key_font, false)
      love.graphics.setFont(small_font)
      UI.print_shadow(item.label, cx + 27, text_y, UI.COLORS.footer_text, UI.COLORS.shadow_soft, 1)
    elseif item.kind == 'dpad' then
      UI.draw_dpad(cx, icon_y)
      love.graphics.setFont(small_font)
      UI.print_shadow(item.label, cx + 27, text_y, UI.COLORS.footer_text, UI.COLORS.shadow_soft, 1)
    elseif item.kind == 'pill' then
      local pw = UI.draw_button_pill(cx, icon_y, key_font, item.key)
      love.graphics.setFont(small_font)
      UI.print_shadow(item.label, cx + pw + 7, text_y, UI.COLORS.footer_text, UI.COLORS.shadow_soft, 1)
    end
    cx = cx + widths[i] + sep_w
  end
end

-- Draw tag chips right-aligned on the card header line, wrapping below if needed.
local function draw_card_tags(tags, x, y, max_width, right_x)
  if not tags or #tags == 0 then return 0 end
  local widths = {}
  local total = 0
  local gap = 6
  for i, tag in ipairs(tags) do
    local pw = math.min(badge_font:getWidth(tostring(tag)) + 20, 140)
    widths[i] = pw
    total = total + pw + (i > 1 and gap or 0)
  end

  if total <= max_width then
    local cx = right_x - total
    for i, tag in ipairs(tags) do
      UI.draw_badge(cx, y, badge_font, tostring(tag), UI.COLORS.tag_bg, UI.COLORS.tag_text, 24)
      cx = cx + widths[i] + gap
    end
    return 0
  end

  local cx, cy = x, y + 30
  local rows = 1
  for i, tag in ipairs(tags) do
    local pw = widths[i]
    if cx > x and cx + pw > right_x then
      rows = rows + 1
      if rows > 2 then
        UI.draw_badge(cx, cy, badge_font, '+' .. (#tags - i + 1), UI.COLORS.tag_bg, UI.COLORS.tag_text, 24)
        return 58
      end
      cx = x
      cy = cy + 28
    end
    UI.draw_badge(cx, cy, badge_font, tostring(tag), UI.COLORS.tag_bg, UI.COLORS.tag_text, 24)
    cx = cx + pw + gap
  end
  return rows * 28 + 4
end

-- is_victory tops the message with a star; with_logo with the CalmCards logo
-- (the loading screens).
local function draw_centered_message(w, h, title, body, footer_items, is_victory, with_logo)
  local mx, my = 68, 96
  local mw, mh = w - 136, h - 178
  UI.draw_tile(mx, my, mw, mh, {
    radius = 8,
    lip_h = 6,
    fill = UI.COLORS.card,
    lip = UI.COLORS.card_lip,
  })

  local star_h = (is_victory or with_logo) and 62 or 0
  local title_f = font_bold(28)
  local body_h = body and text_height(body_font, body, mw - 64) or 0
  local block_h = star_h + title_f:getHeight() + 26 + (body and (body_h + 6) or 0)
  local top_y = math.floor(my + math.max(24, (mh - block_h) / 2))

  if is_victory then
    UI.draw_star(mx + mw / 2, top_y + 22, 26)
    top_y = top_y + star_h
  elseif with_logo then
    UI.draw_logo(mx + mw / 2 - 24, top_y, 48, 'black')
    top_y = top_y + star_h
  end

  love.graphics.setFont(title_f)
  love.graphics.setColor(UI.COLORS.ink)
  love.graphics.printf(title, mx + 24, top_y, mw - 48, 'center')

  UI.draw_divider(mx + 52, top_y + title_f:getHeight() + 14, mw - 104)

  if body then
    love.graphics.setFont(body_font)
    love.graphics.setColor(UI.COLORS.ink_soft)
    love.graphics.printf(body, mx + 32, top_y + title_f:getHeight() + 30, mw - 64, 'center')
  end

  if footer_items then
    draw_footer(w, h, footer_items)
  end
end

-- Playful Mario Menu: bold title on the sky canvas + chunky 3D-lipped menu tiles.
local function draw_option_menu(w, h, title, subtitle, options, current, footer)
  local list_x = 56
  local list_w = w - 112

  -- Menu heading floating directly over the striped Mario sky.
  love.graphics.setFont(title_font)
  UI.print_shadow(title, list_x, 66, UI.COLORS.white, UI.COLORS.shadow, 2.5)
  love.graphics.setFont(sub_font)
  UI.print_shadow(subtitle, list_x + 1, 97, { 0.90, 0.96, 1.00 }, UI.COLORS.shadow_soft, 1.5)

  -- Clean page indicator pill on the right.
  local pos = current .. ' / ' .. math.max(1, #options)
  love.graphics.setFont(badge_font)
  local pw = badge_font:getWidth(pos) + 20
  love.graphics.setColor(UI.COLORS.footer_bg)
  love.graphics.rectangle('fill', list_x + list_w - pw, 72, pw, 24, 4, 4)
  love.graphics.setColor(UI.COLORS.white)
  love.graphics.printf(pos, list_x + list_w - pw, 77, pw, 'center')

  -- Stack of chunky tactile Nintendo menu buttons.
  local list_y = 128
  local row_h = 54
  local btn_h = 42
  local visible_rows = math.max(1, math.floor((h - 180) / row_h))
  local first = math.max(1, math.min(current - math.floor(visible_rows / 2), #options - visible_rows + 1))
  local last = math.min(#options, first + visible_rows - 1)

  local target_ptr_y = nil

  for index = first, last do
    local option = options[index]
    local ry = list_y + (index - first) * row_h
    local selected = (index == current)
    local lift = selected and -2 or 0
    local by = ry + lift

    if selected then
      UI.draw_tile(list_x, by, list_w, btn_h, {
        radius = 6,
        lip_h = 5,
        fill = UI.COLORS.mario_red,
        lip = UI.COLORS.mario_red_lip,
        gloss = true,
        focused = true,
      })
      target_ptr_y = by + btn_h / 2
    else
      UI.draw_tile(list_x, by, list_w, btn_h, {
        radius = 6,
        lip_h = 4,
        fill = UI.COLORS.card,
        lip = UI.COLORS.card_lip,
      })
    end

    -- Colorful leading bullet dot (gold star-dot for All due cards, Mario palette for tags).
    local dot_x = list_x + 22
    local dot_y = by + btn_h / 2
    if selected then
      love.graphics.setColor(UI.COLORS.mario_yellow)
      love.graphics.circle('fill', dot_x, dot_y, 6)
    else
      local dot_c = option.value == '' and UI.COLORS.mario_yellow or TAG_DOT_COLORS[((index - 2) % #TAG_DOT_COLORS) + 1]
      if option.action then dot_c = UI.COLORS.ink_dim end
      love.graphics.setColor(dot_c)
      love.graphics.circle('fill', dot_x, dot_y, 5.5)
    end

    love.graphics.setFont(menu_font)
    local ty = by + math.floor((btn_h - menu_font:getHeight()) / 2) - 0.5
    if selected then
      UI.print_shadow(option.label, list_x + 40, ty, UI.COLORS.white, UI.COLORS.mario_red_lip, 1.5)
      -- Crisp white (A) + Play prompt on the right.
      local rx = list_x + list_w - 86
      UI.draw_button_a(rx, by + 11, key_font, true)
      love.graphics.setFont(small_font)
      UI.print_shadow(option.action and 'Select' or 'Start', rx + 26, by + 13, UI.COLORS.mario_yellow, UI.COLORS.mario_red_lip, 1.5)
    else
      love.graphics.setColor(option.action and UI.COLORS.ink_soft or UI.COLORS.ink)
      love.graphics.print(option.label, list_x + 40, ty)
    end
  end

  -- Scroll chevrons if the deck list extends past the viewport.
  if first > 1 then
    UI.draw_chevron(w / 2, list_y - 11, 'up', UI.COLORS.mario_yellow)
  end
  if last < #options then
    UI.draw_chevron(w / 2, list_y + visible_rows * row_h + 2, 'down', UI.COLORS.mario_yellow)
  end

  if target_ptr_y then
    if not pointer_y_anim or os.getenv('CALMCARDS_SCREENSHOT') then
      pointer_y_anim = target_ptr_y
    else
      pointer_y_anim = pointer_y_anim + (target_ptr_y - pointer_y_anim) * math.min(1, love.timer.getDelta() * 22)
    end
    UI.draw_pointer(list_x - 28, pointer_y_anim, elapsed)
  end

  draw_footer(w, h, footer)
end

local function host_of(url)
  return (url:gsub('^%a+://', ''):gsub('/.*$', ''))
end

-- Dark modules on a white square with a four-module quiet zone.
local function draw_qr(grid, x, y, max_side)
  local n = grid.size
  local cell = math.max(1, math.floor(max_side / (n + 8)))
  local side = cell * (n + 8)
  love.graphics.setColor(UI.COLORS.white)
  love.graphics.rectangle('fill', x, y, side, side, 4, 4)
  love.graphics.setColor(0.05, 0.07, 0.12)
  for r = 1, n do
    for c = 1, n do
      if grid[r][c] then
        love.graphics.rectangle('fill', x + (c + 3) * cell, y + (r + 3) * cell, cell, cell)
      end
    end
  end
  return side
end

local function format_countdown(seconds)
  seconds = math.max(0, math.floor(seconds))
  return string.format('%d:%02d', math.floor(seconds / 60), seconds % 60)
end

-- Footer items plus a "Y: Server" shortcut when the server can be changed here.
local function with_server_pill(items)
  if can_change_server() then
    table.insert(items, #items, { kind = 'pill', key = 'Y', label = 'Server' })
  end
  return items
end

local function pair_retry_footer()
  return with_server_pill({
    { kind = 'a', label = 'New Code' },
    { kind = 'pill', key = 'SELECT', label = 'Quit' },
  })
end

-- QR pairing: big code + QR of the server's /pair page while waiting.
local function draw_pairing(w, h)
  local host = host_of(config.url)
  if pair.status == 'requesting' then
    draw_centered_message(w, h, 'Getting a pairing code…', 'Connecting to ' .. host, nil, false, true)
    return
  elseif pair.status == 'expired' then
    draw_centered_message(w, h, 'Code expired',
      'That pairing code timed out before it was approved.\nPress A for a new code.', pair_retry_footer(), false)
    return
  elseif pair.status == 'denied' then
    draw_centered_message(w, h, 'Pairing denied',
      'The request was declined on your phone.\nPress A to try again with a new code.', with_server_pill({
        { kind = 'a', label = 'Try Again' },
        { kind = 'pill', key = 'SELECT', label = 'Quit' },
      }), false)
    return
  elseif pair.status == 'offline' then
    local wait = math.max(0, OFFLINE_RETRY_SECONDS - (pair.retry_timer or 0))
    draw_centered_message(w, h, 'You’re offline',
      'Can’t reach ' .. host .. ' to get a pairing code. Retrying in ' .. math.ceil(wait) .. 's.\n\n' ..
      tostring(pair.problem or ''), with_server_pill({
        { kind = 'a', label = 'Retry Now' },
        { kind = 'pill', key = 'SELECT', label = 'Quit' },
      }), false)
    return
  end

  -- Waiting for approval.
  local list_x = 56
  love.graphics.setFont(title_font)
  UI.print_shadow('Pair this device', list_x, 66, UI.COLORS.white, UI.COLORS.shadow, 2.5)
  love.graphics.setFont(sub_font)
  UI.print_shadow(pair.notice or 'Link CalmCards to your account to start reviewing.',
    list_x + 1, 97, { 0.90, 0.96, 1.00 }, UI.COLORS.shadow_soft, 1.5)

  local tx, ty = 40, 126
  local tw, th = w - 80, h - ty - 58
  UI.draw_tile(tx, ty, tw, th, {
    radius = 8,
    lip_h = 6,
    fill = UI.COLORS.card,
    lip = UI.COLORS.card_lip,
  })

  local pad = 18
  local qr_side = 0
  if pair.qr then
    qr_side = draw_qr(pair.qr, tx + pad, ty + pad, th - pad * 2)
  end

  local rx = tx + pad + qr_side + 22
  local rw = tx + tw - pad - rx
  local y = ty + 22
  UI.draw_badge(rx, y, badge_font, 'YOUR CODE', UI.COLORS.mario_blue, UI.COLORS.white, 24)
  y = y + 34

  local code_font = font_bold(34)
  for _, size in ipairs({ 34, 30, 26, 22 }) do
    code_font = font_bold(size)
    if code_font:getWidth(pair.code) <= rw then break end
  end
  love.graphics.setFont(code_font)
  love.graphics.setColor(UI.COLORS.ink)
  love.graphics.print(pair.code, rx, y)
  y = y + code_font:getHeight() + 8
  UI.draw_divider(rx, y, rw)
  y = y + 14

  local steps = {
    '1. Scan the QR code with your phone',
    '2. Log in to CalmCards',
    '3. Approve this device',
  }
  love.graphics.setFont(sub_font)
  love.graphics.setColor(UI.COLORS.ink_soft)
  for _, line in ipairs(steps) do
    love.graphics.printf(line, rx, y, rw, 'left')
    y = y + text_height(sub_font, line, rw) + 4
  end
  y = y + 2
  love.graphics.setColor(UI.COLORS.ink_dim)
  love.graphics.printf('Check that your phone shows the same code.', rx, y, rw, 'left')

  -- Status line pinned to the bottom of the card.
  local remaining = pair.expires_at - love.timer.getTime()
  local status, color
  if pair.network_problem then
    status, color = 'Offline, retrying…', UI.COLORS.warn_text
  else
    local dots = os.getenv('CALMCARDS_SCREENSHOT') and 3 or (math.floor(elapsed * 2) % 4)
    status, color = 'Waiting for approval' .. string.rep('.', dots), UI.COLORS.mario_green_lip
  end
  -- Status and countdown share one line; step the size down until both fit
  -- (sized with all three dots so the font doesn't flicker as they animate).
  local expires = 'Expires in ' .. format_countdown(remaining)
  local widest = status:gsub('%.*$', '...')
  local status_font = small_font
  for _, size in ipairs({ 13, 12, 11 }) do
    status_font = font_bold(size)
    if status_font:getWidth(widest) + status_font:getWidth(expires) + 12 <= rw then break end
  end
  love.graphics.setFont(status_font)
  love.graphics.setColor(color)
  local sy = ty + th - pad - small_font:getHeight() - 4
  love.graphics.print(status, rx, sy)
  love.graphics.setColor(UI.COLORS.ink_dim)
  love.graphics.printf(expires, rx, sy, rw, 'right')

  draw_footer(w, h, with_server_pill({
    { kind = 'pill', key = 'SELECT', label = 'Quit' },
  }))
end

-- Setup: QR code + PIN for the phone page that sets the server URL.
local function draw_setup(w, h)
  local footer = { { kind = 'pill', key = 'SELECT', label = 'Quit' } }
  if setup.back_mode then table.insert(footer, 1, { kind = 'pill', key = 'B', label = 'Back' }) end
  if setup.err then
    draw_centered_message(w, h, 'Setup unavailable',
      tostring(setup.err) .. '\n\nAdd your server to config.txt next to main.lua instead:\n' ..
      'url = https://cards.example.com', footer, false)
    return
  elseif not setup.qr then
    draw_centered_message(w, h, 'Starting setup…', 'Opening a setup page on this device.', footer, false, true)
    return
  end

  local list_x = 56
  love.graphics.setFont(title_font)
  UI.print_shadow('Connect to your server', list_x, 66, UI.COLORS.white, UI.COLORS.shadow, 2.5)
  love.graphics.setFont(sub_font)
  UI.print_shadow('Use a phone or computer on the same Wi-Fi.',
    list_x + 1, 97, { 0.90, 0.96, 1.00 }, UI.COLORS.shadow_soft, 1.5)

  local tx, ty = 40, 126
  local tw, th = w - 80, h - ty - 58
  UI.draw_tile(tx, ty, tw, th, { radius = 8, lip_h = 6, fill = UI.COLORS.card, lip = UI.COLORS.card_lip })

  local pad = 18
  local qr_side = draw_qr(setup.qr, tx + pad, ty + pad, th - pad * 2)
  local rx = tx + pad + qr_side + 22
  local rw = tx + tw - pad - rx
  local y = ty + 22
  UI.draw_badge(rx, y, badge_font, 'PIN', UI.COLORS.mario_blue, UI.COLORS.white, 24)
  y = y + 34

  local pin_font = font_bold(34)
  love.graphics.setFont(pin_font)
  love.graphics.setColor(UI.COLORS.ink)
  love.graphics.print(setup.pin, rx, y)
  y = y + pin_font:getHeight() + 8
  UI.draw_divider(rx, y, rw)
  y = y + 14

  love.graphics.setFont(sub_font)
  love.graphics.setColor(UI.COLORS.ink_soft)
  for _, line in ipairs({
    '1. Scan the QR code, or open ' .. setup.url:gsub('^http://', ''):gsub('/$', ''),
    '2. Enter your CalmCards server URL',
    '3. Save; this device restarts',
  }) do
    love.graphics.printf(line, rx, y, rw, 'left')
    y = y + text_height(sub_font, line, rw) + 4
  end

  local status, color
  if setup.wrong_pin then
    status, color = 'Wrong PIN entered', UI.COLORS.warn_text
  elseif setup.paired then
    status, color = 'Connected, waiting for the URL…', UI.COLORS.mario_green_lip
  else
    local dots = os.getenv('CALMCARDS_SCREENSHOT') and 3 or (math.floor(elapsed * 2) % 4)
    status, color = 'Waiting' .. string.rep('.', dots), UI.COLORS.mario_green_lip
  end
  love.graphics.setFont(small_font)
  love.graphics.setColor(color)
  local sy = ty + th - pad - small_font:getHeight() - 4
  love.graphics.print(status, rx, sy)
  if setup.pin_at and setup.period then
    local left = math.max(0, setup.period - (love.timer.getTime() - setup.pin_at))
    love.graphics.setColor(UI.COLORS.ink_dim)
    love.graphics.printf('New PIN in ' .. math.ceil(left) .. 's', rx, sy, rw, 'right')
  end

  draw_footer(w, h, footer)
end

-- Four chunky tactile 3D-lipped Nintendo menu buttons for card ratings.
local function draw_ratings(w, h)
  local margin = 18
  local gap = 12
  local bw = math.floor((w - margin * 2 - gap * (#RATINGS - 1)) / #RATINGS)
  local bh = 46
  local base_y = h - 102

  for i, name in ipairs(RATINGS) do
    local bx = margin + (i - 1) * (bw + gap)
    local spec = UI.RATINGS[name]
    local selected = (i == state.selected)
    local by = selected and (base_y - 3) or base_y

    if selected then
      UI.draw_tile(bx, by, bw, bh, {
        radius = 6,
        lip_h = 5,
        fill = spec.fill,
        lip = spec.lip,
        gloss = true,
        focused = true,
      })
    else
      UI.draw_tile(bx, by, bw, bh, {
        radius = 6,
        lip_h = 4,
        fill = UI.COLORS.card,
        lip = UI.COLORS.card_lip,
      })
    end

    -- Subtle shortcut number in top-right.
    love.graphics.setFont(key_font)
    love.graphics.setColor(selected and { 1, 1, 1, 0.85 } or UI.COLORS.ink_dim)
    love.graphics.printf(tostring(i), bx, by + 5, bw - 9, 'right')

    -- Color indicator dot + bold rounded rating label centered cleanly.
    love.graphics.setFont(menu_font)
    local lw = menu_font:getWidth(name)
    local lh = menu_font:getHeight()
    local dot_r = 5
    local content_w = (selected and 0 or (dot_r * 2 + 8)) + lw
    local start_x = math.floor(bx + (bw - content_w) / 2)
    local text_y = by + math.floor((bh - lh) / 2) - 0.5

    if selected then
      UI.print_shadow(name, start_x, text_y, UI.COLORS.white, spec.lip, 1.5)
    else
      love.graphics.setColor(spec.dot)
      love.graphics.circle('fill', start_x + dot_r, by + bh / 2, dot_r)
      love.graphics.setColor(spec.text_dim)
      love.graphics.print(name, start_x + dot_r * 2 + 8, text_y)
    end
  end

  draw_footer(w, h, {
    { kind = 'dpad', label = 'Choose' },
    { kind = 'a', label = 'Rate' },
    { kind = 'pill', key = 'R1', label = 'Flag' },
    { kind = 'pill', key = 'START', label = 'Decks' },
    { kind = 'pill', key = 'SELECT', label = 'Quit' },
  })
end

local function draw_card(w, h)
  local panel_x, panel_y = 18, 14
  local panel_w = w - 36
  local is_front = (state.mode == 'front')
  local panel_bottom = is_front and (h - 56) or (h - 118)
  local panel_h = panel_bottom - panel_y
  local margin = panel_x + 26
  local width = panel_w - 52
  local front = card_text(state.card, 'front')

  UI.draw_tile(panel_x, panel_y, panel_w, panel_h, {
    radius = 8,
    lip_h = 6,
    fill = UI.COLORS.review_card,
    lip = UI.COLORS.card_lip,
  })

  -- Card header row: bright colored QUESTION / ANSWER pill + tag chips on right.
  local hdr_y = panel_y + 18
  local pill_bg = is_front and UI.COLORS.mario_blue or UI.COLORS.mario_green
  local pill_label = is_front and 'QUESTION' or 'ANSWER'
  local pill_w = UI.draw_badge(margin, hdr_y, badge_font, pill_label, pill_bg, UI.COLORS.white, 24)

  -- Flag in the top-right corner, as in the web app. Left of it: the progress
  -- gauge with "N left", then sync status, then the tag chips.
  local right_x = panel_x + panel_w - 26
  local flag_h = 22
  local flag_w = math.floor(flag_h * 0.8)
  UI.draw_flag(right_x - flag_w, hdr_y + 1, flag_h, state.card.flagged)
  right_x = right_x - flag_w - 14

  -- Progress is per loaded deck: a card counts as done once it is rated
  -- anything but Again (Again re-queues it, so it is still left).
  local remaining = #state.deck + 1
  local total = math.max(state.deck_total, state.deck_done + remaining)
  local ratio = total > 0 and state.deck_done / total or 0
  local gauge_w = 64
  local rx = right_x - gauge_w
  UI.draw_progress(rx, hdr_y + 7, gauge_w, 10, ratio)
  local count_text = remaining .. ' left'
  love.graphics.setFont(small_font)
  rx = rx - 8 - small_font:getWidth(count_text)
  love.graphics.setColor(UI.COLORS.ink_soft)
  love.graphics.print(count_text, rx, hdr_y + 12 - small_font:getHeight() / 2)
  local status_text, status_bg = sync_status()
  if status_text then
    rx = rx - 12 - (badge_font:getWidth(status_text) + 20)
    UI.draw_badge(rx, hdr_y, badge_font, status_text, status_bg, UI.COLORS.white, 24)
  end

  local tags_right = rx - 12
  local extra_tags_h = draw_card_tags(state.card.tags, margin, hdr_y, tags_right - margin - pill_w - 16, tags_right)

  local sep_y = hdr_y + 34 + extra_tags_h
  love.graphics.setColor(UI.COLORS.review_rule)
  love.graphics.rectangle('fill', margin, sep_y, width, 2, 1, 1)

  local top = sep_y + 12
  if state.message then
    love.graphics.setFont(badge_font)
    local mw = math.min(width, badge_font:getWidth(state.message) + 24)
    love.graphics.setColor(UI.COLORS.warn_bg)
    love.graphics.rectangle('fill', margin, top - 4, mw, 22, 4, 4)
    love.graphics.setColor(UI.COLORS.warn_text)
    love.graphics.printf(state.message, margin + 12, top, mw - 24, 'left')
    top = top + 24
  end
  local bottom = panel_bottom - (is_front and 40 or 18)
  local avail_h = math.max(40, bottom - top)

  love.graphics.setScissor(panel_x + 10, top, panel_w - 20, avail_h)
  local center_x = margin + width / 2
  local front_images = card_images(state.card, 'front')
  if is_front then
    -- Images sit above the question; the text gets what's left (or scrolls).
    local img_max_h = front ~= '' and math.floor(avail_h * 0.62) or avail_h
    local img_h = images_height(front_images, width, img_max_h)
    local layout = fit_layout(front, width, math.max(40, avail_h - img_h))
    local height = img_h + (front ~= '' and layout.height or -IMAGE_GAP)
    state.max_scroll = math.max(0, height - avail_h + 16)
    local y = top + math.max(6, (avail_h - height) / 2) - state.scroll
    y = draw_images(front_images, center_x, y, width, img_max_h)
    love.graphics.setColor(UI.COLORS.ink)
    RichText.draw(layout, margin, y, width)
  else
    local back = card_text(state.card, 'back')
    local back_images = card_images(state.card, 'back')
    local front_layout = card_layout(front, 17, width)
    local front_h = front_layout.height
    -- The question's images shrink to thumbnails. The answer's images take
    -- the room left after the answer text (at a modest font size), but never
    -- less than a third of the card: past that, the card scrolls instead.
    local div_gap = 28
    local front_img_max_h = math.floor(avail_h * 0.22)
    local front_img_h = images_height(front_images, width, front_img_max_h)
    local back_text_reserve = back ~= '' and card_layout(back, 18, width).height or 0
    local back_img_max_h = math.floor(math.min(avail_h * 0.8, math.max(avail_h * 0.33,
      avail_h - front_img_h - front_h - div_gap - back_text_reserve - IMAGE_GAP - 4)))
    local back_img_h = images_height(back_images, width, back_img_max_h)
    local rem_h = math.max(40, avail_h - front_img_h - front_h - div_gap - back_img_h - 10)
    local back_layout = fit_layout(back, width, rem_h)
    local back_h = back_layout.height

    local total_content_h = front_img_h + front_h + div_gap + back_img_h + back_h
    state.max_scroll = math.max(0, total_content_h - avail_h + 12)

    local start_y = top + math.max(4, (avail_h - total_content_h) * 0.40) - state.scroll
    local y = draw_images(front_images, center_x, start_y, width, front_img_max_h)
    love.graphics.setColor(UI.COLORS.ink_soft)
    RichText.draw(front_layout, margin, y, width)

    local div_y = y + front_h + math.floor(div_gap / 2)
    UI.draw_divider(margin + 36, div_y, width - 72)

    local answer_y = draw_images(back_images, center_x, y + front_h + div_gap, width, back_img_max_h)
    love.graphics.setColor(UI.COLORS.ink)
    RichText.draw(back_layout, margin, answer_y, width)
  end
  love.graphics.setScissor()

  -- Subtle scroll chevrons if a long card overflows.
  if state.max_scroll > 0 then
    if state.scroll > 0 then
      UI.draw_chevron(panel_x + panel_w - 18, top + 8, 'up', UI.COLORS.mario_blue)
    end
    if state.scroll < state.max_scroll then
      UI.draw_chevron(panel_x + panel_w - 18, bottom - 8, 'down', UI.COLORS.mario_blue)
    end
  end

  if is_front then
    -- Friendly Mario-yellow bouncing prompt pill tucked inside bottom-center of card.
    local bob = os.getenv('CALMCARDS_SCREENSHOT') and 0 or (math.sin(elapsed * 5.5) * 2)
    local prompt = 'Show Answer'
    love.graphics.setFont(small_font)
    local pw = small_font:getWidth(prompt) + 46
    local px = math.floor((w - pw) / 2)
    local py = panel_bottom - 38 + bob
    UI.draw_tile(px, py, pw, 26, {
      radius = 6,
      lip_h = 3,
      fill = UI.COLORS.mario_yellow,
      lip = UI.COLORS.mario_yellow_lip,
    })
    UI.draw_button_a(px + 6, py + 3, key_font, false)
    love.graphics.setFont(small_font)
    love.graphics.setColor(UI.COLORS.ink)
    love.graphics.print(prompt, px + 32, py + 5)

    local hints = {
      { kind = 'pill', key = 'R1', label = 'Flag' },
      { kind = 'pill', key = 'START', label = 'Decks' },
      { kind = 'pill', key = 'SELECT', label = 'Quit' },
    }
    if state.max_scroll > 0 then
      table.insert(hints, 1, { kind = 'dpad', label = 'Scroll' })
    end
    draw_footer(w, h, hints)
  else
    draw_ratings(w, h)
  end
end

function love.draw()
  local w, h = love.graphics.getDimensions()
  UI.draw_backdrop(w, h, elapsed)

  if state.mode == 'loading' then
    draw_centered_message(w, h, 'Loading cards…', 'Connecting to CalmCards', nil, false, true)
  elseif state.mode == 'pair' and pair then
    draw_pairing(w, h)
  elseif state.mode == 'unpair_confirm' then
    local pending = api and api:pending() or 0
    local body = 'This device will forget its key and need to be paired again.'
    if pending > 0 then
      body = body .. '\n\n' .. pending .. ' unsynced change(s) will be lost.'
    end
    draw_centered_message(w, h, 'Unpair this device?', body, {
      { kind = 'a', label = 'Unpair' },
      { kind = 'pill', key = 'B', label = 'Cancel' },
    }, false)
  elseif state.mode == 'tag_select' then
    draw_option_menu(w, h, 'Choose what to practice', 'Pick a tag, or review everything due.',
      state.tag_options, state.tag_index, {
        { kind = 'dpad', label = 'Choose' },
        { kind = 'a', label = 'Start' },
        { kind = 'pill', key = 'SELECT', label = 'Quit' },
      })
  elseif state.mode == 'settings' then
    draw_option_menu(w, h, 'Settings', 'Device options.', state.settings_options, state.settings_index, {
      { kind = 'dpad', label = 'Choose' },
      { kind = 'a', label = 'Select' },
      { kind = 'pill', key = 'B', label = 'Back' },
    })
  elseif state.mode == 'setup' and setup then
    draw_setup(w, h)
  elseif state.mode == 'error' then
    draw_centered_message(w, h, 'Can’t reach CalmCards', state.message, with_server_pill({
      { kind = 'a', label = 'Retry' },
      { kind = 'pill', key = 'SELECT', label = 'Quit' },
    }), false)
  elseif state.mode == 'done' then
    local body = state.reviewed > 0 and ('Reviewed ' .. state.reviewed .. ' cards this session.') or 'Nothing is due right now.'
    if state.message then body = body .. '\n\n' .. state.message end
    draw_centered_message(w, h, 'All caught up!', body, {
      { kind = 'a', label = #state.tag_options > 0 and 'Main Menu' or 'Check Again' },
      { kind = 'pill', key = 'SELECT', label = 'Quit' },
    }, true)
  else
    draw_card(w, h)
  end

  draw_header(w)

  -- Dev aid: CALMCARDS_SCREENSHOT=path.png captures one frame then quits.
  local shot = os.getenv('CALMCARDS_SCREENSHOT')
  local shot_mode = os.getenv('CALMCARDS_SCREENSHOT_MODE')
  local settled = state.mode ~= 'loading' and not (state.mode == 'pair' and pair and pair.status == 'requesting')
  if shot_mode and shot_mode ~= '' then
    settled = state.mode == shot_mode or (pair and state.mode == 'pair' and pair.status == shot_mode)
  end
  if shot and settled then
    local delay = tonumber(os.getenv('CALMCARDS_SCREENSHOT_AFTER') or '0') or 0
    if love.timer.getTime() >= delay then
      love.graphics.captureScreenshot(function(image)
        local file = io.open(shot, 'wb')
        file:write(image:encode('png'):getString())
        file:close()
        love.event.quit()
      end)
    end
  end
end

function love.quit()
  close_setup()
  if api then api:shutdown() end
end
