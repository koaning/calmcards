-- D-pad directions from every way a pad can send them: D-pad buttons, the left stick (Anbernic's
-- Android, e.g. the RG Rotate, sends the D-pad as the left stick, with no D-pad button presses)
-- and, on pads without a gamepad mapping, the first hat and the first two axes.
--
-- Each source holds a direction separately. on_press(dir) runs when the first source pushes it, so
-- a pad that sends one push both as a D-pad button and as the stick still moves once.
local PadDirs = {}
PadDirs.__index = PadDirs

function PadDirs.new(on_press)
  return setmetatable({ on_press = on_press, by = { up = {}, down = {}, left = {}, right = {} } }, PadDirs)
end

function PadDirs:press(dir, src)
  local by = self.by[dir]
  local was = next(by) ~= nil
  by[src] = true
  if not was then self.on_press(dir) end
end

function PadDirs:release(dir, src)
  self.by[dir][src] = nil
end

-- Which of two opposite directions a source holds: d is -1, 0 or 1.
function PadDirs:steer(src, neg, pos, d)
  if d < 0 then self:release(pos, src); self:press(neg, src)
  elseif d > 0 then self:release(neg, src); self:press(pos, src)
  else self:release(neg, src); self:release(pos, src) end
end

-- A stick counts past half way and lets go below a third, so it doesn't flicker.
function PadDirs:axis(src, xy, v)
  local neg, pos = 'left', 'right'
  if xy == 'y' then neg, pos = 'up', 'down' end
  local d = 0
  if v <= -0.5 or (self.by[neg][src] and v < -0.33) then d = -1
  elseif v >= 0.5 or (self.by[pos][src] and v > 0.33) then d = 1 end
  self:steer(src, neg, pos, d)
end

-- A hat position from love.joystickhat: 'c', 'l', 'ru', ...
function PadDirs:hat(src, h)
  self:steer(src, 'left', 'right', h:find('l') and -1 or h:find('r') and 1 or 0)
  self:steer(src, 'up', 'down', h:find('u') and -1 or h:find('d') and 1 or 0)
end

return PadDirs
