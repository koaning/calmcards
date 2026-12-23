-- Playful, clean Nintendo / Mario-inspired menu primitives for CalmCards.
-- Tactile 3D-lipped rounded menu buttons, crisp cream card sheets, bright
-- Mario sky diagonal-stripe canvas, sunny-yellow focus rings, and clean
-- handheld controller icons.

local M = {}

M.COLORS = {
  sky_top = { 0.24, 0.56, 0.94 },
  sky_bot = { 0.38, 0.70, 0.98 },
  stripe = { 1.00, 1.00, 1.00, 0.085 },
  shadow = { 0.08, 0.22, 0.46, 0.26 },
  shadow_soft = { 0.08, 0.22, 0.46, 0.16 },

  card = { 1.00, 0.992, 0.968 },
  card_lip = { 0.78, 0.85, 0.93 },
  card_border = { 0.84, 0.90, 0.96 },
  -- Review card face: a soft grey-cream so white edges in card images
  -- (flags, diagrams) stay distinguishable from the card itself.
  review_card = { 0.925, 0.92, 0.905 },
  review_rule = { 0.82, 0.84, 0.87 },

  ink = { 0.14, 0.19, 0.30 },
  ink_soft = { 0.36, 0.44, 0.56 },
  ink_dim = { 0.54, 0.62, 0.72 },
  white = { 1.00, 1.00, 1.00 },

  mario_red = { 0.90, 0.16, 0.15 },
  mario_red_lip = { 0.66, 0.09, 0.09 },
  mario_yellow = { 1.00, 0.83, 0.16 },
  mario_yellow_lip = { 0.82, 0.58, 0.04 },
  mario_green = { 0.15, 0.70, 0.32 },
  mario_green_lip = { 0.09, 0.49, 0.21 },
  mario_blue = { 0.11, 0.56, 0.92 },
  mario_blue_lip = { 0.06, 0.39, 0.68 },
  mario_orange = { 0.96, 0.58, 0.07 },
  mario_orange_lip = { 0.72, 0.39, 0.02 },

  tag_bg = { 0.90, 0.95, 1.00 },
  tag_border = { 0.76, 0.86, 0.97 },
  tag_text = { 0.14, 0.42, 0.76 },

  footer_bg = { 0.09, 0.26, 0.54, 0.42 },
  footer_text = { 0.96, 0.98, 1.00 },
  pill_bg = { 1.00, 1.00, 1.00, 0.92 },
  pill_text = { 0.14, 0.24, 0.42 },

  warn_bg = { 1.00, 0.93, 0.86 },
  warn_text = { 0.76, 0.26, 0.08 },
}

M.RATINGS = {
  Again = {
    fill = M.COLORS.mario_red,
    lip = M.COLORS.mario_red_lip,
    dot = M.COLORS.mario_red,
    text_dim = { 0.78, 0.14, 0.14 },
  },
  Hard = {
    fill = M.COLORS.mario_orange,
    lip = M.COLORS.mario_orange_lip,
    dot = M.COLORS.mario_orange,
    text_dim = { 0.76, 0.42, 0.04 },
  },
  Good = {
    fill = M.COLORS.mario_green,
    lip = M.COLORS.mario_green_lip,
    dot = M.COLORS.mario_green,
    text_dim = { 0.10, 0.54, 0.24 },
  },
  Easy = {
    fill = M.COLORS.mario_blue,
    lip = M.COLORS.mario_blue_lip,
    dot = M.COLORS.mario_blue,
    text_dim = { 0.08, 0.44, 0.76 },
  },
}

local sky_mesh = nil

function M.init()
  if sky_mesh then return end
  local t, b = M.COLORS.sky_top, M.COLORS.sky_bot
  sky_mesh = love.graphics.newMesh({
    { 0, 0, 0, 0, t[1], t[2], t[3], 1 },
    { 1, 0, 1, 0, t[1], t[2], t[3], 1 },
    { 1, 1, 1, 1, b[1], b[2], b[3], 1 },
    { 0, 1, 0, 1, b[1], b[2], b[3], 1 },
  }, 'fan')
end

function M.print_shadow(text, x, y, color, shadow_color, offset)
  local o = offset or 2
  love.graphics.setColor(shadow_color or M.COLORS.shadow)
  love.graphics.print(text, x, y + o)
  love.graphics.setColor(color or M.COLORS.white)
  love.graphics.print(text, x, y)
end

function M.printf_shadow(text, x, y, limit, align, color, shadow_color, offset)
  local o = offset or 2
  love.graphics.setColor(shadow_color or M.COLORS.shadow)
  love.graphics.printf(text, x, y + o, limit, align)
  love.graphics.setColor(color or M.COLORS.white)
  love.graphics.printf(text, x, y, limit, align)
end

-- Classic Mario menu sky-blue backdrop with subtle diagonal tonal stripes.
function M.draw_backdrop(w, h, time)
  love.graphics.setColor(1, 1, 1, 1)
  love.graphics.draw(sky_mesh, 0, 0, 0, w, h)

  local stripe_w = 28
  local period = stripe_w * 2
  local drift = os.getenv('CALMCARDS_SCREENSHOT') and 0 or ((time or 0) * 14 % period)

  love.graphics.setColor(M.COLORS.stripe)
  for x = -h - period, w + period, period do
    local sx = x + drift
    love.graphics.polygon(
      'fill',
      sx, 0,
      sx + stripe_w, 0,
      sx + stripe_w + h * 0.55, h,
      sx + h * 0.55, h
    )
  end
end

-- Tactile 3D-lipped Nintendo menu panel or button.
-- Draws soft drop shadow, chunky darker bottom lip, crisp rounded face,
-- optional top gloss highlight, and optional sunny-yellow focus ring.
function M.draw_tile(x, y, w, h, opts)
  opts = opts or {}
  local r = opts.radius or 6
  local lip = opts.lip_h or 5
  local fill = opts.fill or M.COLORS.card
  local lip_color = opts.lip or M.COLORS.card_lip
  local focused = opts.focused

  -- Soft drop shadow below lip.
  love.graphics.setColor(M.COLORS.shadow)
  love.graphics.rectangle('fill', x, y + lip + 3, w, h, r, r)

  -- Chunky sunny-yellow Mario focus outline wrapping the whole tactile button.
  if focused then
    local pad = 3.5
    love.graphics.setColor(M.COLORS.mario_yellow_lip)
    love.graphics.rectangle('fill', x - pad, y - pad + 2, w + pad * 2, h + lip + pad * 2, r + 3, r + 3)
    love.graphics.setColor(M.COLORS.mario_yellow)
    love.graphics.rectangle('fill', x - pad, y - pad, w + pad * 2, h + lip + pad * 2 - 2, r + 3, r + 3)
  end

  -- 3D bottom lip.
  love.graphics.setColor(lip_color)
  love.graphics.rectangle('fill', x, y + lip, w, h, r, r)

  -- Crisp main face.
  love.graphics.setColor(fill)
  love.graphics.rectangle('fill', x, y, w, h, r, r)

  -- Subtle glossy top highlight on colored buttons.
  if opts.gloss then
    love.graphics.setColor(1, 1, 1, 0.22)
    love.graphics.rectangle('fill', x + 6, y + 3, w - 12, math.max(5, h * 0.24), r * 0.5, r * 0.5)
  elseif opts.border then
    love.graphics.setColor(opts.border)
    love.graphics.setLineWidth(1.5)
    love.graphics.rectangle('line', x + 0.75, y + 0.75, w - 1.5, h - 1.5, r, r)
  end
end

-- Playful Mario menu pointer triangle (sunshine yellow with crisp white rim).
function M.draw_pointer(x, y, time)
  local bob = os.getenv('CALMCARDS_SCREENSHOT') and 0 or (math.sin((time or 0) * 7.5) * 3)
  local px = x + bob
  local py = y

  love.graphics.setColor(M.COLORS.shadow)
  love.graphics.polygon('fill', px - 1, py - 9, px + 14, py + 2, px - 1, py + 13)
  love.graphics.setColor(M.COLORS.white)
  love.graphics.polygon('fill', px - 2, py - 11, px + 15, py, px - 2, py + 11)
  love.graphics.setColor(M.COLORS.mario_yellow)
  love.graphics.polygon('fill', px, py - 8, px + 11, py, px, py + 8)
end

-- Clean rounded divider with small yellow accent dot.
function M.draw_divider(x, y, w)
  local cx = x + w / 2
  love.graphics.setColor(0.84, 0.90, 0.96)
  love.graphics.rectangle('fill', x, y, w / 2 - 12, 2, 1, 1)
  love.graphics.rectangle('fill', cx + 12, y, w / 2 - 12, 2, 1, 1)
  love.graphics.setColor(M.COLORS.mario_yellow)
  love.graphics.circle('fill', cx, y + 1, 4.5)
  love.graphics.setColor(M.COLORS.mario_yellow_lip)
  love.graphics.setLineWidth(1.2)
  love.graphics.circle('line', cx, y + 1, 4.5)
end

-- Cheerful rounded Mario Power Star for the "All caught up!" screen.
function M.draw_star(cx, cy, outer_r)
  local inner_r = outer_r * 0.48
  local pts = {}
  local shadow_pts = {}
  for i = 0, 9 do
    local angle = -math.pi / 2 + i * (math.pi / 5)
    local r = (i % 2 == 0) and outer_r or inner_r
    local px = cx + math.cos(angle) * r
    local py = cy + math.sin(angle) * r
    pts[#pts + 1] = px
    pts[#pts + 1] = py
    shadow_pts[#shadow_pts + 1] = px
    shadow_pts[#shadow_pts + 1] = py + 3.5
  end

  -- Soft shadow / 3D lip.
  love.graphics.setColor(M.COLORS.mario_yellow_lip)
  love.graphics.polygon('fill', shadow_pts)

  -- Bright Mario gold star body.
  love.graphics.setColor(M.COLORS.mario_yellow)
  love.graphics.polygon('fill', pts)

  -- Subtle warm outline.
  love.graphics.setColor(M.COLORS.mario_yellow_lip)
  love.graphics.setLineWidth(2)
  love.graphics.polygon('line', pts)

  -- Cute classic Mario star eyes!
  local ex = outer_r * 0.17
  local ey = cy - outer_r * 0.04
  love.graphics.setColor(M.COLORS.ink)
  love.graphics.ellipse('fill', cx - ex, ey, outer_r * 0.075, outer_r * 0.17)
  love.graphics.ellipse('fill', cx + ex, ey, outer_r * 0.075, outer_r * 0.17)
  love.graphics.setColor(1, 1, 1, 0.9)
  love.graphics.circle('fill', cx - ex - 1, ey - outer_r * 0.07, outer_r * 0.032)
  love.graphics.circle('fill', cx + ex - 1, ey - outer_r * 0.07, outer_r * 0.032)
end

-- Clean tactile mini stacked-cards icon for the CalmCards brand pill.
-- The CalmCards logo, rasterised from the web app's static/icons/icon-*.svg
-- by scripts/build_icons.py at each size drawn here (logo-<variant>-<size>.png;
-- white-24 and black-48), so it is drawn 1:1 and its thin strokes stay sharp.
local logos = {}
function M.draw_logo(x, y, size, variant)
  local file = 'logo-' .. (variant or 'white') .. '-' .. size .. '.png'
  if logos[file] == nil then
    logos[file] = love.filesystem.getInfo(file) and love.graphics.newImage(file) or false
  end
  if not logos[file] then return end
  love.graphics.setColor(1, 1, 1, 1)
  love.graphics.draw(logos[file], math.floor(x + 0.5), math.floor(y + 0.5))
end

-- Clean rounded pill badge (QUESTION / ANSWER / tags). Returns width.
function M.draw_badge(x, y, font, text, bg, fg, h)
  h = h or 24
  love.graphics.setFont(font)
  local tw = font:getWidth(text)
  local th = font:getHeight()
  local w = tw + 20
  love.graphics.setColor(bg)
  love.graphics.rectangle('fill', x, y, w, h, 4, 4)
  love.graphics.setColor(fg)
  love.graphics.print(text, x + 10, y + (h - th) / 2 - 0.5)
  return w
end

-- Clean Nintendo circular (A) button icon. Returns width.
function M.draw_button_a(x, y, font, inverted)
  local r = 10
  local cx, cy = x + r, y + r
  love.graphics.setColor(M.COLORS.shadow_soft)
  love.graphics.circle('fill', cx, cy + 1.5, r)
  if inverted then
    love.graphics.setColor(M.COLORS.white)
    love.graphics.circle('fill', cx, cy, r)
    love.graphics.setColor(M.COLORS.mario_red)
  else
    love.graphics.setColor(M.COLORS.mario_red)
    love.graphics.circle('fill', cx, cy, r)
    love.graphics.setColor(1, 1, 1, 0.25)
    love.graphics.arc('fill', cx, cy, r - 1, math.pi * 1.1, math.pi * 1.9)
    love.graphics.setColor(M.COLORS.white)
  end
  love.graphics.setFont(font)
  local aw = font:getWidth('A')
  local ah = font:getHeight()
  love.graphics.print('A', cx - aw / 2, cy - ah / 2 - 0.5)
  return r * 2
end

-- Clean Nintendo D-pad icon. Returns width.
function M.draw_dpad(x, y)
  local cx, cy = x + 10, y + 10
  love.graphics.setColor(M.COLORS.shadow_soft)
  love.graphics.rectangle('fill', cx - 3.5, cy - 8, 7, 18, 2, 2)
  love.graphics.rectangle('fill', cx - 9, cy - 2.5, 18, 7, 2, 2)

  love.graphics.setColor(M.COLORS.pill_bg)
  love.graphics.rectangle('fill', cx - 3.5, cy - 9, 7, 18, 2, 2)
  love.graphics.rectangle('fill', cx - 9, cy - 3.5, 18, 7, 2, 2)
  love.graphics.setColor(0.14, 0.24, 0.42, 0.25)
  love.graphics.circle('fill', cx, cy, 2.2)
  return 20
end

-- Clean rounded START / SELECT capsule badge. Returns width.
function M.draw_button_pill(x, y, font, text)
  love.graphics.setFont(font)
  local tw = font:getWidth(text)
  local th = font:getHeight()
  local w = tw + 14
  local h = 20
  love.graphics.setColor(M.COLORS.shadow_soft)
  love.graphics.rectangle('fill', x, y + 1.5, w, h, 4, 4)
  love.graphics.setColor(M.COLORS.pill_bg)
  love.graphics.rectangle('fill', x, y, w, h, 4, 4)
  love.graphics.setColor(M.COLORS.pill_text)
  love.graphics.print(text, x + 7, y + (h - th) / 2 - 0.5)
  return w
end

-- Card flag (like the web app's ⚑): a pole with a swallow-tailed banner,
-- h pixels tall. Orange when flagged, a faint outline when not. Returns width.
function M.draw_flag(x, y, h, flagged)
  local w = math.floor(h * 0.8)
  local pole_w = math.max(2, math.floor(h / 9))
  local bx, by, bh = x + pole_w, y + 1, math.floor(h * 0.55)
  local banner = { bx, by, x + w, by, x + w - bh * 0.35, by + bh / 2, x + w, by + bh, bx, by + bh }
  if flagged then
    love.graphics.setColor(M.COLORS.mario_orange_lip)
    love.graphics.rectangle('fill', x, y, pole_w, h, 1, 1)
    love.graphics.setColor(M.COLORS.mario_orange)
    love.graphics.polygon('fill', banner)
  else
    love.graphics.setColor(M.COLORS.card_lip)
    love.graphics.rectangle('fill', x, y, pole_w, h, 1, 1)
    love.graphics.setLineWidth(1.5)
    love.graphics.setLineJoin('miter')
    love.graphics.polygon('line', banner)
  end
  return w
end

-- Mario-green progress gauge. The fill is drawn at its exact width so the
-- bar never overstates progress.
function M.draw_progress(x, y, w, h, ratio)
  local r = math.max(0, math.min(1, ratio or 0))
  local corner = math.min(3, h / 2)
  love.graphics.setColor(0.86, 0.91, 0.97)
  love.graphics.rectangle('fill', x, y, w, h, corner, corner)
  local fw = w * r
  if fw > 0 then
    local fc = math.min(corner, fw / 2)
    love.graphics.setColor(M.COLORS.mario_green)
    love.graphics.rectangle('fill', x, y, fw, h, fc, fc)
    if fw > 6 then
      love.graphics.setColor(1, 1, 1, 0.28)
      love.graphics.rectangle('fill', x + 2, y + 2, fw - 4, h * 0.3, 1, 1)
    end
  end
end

-- Clean smooth bouncing scroll / continue chevron.
function M.draw_chevron(x, y, dir, color)
  love.graphics.setColor(color or M.COLORS.mario_yellow)
  if dir == 'up' then
    love.graphics.polygon('fill', x - 6, y + 4, x + 6, y + 4, x, y - 4)
  else
    love.graphics.polygon('fill', x - 6, y - 4, x + 6, y - 4, x, y + 4)
  end
end

return M
