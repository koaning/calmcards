-- Minimal JSON encode/decode for the CalmCards client.
-- Handles everything the CalmCards API returns: objects, arrays, strings with
-- \u escapes (incl. surrogate pairs), numbers, booleans and null (-> nil).

local json = {}

local escapes = {
  ['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b', ['\f'] = '\\f',
  ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t',
}

local function encode_string(s)
  return '"' .. s:gsub('[%c"\\]', function(c)
    return escapes[c] or string.format('\\u%04x', c:byte())
  end) .. '"'
end

local function is_array(t)
  if next(t) == nil then return true end
  local n = 0
  for k in pairs(t) do
    if type(k) ~= 'number' or k <= 0 or k % 1 ~= 0 then return false end
    n = math.max(n, k)
  end
  return n == #t
end

local function encode(value)
  local kind = type(value)
  if kind == 'nil' then return 'null' end
  if kind == 'boolean' then return tostring(value) end
  if kind == 'number' then
    if value ~= value or value == math.huge or value == -math.huge then
      error('cannot encode non-finite number')
    end
    return string.format('%.14g', value)
  end
  if kind == 'string' then return encode_string(value) end
  if kind == 'table' then
    local parts = {}
    if is_array(value) then
      for i = 1, #value do parts[i] = encode(value[i]) end
      return '[' .. table.concat(parts, ',') .. ']'
    end
    for k, v in pairs(value) do
      parts[#parts + 1] = encode_string(tostring(k)) .. ':' .. encode(v)
    end
    table.sort(parts)
    return '{' .. table.concat(parts, ',') .. '}'
  end
  error('cannot encode value of type ' .. kind)
end

json.encode = encode

local function utf8_char(cp)
  if cp < 0x80 then return string.char(cp) end
  if cp < 0x800 then
    return string.char(0xC0 + math.floor(cp / 0x40), 0x80 + cp % 0x40)
  end
  if cp < 0x10000 then
    return string.char(0xE0 + math.floor(cp / 0x1000),
      0x80 + math.floor(cp / 0x40) % 0x40, 0x80 + cp % 0x40)
  end
  return string.char(0xF0 + math.floor(cp / 0x40000),
    0x80 + math.floor(cp / 0x1000) % 0x40,
    0x80 + math.floor(cp / 0x40) % 0x40, 0x80 + cp % 0x40)
end

local unescapes = { b = '\b', f = '\f', n = '\n', r = '\r', t = '\t', ['"'] = '"', ['\\'] = '\\', ['/'] = '/' }

function json.decode(str)
  local pos = 1

  local function fail(msg)
    error(string.format('json: %s at position %d', msg, pos), 0)
  end

  local function skip()
    pos = str:find('[^ \t\r\n]', pos) or #str + 1
  end

  local parse

  local function parse_string()
    pos = pos + 1 -- opening quote
    local out = {}
    while true do
      local chunk_end = str:find('["\\]', pos)
      if not chunk_end then fail('unterminated string') end
      out[#out + 1] = str:sub(pos, chunk_end - 1)
      pos = chunk_end
      if str:sub(pos, pos) == '"' then
        pos = pos + 1
        return table.concat(out)
      end
      local esc = str:sub(pos + 1, pos + 1)
      if esc == 'u' then
        local cp = tonumber(str:sub(pos + 2, pos + 5), 16)
        if not cp then fail('bad unicode escape') end
        pos = pos + 6
        if cp >= 0xD800 and cp <= 0xDBFF and str:sub(pos, pos + 1) == '\\u' then
          local low = tonumber(str:sub(pos + 2, pos + 5), 16)
          if low and low >= 0xDC00 and low <= 0xDFFF then
            cp = 0x10000 + (cp - 0xD800) * 0x400 + (low - 0xDC00)
            pos = pos + 6
          end
        end
        out[#out + 1] = utf8_char(cp)
      else
        local ch = unescapes[esc]
        if not ch then fail('bad escape') end
        out[#out + 1] = ch
        pos = pos + 2
      end
    end
  end

  local function parse_number()
    local num_str = str:match('^-?%d+%.?%d*[eE]?[-+]?%d*', pos)
    if not num_str or num_str == '' then fail('bad number') end
    pos = pos + #num_str
    return tonumber(num_str) or fail('bad number')
  end

  local literals = { ['true'] = true, ['false'] = false, ['null'] = json.null }

  function parse()
    skip()
    local ch = str:sub(pos, pos)
    if ch == '{' then
      pos = pos + 1
      local obj = {}
      skip()
      if str:sub(pos, pos) == '}' then pos = pos + 1 return obj end
      while true do
        skip()
        if str:sub(pos, pos) ~= '"' then fail('expected key') end
        local key = parse_string()
        skip()
        if str:sub(pos, pos) ~= ':' then fail("expected ':'") end
        pos = pos + 1
        local value = parse()
        if value ~= json.null then obj[key] = value end
        skip()
        local sep = str:sub(pos, pos)
        pos = pos + 1
        if sep == '}' then return obj end
        if sep ~= ',' then fail("expected ',' or '}'") end
      end
    elseif ch == '[' then
      pos = pos + 1
      local arr = {}
      skip()
      if str:sub(pos, pos) == ']' then pos = pos + 1 return arr end
      while true do
        local value = parse()
        if value ~= json.null then arr[#arr + 1] = value end
        skip()
        local sep = str:sub(pos, pos)
        pos = pos + 1
        if sep == ']' then return arr end
        if sep ~= ',' then fail("expected ',' or ']'") end
      end
    elseif ch == '"' then
      return parse_string()
    elseif ch == '-' or ch:match('%d') then
      return parse_number()
    end
    for word, value in pairs(literals) do
      if str:sub(pos, pos + #word - 1) == word then
        pos = pos + #word
        return value
      end
    end
    fail('unexpected character')
  end

  local result = parse()
  skip()
  if pos <= #str then fail('trailing garbage') end
  if result == json.null then return nil end
  return result
end

-- Sentinel used while parsing; nulls are dropped from decoded objects/arrays.
json.null = setmetatable({}, { __tostring = function() return 'null' end })

return json
