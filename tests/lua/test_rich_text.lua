-- Run: luajit tests/lua/test_rich_text.lua <lovegame dir>
-- Exercises rich_text.lua's **bold** parsing and word wrapping with stub fonts.
local game_dir = arg[1]
package.path = game_dir .. '/?.lua;' .. package.path
local RichText = require('rich_text')

-- Every character is 1 unit wide (bold: 2), so widths are easy to reason about.
local function stub_font(char_w, height)
  return {
    getWidth = function(_, s) local n = 0; for _ in s:gmatch('[%z\1-\127\194-\244][\128-\191]*') do n = n + 1 end; return n * char_w end,
    getHeight = function() return height end,
  }
end
local regular, bold = stub_font(1, 10), stub_font(2, 12)

local failures = 0
local function check(cond, msg)
  if not cond then failures = failures + 1; print('FAIL: ' .. msg) else print('ok   ' .. msg) end
end

local function describe(layout)
  local out = {}
  for _, line in ipairs(layout.lines) do
    local parts = {}
    for _, run in ipairs(line.runs) do
      parts[#parts + 1] = (run.font == bold and '*' or '') .. run.text .. (run.font == bold and '*' or '')
    end
    out[#out + 1] = table.concat(parts, '')
  end
  return table.concat(out, '|')
end

local function lay(text, width) return describe(RichText.layout(text, regular, bold, width)) end

-- Parsing
local segs = RichText.parse('a **b** c')
check(#segs == 3 and segs[2].text == 'b' and segs[2].bold and not segs[1].bold, 'parses a bold span')
check(#RichText.parse('2 ** 3') == 1, 'stray ** stays literal')
check(lay('a ** b', 100) == 'a ** b', 'stray ** is drawn as text')
check(lay('****', 100) == '', 'empty bold span vanishes')

-- Layout
check(lay('plain text', 100) == 'plain text', 'short text is one line')
check(lay('a **bold** word', 100) == 'a *bold* word', 'bold run sits between regular runs')
check(lay('one two three', 7) == 'one two|three', 'wraps at word boundaries')
check(lay('**aaa** bbb', 7) == '*aaa*|bbb', 'bold words take more room when wrapping')
check(lay('a\n\nb', 100) == 'a||b', 'keeps blank lines')
check(lay('**x\ny**', 100) == '*x*|*y*', 'bold span across a newline')
check(lay('abcdefghij', 4) == 'abcd|efgh|ij', 'splits words longer than the line')
check(lay('é€abc', 2) == 'é€|ab|c', 'splits on UTF-8 characters, not bytes')
check(lay('   lead  and   gaps ', 100) == 'lead and gaps', 'collapses spaces, drops leading/trailing ones')
check(lay('', 100) == '', 'empty text')

local layout = RichText.layout('a **b**\nc', regular, bold, 100)
check(layout.height == 24 and layout.line_height == 12, 'height uses the taller font per line')
check(layout.lines[1].width == 4, 'line width counts both fonts (a + space + bold b)')
check(layout.lines[1].runs[2].x == 2, 'runs are positioned after the preceding text')

if failures > 0 then
  print(failures .. ' rich-text check(s) failed')
  os.exit(1)
end
print('all rich-text checks passed')
