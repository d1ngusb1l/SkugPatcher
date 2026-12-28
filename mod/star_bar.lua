ModInfo = { ModName = "SkugStarBar", Version = 2, Author = "d1ngusb1l", Desc = "Shows Annie's Star Bar" }

-- Annie's Star Bar is her variable v106, 0 to 1000 (preset kind star-bar fills and spends it). This shows it where
-- Umbrella's hunger bar goes: the same empty frame, one fill colour, one mark at the half.
-- When a match starts, the game looks up the parts of the hunger bar with the same code written out thirty times
-- (1003 bytes). Here it is one loop over a table with the same result, and the space left over draws the Star Bar.
-- The game's own code creates the pictures the first time Annie is on point in a new HUD, in the group that holds the
-- hunger bar, and they go away with the HUD. No game files are needed.
-- Training refills the meter in one instruction. The bar follows the meter, so for Annie that instruction also notes
-- the size of the refill in v104, which star-bar takes out again. Nothing else about a fighter is changed.
-- Only the running game's memory changes; the exe file is never touched.
-- Every check must pass first, otherwise the game is left as it is.

local TIMESTAMP, IMAGE_SIZE = 0x6AF3723F, 0x8BD000 -- Steam build 26588330
local SITE, SIZE, STOCK_SUM = 0x23BF15, 1003, 0x8C32989B
local CALL, STOCK_UPDATE, HOOK = 0x22E88B, 0x23C4B0, 0x23BF76 -- the HUD's call to update the hunger bar
local REFILL, STOCK_REFILL, NOTE_REFILL = 0x18B2B7, "\xF3\x0F\x11\x8E\x08\x01\x00\x00", 0x23C0C8 -- Training's meter setting

local function relative(from, to) return string.pack("<i4", to - from) end

-- Width of one bar unit and the right end of the bar, then the names the game looks up (from 0x803600, first and
-- second side in turn), then the pictures as the game's layout files describe them (number of the word, its value).
local DATA = string.pack("<ff", 0.12, 132.8)
    .. string.pack("<" .. ("I2"):rep(60),
        0x0E0, 0x0CC, 0x060, 0x04C, 0x08C, 0x074, 0x164, 0x14C, 0x194, 0x17C, 0x10C, 0x0F4,
        0x138, 0x124, 0x24C, 0x234, 0x280, 0x264, 0x1CC, 0x1AC, 0x210, 0x1EC, 0x334, 0x30C,
        0x378, 0x35C, 0x2B8, 0x29C, 0x2F0, 0x2D4, 0x420, 0x404, 0x458, 0x43C, 0x3B0, 0x394,
        0x3E8, 0x3CC, 0x4EC, 0x4D4, 0x51C, 0x504, 0x48C, 0x474, 0x4BC, 0x4A4, 0x5DC, 0x5C0,
        0x618, 0x5F8, 0x550, 0x534, 0x598, 0x56C, 0x6E8, 0x6B8, 0x740, 0x710, 0x668, 0x638)
    .. "\x00\x50\x52\x47\x47\x01\x00\x02\x00\x00\x13\x00\x00\xAC\x41\x14\x9A\x99\xC2\x42\x17\xCD\x4C\x14\x43\x18\x00\x00\xD8\x41\x1C\x03\x00\x00\x00" -- group: at 21.5, 97.3, three pictures
    .. "\x1D\x52\x50\x53\x47\x1E\x84\x00\x00\x00\x30\x00\x00\x93\x42\x31\x33\x33\x5B\x41\x32\x00\x00\x91\x42\x33\x00\x00\x58\x41\x34\x00\x00\x11\x43\x35\x00\x00\xD8\x41\x38\xFF\xFF\xFF\xFF\x39\x0F\x01\x01\xE9\x3A\xFF\xFF\xFF\xFF" -- the hunger bar's empty frame
    .. "\x3E\x52\x50\x53\x47\x3F\x84\x00\x00\x00\x51\xCD\xCC\x4C\x41\x52\x66\x66\x06\x41\x55\x00\x00\x00\x00\x56\xCD\xCC\x3C\x41\x59\xFF\xFF\xFF\xFF\x5A\xFF\xFF\x01\xE9\x5B\x20\xC0\xFF\xFF" -- the fill: a plain rectangle in one colour, its width is set each frame
    .. "\x5F\x52\x50\x53\x47\x60\x84\x00\x00\x00\x72\x00\x00\xD5\x42\x73\x33\x33\x5B\x41\x74\x00\x00\x91\x42\x75\x00\x00\x58\x41\x76\x00\x00\x11\x43\x77\x00\x00\xD8\x41\x7A\xFF\xFF\xFF\xFF\x7B\x14\x01\x01\xE9\x7C\xFF\xFF\xFF\xFF" -- one of the hunger bar's notches, moved to the half

-- In the loop edi is the side, esi and ebp the stock code's own; it leaves as the stock code does.
local function newCode(at)
    local code =
        "\x53"                                                  -- push ebx  ; stock lookups, as a loop over a table of names
        .. "\x56"                                               -- push esi
        .. "\x31\xDB"                                           -- xor ebx, ebx
        .. "\x8D\x04\x5F"                                       -- next: lea eax, [edi+ebx*2]
        .. "\x0F\xB7\x04\x45" .. at(0x23C1CA)                   -- movzx eax, word ptr [eax*2+0x63c1ca]
        .. "\x05" .. at(0x403600)                               -- add eax, 0x803600
        .. "\x50"                                               -- push eax  ; the name for this side
        .. "\x8B\x4D\xF0"                                       -- mov ecx, [ebp-0x10]
        .. "\x8B\x49\x20"                                       -- mov ecx, [ecx+0x20]
        .. "\x83\xFB\x19"                                       -- cmp ebx, 25
        .. "\x74\x10"                                           -- je control
        .. "\x77\x18"                                           -- ja texture
        .. "\xE8" .. relative(0x23BF3C, 0x2B1790)               -- call 0x6b1790  ; an animation of the hunger bar
        .. "\x8B\x4D\xEC"                                       -- mov ecx, [ebp-0x14]
        .. "\x89\x44\x99\xF8"                                   -- mov [ecx+ebx*4-8], eax
        .. "\xEB\x19"                                           -- jmp step
        .. "\xE8" .. relative(0x23BF4A, 0x2AE3B0)               -- control: call 0x6ae3b0  ; its level 2 picture
        .. "\x89\x46\x2C"                                       -- mov [esi+0x2c], eax
        .. "\xEB\x0F"                                           -- jmp step
        .. "\x8B\x49\x1C"                                       -- texture: mov ecx, [ecx+0x1c]
        .. "\xE8" .. relative(0x23BF57, 0x2A7BE0)               -- call 0x6a7be0  ; a texture
        .. "\x8B\x4D\xE8"                                       -- mov ecx, [ebp-0x18]
        .. "\x89\x44\x99\x94"                                   -- mov [ecx+ebx*4-108], eax
        .. "\x43"                                               -- step: inc ebx
        .. "\x83\xFB\x1E"                                       -- cmp ebx, 30
        .. "\x7C\xB5"                                           -- jl next
        .. "\x5E"                                               -- pop esi
        .. "\x5B"                                               -- pop ebx
        .. "\x8B\x7D\xF0"                                       -- mov edi, [ebp-0x10]
        .. "\x31\xC0"                                           -- xor eax, eax
        .. "\x89\x45\xD8"                                       -- mov [ebp-0x28], eax
        .. "\x89\x45\xDC"                                       -- mov [ebp-0x24], eax
        .. "\xE9" .. relative(0x23BF76, 0x23C300)               -- jmp 0x63c300  ; back to the stock code
        .. "\x60"                                               -- hook: pushad  ; Star Bar, before each update of the hunger bar; ecx = HUD
        .. "\x89\xCE"                                           -- mov esi, ecx
        .. "\x31\xFF"                                           -- xor edi, edi  ; side
        .. "\x8B\x56\x1C"                                       -- side: mov edx, [esi+0x1c]
        .. "\x8D\x04\x7F"                                       -- lea eax, [edi+edi*2]
        .. "\x8B\x84\x82\x9C\x01\x00\x00"                       -- mov eax, [edx+eax*4+0x19c]
        .. "\x8B\xAC\x82\xD4\x01\x00\x00"                       -- mov ebp, [edx+eax*4+0x1d4]  ; point character
        .. "\x68\x42\x61\x72\x00"                               -- push 0x726142  ; P1_Star_Bar or P2_Star_Bar, on the stack
        .. "\x68\x74\x61\x72\x5F"                               -- push 0x5f726174
        .. "\x89\xF8"                                           -- mov eax, edi
        .. "\xC1\xE0\x08"                                       -- shl eax, 8
        .. "\x05\x50\x31\x5F\x53"                               -- add eax, 0x535f3150
        .. "\x50"                                               -- push eax
        .. "\x89\xE1"                                           -- mov ecx, esp
        .. "\x51"                                               -- push ecx
        .. "\x8B\x4E\x20"                                       -- mov ecx, [esi+0x20]
        .. "\xE8" .. relative(0x23BFAF, 0x2AE3B0)               -- call 0x6ae3b0  ; find the bar by name
        .. "\x89\xC3"                                           -- mov ebx, eax
        .. "\x85\xED"                                           -- test ebp, ebp
        .. "\x0F\x84\xF4\x00\x00\x00"                           -- je hide
        .. "\x81\xBD\xBC\x00\x00\x00\xC8\x19\x52\x0C"           -- cmp dword ptr [ebp+0xbc], 0x0c5219c8  ; Annie
        .. "\x0F\x85\xE4\x00\x00\x00"                           -- jne hide
        .. "\x85\xDB"                                           -- test ebx, ebx
        .. "\x0F\x85\x96\x00\x00\x00"                           -- jne show
        .. "\x8B\x84\xBE\x30\x08\x00\x00"                       -- mov eax, [esi+edi*4+0x830]  ; no bar yet (new HUD): make it, next to the hunger bar
        .. "\x6A\x05"                                           -- push 5
        .. "\x59"                                               -- pop ecx
        .. "\x85\xC0"                                           -- up: test eax, eax
        .. "\x0F\x84\xD2\x00\x00\x00"                           -- je done
        .. "\x8B\x40\x0C"                                       -- mov eax, [eax+0xc]
        .. "\xE2\xF3"                                           -- loop up
        .. "\x85\xC0"                                           -- test eax, eax
        .. "\x0F\x84\xC5\x00\x00\x00"                           -- je done
        .. "\x57"                                               -- push edi
        .. "\x56"                                               -- push esi
        .. "\x50"                                               -- push eax
        .. "\x68\x00\x02\x00\x00"                               -- push 512
        .. "\xE8" .. relative(0x23BFFD, 0x2AB410)               -- call 0x6ab410  ; the game's own memory, freed together with the bar
        .. "\x59"                                               -- pop ecx
        .. "\x89\xC2"                                           -- mov edx, eax
        .. "\x89\xFB"                                           -- mov ebx, edi
        .. "\x89\xC7"                                           -- mov edi, eax
        .. "\x31\xC0"                                           -- xor eax, eax
        .. "\xB9\x80\x00\x00\x00"                               -- mov ecx, 128
        .. "\xF3\xAB"                                           -- rep stosd
        .. "\xBE" .. at(0x23C242)                               -- mov esi, 0x63c242
        .. "\xB1\x26"                                           -- mov cl, 38
        .. "\x0F\xB6\x3E"                                       -- fill: movzx edi, byte ptr [esi]
        .. "\x8B\x46\x01"                                       -- mov eax, [esi+1]
        .. "\x89\x04\xBA"                                       -- mov [edx+edi*4], eax
        .. "\x83\xC6\x05"                                       -- add esi, 5
        .. "\xE2\xF2"                                           -- loop fill
        .. "\x8D\x74\x24\x0C"                                   -- lea esi, [esp+12]
        .. "\x8D\x7A\x0C"                                       -- lea edi, [edx+12]
        .. "\xA5"                                               -- movsd
        .. "\xA5"                                               -- movsd
        .. "\xA5"                                               -- movsd
        .. "\x85\xDB"                                           -- test ebx, ebx
        .. "\x74\x18"                                           -- je made
        .. "\xC7\x42\x4C\x33\x03\x8B\x44"                       -- mov dword ptr [edx+0x4c], 0x448b0333  ; second side: place, and the mark mirrored
        .. "\xC7\x82\xC8\x01\x00\x00\x00\x00\x22\x42"           -- mov dword ptr [edx+456], 0x42220000
        .. "\xC6\x82\xF8\x01\x00\x00\x01"                       -- mov byte ptr [edx+504], 1
        .. "\x8B\x4C\x24\x04"                                   -- made: mov ecx, [esp+4]
        .. "\x8B\x49\x20"                                       -- mov ecx, [ecx+0x20]
        .. "\xFF\x34\x24"                                       -- push dword ptr [esp]
        .. "\x52"                                               -- push edx
        .. "\xE8" .. relative(0x23C058, 0x2B0E20)               -- call 0x6b0e20  ; create the group with its three pictures
        .. "\x89\xC3"                                           -- mov ebx, eax
        .. "\xC6\x43\x22\x01"                                   -- mov byte ptr [ebx+0x22], 1  ; it owns the description
        .. "\x59"                                               -- pop ecx
        .. "\x53"                                               -- push ebx
        .. "\xE8" .. relative(0x23C065, 0x2ADD70)               -- call 0x6add70  ; add it
        .. "\x5E"                                               -- pop esi
        .. "\x5F"                                               -- pop edi
        .. "\xC6\x43\x20\x01"                                   -- show: mov byte ptr [ebx+0x20], 1
        .. "\x8B\x53\x08"                                       -- mov edx, [ebx+8]
        .. "\xF3\x0F\x10\x85\xA8\x01\x00\x00"                   -- movss xmm0, dword ptr [ebp+0x1a8]  ; the bar, 0 to 1000
        .. "\xF3\x0F\x59\x05" .. at(0x23C1C2)                   -- mulss xmm0, dword ptr [0x63c1c2]
        .. "\xF3\x0F\x11\x82\x54\x01\x00\x00"                   -- movss dword ptr [edx+340], xmm0
        .. "\x85\xFF"                                           -- test edi, edi
        .. "\x74\x14"                                           -- je drawn
        .. "\xF3\x0F\x10\x0D" .. at(0x23C1C6)                   -- movss xmm1, dword ptr [0x63c1c6]  ; the second side fills from the right
        .. "\xF3\x0F\x5C\xC8"                                   -- subss xmm1, xmm0
        .. "\xF3\x0F\x11\x8A\x44\x01\x00\x00"                   -- movss dword ptr [edx+324], xmm1
        .. "\x8B\x43\x10"                                       -- drawn: mov eax, [ebx+0x10]
        .. "\x8B\x40\x04"                                       -- mov eax, [eax+4]
        .. "\xC6\x80\xA8\x00\x00\x00\x01"                       -- mov byte ptr [eax+0xa8], 1  ; place the fill again
        .. "\xEB\x08"                                           -- jmp done
        .. "\x85\xDB"                                           -- hide: test ebx, ebx
        .. "\x74\x04"                                           -- je done
        .. "\xC6\x43\x20\x00"                                   -- mov byte ptr [ebx+0x20], 0
        .. "\x83\xC4\x0C"                                       -- done: add esp, 12
        .. "\x47"                                               -- inc edi
        .. "\x83\xFF\x02"                                       -- cmp edi, 2
        .. "\x0F\x8C\xB9\xFE\xFF\xFF"                           -- jl side
        .. "\x61"                                               -- popad
        .. "\xE9" .. relative(0x23C0C8, 0x23C4B0)               -- jmp 0x63c4b0  ; the stock update
        .. "\x81\xBE\xBC\x00\x00\x00\xC8\x19\x52\x0C"           -- refill: cmp dword ptr [esi+0xbc], 0x0c5219c8  ; Training sets the meter of esi to xmm1; is it Annie?
        .. "\x75\x1C"                                           -- jne set
        .. "\xF3\x0F\x10\x86\x08\x01\x00\x00"                   -- movss xmm0, dword ptr [esi+0x108]
        .. "\xF3\x0F\x5C\xC1"                                   -- subss xmm0, xmm1
        .. "\xF3\x0F\x58\x86\xA0\x01\x00\x00"                   -- addss xmm0, dword ptr [esi+0x1a0]  ; v104: how much of the change in meter was not hers
        .. "\xF3\x0F\x11\x86\xA0\x01\x00\x00"                   -- movss dword ptr [esi+0x1a0], xmm0
        .. "\xF3\x0F\x11\x8E\x08\x01\x00\x00"                   -- set: movss dword ptr [esi+0x108], xmm1  ; the stock instruction
        .. "\xC3"                                               -- ret
    return code .. ("\xCC"):rep(SIZE - #code - #DATA) .. DATA
end

-- Adler-32, so the game's own code does not have to be copied here.
local function sum(data)
    local a, b = 1, 0
    for i = 1, #data do
        a = (a + data:byte(i)) % 65521
        b = (b + a) % 65521
    end
    return b << 16 | a
end

-- A patch made from annie.star-bar in the patch maker is a copy that takes its place, and names this script too.
local function usesBar(key)
    if key == "annie.star-bar" then return true end
    if not key:find("^annie%.[%w%-_]+$") then return false end
    local file = io.open(CCLib.work_dir .. "\\mods\\SkugMoves\\patches\\" .. key .. ".patch", "rb")
    if not file then return false end
    local text = file:read("a")
    file:close()
    return text:find(string.pack("<s4", "SkugStarBar"), 1, true) ~= nil
end

-- With SkugMoves the bar is only for that patch and copies of it; without its settings file it is on.
local function turnedOff()
    local file = io.open(CCLib.work_dir .. "\\mods\\SkugMoves\\settings.txt", "r")
    if not file then return false end
    local chosen, off = false, false
    for line in file:lines() do
        local key, value = line:gsub("^\xEF\xBB\xBF", ""):gsub("#.*", ""):lower():match("^%s*(.-)%s*=%s*(.-)%s*$")
        if value == "on" and not chosen then chosen = usesBar(key) end
        if key == "everything" and value == "off" then off = true end
    end
    file:close()
    return off or not chosen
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
    local function word(offset) return string.pack("<I4", (base + offset) & 0xFFFFFFFF) end
    local new = newCode(word)
    assert(#new == SIZE, "wrong size")
    local stockCall, newCall = "\xE8" .. relative(CALL + 5, STOCK_UPDATE), "\xE8" .. relative(CALL + 5, HOOK)
    local newRefill = "\xE8" .. relative(REFILL + 5, NOTE_REFILL) .. "\x90\x90\x90"
    local now, call, refill = read(SITE, SIZE), read(CALL, 5), read(REFILL, 8)
    if now == new and call == newCall and refill == newRefill then return "on (already applied)" end
    -- The stock code holds the addresses of the names, which depend on where the game was loaded: count them from there.
    local plain = now:gsub("([\xB8-\xBA])(....)", function(op, address)
        local at = (string.unpack("<I4", address) - base) & 0xFFFFFFFF
        if at >= 0x403600 and at < 0x403E00 then return op .. string.pack("<I4", at) end
    end)
    if sum(plain) ~= STOCK_SUM or call ~= stockCall or refill ~= STOCK_REFILL then
        return "left alone, something else changed this part of the game"
    end
    -- The new code first, then the two places that lead to it.
    local steps = { { SITE, now, new }, { CALL, call, newCall }, { REFILL, refill, newRefill } }
    for i, step in ipairs(steps) do
        if not write(step[1], step[3]) then
            local undone = true
            for k = i, 1, -1 do undone = write(steps[k][1], steps[k][2]) and undone end
            return undone and "off, the loader could not write it" or "FAILED halfway, restart the game"
        end
    end
    return "on"
end

local function launch()
    local ok, result = pcall(apply)
    local text = "Star Bar: " .. (ok and result or "stopped, " .. tostring(result))
    print("[SkugStarBar] " .. text)
    local file = io.open(CCLib.work_dir .. "\\mods\\SkugStarBar.log", "w")
    if file then
        file:write("Last launch: ", os.date("%Y-%m-%d %H:%M"), "\n", text, "\n")
        file:close()
    end
end

Mod = { install = function() end, update = function() end, init = function() end, launch = launch }
