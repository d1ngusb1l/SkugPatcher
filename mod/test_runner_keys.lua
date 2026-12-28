ModInfo = { ModName = "TestRunnerKeys", Version = 2, Author = "d1ngusb1l", Desc = "Turns on the game's own debug keys (test copies only)" }

-- Same as starting the game with -debugkeys: that option only sets this byte.
-- 0 stops and resumes, - slows down, then stops, then steps one frame, = speeds up again.
-- Only the running game's memory changes. Not part of the released package.
-- Once a second TestRunnerKeys.log gets a line if something the keys depend on has changed.

local TIMESTAMP, IMAGE_SIZE = 0x6AF3723F, 0x8BD000
local FLAG, READER = 0x85EA49, 0x119654
local ACTIVE, ROOT, MODE, BLOCK, ONLINE, SPEED = 0x85EA0C, 0x85EA4C, 0x174, 0x85EA27, 0x85EA56, 0x86DBF8

local function apply()
    local base = math.tointeger(CCLib.getGameBaseAddress()) & 0xFFFFFFFF
    local function read(at, size) return CCLib.readAddressString(base + at, size) end
    if read(0, 2) ~= "MZ" then return "off, the game could not be read" end
    local pe = string.unpack("<I4", read(0x3C, 4))
    if pe > 0x1000 or string.unpack("<I4", read(pe + 8, 4)) ~= TIMESTAMP
        or string.unpack("<I4", read(pe + 80, 4)) ~= IMAGE_SIZE then
        return "off, this game version is not supported"
    end
    -- The check that reads the byte: cmp byte ptr [flag], 0
    if read(READER, 7) ~= "\x80\x3D" .. string.pack("<I4", (base + FLAG) & 0xFFFFFFFF) .. "\x00" then
        return "off, something else changed this part of the game"
    end
    if read(FLAG, 1) == "\x01" then return "on (already)" end
    return CCLib.writeAddressString(base + FLAG, 1, "\x01") and read(FLAG, 1) == "\x01" and "on" or "off, the loader could not write it"
end

local LOG = CCLib.work_dir .. "\\mods\\TestRunnerKeys.log"
local running, last, count = false, nil, 0

local function write(how, text)
    local file = io.open(LOG, how)
    if file then
        file:write(text, "\n")
        file:close()
    end
end

local function launch()
    local ok, result = pcall(apply)
    local text = "Debug keys: " .. (ok and result or "stopped, " .. tostring(result))
    print("[TestRunnerKeys] " .. text)
    write("w", "Last launch: " .. os.date("%Y-%m-%d %H:%M") .. "\n" .. text)
    running = ok and result:find("^on") ~= nil
end

local function watch()
    local base = math.tointeger(CCLib.getGameBaseAddress()) & 0xFFFFFFFF
    local function byte(at) return string.byte(CCLib.readAddressString(base + at, 1)) end
    local function number(at) return (string.unpack("<I4", CCLib.readAddressString(base + at, 4))) end
    local root = number(ROOT)
    local mode = root ~= 0 and string.unpack("<I4", CCLib.readAddressString(root + MODE, 4)) or "none"
    local state = string.format("keys %s, game window %s, mode %s, online %d, blocked %d, speed step %d",
        byte(FLAG) == 1 and "on" or "OFF", number(ACTIVE) ~= 0 and "has the keyboard" or "WITHOUT the keyboard",
        mode, byte(ONLINE), byte(BLOCK), number(SPEED))
    if state ~= last then
        last, count = state, count + 1
        write("a", os.date("%H:%M:%S ") .. state)
    end
end

local function loop()
    if not running then return end
    if not pcall(watch) or count >= 300 then running = false end
end

Mod = { install = function() end, update = function() end, init = function() end, launch = launch, loop = loop }
