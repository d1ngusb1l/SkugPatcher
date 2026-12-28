ModInfo = { ModName = "SkugUndizzyDisplay", Version = 2, Author = "d1ngusb1l", Desc = "Shows the current undizzy under the combo counter" }

-- The routine that updates the combo counter goes over the six fighters with the same code
-- written out six times (593 bytes). Here it is one loop with the same result, and the space
-- left over shows the undizzy of the fighter in the combo, the point character if there are
-- several. It is hidden once the combo ends, where the game shows its end-of-combo phrase.
-- The text is made by the game's own code when a new HUD first updates, in the counter's own
-- group, so it slides in and out with it and goes away with the HUD. No game files are needed.
-- Fighters are only read, never changed.
-- Only the running game's memory changes; the exe file is never touched.
-- Every check must pass first, otherwise the game is left as it is.

local TIMESTAMP, IMAGE_SIZE = 0x6AF3723F, 0x8BD000 -- Steam build 26588330
local SITE, SIZE, STOCK_SUM = 0x2351A3, 593, 0x354F0D15

local function relative(from, to) return string.pack("<i4", to - from) end

-- The text as the game's layout files describe one, in the lettering of HITS (font 18).
-- P1's middle of HITS is at 200.5; the code below changes the 0 in the name and P2's middle.
local TEXT = "LBLG" .. string.pack("<I4I4c64", 160, 0xD1220000, "P0_Undizzy")
    .. string.pack("<fffffffi4i4", 200.5, 188, 80, 14, 160, 28, 0, 0, -1) -- middle, half size, size, angle
    .. string.pack("<I4I4ffffI4I4fI4I4I4", 18, 0xFFFFFFFF, 1, 1, 0, 0, 1, 1, 0.15, 0, 0, 0)

-- On entry ecx is the side being hit, esi the last seen hit of each fighter, edi the HUD and edx 0.
local function newCode(at)
    local code =
        "\xC7\x85\x28\xFE\xFF\xFF\x04\x00\x00\x00"           -- mov dword ptr [ebp-0x1d8], 4  ; as stock, used further down
        .. "\xF3\x0F\x2A\xC9"                                   -- cvtsi2ss xmm1, ecx  ; the side being hit
        .. "\x31\xC9"                                           -- xor ecx, ecx  ; fighter 0 of 6, each side's point character comes first
        .. "\x89\x8D\x2C\xFE\xFF\xFF"                           -- mov dword ptr [ebp-0x1d4], ecx  ; nobody in a combo yet
        .. "\x8B\x43\x14"                                       -- next: mov eax, dword ptr [ebx+0x14]
        .. "\x8B\x04\x88"                                       -- mov eax, dword ptr [eax+ecx*4]
        .. "\x85\xC0"                                           -- test eax, eax
        .. "\x74\x40"                                           -- je skip
        .. "\x0F\x2E\x48\x64"                                   -- ucomiss xmm1, dword ptr [eax+0x64]  ; on the other side: skip
        .. "\x7A\x3A"                                           -- jp skip
        .. "\x75\x38"                                           -- jne skip
        .. "\x83\xB8\x6C\x03\x00\x00\x00"                       -- cmp dword ptr [eax+0x36c], 0  ; no hits taken in this combo: skip
        .. "\x7E\x2F"                                           -- jle skip
        .. "\x57"                                               -- push edi
        .. "\x0F\xB6\xB8\x3D\x03\x00\x00"                       -- movzx edi, byte ptr [eax+0x33d]
        .. "\x3B\x3C\x8E"                                       -- cmp edi, dword ptr [esi+ecx*4]  ; nothing new since the last frame: same
        .. "\x74\x0B"                                           -- je same
        .. "\x89\x3C\x8E"                                       -- mov dword ptr [esi+ecx*4], edi
        .. "\x03\x90\x6C\x03\x00\x00"                           -- add edx, dword ptr [eax+0x36c]
        .. "\xEB\x07"                                           -- jmp counted
        .. "\xC6\x85\x3F\xFE\xFF\xFF\x01"                       -- same: mov byte ptr [ebp-0x1c1], 1
        .. "\x5F"                                               -- counted: pop edi
        .. "\x83\xBD\x2C\xFE\xFF\xFF\x00"                       -- cmp dword ptr [ebp-0x1d4], 0  ; remember the first fighter in a combo
        .. "\x75\x06"                                           -- jne skip
        .. "\x89\x85\x2C\xFE\xFF\xFF"                           -- mov dword ptr [ebp-0x1d4], eax
        .. "\x41"                                               -- skip: inc ecx
        .. "\x83\xF9\x06"                                       -- cmp ecx, 6
        .. "\x7C\xB0"                                           -- jl next
        .. "\x52"                                               -- push edx  ; the game's own loop is done, the display starts here
        .. "\x89\xD6"                                           -- mov esi, edx  ; esi = hits the counter will show
        .. "\x8B\x8D\x34\xFE\xFF\xFF"                           -- mov ecx, dword ptr [ebp-0x1cc]  ; ecx = side of the counter, 1 or 2
        .. "\x80\xBD\x3F\xFE\xFF\xFF\x00"                       -- cmp byte ptr [ebp-0x1c1], 0
        .. "\x74\x0D"                                           -- je name
        .. "\x8B\x43\x0C"                                       -- mov eax, dword ptr [ebx+0xc]
        .. "\x83\xF9\x01"                                       -- cmp ecx, 1
        .. "\x75\x03"                                           -- jne second
        .. "\x83\xC0\x04"                                       -- add eax, 4
        .. "\x8B\x30"                                           -- second: mov esi, dword ptr [eax]
        .. "\x68\x7A\x79\x00\x00"                               -- name: push 31098  ; P1_Undizzy or P2_Undizzy, on the stack
        .. "\x68\x6E\x64\x69\x7A"                               -- push 2053727342
        .. "\xC1\xE1\x08"                                       -- shl ecx, 8
        .. "\x81\xC1\x50\x30\x5F\x55"                           -- add ecx, 1432301648
        .. "\x51"                                               -- push ecx
        .. "\x89\xE1"                                           -- mov ecx, esp
        .. "\x51"                                               -- push ecx
        .. "\x8B\x8F\x94\x05\x00\x00"                           -- mov ecx, dword ptr [edi+0x594]  ; the combo counter's layout
        .. "\xE8" .. relative(0x23524A, 0x2AE3B0)               -- call 0x6ae3b0  ; find the text by name
        .. "\x85\xC0"                                           -- test eax, eax
        .. "\x0F\x85\x84\x00\x00\x00"                           -- jne have
        .. "\x50"                                               -- push eax  ; no such text yet (new HUD): make it, in the counter's own group
        .. "\x68\x6F\x6D\x62\x6F"                               -- push 0x6F626D6F
        .. "\x8B\x8D\x34\xFE\xFF\xFF"                           -- mov ecx, dword ptr [ebp-0x1cc]
        .. "\xC1\xE1\x08"                                       -- shl ecx, 8
        .. "\x81\xC1\x50\x30\x5F\x43"                           -- add ecx, 0x435F3050
        .. "\x51"                                               -- push ecx
        .. "\x89\xE1"                                           -- mov ecx, esp
        .. "\x51"                                               -- push ecx
        .. "\x8B\x8F\x94\x05\x00\x00"                           -- mov ecx, dword ptr [edi+0x594]
        .. "\xE8" .. relative(0x235276, 0x2AE3B0)               -- call 0x6ae3b0  ; find P1_Combo or P2_Combo
        .. "\x83\xC4\x0C"                                       -- add esp, 12
        .. "\x85\xC0"                                           -- test eax, eax  ; the layout has no such group: done
        .. "\x0F\x84\xB8\x00\x00\x00"                           -- je done
        .. "\x56"                                               -- push esi
        .. "\x57"                                               -- push edi
        .. "\x50"                                               -- push eax
        .. "\x68\xA0\x00\x00\x00"                               -- push 0xA0
        .. "\xE8" .. relative(0x23528E, 0x2AB410)               -- call 0x6ab410  ; the game's own memory, freed together with the text
        .. "\x59"                                               -- pop ecx
        .. "\x89\xC2"                                           -- mov edx, eax
        .. "\x89\xC7"                                           -- mov edi, eax
        .. "\xBE" .. at(0x235354)                               -- mov esi, TEXT
        .. "\xB9\x28\x00\x00\x00"                               -- mov ecx, 0x28
        .. "\xF3\xA5"                                           -- rep movsd dword ptr es:[edi], dword ptr [esi]
        .. "\x8B\x8D\x34\xFE\xFF\xFF"                           -- mov ecx, dword ptr [ebp-0x1cc]
        .. "\x00\x4A\x0D"                                       -- add byte ptr [edx+13], cl  ; P0 becomes P1 or P2
        .. "\x83\xF9\x01"                                       -- cmp ecx, 1
        .. "\x74\x07"                                           -- je placed
        .. "\xC7\x42\x4C\x00\x80\x01\x43"                       -- mov dword ptr [edx+76], 0x43018000  ; the middle of HITS on the second side
        .. "\x5E"                                               -- placed: pop esi
        .. "\x5F"                                               -- pop edi
        .. "\x57"                                               -- push edi
        .. "\x56"                                               -- push esi
        .. "\x52"                                               -- push edx
        .. "\x8B\x8F\x94\x05\x00\x00"                           -- mov ecx, dword ptr [edi+0x594]
        .. "\xE8" .. relative(0x2352C4, 0x2B0E20)               -- call 0x6b0e20  ; create a text from that description
        .. "\x89\xF1"                                           -- mov ecx, esi
        .. "\x89\xC6"                                           -- mov esi, eax
        .. "\xC6\x40\x22\x01"                                   -- mov byte ptr [eax+0x22], 1  ; it owns the description
        .. "\x50"                                               -- push eax
        .. "\xE8" .. relative(0x2352D2, 0x2ADD70)               -- call 0x6add70  ; add it to the group
        .. "\x89\xF0"                                           -- mov eax, esi
        .. "\x5F"                                               -- pop edi
        .. "\x5E"                                               -- pop esi
        .. "\x8B\x8D\x2C\xFE\xFF\xFF"                           -- have: mov ecx, dword ptr [ebp-0x1d4]
        .. "\x85\xC9"                                           -- test ecx, ecx
        .. "\x74\x55"                                           -- je hide
        .. "\x83\xFE\x02"                                       -- cmp esi, 2  ; the counter only shows from 2 hits
        .. "\x7C\x50"                                           -- jl hide
        .. "\x83\x3D" .. at(0x85EBE8) .. "\x02"                 -- cmp dword ptr [0xc5ebe8], 2  ; the setting that hides the combo counter
        .. "\x74\x47"                                           -- je hide
        .. "\xC6\x40\x20\x01"                                   -- mov byte ptr [eax+0x20], 1  ; visible
        .. "\x89\xC6"                                           -- mov esi, eax
        .. "\xF3\x0F\x2C\x81\x98\x00\x00\x00"                   -- cvttss2si eax, dword ptr [ecx+0x98]  ; undizzy, a whole number
        .. "\x89\xE1"                                           -- mov ecx, esp
        .. "\x50"                                               -- push eax
        .. "\x68" .. at(0x3E7ADC)                               -- push 0x7e7adc  ; "%d"
        .. "\x51"                                               -- push ecx
        .. "\xE8" .. relative(0x23530A, 0x4E910)                -- call 0x44e910  ; write it over the name
        .. "\x83\xC4\x0C"                                       -- add esp, 12
        .. "\x8B\x86\xC0\x00\x00\x00"                           -- mov eax, dword ptr [esi+0xc0]  ; the text shown now
        .. "\x85\xC0"                                           -- test eax, eax
        .. "\x74\x10"                                           -- je set
        .. "\x89\xE1"                                           -- mov ecx, esp
        .. "\x8A\x11"                                           -- compare: mov dl, byte ptr [ecx]
        .. "\x3A\x10"                                           -- cmp dl, byte ptr [eax]
        .. "\x75\x08"                                           -- jne set
        .. "\x41"                                               -- inc ecx
        .. "\x40"                                               -- inc eax
        .. "\x84\xD2"                                           -- test dl, dl
        .. "\x75\xF4"                                           -- jne compare
        .. "\xEB\x12"                                           -- jmp done  ; no change: done
        .. "\x89\xE1"                                           -- set: mov ecx, esp
        .. "\x6A\x00"                                           -- push 0
        .. "\x51"                                               -- push ecx
        .. "\x89\xF1"                                           -- mov ecx, esi
        .. "\xE8" .. relative(0x235333, 0x2AA7B0)               -- call 0x6aa7b0  ; set the text
        .. "\xEB\x04"                                           -- jmp done
        .. "\xC6\x40\x20\x00"                                   -- hide: mov byte ptr [eax+0x20], 0
        .. "\x83\xC4\x0C"                                       -- done: add esp, 12
        .. "\x5A"                                               -- pop edx
        .. "\xE9" .. relative(0x235342, 0x2353F4)               -- jmp 6509556
    return code .. ("\xCC"):rep(SIZE - #code - #TEXT) .. TEXT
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

-- SkugMoves' settings can turn the display off; without that file it is on.
local function turnedOff()
    local file = io.open(CCLib.work_dir .. "\\mods\\SkugMoves\\settings.txt", "r")
    if not file then return false end
    local off = false
    for line in file:lines() do
        local key, value = line:gsub("^\xEF\xBB\xBF", ""):gsub("#.*", ""):lower():match("^%s*(.-)%s*=%s*(.-)%s*$")
        if (key == "undizzy-display" or key == "everything") and value == "off" then off = true end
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
    local new = newCode(function(offset) return string.pack("<I4", (base + offset) & 0xFFFFFFFF) end)
    assert(#new == SIZE, "wrong size")
    local now = read(SITE, SIZE)
    if now == new then return "on (already applied)" end
    if sum(now) ~= STOCK_SUM then return "left alone, something else changed this part of the game" end
    if not write(SITE, new) then
        return write(SITE, now) and "off, the loader could not write it" or "FAILED halfway, restart the game"
    end
    return "on"
end

local function launch()
    local ok, result = pcall(apply)
    local text = "Undizzy display: " .. (ok and result or "stopped, " .. tostring(result))
    print("[SkugUndizzyDisplay] " .. text)
    local file = io.open(CCLib.work_dir .. "\\mods\\SkugUndizzyDisplay.log", "w")
    if file then
        file:write("Last launch: ", os.date("%Y-%m-%d %H:%M"), "\n", text, "\n")
        file:close()
    end
end

Mod = { install = function() end, update = function() end, init = function() end, launch = launch }
