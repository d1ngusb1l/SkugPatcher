ModInfo = { ModName = "SkugShadowRotation", Version = 1, Author = "d1ngusb1l", Desc = "Super shadows turn together with the character" }

-- Stock: during a super the game keeps the last poses of a character and draws them as
-- after-images. Each kept pose has the sprite, place, scale and side, but not the angle
-- (ARTROTATION, variable 122), so a turned character leaves upright shadows in the wrong place.
-- Here the angle is kept with each pose, in whole degrees, and used when the pose is drawn.
-- Looks only: nothing in a match depends on it.
-- Only the running game's memory changes; the exe file is never touched.
-- Every check must pass first, otherwise the game is left as it is.

local TIMESTAMP, IMAGE_SIZE = 0x6AF3723F, 0x8BD000 -- Steam build 26588330
local KEEP, DRAW, ONE = 0xA3AFD, 0xA32F0, 0x407B78

-- A kept pose takes 60 bytes. Byte 28h says which side it faces and 2Ah-2Bh are unused:
-- the angle goes there. Both pieces of new code fit in place of longer stock code that
-- did the same work, so no other space in the game is used.
local function stock_keep(base)
    return "\xF3\x0F\x10\x83\xE0\x00\x00\x00\x0F\x2E\x05" .. string.pack("<I4", (base + ONE) & 0xFFFFFFFF)
        .. "\x9F\xF6\xC4\x44\x7A\x04\xB0\x01\xEB\x02\x32\xC0\x88\x44\xB7\x28"
end
local NEW_KEEP = "\x81\xBB\xE0\x00\x00\x00\x00\x00\x80\x3F"  -- does the character face right (1.0)?
    .. "\x0F\x94\xC0\x88\x44\xB7\x28"                      -- keep the answer, as stock does
    .. "\xF3\x0F\x2C\x83\xE8\x01\x00\x00"                  -- eax = ARTROTATION
    .. "\x66\x89\x44\xB7\x2A\x90"                          -- keep it

-- Stock works out a place as origin + (art - origin) with a detour through floats, which gives
-- the art's place again. The new code copies it, and adds the point to turn around and the angle.
local STOCK_DRAW = "\x8B\x44\xB7\x0C\x2B\x44\xB7\x20\x66\x0F\x6E\xC0\x0F\x5B\xC0\xF3\x0F\x2C\xC0\x03\x44\xB7\x20\x89\x85\xF4\xFE\xFF\xFF"
    .. "\x8B\x44\xB7\x10\x2B\x44\xB7\x24\x66\x0F\x6E\xC0\x0F\x5B\xC0\xF3\x0F\x2C\xC0\x03\x44\xB7\x24\x89\x85\xF8\xFE\xFF\xFF"
local NEW_DRAW = "\x8B\x44\xB7\x0C\x89\x85\xF4\xFE\xFF\xFF\x8B\x44\xB7\x10\x89\x85\xF8\xFE\xFF\xFF" -- art
    .. "\x8B\x44\xB7\x20\x89\x85\xFC\xFE\xFF\xFF\x8B\x44\xB7\x24\x89\x85\x00\xFF\xFF\xFF"          -- origin
    .. "\x0F\xBF\x44\xB7\x2A\xF3\x0F\x2A\xC0\xF3\x0F\x11\x45\xBC"                                  -- angle
    .. "\x0F\x1F\x40\x00"

local function apply()
    local base = math.tointeger(CCLib.getGameBaseAddress()) & 0xFFFFFFFF
    local function read(at, size) return CCLib.readAddressString(base + at, size) end
    local function write(at, data)
        return CCLib.writeAddressString(base + at, #data, data) and read(at, #data) == data
    end
    if read(0, 2) ~= "MZ" then return "left alone, the game could not be read" end
    local pe = string.unpack("<I4", read(0x3C, 4))
    if pe > 0x1000 or string.unpack("<I4", read(pe + 8, 4)) ~= TIMESTAMP
        or string.unpack("<I4", read(pe + 80, 4)) ~= IMAGE_SIZE then
        return "left alone, this game version is not supported"
    end
    -- In this order the game's code is valid after every step.
    local steps = { { KEEP, stock_keep(base), NEW_KEEP }, { DRAW, STOCK_DRAW, NEW_DRAW } }
    local done, stock = true, true
    for _, step in ipairs(steps) do
        assert(#step[2] == #step[3], "wrong size")
        local now = read(step[1], #step[2])
        done, stock = done and now == step[3], stock and now == step[2]
    end
    if done then return "on (already applied)" end
    if not stock then
        return "left alone, something else changed this part of the game"
    end
    for i, step in ipairs(steps) do
        if not write(step[1], step[3]) then
            for j = i, 1, -1 do
                if not write(steps[j][1], steps[j][2]) then return "FAILED halfway, restart the game" end
            end
            return "off, the loader could not write it"
        end
    end
    return "on"
end

local function launch()
    local ok, result = pcall(apply)
    local text = "Shadow rotation: " .. (ok and result or "stopped, " .. tostring(result))
    print("[SkugShadowRotation] " .. text)
    local file = io.open(CCLib.work_dir .. "\\mods\\SkugShadowRotation.log", "w")
    if file then
        file:write("Last launch: ", os.date("%Y-%m-%d %H:%M"), "\n", text, "\n")
        file:close()
    end
end

Mod = { install = function() end, update = function() end, init = function() end, launch = launch }
