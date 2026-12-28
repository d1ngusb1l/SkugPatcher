ModInfo = { ModName = "SkugMovesSystem", Version = 2, Author = "d1ngusb1l", Desc = "Negative undizzy drains back to 0 at the normal rate" }

-- Stock: once the combo is over, undizzy below 0 is overwritten with 0.
-- Here it climbs by 5.5 per frame, the rate normal undizzy drains at.
-- Only the running game's memory changes; the exe file is never touched.
-- Every check must pass first, otherwise the game is left as it is.

local TIMESTAMP, IMAGE_SIZE = 0x6AF3723F, 0x8BD000 -- Steam build 26588330
local SITE, ONE, RATE, HUNDRED, RANGE = 0x98DFC, 0x407B78, 0x4080A8, 0x408160, 0x40816C

-- Both versions fill the same 102 bytes of the game's own routine. No spare
-- space is used: the Palette Editor writes its code into the gap after .text.
-- On entry xmm2 is undizzy, xmm3 the floor (0, or a training setting), xmm1 is 0.
local function stockCode(at)
    return "\x0F\x2F\xD3\x76\x52\xF3\x0F\x10\x25" .. at(0x407B78)
        .. "\xF3\x0F\x5F\xD4\x0F\x28\xC2\xF3\x0F\x5C\x05" .. at(0x408160)
        .. "\xF3\x0F\x5E\x05" .. at(0x40816C)
        .. "\x0F\x2F\xC8\x77\x07\x0F\x28\xCC\xF3\x0F\x5D\xC8\xF3\x0F\x5C\xE1\x0F\x28\xC1\xF3\x0F\x58\xC1\xF3\x0F\x59\x25" .. at(0x4080A8)
        .. "\xF3\x0F\x58\xC4\xF3\x0F\x5C\xD0\xF3\x0F\x5F\xD3\xF3\x0F\x11\x96\x98\x00\x00\x00\x0F\x2F\xDA\x76\x2A\xF3\x0F\x11\x9E\x98\x00\x00\x00\xEB\x20"
end

local function newCode(at)
    return "\xB8" .. at(RATE + 0x48)                         -- mov eax, constants
        .. "\x0F\x2F\xD3\x76\x3C"                            -- above the floor? else go to low
        -- Stock drain, in fewer bytes: 5.5 per frame up to 100, easing to 2 at 240.
        .. "\xF3\x0F\x10\x25" .. at(ONE)                     -- movss xmm4, [1]
        .. "\xF3\x0F\x5F\xD4\x0F\x28\xC2"                    -- xmm0 = xmm2 = max(undizzy, 1)
        .. "\xF3\x0F\x5C\x40\x70\xF3\x0F\x5E\x40\x7C"        -- xmm0 = (xmm0 - 100) / 140
        .. "\xF3\x0F\x5F\xC8\xF3\x0F\x5D\xCC"                -- xmm1 = t = clamp(xmm0, 0, 1)
        .. "\xF3\x0F\x5C\xE1\xF3\x0F\x58\xC9"                -- xmm4 = 1 - t, xmm1 = 2t
        .. "\xF3\x0F\x59\x60\xB8\xF3\x0F\x58\xCC"            -- xmm1 = 2t + 5.5(1 - t)
        .. "\xF3\x0F\x5C\xD1\xF3\x0F\x5F\xD3\xEB\x11"        -- xmm2 = max(xmm2 - xmm1, floor); go to store
        -- low: from 0 up take the floor at once as before, below 0 climb by 5.5.
        .. "\x0F\x2F\xD1\x72\x03\x0F\x28\xD3"                -- if undizzy >= 0 then xmm2 = floor
        .. "\xF3\x0F\x58\x50\xB8\xF3\x0F\x5D\xD3"            -- xmm2 = min(xmm2 + 5.5, floor)
        .. "\xF3\x0F\x11\x96\x98\x00\x00\x00"                -- store: undizzy = xmm2
        .. "\xEB\x25" .. ("\x90"):rep(5)                      -- on to the next part of the routine
end

-- SkugMoves' settings can turn this off; without that file it is on.
local function turnedOff()
    local file = io.open(CCLib.work_dir .. "\\mods\\SkugMoves\\settings.txt", "r")
    if not file then return false end
    local off = false
    for line in file:lines() do
        local key, value = line:gsub("^\xEF\xBB\xBF", ""):gsub("#.*", ""):lower():match("^%s*(.-)%s*=%s*(.-)%s*$")
        if (key == "negative-undizzy-drain" or key == "everything") and value == "off" then off = true end
    end
    file:close()
    return off
end

local function apply()
    if turnedOff() then return "off in settings.txt" end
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
    local stock, new = stockCode(at), newCode(at)
    assert(#stock == 102 and #new == 102, "wrong size")
    if read(SITE, #new) == new then return "on (already applied)" end
    if read(SITE, #stock) ~= stock or read(ONE, 4) ~= string.pack("<f", 1) or read(RATE, 4) ~= string.pack("<f", 5.5)
        or read(HUNDRED, 4) ~= string.pack("<f", 100) or read(RANGE, 4) ~= string.pack("<f", 140) then
        return "left alone, something else changed this part of the game"
    end
    if not write(SITE, new) then
        return write(SITE, stock) and "off, the loader could not write it" or "FAILED halfway, restart the game"
    end
    return "on"
end

local function launch()
    local ok, result = pcall(apply)
    local text = "Gradual negative undizzy: " .. (ok and result or "stopped, " .. tostring(result))
    print("[SkugMovesSystem] " .. text)
    local file = io.open(CCLib.work_dir .. "\\mods\\SkugMovesSystem.log", "w")
    if file then
        file:write("Last launch: ", os.date("%Y-%m-%d %H:%M"), "\n", text, "\n")
        file:close()
    end
end

Mod = { install = function() end, update = function() end, init = function() end, launch = launch }
