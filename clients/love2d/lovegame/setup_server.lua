-- Setup server thread: a tiny HTTP server so a phone or computer on the same
-- network can tell the handheld which CalmCards server to use (and, optionally,
-- an API key). It runs only while the setup screen is open.
--   GET  /         the setup page
--   POST /pin      X-Pin header: the PIN on the handheld's screen; answers { key }
--   POST /config   X-Key header, JSON body { url, api_key? }; answers { ok }
-- Only someone who can see the handheld's screen may change its settings: it
-- shows a PIN that changes every PIN_PERIOD seconds, and a browser that sends
-- the right one gets a session key, which /config needs. The same pattern as
-- Geyser's upload server.
-- Stops when the main thread pushes 'stop' on "setup_ctl". Reports on
-- "setup_events": started { port }, pin { pin, period }, paired, wrong_pin,
-- configured { url, api_key }, error { err }.
require('love.filesystem') -- lets require() find json.lua inside the game
local socket = require('socket')
local json = require('json')

local ctl = love.thread.getChannel('setup_ctl')
local events = love.thread.getChannel('setup_events')

local PAGE = [[<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CalmCards - set up your handheld</title>
<style>
:root{--bg:#4a9be8;--card:#fffdf6;--ink:#1f2a44;--dim:#5b6b86;--accent:#2f7de1;--ok:#3a9a4a;--err:#d9483b}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:480px;width:calc(100% - 24px);margin:24px auto;padding:24px 22px 28px;background:var(--card);border-radius:14px;
  box-shadow:0 6px 0 #d9dfe9}
h1{margin:0 0 4px;font-size:26px}
.sub{margin:0 0 20px;color:var(--dim)}
label{display:block;font-weight:600;margin:16px 0 6px}
.hint{color:var(--dim);font-size:14px;margin:6px 0 0}
input{width:100%;padding:10px 12px;border:2px solid #cfd8e6;border-radius:10px;font:16px system-ui,sans-serif;
  background:#fff;color:var(--ink);outline:none}
input:focus{border-color:var(--accent)}
#pin{width:180px;font-size:36px;letter-spacing:.25em;text-align:center}
button{margin-top:22px;width:100%;padding:12px;border:0;border-radius:999px;background:var(--accent);color:#fff;
  font:600 18px system-ui,sans-serif;cursor:pointer}
.msg{min-height:1.4em;margin:12px 0 0}
.msg.err{color:var(--err)} .msg.ok{color:var(--ok)}
</style></head><body><main>
<h1>Set up CalmCards</h1>
<p class="sub">Tell your handheld where your CalmCards server lives.</p>
<form id="lock" hidden><label for="pin">Enter the PIN shown on the handheld</label>
<input id="pin" inputmode="numeric" autocomplete="one-time-code" maxlength="4" pattern="[0-9]*" placeholder="0000">
<p class="msg err" id="pinerr"></p></form>
<form id="setup" hidden>
<label for="url">Server URL</label>
<input id="url" type="url" required placeholder="https://cards.example.com" autocapitalize="off" spellcheck="false">
<label for="key">API key <span style="font-weight:normal;color:var(--dim)">(optional)</span></label>
<input id="key" type="password" placeholder="rc_..." autocomplete="off" autocapitalize="off" spellcheck="false">
<p class="hint">Leave this empty and the handheld will show a pairing code instead: scan it, log in, approve.
That is the safer route, since the key then never leaves your server's HTTPS connection.</p>
<button type="submit">Save</button>
<p class="msg" id="msg"></p></form>
</main><script>
const $ = id => document.getElementById(id);
// The PIN comes from the QR code's link (#pin=1234) or is typed in, and buys a
// key for this tab that keeps working after the PIN changes.
let key = sessionStorage.getItem('key') || '';
const qrPin = new URLSearchParams(location.hash.slice(1)).get('pin');
try { history.replaceState(null, '', location.pathname); } catch (e) {}
function unlock(pin){
  $('pinerr').textContent = 'Checking...';
  fetch('/pin', {method: 'POST', headers: {'X-Pin': pin}}).then(r => r.json().then(j => {
    if (!r.ok) return locked(j.error);
    key = j.key; sessionStorage.setItem('key', key); ready();
  })).catch(() => locked('Cannot reach the handheld'));
}
function locked(msg){
  $('setup').hidden = true; $('lock').hidden = false; $('pinerr').textContent = msg || '';
  $('pin').value = ''; $('pin').focus();
}
function ready(){ $('lock').hidden = true; $('setup').hidden = false; $('url').focus(); }
$('pin').addEventListener('input', e => { if (e.target.value.length == 4) unlock(e.target.value); });
$('lock').addEventListener('submit', e => e.preventDefault());
$('setup').addEventListener('submit', e => {
  e.preventDefault();
  const msg = $('msg');
  msg.className = 'msg'; msg.textContent = 'Saving...';
  fetch('/config', {method: 'POST', headers: {'X-Key': key, 'Content-Type': 'application/json'},
    body: JSON.stringify({url: $('url').value.trim(), api_key: $('key').value.trim()})})
    .then(r => r.json().then(j => {
      if (r.status == 403) return locked(j.error);
      if (!r.ok){ msg.className = 'msg err'; msg.textContent = j.error || 'Could not save'; return; }
      msg.className = 'msg ok'; msg.textContent = 'Saved. Your handheld is restarting; you can close this page.';
      $('setup').querySelector('button').disabled = true;
    })).catch(() => { msg.className = 'msg err'; msg.textContent = 'Cannot reach the handheld'; });
});
if (key) ready(); else if (qrPin) unlock(qrPin); else locked();
</script></body></html>]]

local STATUS = { [200] = 'OK', [400] = 'Bad Request', [403] = 'Forbidden', [404] = 'Not Found',
                 [411] = 'Length Required', [413] = 'Payload Too Large', [429] = 'Too Many Requests' }
local MAX_BODY = 4096

local function respond(c, code, ctype, body)
  c:send(table.concat({
    'HTTP/1.1 ' .. code .. ' ' .. STATUS[code], 'Content-Type: ' .. ctype,
    'Content-Length: ' .. #body, 'Cache-Control: no-store', 'Connection: close', '', body }, '\r\n'))
end
local function respond_json(c, code, v) respond(c, code, 'application/json', json.encode(v)) end

local function stopping() return ctl:peek() == 'stop' end

-- A new PIN every PIN_PERIOD seconds; the one before it still counts, so it
-- doesn't change under someone typing it. After a wrong guess, PIN checks pause
-- for WRONG_PAUSE seconds, which makes guessing hopeless before the PIN moves on.
local PIN_PERIOD, WRONG_PAUSE = 15, 2

local function random_bytes(n)
  local f = io.open('/dev/urandom', 'rb')
  local b = f and f:read(n)
  if f then f:close() end
  if b and #b == n then return b end
  local t = {}
  for i = 1, n do t[i] = string.char(math.random(0, 255)) end
  return table.concat(t)
end
math.randomseed(socket.gettime() * 1000)

local pin, old_pin, pin_until = nil, nil, 0
local paused_until = 0
local keys = {} -- session key -> true, for browsers that sent a right PIN

local function rotate_pin()
  local b = random_bytes(4)
  local n = ((b:byte(1) * 256 + b:byte(2)) * 256 + b:byte(3)) * 256 + b:byte(4)
  old_pin, pin = pin, ('%04d'):format(n % 10000)
  pin_until = socket.gettime() + PIN_PERIOD
  events:push({ kind = 'pin', pin = pin, period = PIN_PERIOD })
end

local function check_pin(c, headers)
  local now = socket.gettime()
  if now < paused_until then
    return respond_json(c, 429, { error = 'Wrong PIN. Wait a moment and try again.' })
  end
  local given = headers['x-pin'] or ''
  if given ~= '' and (given == pin or given == old_pin) then
    local key = random_bytes(16):gsub('.', function(ch) return ('%02x'):format(ch:byte()) end)
    keys[key] = true
    events:push({ kind = 'paired' })
    return respond_json(c, 200, { key = key })
  end
  paused_until = now + WRONG_PAUSE
  events:push({ kind = 'wrong_pin' })
  respond_json(c, 403, { error = 'Wrong PIN' })
end

-- http(s)://host[:port][/path], no whitespace or quotes, at most 200 bytes.
local function valid_url(url)
  return type(url) == 'string' and #url <= 200 and url:match('^https?://[%w%.%-]+[:%d]*[%w%._~%-/]*$') ~= nil
end

local function valid_key(k)
  return type(k) == 'string' and #k <= 200 and k:match('^rc_[%w_%-]+$') ~= nil
end

local function receive_config(c, headers)
  if not keys[headers['x-key'] or ''] then
    return respond_json(c, 403, { error = 'Enter the PIN shown on the handheld' })
  end
  local len = tonumber(headers['content-length'])
  if not len then return respond_json(c, 411, { error = 'No Content-Length' }) end
  if len > MAX_BODY then return respond_json(c, 413, { error = 'Too large' }) end
  local body = len > 0 and c:receive(len) or ''
  local ok, data = pcall(json.decode, body or '')
  if not ok or type(data) ~= 'table' then return respond_json(c, 400, { error = 'Bad request' }) end

  local url = type(data.url) == 'string' and data.url:gsub('^%s+', ''):gsub('%s+$', ''):gsub('/+$', '') or nil
  if not valid_url(url) then
    return respond_json(c, 400, { error = 'Enter a URL like https://cards.example.com' })
  end
  local api_key = type(data.api_key) == 'string' and data.api_key:gsub('%s', '') or ''
  if api_key ~= '' and not valid_key(api_key) then
    return respond_json(c, 400, { error = 'That does not look like a CalmCards API key (rc_...)' })
  end
  respond_json(c, 200, { ok = true })
  events:push({ kind = 'configured', url = url, api_key = api_key })
end

local function handle(c)
  c:settimeout(10)
  local line = c:receive('*l')
  if not line then return end
  local method, target = line:match('^(%u+) (%S+)')
  if not method then return respond(c, 400, 'text/plain', 'Bad request') end
  local headers = {}
  while true do
    local h = c:receive('*l')
    if not h or h == '' then break end
    local k, v = h:match('^([^:]+):%s*(.-)%s*$')
    if k then headers[k:lower()] = v end
  end
  local path = target:match('^([^?#]*)')
  if method == 'GET' and (path == '/' or path == '/index.html') then
    respond(c, 200, 'text/html; charset=utf-8', PAGE)
  elseif method == 'POST' and path == '/pin' then
    check_pin(c, headers)
  elseif method == 'POST' and path == '/config' then
    receive_config(c, headers)
  else
    respond(c, 404, 'text/plain', 'Not found')
  end
end

local server, port
local first_port = tonumber(os.getenv('CALMCARDS_SETUP_PORT') or '') or 8080
for p = first_port, first_port + 9 do
  server = socket.bind('*', p)
  if server then port = p break end
end
if not server then
  events:push({ kind = 'error', err = 'No free port (' .. first_port .. '-' .. (first_port + 9) .. ')' })
  return
end
server:settimeout(0)
events:push({ kind = 'started', port = port })
rotate_pin()
-- Browsers open spare connections they may never use, so a connection is only
-- handled once it has sent something; until then it waits (up to 20 seconds).
local waiting = {} -- socket -> time it connected
while not stopping() do
  if socket.gettime() >= pin_until then rotate_pin() end
  local watch = { server }
  for c in pairs(waiting) do watch[#watch + 1] = c end
  local readable = socket.select(watch, nil, 0.2)
  for _, s in ipairs(readable) do
    if s == server then
      local c = server:accept()
      if c then waiting[c] = socket.gettime() end
    elseif waiting[s] then
      waiting[s] = nil
      pcall(handle, s)
      s:close()
    end
  end
  for c, t in pairs(waiting) do
    if socket.gettime() - t > 20 then waiting[c] = nil; c:close() end
  end
end
for c in pairs(waiting) do c:close() end
server:close()
ctl:clear()
