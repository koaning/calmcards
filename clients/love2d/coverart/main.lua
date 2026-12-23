-- Renders the CalmCards cartridge cover: a square picture for the Geyser store.
--   love clients/love2d/coverart <out.png> [size]
-- The store crops covers to a square window, so a 4:3 screenshot loses its edges.
-- This draws a square scene with the game's own palette, fonts, and widgets instead.
-- It lives outside lovegame/ so it is not packed into the cart.

local game = love.filesystem.getSource() .. '/../lovegame/'
local UI = assert(loadfile(game .. 'menu_ui.lua'))()

local L = 256 -- logical canvas size; everything below is laid out in these units
local S = 2   -- canvas pixels per unit, set from the requested size

local function file_data(path, name)
  local f = assert(io.open(path, 'rb'), 'cannot open ' .. path)
  local data = f:read('*a')
  f:close()
  return love.filesystem.newFileData(data, name)
end

local font_files = {}
local fonts = {}
-- A font rasterised at its final pixel size, so text stays crisp at any scale.
local function font(name, size)
  local key = name .. size
  if not fonts[key] then
    font_files[name] = font_files[name] or file_data(game .. name, name)
    fonts[key] = love.graphics.newFont(font_files[name], math.floor(size * S + 0.5))
  end
  return fonts[key]
end

-- Text in logical units: x, y, w are units, size is the font size in units.
local function text(str, x, y, size, color, opts)
  opts = opts or {}
  local f = font(opts.regular and 'font_regular.ttf' or 'font.ttf', size)
  love.graphics.push()
  love.graphics.translate(x, y)
  love.graphics.scale(1 / S)
  love.graphics.setFont(f)
  if opts.shadow then
    love.graphics.setColor(opts.shadow)
    love.graphics.printf(str, 0, (opts.shadow_offset or 1.5) * S, (opts.w or L) * S, opts.align or 'left')
  end
  love.graphics.setColor(color)
  love.graphics.printf(str, 0, 0, (opts.w or L) * S, opts.align or 'left')
  love.graphics.pop()
  return f:getWidth(str) / S, f:getHeight() / S
end

local function width(str, size)
  return font('font.ttf', size):getWidth(str) / S
end

-- A blank card sheet, rotated about its centre, for the stack behind the front card.
local function back_card(cx, cy, w, h, angle, tint)
  love.graphics.push()
  love.graphics.translate(cx, cy)
  love.graphics.rotate(angle)
  UI.draw_tile(-w / 2, -h / 2, w, h, { radius = 12, lip_h = 4, fill = tint, lip = UI.COLORS.card_lip })
  love.graphics.pop()
end

local logo
-- The web app's logo (rendered to PNG by scripts/build_icons.py), size units wide.
local function draw_logo(x, y, size)
  if not logo then
    logo = love.graphics.newImage(love.image.newImageData(file_data(game .. 'logo-black-128.png', 'logo.png')),
      { mipmaps = true })
    logo:setMipmapFilter('linear')
  end
  love.graphics.setColor(1, 1, 1)
  love.graphics.draw(logo, x, y, 0, size / logo:getWidth(), size / logo:getHeight())
end

-- The front card carries the logo above the name, centred on the card.
local function front_card(x, y, w, h)
  local C = UI.COLORS
  UI.draw_tile(x, y, w, h, { radius = 14, lip_h = 5, fill = C.card, lip = C.card_lip, border = C.card_border })

  local size, logo_size, gap = 32, 40, 4
  local tw, th = width('CalmCards', size), font('font.ttf', size):getHeight() / S
  local top = y + (h - logo_size - gap - th) / 2
  draw_logo(x + (w - logo_size) / 2, top, logo_size)
  text('CalmCards', x + (w - tw) / 2, top + logo_size + gap, size, C.ink, { shadow = C.card_lip, shadow_offset = 2 })
end

local function rating_row(y)
  local C = UI.COLORS
  local labels = { 'Again', 'Hard', 'Good', 'Easy' }
  local gap, w, h = 6, 52, 24
  local x = (L - (#labels * w + (#labels - 1) * gap)) / 2
  for i, label in ipairs(labels) do
    local r = UI.RATINGS[label]
    local focused = label == 'Good'
    UI.draw_tile(x, y, w, h, {
      radius = 8, lip_h = 4,
      fill = focused and r.fill or C.card,
      lip = focused and r.lip or C.card_lip,
      gloss = focused, focused = focused,
    })
    text(label, x, y + 5.5, 10.5, focused and C.white or r.text_dim, { w = w, align = 'center' })
    x = x + w + gap
  end
end

function love.load(args)
  local out = args[1]
  assert(out, 'usage: love clients/love2d/coverart <out.png> [size]')
  local size = tonumber(args[2] or '512')
  S = size / L

  UI.init()

  local canvas = love.graphics.newCanvas(size, size, { msaa = 8 })
  love.graphics.setCanvas(canvas)
  love.graphics.clear(0, 0, 0, 0)
  love.graphics.push()
  love.graphics.scale(S)

  UI.draw_backdrop(L, L, 0)
  local cw, ch = 196, 132
  local cx, cy = L / 2, 104
  back_card(cx - 8, cy + 6, cw, ch, -0.17, { 0.86, 0.92, 0.99 })
  back_card(cx + 8, cy + 3, cw, ch, 0.1, { 0.94, 0.96, 0.99 })
  front_card(cx - cw / 2, cy - ch / 2, cw, ch)


  rating_row(198)

  love.graphics.pop()
  -- Multisampled canvases can't be read back, so resolve into a plain one.
  local plain = love.graphics.newCanvas(size, size)
  love.graphics.setCanvas(plain)
  love.graphics.clear(0, 0, 0, 0)
  love.graphics.setColor(1, 1, 1)
  love.graphics.draw(canvas)
  love.graphics.setCanvas()

  local png = plain:newImageData():encode('png')
  local f = assert(io.open(out, 'wb'))
  f:write(png:getString())
  f:close()
  print('wrote ' .. out)
  love.event.quit()
end
