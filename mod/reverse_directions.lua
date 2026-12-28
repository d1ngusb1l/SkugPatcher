ModInfo = { ModName = "SkugReverseDirections", Version = 1, Author = "d1ngusb1l", Desc = "Characters with negative input lag have left and right reversed and block by holding forward" }

-- Stock: INPUTLAG (variable 141) below 0 counts as 0, and no stock script sets it below 0.
-- Here a character with INPUTLAG below 0 has left and right swapped in each new input as it
-- is stored, so movement and motions see the mirrored stick. Up and down are untouched.
-- Its guard checks are swapped as well: holding forward, up-forward or down-forward blocks,
-- and holding back does not.
-- Only the running game's memory changes; the exe file is never touched.
-- Every check must pass first, otherwise the game is left as it is.

local TIMESTAMP, IMAGE_SIZE = 0x6AF3723F, 0x8BD000 -- Steam build 26588330
local BRANCH, SPARE, CALL, AFTER = 0x98671, 0x986E7, 0x98731, 0xA3810
local MATCH, STEP_CALL, STEP, TRANSITION = 0x6E000, 0x6DDE3, 0x6C860, 0x988A1
local MIRROR = 0x3E7C98 -- the game's own left/right table, one int per direction
local MIRROR_TABLE = string.pack("<I4I4I4I4I4I4I4I4I4", 4, 3, 2, 1, 0, 7, 6, 5, 8)

-- The input routine stores the input in two places that do the same thing.
-- The branch to the second is pointed at the first, and the second (63 bytes)
-- then holds the new code. No other space in the game is used.
local STOCK_BRANCH, NEW_BRANCH = "\x7A\x74", "\x7A\xB6"
local STOCK_SPARE = "\x8B\x46\x18\x89\x45\xE8\xC7\x45\xFC\x01\x00\x00\x00\x83\xEC\x1C\x0F\x10\x06\x8B\xCC\x0F\x11\x01"
    .. "\xF3\x0F\x7E\x46\x10\x66\x0F\xD6\x41\x10\x89\x41\x18\x8D\x8F\xB4\x03\x00\x00\xE8\xE9\x49\xFD\xFF"
    .. "\x8D\x4D\xD0\xC7\x45\xFC\xFF\xFF\xFF\xFF\xE8\xBA\x3A\xFD\xFF"

local function relative(from, to) return string.pack("<i4", to - from) end

-- Directions count round the stick: 0 right, 2 down, 4 left, 6 up, diagonals between, 8 neutral.
local function newSpare(at)
    return "\x80\x7C\x24\x04\x00\x74\x24"          -- no input stored this frame: go to out
        .. "\xF6\x81\x37\x02\x00\x00\x80\x74\x1B"  -- INPUTLAG not below 0: go to out
        .. "\x8B\x81\xC0\x03\x00\x00\x6B\xC0\x1C"  -- eax = newest input's place in the history
        .. "\x03\x81\xB4\x03\x00\x00"
        .. "\x0F\xB6\x10\x8A\x14\x95" .. at(MIRROR) .. "\x88\x10" -- direction = mirror[direction]
        .. "\xE9" .. relative(SPARE + 48, AFTER)       -- out: on to the routine called before
        .. ("\xCC"):rep(15)
end

-- The routine that matches a condition's inputs works out "the input at this frame" twice in
-- a row for two outcomes of one test (164 bytes). Written once, using the game's own helper,
-- it takes 50 bytes, and the guard code below fits in the rest.
local STOCK_MATCH = "\x80\x7D\xFE\x00\x8B\x0A\x8B\x42\x04\x74\x4E"
    .. "\x3B\xC8\x74\x33\x85\xDB\x78\x2F\x2B\xC1\x33\xD2\xC1\xF8\x02\x69\xC8\xB7\x6D\xDB\xB6\x8B\xC3\x8B"
    .. "\x5D\xF8\xF7\xF1\x8B\x43\x0C\x2B\xC2\x33\xD2\x03\xC1\xF7\xF1\x8B\x0B\x8D\x04\xD5\x00\x00\x00\x00"
    .. "\x2B\xC2\x8D\x04\x81\xEB\x02\x33\xC0\xFF\x75\x0C\x8B\x4D\xEC\xFF\x75\x08\x50\xE8\x0D\xE8\xFF\xFF"
    .. "\x84\xC0\x74\x4D\xEB\x4F\x3B\xC8\x74\x33\x85\xDB\x78\x2F\x2B\xC1\x33\xD2\xC1\xF8\x02\x69\xC8\xB7"
    .. "\x6D\xDB\xB6\x8B\xC3\x8B\x5D\xF8\xF7\xF1\x8B\x43\x0C\x2B\xC2\x33\xD2\x03\xC1\xF7\xF1\x8B\x0B\x8D"
    .. "\x04\xD5\x00\x00\x00\x00\x2B\xC2\x8D\x04\x81\xEB\x02\x33\xC0\xFF\x75\x0C\x8B\xCF\xFF\x75\x08\x50"
    .. "\xE8\xC0\xE7\xFF\xFF\x84\xC0\x75\x53"
local GUARD = MATCH + 50

local function newMatch(at)
    local code = "\xFF\x75\x0C\xFF\x75\x08\x8D\x4D\x14\xE8" .. relative(MATCH + 14, 0x6D1A0) -- eax = input
        .. "\x50\x89\xF9\x80\x7D\xFE\x00\x74\x03\x8B\x4D\xEC"  -- ecx = first step, or the last one matched
        .. "\xE8" .. relative(MATCH + 31, STEP)
        .. "\x84\xC0\x0F\x84\x7D\x00\x00\x00"      -- no match: go on as before
        .. "\x80\x7D\xFE\x00\x75\x7B"              -- match: the same two ways out as before
        .. "\xE9" .. relative(MATCH + 50, 0x6E0F7)
        -- GUARD, run before a condition's first step is compared. ecx = step, ebx = character.
        .. "\x85\xDB\x74\x4C"                      -- no character: go to out
        .. "\xF6\x83\x37\x02\x00\x00\x80\x74\x43"  -- INPUTLAG not below 0: go to out
        .. "\x8B\x45\xF4\x66\x83\x38\x01\x75\x3A"  -- more than one step: go to out
        .. "\x80\x79\x03\x0A\x75\x34"              -- tests buttons (dashes do): go to out
        .. "\x80\x79\x01\x0A\x75\x11"              -- several directions: go to facing
        .. "\xF6\x01\x03\x75\x0C"                  -- not straight forward or back: go to facing
        .. "\x8B\x45\x00\x81\x78\x04" .. at(TRANSITION) .. "\x74\x1D" -- starts a walk: go to out
        .. "\x8B\x41\x18"                          -- facing: look through the step's tests
        .. "\x85\xC0\x74\x16"                      -- none left: go to out
        .. "\x80\x78\x04\x38\x75\x06\x80\x78\x14\x17\x74\x05" -- FACINGDIR against FACINGTOENEMY: go to flip
        .. "\x8B\x40\x1C\xEB\xEB"
        .. "\x80\x74\x24\x08\x01"                  -- flip: forward and back trade places
        .. "\xE9" .. relative(MATCH + 135, STEP)      -- out: compare the step
    return code .. ("\xCC"):rep(#STOCK_MATCH - #code)
end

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
    local function at(offset) return string.pack("<I4", (base + offset) & 0xFFFFFFFF) end
    if read(MIRROR, #MIRROR_TABLE) ~= MIRROR_TABLE then
        return "left alone, something else changed this part of the game"
    end
    -- In this order the game's code is valid after every step.
    local steps = {
        { MATCH, STOCK_MATCH, newMatch(at) },
        { STEP_CALL, "\xE8" .. relative(STEP_CALL + 5, STEP), "\xE8" .. relative(STEP_CALL + 5, GUARD) },
        { BRANCH, STOCK_BRANCH, NEW_BRANCH },
        { SPARE, STOCK_SPARE, newSpare(at) },
        { CALL, "\xE8" .. relative(CALL + 5, AFTER), "\xE8" .. relative(CALL + 5, SPARE) },
    }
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
    local text = "Reversed directions: " .. (ok and result or "stopped, " .. tostring(result))
    print("[SkugReverseDirections] " .. text)
    local file = io.open(CCLib.work_dir .. "\\mods\\SkugReverseDirections.log", "w")
    if file then
        file:write("Last launch: ", os.date("%Y-%m-%d %H:%M"), "\n", text, "\n")
        file:close()
    end
end

Mod = { install = function() end, update = function() end, init = function() end, launch = launch }
