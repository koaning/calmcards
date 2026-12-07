-- Copied from the Geyser client (github.com/koaning/geyser, client/geyser/app/qr.lua).
-- Used here to draw the pairing URL.
-- A small QR code encoder: byte mode, error correction level M, versions 1-6 (up to 106 bytes).
-- Enough for the upload page's URL. qr.encode(text) returns a size x size grid (grid[y][x] is true
-- for a dark module), or nil if the text is too long. Follows Project Nayuki's reference encoder.
local bit = require 'bit'
local band, bxor, lshift, rshift = bit.band, bit.bxor, bit.lshift, bit.rshift

local qr = {}

-- Per version at level M: error correction codewords per block, then the blocks' data codewords.
local VERSIONS = {
  { ec = 10, blocks = { 16 } },
  { ec = 16, blocks = { 28 } },
  { ec = 26, blocks = { 44 } },
  { ec = 18, blocks = { 32, 32 } },
  { ec = 24, blocks = { 43, 43 } },
  { ec = 16, blocks = { 27, 27, 27, 27 } },
}
local ALIGN = { nil, 18, 22, 26, 30, 34 } -- the one alignment pattern of versions 2-6, at (n, n)

local function gf_mul(x, y)
  local z = 0
  for i = 7, 0, -1 do
    z = bxor(lshift(z, 1), rshift(z, 7) * 0x11D)
    z = band(z, 0xFF)
    if band(rshift(y, i), 1) == 1 then z = bxor(z, x) end
  end
  return z
end

local function rs_divisor(degree)
  local r = {}
  for i = 1, degree - 1 do r[i] = 0 end
  r[degree] = 1
  local root = 1
  for _ = 1, degree do
    for j = 1, degree do
      r[j] = gf_mul(r[j], root)
      if j < degree then r[j] = bxor(r[j], r[j + 1]) end
    end
    root = gf_mul(root, 2)
  end
  return r
end

local function rs_remainder(data, divisor)
  local r = {}
  for i = 1, #divisor do r[i] = 0 end
  for _, b in ipairs(data) do
    local factor = bxor(b, r[1])
    table.remove(r, 1)
    r[#r + 1] = 0
    for i = 1, #divisor do r[i] = bxor(r[i], gf_mul(divisor[i], factor)) end
  end
  return r
end

-- The codewords for text in version v: data in blocks, each with its error correction, interleaved.
local function codewords(text, v)
  local info = VERSIONS[v]
  local capacity = 0
  for _, n in ipairs(info.blocks) do capacity = capacity + n end
  local bits = {}
  local function put(value, len)
    for i = len - 1, 0, -1 do bits[#bits + 1] = band(rshift(value, i), 1) end
  end
  put(4, 4) -- byte mode
  put(#text, 8)
  for i = 1, #text do put(text:byte(i), 8) end
  for _ = 1, math.min(4, capacity * 8 - #bits) do bits[#bits + 1] = 0 end
  while #bits % 8 ~= 0 do bits[#bits + 1] = 0 end
  local data = {}
  for i = 1, #bits, 8 do
    local b = 0
    for j = 0, 7 do b = b * 2 + bits[i + j] end
    data[#data + 1] = b
  end
  local pad = { 0xEC, 0x11 }
  for i = 0, capacity - #data - 1 do data[#data + 1] = pad[i % 2 + 1] end

  local divisor = rs_divisor(info.ec)
  local blocks, eccs, k = {}, {}, 1
  for i, n in ipairs(info.blocks) do
    blocks[i] = { unpack(data, k, k + n - 1) }
    eccs[i] = rs_remainder(blocks[i], divisor)
    k = k + n
  end
  local out = {}
  for i = 1, info.blocks[#info.blocks] do
    for _, b in ipairs(blocks) do if b[i] then out[#out + 1] = b[i] end end
  end
  for i = 1, info.ec do
    for _, e in ipairs(eccs) do out[#out + 1] = e[i] end
  end
  return out
end

local MASKS = {
  function(x, y) return (x + y) % 2 == 0 end,
  function(_, y) return y % 2 == 0 end,
  function(x, _) return x % 3 == 0 end,
  function(x, y) return (x + y) % 3 == 0 end,
  function(x, y) return (math.floor(x / 3) + math.floor(y / 2)) % 2 == 0 end,
  function(x, y) return x * y % 2 + x * y % 3 == 0 end,
  function(x, y) return (x * y % 2 + x * y % 3) % 2 == 0 end,
  function(x, y) return ((x + y) % 2 + x * y % 3) % 2 == 0 end,
}

-- Rough badness of a masked grid (long runs, 2x2 blocks, dark/light imbalance): lower is better.
local function penalty(m, size)
  local p, dark = 0, 0
  for a = 0, size - 1 do
    local run_r, run_c = 1, 1
    for b = 1, size - 1 do
      if m[a][b] == m[a][b - 1] then run_r = run_r + 1 else run_r = 1 end
      if run_r == 5 then p = p + 3 elseif run_r > 5 then p = p + 1 end
      if m[b][a] == m[b - 1][a] then run_c = run_c + 1 else run_c = 1 end
      if run_c == 5 then p = p + 3 elseif run_c > 5 then p = p + 1 end
    end
  end
  for y = 0, size - 1 do
    for x = 0, size - 1 do
      if m[y][x] then dark = dark + 1 end
      if x < size - 1 and y < size - 1 and m[y][x] == m[y][x + 1] and m[y][x] == m[y + 1][x]
          and m[y][x] == m[y + 1][x + 1] then
        p = p + 3
      end
    end
  end
  return p + math.floor(math.abs(dark * 20 - size * size * 10) / (size * size)) * 10
end

function qr.encode(text)
  local v
  for i, info in ipairs(VERSIONS) do
    local capacity = 0
    for _, n in ipairs(info.blocks) do capacity = capacity + n end
    if #text <= capacity - 2 then v = i break end
  end
  if not v then return nil end
  local size = 17 + 4 * v
  local m, fn = {}, {} -- modules (0-based [y][x]) and which of them are function patterns
  for y = 0, size - 1 do
    m[y], fn[y] = {}, {}
    for x = 0, size - 1 do m[y][x], fn[y][x] = false, false end
  end
  local function set(x, y, dark) m[y][x], fn[y][x] = dark, true end

  for i = 0, size - 1 do -- timing patterns
    set(6, i, i % 2 == 0)
    set(i, 6, i % 2 == 0)
  end
  local function finder(cx, cy)
    for dy = -4, 4 do
      for dx = -4, 4 do
        local x, y = cx + dx, cy + dy
        if x >= 0 and x < size and y >= 0 and y < size then
          local d = math.max(math.abs(dx), math.abs(dy))
          set(x, y, d ~= 2 and d ~= 4)
        end
      end
    end
  end
  finder(3, 3)
  finder(size - 4, 3)
  finder(3, size - 4)
  if ALIGN[v] then
    local c = ALIGN[v]
    for dy = -2, 2 do
      for dx = -2, 2 do set(c + dx, c + dy, math.max(math.abs(dx), math.abs(dy)) ~= 1) end
    end
  end

  local function format_bits(mask)
    local data = mask -- level M is 00
    local rem = data
    for _ = 1, 10 do rem = bxor(lshift(rem, 1), rshift(rem, 9) * 0x537) end
    local bits = bxor(bxor(lshift(data, 10), rem), 0x5412)
    local function b(i) return band(rshift(bits, i), 1) == 1 end
    for i = 0, 5 do set(8, i, b(i)) end
    set(8, 7, b(6))
    set(8, 8, b(7))
    set(7, 8, b(8))
    for i = 9, 14 do set(14 - i, 8, b(i)) end
    for i = 0, 7 do set(size - 1 - i, 8, b(i)) end
    for i = 8, 14 do set(8, size - 15 + i, b(i)) end
    set(8, size - 8, true)
  end
  format_bits(0) -- reserve the format areas before placing data

  local data = codewords(text, v)
  local i, total = 0, #data * 8
  local right = size - 1
  while right >= 1 do
    if right == 6 then right = 5 end
    for vert = 0, size - 1 do
      for j = 0, 1 do
        local x = right - j
        local upward = band(right + 1, 2) == 0
        local y = upward and (size - 1 - vert) or vert
        if not fn[y][x] and i < total then
          m[y][x] = band(rshift(data[rshift(i, 3) + 1], 7 - band(i, 7)), 1) == 1
          i = i + 1
        end
      end
    end
    right = right - 2
  end

  local function apply(mask)
    local f = MASKS[mask + 1]
    for y = 0, size - 1 do
      for x = 0, size - 1 do
        if not fn[y][x] and f(x, y) then m[y][x] = not m[y][x] end
      end
    end
  end
  local best, best_p
  for mask = 0, 7 do
    apply(mask)
    format_bits(mask)
    local p = penalty(m, size)
    if not best_p or p < best_p then best, best_p = mask, p end
    apply(mask) -- undo (XOR)
  end
  apply(best)
  format_bits(best)

  local grid = { size = size }
  for y = 0, size - 1 do
    grid[y + 1] = {}
    for x = 0, size - 1 do grid[y + 1][x + 1] = m[y][x] end
  end
  return grid
end

return qr
