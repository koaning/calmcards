-- Run: luajit tests/lua/test_pad_dirs.lua <lovegame dir>
-- Pad directions reach the app however the pad sends the D-pad: as D-pad buttons, as the left
-- stick (Anbernic's Android, e.g. the RG Rotate) or as a hat, once per push. Loads main.lua on a
-- stub love and records the directions its pad callbacks hand to the app.
local game_dir = arg[1]
package.path = game_dir .. '/?.lua;' .. package.path

-- A love whose every function does nothing and returns a do-nothing object.
local function anything()
  return setmetatable({}, { __index = function() return anything end, __call = function() return anything() end })
end
love = setmetatable({}, { __index = function(t, k) local v = anything(); rawset(t, k, v); return v end })

local got = {}
local PadDirs = require('pad_dirs')
local new = PadDirs.new
PadDirs.new = function(on_press)
  return new(function(dir) got[#got + 1] = dir; on_press(dir) end)
end
dofile(game_dir .. '/main.lua')

local failures = 0
local function check(cond, msg)
  if not cond then failures = failures + 1; print('FAIL: ' .. msg) else print('ok   ' .. msg) end
end
local function took(want, msg)
  check(table.concat(got, ' ') == want, msg .. ' (got: ' .. table.concat(got, ' ') .. ')')
  got = {}
end

local pad = { isGamepad = function() return true end, getName = function() return 'pad' end }
local stick = { isGamepad = function() return false end, getName = function() return 'Generic pad' end }
local tilt = { isGamepad = function() return false end, getName = function() return 'Android Accelerometer' end }

-- D-pad buttons, as before.
love.gamepadpressed(pad, 'dpdown'); love.gamepadreleased(pad, 'dpdown')
love.gamepadpressed(pad, 'dpleft'); love.gamepadreleased(pad, 'dpleft')
took('down left', 'D-pad buttons move')

-- The D-pad as the left stick: menus (up/down) and ratings (left/right), once per push.
for _, v in ipairs({ 0.2, 0.7, 1, 0.9, 0.4, 0 }) do love.gamepadaxis(pad, 'lefty', v) end
for _, v in ipairs({ -1, -1, 0 }) do love.gamepadaxis(pad, 'lefty', v) end
for _, v in ipairs({ 1, 0, -1, 0 }) do love.gamepadaxis(pad, 'leftx', v) end
took('down up right left', 'the left stick moves once per push')

-- One push sent both as a D-pad button and as the stick moves once.
love.gamepadpressed(pad, 'dpright'); love.gamepadaxis(pad, 'leftx', 1)
love.gamepadreleased(pad, 'dpright'); love.gamepadaxis(pad, 'leftx', 0)
took('right', 'a push sent as button and stick moves once')

-- Pads without a mapping: the hat and the first axes; a tilt sensor is ignored.
love.joystickhat(stick, 1, 'd'); love.joystickhat(stick, 1, 'c')
love.joystickaxis(stick, 1, -1); love.joystickaxis(stick, 1, 0)
love.joystickaxis(tilt, 2, 1); love.joystickaxis(tilt, 2, 0)
love.joystickaxis(pad, 1, 1) -- mapped pads go through gamepadaxis
took('down left', 'unmapped pads steer with hat and axes, the tilt sensor does not')

if failures > 0 then os.exit(1) end
print('all pad-direction checks passed')
