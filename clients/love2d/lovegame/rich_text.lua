-- Card text with **bold** spans, word-wrapped across two fonts.
--
-- The server keeps bold as **…** in front_text/back_text (everything else is
-- plain text). love.graphics.printf can't mix fonts, so this lays text out
-- into lines of runs itself. Fonts only need getWidth and getHeight, so the
-- layout can be tested without LÖVE.
local RichText = {}

local UTF8_CHAR = '[%z\1-\127\194-\244][\128-\191]*'

-- Split text into { text = ..., bold = bool } segments. Only paired ** count;
-- a stray ** stays literal.
function RichText.parse(text)
  local segments = {}
  local pos = 1
  while true do
    local s, e, inner = text:find('%*%*(.-)%*%*', pos)
    if not s then break end
    if s > pos then segments[#segments + 1] = { text = text:sub(pos, s - 1), bold = false } end
    if inner ~= '' then segments[#segments + 1] = { text = inner, bold = true } end
    pos = e + 1
  end
  if pos <= #text then segments[#segments + 1] = { text = text:sub(pos), bold = false } end
  return segments
end

-- Tokens: words, runs of spaces, and newlines, each tagged with its boldness.
local function tokenize(segments)
  local tokens = {}
  local function add_words(piece, bold)
    for space, word in piece:gmatch('([ \t]*)([^ \t]*)') do
      if space ~= '' then tokens[#tokens + 1] = { kind = 'space', text = ' ', bold = bold } end
      if word ~= '' then tokens[#tokens + 1] = { kind = 'word', text = word, bold = bold } end
    end
  end
  for _, seg in ipairs(segments) do
    local pos = 1
    while true do
      local nl = seg.text:find('\n', pos, true)
      add_words(seg.text:sub(pos, (nl or 0) - 1), seg.bold)
      if not nl then break end
      tokens[#tokens + 1] = { kind = 'newline' }
      pos = nl + 1
    end
  end
  return tokens
end

-- Break a word wider than the line into pieces that fit (at least one char each).
local function split_word(word, font, width)
  local pieces, current = {}, ''
  for ch in word:gmatch(UTF8_CHAR) do
    if current ~= '' and font:getWidth(current .. ch) > width then
      pieces[#pieces + 1] = current
      current = ch
    else
      current = current .. ch
    end
  end
  if current ~= '' then pieces[#pieces + 1] = current end
  return pieces
end

-- Lay ``text`` out to ``width``. Returns { lines = {...}, height = n }; each
-- line is { width = w, runs = { { text, font, x }, ... } }.
function RichText.layout(text, regular, bold, width)
  local lines = {}
  local line = { width = 0, runs = {} }
  local pending_space -- spaces are only placed once a word follows them

  local function push_line()
    lines[#lines + 1] = line
    line = { width = 0, runs = {} }
    pending_space = nil
  end

  local function place(str, font)
    local last = line.runs[#line.runs]
    if last and last.font == font then
      last.text = last.text .. str
    else
      line.runs[#line.runs + 1] = { text = str, font = font, x = line.width }
    end
    line.width = line.width + font:getWidth(str)
  end

  for _, token in ipairs(tokenize(RichText.parse(text or ''))) do
    if token.kind == 'newline' then
      push_line()
    elseif token.kind == 'space' then
      if #line.runs > 0 then pending_space = token end
    else
      local font = token.bold and bold or regular
      local space_w = pending_space and (pending_space.bold and bold or regular):getWidth(pending_space.text) or 0
      local word_w = font:getWidth(token.text)
      if #line.runs > 0 and line.width + space_w + word_w > width then
        push_line()
        space_w = 0
      end
      if pending_space then
        place(pending_space.text, pending_space.bold and bold or regular)
        pending_space = nil
      end
      if word_w <= width then
        place(token.text, font)
      else
        local pieces = split_word(token.text, font, width)
        for i, piece in ipairs(pieces) do
          if i > 1 or #line.runs > 0 and line.width + font:getWidth(piece) > width then push_line() end
          place(piece, font)
        end
      end
    end
  end
  lines[#lines + 1] = line

  local line_h = math.max(regular:getHeight(), bold:getHeight())
  return { lines = lines, line_height = line_h, height = #lines * line_h }
end

-- Draw a layout centred (default) or left-aligned in [x, x + width].
function RichText.draw(layout, x, y, width, align)
  for i, line in ipairs(layout.lines) do
    local left = x
    if align ~= 'left' then left = x + math.floor((width - line.width) / 2) end
    local top = y + (i - 1) * layout.line_height
    for _, run in ipairs(line.runs) do
      love.graphics.setFont(run.font)
      love.graphics.print(run.text, left + run.x, top)
    end
  end
end

return RichText
