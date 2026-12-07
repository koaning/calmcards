-- HTTP worker that runs inside a love.thread so the UI never blocks on WiFi.
--
-- Receives requests on the "calmcards_req" channel:
--   { id = n, method = "GET", url = "...", headers = "K: V\nK: V", body = "..." }
-- and answers on "calmcards_resp":
--   { id = n, status = 200, body = "..." }    (status 0 = network failure)
--
-- Downloads set `out` to an absolute file path. The body is then written
-- straight to `<out>.part` (curl -o / a LuaSocket file sink), never through a
-- pipe or string, so binary images survive intact. On HTTP 200 the file is
-- renamed to `out`; otherwise it is removed. The response body is then empty.
--
-- HTTPS goes through the system `curl` binary (LÖVE 11 has no TLS). Plain
-- http:// URLs fall back to LuaSocket when curl is missing.

local requests = love.thread.getChannel('calmcards_req')
local responses = love.thread.getChannel('calmcards_resp')

local function shell_quote(s)
  return "'" .. tostring(s):gsub("'", "'\\''") .. "'"
end

local function succeeded(...)
  -- os.execute returns 0 on LuaJIT/5.1 and true on 5.2+.
  local first = ...
  return first == 0 or first == true
end

local has_curl = succeeded(os.execute('command -v curl >/dev/null 2>&1'))

local function finish_download(req, code)
  local part = req.out .. '.part'
  if code == 200 and os.rename(part, req.out) then
    return
  end
  os.remove(part)
end

local function curl_request(req)
  local parts = {
    'curl', '-sS', '--max-time', req.out and '60' or '15', '--connect-timeout', '8',
    '-X', shell_quote(req.method),
    '-w', shell_quote('\n%{http_code}'),
  }
  if req.out then
    parts[#parts + 1] = '-o'
    parts[#parts + 1] = shell_quote(req.out .. '.part')
  end
  for line in (req.headers or ''):gmatch('[^\n]+') do
    parts[#parts + 1] = '-H'
    parts[#parts + 1] = shell_quote(line)
  end
  if req.body and req.body ~= '' then
    parts[#parts + 1] = '--data-binary'
    parts[#parts + 1] = shell_quote(req.body)
  end
  parts[#parts + 1] = shell_quote(req.url)
  parts[#parts + 1] = '2>&1'

  local pipe = io.popen(table.concat(parts, ' '), 'r')
  if not pipe then
    return 0, 'could not start curl'
  end
  local output = pipe:read('*a') or ''
  pipe:close()

  local body, code = output:match('^(.*)\n(%d%d%d)$')
  if not code then
    if req.out then os.remove(req.out .. '.part') end
    return 0, output
  end
  code = tonumber(code)
  if req.out then finish_download(req, code) end
  if code == 0 then
    return 0, body ~= '' and body or 'network error'
  end
  return code, body
end

local function socket_request(req)
  local ok_http, http = pcall(require, 'socket.http')
  local ok_ltn12, ltn12 = pcall(require, 'ltn12')
  if not (ok_http and ok_ltn12) then
    return 0, 'LuaSocket unavailable'
  end
  http.TIMEOUT = 15

  local headers = {}
  for line in (req.headers or ''):gmatch('[^\n]+') do
    local k, v = line:match('^([^:]+):%s*(.*)$')
    if k then headers[k:lower()] = v end
  end
  local body = req.body
  if body and body ~= '' then
    headers['content-length'] = tostring(#body)
  end

  local chunks = {}
  local sink = ltn12.sink.table(chunks)
  if req.out then
    local fh = io.open(req.out .. '.part', 'wb')
    if not fh then return 0, 'could not write ' .. req.out end
    sink = ltn12.sink.file(fh)  -- closes fh when the body ends
  end
  local _, code = http.request({
    url = req.url,
    method = req.method,
    headers = headers,
    source = body and body ~= '' and ltn12.source.string(body) or nil,
    sink = sink,
  })
  if type(code) ~= 'number' then
    if req.out then os.remove(req.out .. '.part') end
    return 0, tostring(code)
  end
  if req.out then finish_download(req, code) end
  return code, table.concat(chunks)
end

local function perform(req)
  if has_curl then
    return curl_request(req)
  end
  if req.url:match('^http://') then
    return socket_request(req)
  end
  return 0, 'HTTPS needs curl, which was not found on this device'
end

while true do
  local req = requests:demand()
  if req == 'quit' then break end
  local ok, status, body = pcall(perform, req)
  if not ok then
    status, body = 0, tostring(status)
  end
  responses:push({ id = req.id, status = status, body = body or '', download = req.out ~= nil })
end
