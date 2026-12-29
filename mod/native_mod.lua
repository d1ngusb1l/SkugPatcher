ModInfo = { ModName = "@NAME@", Version = @VERSION@, Author = "@AUTHOR@", Desc = "@DESCRIPTION@" }

-- Applies the chosen character changes at launch. Always starts from the stock
-- character in data01 (read only); only the loader writes data02.
-- Every change is a file in patches\. The larger ones hold each of their combinations as
-- a delta, and every other change is stored as edits on top of each of those.

local CHARACTERS = { @CHARACTERS@ }
-- Checksums of the game's own characters that the patches were made for.
local STOCK = { @STOCK@ }
-- The patch files that belong to this version. Any others in the folder are used as well.
local PATCHES = { @PATCHES@ }
-- Checksums of characters written by earlier releases, so an update works without a state file.
local EARLIER = { @EARLIER@ }
-- Characters whose changes also need new cues in the game's sound files.
local SOUNDS = { @SOUNDS@ }
-- Scripts beside this one that read their own switch in settings.txt.
local SCRIPTS = { @SCRIPTS@ }
local OWN_FILES = { @FILES@ }
-- Separate mods that are now part of this one.
local REPLACED = { ["StarBar.lua"] = "annie.star-bar", ["AssistC4.lua"] = "blackdahlia.assist-c4" }
local NAMES = { filia = "Filia", cerebella = "Cerebella", peacock = "Peacock", parasoul = "Parasoul",
    msfortune = "Ms. Fortune", painwheel = "Painwheel", valentine = "Valentine", double = "Double",
    squigly = "Squigly", bigband = "Big Band", eliza = "Eliza", fukua = "Fukua", beowulf = "Beowulf",
    robofortune = "Robo-Fortune", annie = "Annie", umbrella = "Umbrella", blackdahlia = "Black Dahlia", marie = "Marie" }
local ARCHIVE = "characters-foits"
local modsDir = CCLib.work_dir .. "\\mods\\"
local dir = modsDir .. "@NAME@\\"
local statePath = modsDir .. "@NAME@-state.txt" -- outside the folder, so replacing the folder keeps it
local function stockFile(archive) return CCLib.data01_dir .. "\\" .. archive .. ".gfs" end
local function liveFile(archive) return CCLib.data02_dir .. "\\" .. archive .. ".gfs" end
local stockPath, livePath = stockFile(ARCHIVE), liveFile(ARCHIVE)

local lines, said = {}, {}
local function say(text)
    if said[text] then return end
    said[text] = true
    lines[#lines + 1] = text
    print("[@NAME@] " .. text)
end

-- CRC-32, four bytes at a time: every launch checks about 45 MB of character files.
local crc0, crc1, crc2, crc3 = {}, {}, {}, {}
for i = 0, 255 do
    local c = i
    for _ = 1, 8 do c = (c & 1) == 1 and ((c >> 1) ~ 0xEDB88320) or (c >> 1) end
    crc0[i] = c
end
for i = 0, 255 do
    crc1[i] = (crc0[i] >> 8) ~ crc0[crc0[i] & 255]
    crc2[i] = (crc1[i] >> 8) ~ crc0[crc1[i] & 255]
    crc3[i] = (crc2[i] >> 8) ~ crc0[crc2[i] & 255]
end
local BLOCK = ("I4"):rep(64)
local function crc32(s)
    local c, at, whole = 0xFFFFFFFF, 1, #s - #s % 256
    while at <= whole do
        local words = { string.unpack("<" .. BLOCK, s, at) }
        for i = 1, 64 do
            c = c ~ words[i]
            c = crc3[c & 255] ~ crc2[(c >> 8) & 255] ~ crc1[(c >> 16) & 255] ~ crc0[c >> 24]
        end
        at = at + 256
    end
    for i = at, #s do c = (c >> 8) ~ crc0[(c ~ s:byte(i)) & 255] end
    return c ~ 0xFFFFFFFF
end

local function readFile(path)
    local file = io.open(path, "rb")
    if not file then return nil end
    local data = file:read("a")
    file:close()
    return data
end

-- Returns an asset and its full size; with a limit, only that many bytes from its start.
local function readAsset(path, wanted, limit)
    local file <close> = assert(io.open(path, "rb"))
    local dataOffset = string.unpack(">I4", file:read(4))
    file:seek("set", 0)
    local head, at, count, _ = file:read(dataOffset), 5
    _, at = string.unpack(">s8", head, at)
    _, at = string.unpack(">s8", head, at)
    count, at = string.unpack(">I8", head, at)
    local offset = dataOffset
    for _ = 1, count do
        local name, size, align
        name, size, align, at = string.unpack(">s8I8I4", head, at)
        offset = (offset + align - 1) // align * align
        if name == wanted then
            file:seek("set", offset)
            local length = math.min(size, limit or size)
            local data = file:read(length)
            assert(data and #data == length, "truncated game data")
            return data, size
        end
        offset = offset + size
    end
    error(wanted .. " is not in the game archive")
end

-- A number of seven bits a byte, the lowest first; the top bit says that more follow.
local function number(data, at)
    local value, shift = 0, 0
    while true do
        local byte = data:byte(at)
        value, shift, at = value | (byte & 127) << shift, shift + 7, at + 1
        if byte < 128 then return value, at end
    end
end

-- The same with a sign in the lowest bit.
local function signed(data, at)
    local value
    value, at = number(data, at)
    return value & 1 == 0 and value >> 1 or -(value + 1 >> 1), at
end

local function applyDelta(old, delta)
    local at, out, source, size, extra = 1, {}, 0, nil, nil
    while at <= #delta do
        local move
        move, at = signed(delta, at)
        size, at = number(delta, at)
        extra, at = number(delta, at)
        source = source + move
        out[#out + 1] = old:sub(source + 1, source + size)
        out[#out + 1] = delta:sub(at, at + extra - 1)
        source, at = source + size, at + extra
    end
    return table.concat(out)
end

-- Puts repeated parts of a patch file back (squeeze in export_mod.py).
local function expand(data)
    local pieces, starts, total, at = {}, {}, 0, 1
    local function add(piece)
        if #piece > 0 then
            pieces[#pieces + 1], starts[#starts + 1] = piece, total
            total = total + #piece
        end
    end
    while true do
        local count, size, distance
        count, at = number(data, at)
        add(data:sub(at, at + count - 1))
        at = at + count
        if at > #data then return table.concat(pieces) end
        size, at = number(data, at)
        distance, at = number(data, at)
        local from = total - distance
        local low, high = 1, #starts
        while low < high do -- the last piece that starts at or before it
            local middle = (low + high + 1) // 2
            if starts[middle] <= from then low = middle else high = middle - 1 end
        end
        while size > 0 do
            local skip = from - starts[low]
            local piece = pieces[low]:sub(skip + 1, skip + size)
            add(piece)
            from, size, low = from + #piece, size - #piece, low + 1
        end
    end
end

-- The names in a folder, from the command line's own list.
local function listFolder(path, pattern)
    local out = {}
    local ok, pipe = pcall(io.popen, 'dir /b /a-d "' .. path .. '" 2>nul')
    if not ok or not pipe then return out end
    for name in pipe:lines() do
        name = name:gsub("%s+$", "")
        if name:find(pattern) then out[#out + 1] = name end
    end
    pipe:close()
    table.sort(out)
    return out
end

-- Reads a patch file and adds its change to its characters.
local function readPatch(name, packs)
    local path = dir .. "patches\\" .. name
    local text = assert(readFile(path), "it is missing")
    assert(text:sub(1, 8) == "SKUGPTC4", "it is damaged or for another version of @NAME@")
    assert(#text > 16 and crc32(text:sub(13)) == string.unpack("<I4", text, 9), "it is damaged, copy it from the zip again")
    local head, blob = string.unpack("<s4", text, 13)
    local change, on, large, count, at = { needs = {}, clashes = {}, file = name }
    change.name, change.order, large, on, change.label, change.title, change.script, change.tags, change.was, at =
        string.unpack("<s4I4I4I4s4s4s4s4s4", head)
    change.large, change.default = large == 1, on == 1
    count, at = string.unpack("<I4", head, at)
    for index = 1, count do
        local need, stock = {}
        need.name, need.reason, stock, at = string.unpack("<s4s4I4", head, at)
        need.stock = stock == 1 -- without it this change collides with the stock game
        change.needs[index] = need
    end
    count, at = string.unpack("<I4", head, at)
    for _ = 1, count do
        local with, reason
        with, reason, at = string.unpack("<s4s4", head, at)
        change.clashes[with] = reason
    end
    -- What the file holds for each character is unpacked once something needs it.
    local whole
    local function part(offset, size)
        return function()
            whole = whole or expand(text:sub(blob))
            return whole:sub(offset + 1, offset + size)
        end
    end
    local first = at
    count, at = string.unpack("<I4", head, at)
    for _ = 1, count do
        local character, amount
        character, amount, at = string.unpack("<s4I4", head, at)
        local own, pack = setmetatable({ bases = {}, parts = {} }, { __index = change }), packs[character]
        for index = 1, amount do
            local base, offset, size = {}
            base.key, base.crc, base.below, base.belowCrc, offset, size, at = string.unpack("<s4I4s4I4I4I4", head, at)
            base.delta = part(offset, size)
            own.bases[index] = base
        end
        amount, at = string.unpack("<I4", head, at)
        for _ = 1, amount do
            local crc, offset, size
            crc, offset, size, at = string.unpack("<I4I4I4", head, at)
            own.parts[crc] = part(offset, size)
        end
        if pack and not pack.byName[own.name] then
            pack.changes[#pack.changes + 1], pack.byName[own.name] = own, own
        end
    end
    -- What the patch does, so players can compare theirs: not its texts and tags before this part, nor what
    -- the patch maker keeps after it.
    change.mark = string.format("%08x", crc32(head:sub(first, at - 1) .. text:sub(blob)))
end

-- Every character with its patches. ``bases`` maps the names of the larger changes that are on to
-- what the character then is: the change made to another combination, down to the stock character.
local function readPatches()
    local packs, names, listed = {}, { table.unpack(PATCHES) }, {}
    for _, character in ipairs(CHARACTERS) do
        packs[character] = { changes = {}, byName = {}, bases = { [""] = { crc = STOCK[character] } } }
    end
    for _, name in ipairs(names) do listed[name:lower()] = true end
    for _, name in ipairs(listFolder(dir .. "patches", "%.patch$")) do
        if not listed[name:lower()] then names[#names + 1] = name end
    end
    for index, name in ipairs(names) do
        local ok, problem = pcall(readPatch, name, packs)
        if not ok then
            problem = tostring(problem):gsub("^.-%.lua:%d+: ", "")
            say("patches\\" .. name .. ": not used, " .. problem)
            -- One that belongs here still shows, with the reason. Deleting a file takes the patch out.
            local character, change = name:match("^([%w_]+)%.(.+)%.patch$")
            if character == "system" then character, change = CHARACTERS[1], "system." .. change end
            local pack = index <= #PATCHES and packs[character]
            if pack and not problem:find("^it is missing") then
                pack.changes[#pack.changes + 1] = { name = change, order = math.maxinteger, default = false, label = name, title = "",
                    script = "", tags = "", was = "", needs = {}, clashes = {}, problem = "This file cannot be used: " .. problem .. "." }
                pack.byName[change] = pack.changes[#pack.changes]
            end
        end
    end
    for _, pack in pairs(packs) do
        table.sort(pack.changes, function(a, b)
            local first, second = a.name:find("^system%.") ~= nil, b.name:find("^system%.") ~= nil
            if first ~= second then return second end
            if a.order ~= b.order then return a.order < b.order end
            return a.name < b.name
        end)
        local bases = {}
        for _, change in ipairs(pack.changes) do
            for _, base in ipairs(change.bases or {}) do
                base.owner, bases[#bases + 1] = change, base
            end
        end
        -- A combination stands on a smaller one, so the smaller ones come first.
        local function size(base) return select(2, base.key:gsub(" ", "")) end
        table.sort(bases, function(a, b)
            if size(a) ~= size(b) then return size(a) < size(b) end
            return a.key < b.key
        end)
        local fits = {}
        for _, base in ipairs(bases) do
            if pack.bases[base.below] and pack.bases[base.below].crc == base.belowCrc then
                pack.bases[base.key], fits[base.owner] = base, true
            end
        end
        for _, change in ipairs(pack.changes) do
            for _, base in pairs(change.parts and pack.bases or {}) do fits[change] = fits[change] or change.parts[base.crc] ~= nil end
            if not fits[change] and not change.problem then
                change.problem = "This patch was made for another version of @NAME@."
            end
        end
    end
    return packs
end

local function keyOf(character, change)
    return change.name:find("^system%.") and change.name or character .. "." .. change.name
end

-- Fills in values = { [key] = bool } and held = { character = reason }.
local function readSettings(packs, known)
    local result, former, earlier = { values = {}, held = {}, window = true }, {}, {}
    for _, item in pairs(known) do
        for _, key in ipairs(item.was) do former[key] = true end
    end
    local text = readFile(dir .. "settings.txt")
    if not text then return result end
    result.found = true
    text = text:gsub("^\xEF\xBB\xBF", "")
    for line in text:gmatch("[^\r\n]+") do
        line = line:gsub("#.*", ""):match("^%s*(.-)%s*$")
        if line ~= "" then
            local key, value = line:lower():match("^(.-)%s*=%s*(.-)$")
            local state = nil
            if value == "on" then state = true elseif value == "off" then state = false end
            local character = (key or line:lower()):match("^([%w_]+)%.")
            if key == "everything" and state ~= nil then
                result.off = not state
            elseif key == "everything" then
                result.hold = "settings.txt has an unclear line: " .. line
            elseif key == "window" and state ~= nil then
                result.window = state
            elseif key and known[key] and state ~= nil then
                result.values[key] = state
            elseif former[key] and state ~= nil then
                earlier[key] = state
            elseif packs[character] and key == character .. ".all-changes" and state ~= nil then
                -- One switch per character, as versions 2 to 12 had it.
                if not state then
                    for _, change in ipairs(packs[character].changes) do
                        local own = character .. "." .. change.name
                        if not change.name:find("^system%.") and result.values[own] == nil then result.values[own] = false end
                    end
                end
            elseif character and packs[character] ~= nil and state == nil then
                result.held[character] = "settings.txt has an unclear line: " .. line
            else
                say("Ignored a line in settings.txt: " .. line)
            end
        end
    end
    -- A switch that was split passes its setting on to the parts.
    for _, item in pairs(known) do
        for _, key in ipairs(item.was) do
            if result.values[item.key] == nil then result.values[item.key] = earlier[key] end
        end
    end
    return result
end

local function writeSettings(items, settings)
    local out = { "# The window before the game changes this file. You can also edit it: on or off, save, restart the game.",
        "# To remove the mod: set everything to off, start the game once, then delete the mod.",
        "everything = " .. (settings.off and "off" or "on"), "",
        "# Show the window before the game", "window = " .. (settings.window and "on" or "off") }
    for _, item in ipairs(items) do
        out[#out + 1] = "\n# " .. item.label .. " (" .. item.tags:gsub("|", ", ") .. "): " .. item.title
        out[#out + 1] = item.key .. " = " .. (settings.values[item.key] and "on" or "off")
    end
    local file = assert(io.open(dir .. "settings.txt", "wb"))
    file:write((table.concat(out, "\n") .. "\n"):gsub("\n", "\r\n"), "")
    file:close()
end

local function scriptMark(name)
    return string.format("%08x", crc32(readFile(modsDir .. name .. ".lua") or ""))
end

-- Every switch, in the order shown: the system ones, then each character's.
local function listItems(packs)
    local items, byKey, scripts = {}, {}, {}
    for _, script in ipairs(SCRIPTS) do scripts[script.key] = true end
    local function needsOf(group, change)
        local out = {}
        for index, need in ipairs(change.needs) do
            local key = scripts[need.name] and need.name or keyOf(group, need)
            out[index] = { key = key, reason = need.reason, stock = need.stock }
        end
        return out
    end
    local function add(item)
        if byKey[item.key] then return end
        local was = {}
        for name in (item.was or ""):gmatch("%S+") do was[#was + 1] = keyOf(item.group, { name = name }) end
        item.was = was
        items[#items + 1], byKey[item.key] = item, item
    end
    for _, character in ipairs(CHARACTERS) do
        for _, change in ipairs(packs[character].changes) do
            if change.name:find("^system%.") then
                add({ key = change.name, group = "system", label = change.label, title = change.title,
                      default = change.default, tags = change.tags, needs = needsOf("system", change), clashes = {},
                      file = change.file, mark = change.mark })
            end
        end
    end
    for _, script in ipairs(SCRIPTS) do
        add({ key = script.key, group = "system", label = script.label, title = script.title, default = true,
              tags = script.tags, needs = {}, clashes = {}, script = script.name, own = true,
              mark = not script.shown and scriptMark(script.name) or "" })
    end
    local order = { table.unpack(CHARACTERS) }
    table.sort(order, function(a, b) return (NAMES[a] or a) < (NAMES[b] or b) end)
    for _, character in ipairs(order) do
        for _, change in ipairs(packs[character].changes) do
            if not change.name:find("^system%.") then
                local item = { key = character .. "." .. change.name, group = character, label = change.label, file = change.file,
                               title = change.title, default = change.default, tags = change.tags, was = change.was, mark = change.mark,
                               clashes = {}, problem = change.problem }
                item.needs = needsOf(character, change)
                if change.script ~= "" then
                    item.script = change.script
                    if not readFile(modsDir .. change.script .. ".lua") then
                        item.problem = item.problem or "Needs mods\\" .. change.script .. ".lua, which is missing. Copy it from the zip."
                    end
                end
                for name, reason in pairs(change.clashes) do item.clashes[keyOf(character, { name = name })] = reason end
                add(item)
            end
        end
    end
    -- A clash counts for both sides, whichever of them names it.
    for _, item in ipairs(items) do
        for key, reason in pairs(item.clashes) do
            if byKey[key] then byKey[key].clashes[item.key] = byKey[key].clashes[item.key] or reason end
        end
    end
    return items, byKey, order
end

-- The changes to apply once needs and clashes are settled, and why any of them stay off.
local function settle(items, byKey, settings)
    local on, why = {}, {}
    if settings.off then return on, why end
    for _, item in ipairs(items) do
        on[item.key] = settings.values[item.key] and not item.problem or nil
        if settings.values[item.key] and item.problem then why[#why + 1] = item.key .. " stays off: " .. item.problem end
    end
    local again = true
    while again do
        again = false
        for _, item in ipairs(items) do
            for _, need in ipairs(item.needs) do
                if on[item.key] and not on[need.key] then
                    on[item.key], again = nil, true
                    why[#why + 1] = "Conflict: " .. item.key .. " stays off because it needs " .. need.key .. ". " .. need.reason
                end
            end
        end
        for index = #items, 1, -1 do
            local item = items[index]
            for key, reason in pairs(item.clashes) do
                if not again and on[item.key] and on[key] then
                    on[item.key], again = nil, true
                    why[#why + 1] = "Conflict: " .. item.key .. " stays off because " .. key .. " is on. " .. reason
                end
            end
        end
    end
    return on, why
end

-- Combines the packed edits in ``chosen``. Returns the bytes, or nil and which two of them touch the same place.
local function combine(old, chosen)
    local items, total, growth, all, parts = {}, {}, {}, 0, {}
    for owner, part in ipairs(chosen) do
        local data, at, count, last = part(), 1, nil, 0
        local edits, fixes = {}, {}
        parts[owner], growth[owner] = { edits = edits, fixes = fixes }, 0
        count, at = number(data, at)
        for _ = 1, count do
            local move, amount
            move, at = number(data, at)
            amount, at = signed(data, at)
            last = last + move
            total[last] = (total[last] or 0) + amount
        end
        count, at = number(data, at)
        last = 0
        for index = 1, count do
            local move, length, size
            move, at = number(data, at)
            length, at = number(data, at)
            size, at = number(data, at)
            edits[index] = { last + move, last + move + length, owner, data:sub(at, at + size - 1) }
            last, at = last + move + length, at + size
            growth[owner] = growth[owner] + size - length
        end
        count, at = number(data, at)
        for index = 1, count do
            local edit, place
            edit, at = number(data, at)
            place, at = number(data, at)
            fixes[index] = { edit, place }
        end
        all = all + growth[owner]
    end
    for owner, part in ipairs(parts) do
        for _, fix in ipairs(part.fixes) do
            local edit = part.edits[fix[1]]
            local moved = string.unpack("<I4", edit[4], fix[2]) + all - growth[owner]
            edit[4] = edit[4]:sub(1, fix[2] - 1) .. string.pack("<I4", moved & 0xFFFFFFFF) .. edit[4]:sub(fix[2] + 4)
        end
        for _, edit in ipairs(part.edits) do items[#items + 1] = edit end
    end
    for place, amount in pairs(total) do
        local moved = string.unpack("<I4", old, place + 1) + amount
        items[#items + 1] = { place, place + 4, 0, string.pack("<I4", moved & 0xFFFFFFFF) }
    end
    table.sort(items, function(a, b)
        if a[1] ~= b[1] then return a[1] < b[1] end
        if a[2] ~= b[2] then return a[2] < b[2] end
        return a[3] < b[3]
    end)
    local out, at, last = {}, 0, 0
    for _, edit in ipairs(items) do
        if edit[1] < at then return nil, last > 0 and last or edit[3], edit[3] > 0 and edit[3] or last end
        out[#out + 1] = old:sub(at + 1, edit[1])
        out[#out + 1] = edit[4]
        at, last = edit[2], edit[3]
    end
    out[#out + 1] = old:sub(at + 1)
    return table.concat(out)
end

local function namesOf(character, chosen)
    return #chosen == 0 and "all changes off" or "on: " .. table.concat(chosen, ", ")
end

-- Decides what one character should become. Returns { data, crc, asset, text }, or nil, text and the installed checksum.
-- found.clash = { key, key } and found.foreign = true report what the player should see first.
local function plan(character, pack, on, settings, state, found)
    local asset = "characters/" .. character .. ".foit"
    local stock, live = readAsset(stockPath, asset), readAsset(livePath, asset)
    local stockCrc = crc32(stock)
    local liveCrc = live == stock and stockCrc or crc32(live)
    local ours = state.applied[character] == liveCrc
        or (EARLIER[character] or ""):find(string.format("%08x", liveCrc), 1, true) ~= nil
    if stockCrc ~= pack.bases[""].crc then
        if ours and liveCrc ~= stockCrc then
            return { data = stock, crc = stockCrc, asset = asset, active = {},
                     text = "this game version is not supported, so the game's own character was put back" }
        end
        return nil, "left alone, this game version is not supported"
    end
    local chosen, active, large, seen = {}, {}, {}, {}
    for _, change in ipairs(pack.changes) do
        if on[keyOf(character, change)] then
            chosen[#chosen + 1], active[change.name] = change.name, true
            local list = change.large and large or seen
            list[#list + 1] = change.name
        end
    end
    state.foreign[character] = nil
    if liveCrc ~= stockCrc and not ours and not settings.takeover[character] then
        for _, base in pairs(pack.bases) do ours = ours or base.crc == liveCrc end
        if not ours then
            state.foreign[character] = true
            if #chosen > 0 then found.foreign = true end
            return nil, "left alone, another mod (or a removed copy of this one) changed this character"
        end
    end
    if not settings.off and (settings.hold or settings.held[character]) then
        return nil, "left as it was, " .. (settings.hold or settings.held[character])
    end
    -- Changes combine in one fixed order, whatever order the files were found in.
    table.sort(seen)
    local base, parts = pack.bases[table.concat(large, " ")], {}
    local missing = not base and large[#large]
    for index, name in ipairs(base and seen or {}) do
        parts[index] = pack.byName[name].parts[base.crc]
        missing = missing or not parts[index] and name
    end
    if missing then
        found.missing = keyOf(character, { name = missing })
        return nil, "left as it was, " .. missing .. " was not made for the other changes that are on"
    end
    local built
    function built(from) return from.below and applyDelta(built(pack.bases[from.below]), from.delta()) or stock end
    local old = built(base)
    local data, first, second = old, nil, nil
    if #seen > 0 then data, first, second = combine(old, parts) end
    if not data then
        first, second = seen[first], seen[second]
        found.clash = { keyOf(character, { name = first }), keyOf(character, { name = second }) }
        return nil, "left as it was, " .. first .. " and " .. second .. " change the same place"
    end
    local text = namesOf(character, chosen)
    if data == live then return nil, text, liveCrc, active end
    assert(crc32(old) == base.crc, "its patches did not rebuild correctly")
    return { data = data, crc = crc32(data), asset = asset, text = text, active = active }
end

local function writeFile(path, data)
    local file = assert(io.open(path, "wb"))
    file:write(data)
    assert(file:close())
end

-- Adds or removes a character's sound cues. Only the cue table at the start of a
-- sound bank changes, so the recordings of a voice mod with the same table are kept.
-- ``active`` holds the names of the changes that are now installed.
local function updateSounds(character, active)
    local text, at = assert(readFile(dir .. character .. ".sounds"), "its sound file is missing"), 9
    assert(text:sub(1, 8) == "SKUGSND3", "its sound file is damaged")
    local needs, count, writes = nil, nil, {}
    needs, count, at = string.unpack("<s4I4", text, at)
    local wanted = false
    for name in needs:gmatch("%S+") do wanted = wanted or active[name] == true end
    for _ = 1, count do
        local archive, asset, stockSize, stockCrc, headSize, newCrc, delta
        archive, asset, stockSize, stockCrc, headSize, newCrc, delta, at = string.unpack("<s4s4I4I4I4I4s4", text, at)
        local label = character .. " sounds (" .. asset .. "): "
        local ok, problem = pcall(function()
            local stock, size = readAsset(stockFile(archive), asset, headSize)
            if size ~= stockSize or crc32(stock) ~= stockCrc then
                return say(label .. "left alone, this game version is not supported")
            end
            local added = applyDelta(stock, delta)
            assert(crc32(added) == newCrc, "the cues did not rebuild correctly")
            local grow = #added - #stock
            local live, liveSize = readAsset(liveFile(archive), asset, #added)
            local from
            if liveSize == stockSize and live:sub(1, #stock) == stock then
                from = stock
            elseif liveSize == stockSize + grow and live == added then
                from = added
            else
                return say(label .. "left alone, another mod changed this file")
            end
            local to = wanted and added or stock
            if from == to then return say(label .. (wanted and "on" or "off")) end
            local temp = dir .. character .. #writes .. ".tmp"
            writeFile(temp, to .. readAsset(liveFile(archive), asset):sub(#from + 1))
            writes[#writes + 1] = { archive = archive, asset = asset, temp = temp, head = to,
                                    size = stockSize + #to - #stock, label = label }
        end)
        if not ok then say(label .. "left alone, " .. tostring(problem)) end
    end
    if #writes == 0 then return end
    local ok, problem = pcall(function()
        for _, write in ipairs(writes) do
            os.remove(liveFile(write.archive) .. ".tmp")
            CCLib.gfsAddFile(write.archive, write.asset, write.temp)
        end
        CCLib.gfsCommitChanges()
    end)
    for _, write in ipairs(writes) do
        os.remove(write.temp)
        local read, head, size = pcall(readAsset, liveFile(write.archive), write.asset, #write.head)
        if ok and read and head == write.head and size == write.size then
            say(write.label .. (wanted and "on" or "off"))
        else
            say(write.label .. "could not be changed, " .. (ok and "the game file did not update" or tostring(problem)))
        end
    end
end

local function readState()
    local state = { applied = {}, foreign = {}, seen = {}, fresh = true }
    for character, crc in (readFile(dir .. "applied.txt") or ""):gmatch("([%w_]+) (%x+)") do -- up to version 12
        state.applied[character] = tonumber(crc, 16)
    end
    for line in (readFile(statePath) or ""):gmatch("[^\r\n]+") do
        local kind, name, value = line:match("^(%S+) (%S+) ?(.*)$")
        state.fresh = false
        if kind == "applied" then state.applied[name] = tonumber(value, 16)
        elseif kind == "foreign" then state.foreign[name] = true
        elseif kind == "seen" then state.seen[name] = true end
    end
    return state
end

local function writeState(state, items)
    local file = assert(io.open(statePath, "w"))
    for _, character in ipairs(CHARACTERS) do
        if state.applied[character] then file:write(string.format("applied %s %08x\n", character, state.applied[character])) end
        if state.foreign[character] then file:write("foreign ", character, "\n") end
    end
    for _, item in ipairs(items) do file:write("seen ", item.key, "\n") end
    file:close()
end

-- Other mods in the mods folder: { name, file, characters they change }.
local function otherMods()
    local own, out = {}, {}
    for _, name in ipairs(OWN_FILES) do own[name:lower()] = true end
    for _, name in ipairs(listFolder(modsDir, "%.[lL][uU][aA]$")) do
        local text = not own[name:lower()] and readFile(modsDir .. name)
        if text then
            local other = { file = name, name = text:match('ModName%s*=%s*"([^"]+)"') or name, characters = {} }
            if text:find("gfsAddFile", 1, true) then
                for _, character in ipairs(CHARACTERS) do
                    if text:lower():find("%f[%w]" .. character .. "%.foit") then other.characters[character] = true end
                end
            end
            if REPLACED[name] and text:find("SKUGPACK", 1, true) then
                other.replaced = REPLACED[name]
                other.characters[REPLACED[name]:match("^[^.]+")] = true
            end
            out[#out + 1] = other
        end
    end
    return out
end

local function culprits(others, character)
    local out = {}
    for _, other in ipairs(others) do
        if other.characters[character] then out[#out + 1] = other.name .. " (mods\\" .. other.file .. ")" end
    end
    return table.concat(out, " and ")
end

-- What a script's log said at the last launch, if it could not switch its part on.
local function scriptProblem(item)
    local text = item.script and readFile(modsDir .. item.script .. ".log") or ""
    if text:find("something else changed", 1, true) then
        return "At the last launch another mod had already changed this part of the game, so this stayed off."
    end
end

-- Describes every switch for the window. The file stays there, so the window also opens
-- without the game (a double-click on PatchWindow.exe) and leaves its answer for the next launch.
local function writeRows(items, byKey, order, settings, state, others, message)
    local function clean(value) return (tostring(value):gsub("[\t\r\n]", " ")) end
    local out = {}
    local function row(...)
        local cells = { ... }
        for index = 1, #cells do cells[index] = clean(cells[index]) end
        out[#out + 1] = table.concat(cells, "\t")
    end
    row("title", "@NAME@ @VERSION@")
    row("window", settings.window and 1 or 0)
    if message then row("message", message) end
    local own, scripts = {}, { ["@NAME@.lua"] = true }
    for _, name in ipairs(PATCHES) do own[name:lower()] = true end
    for _, script in ipairs(SCRIPTS) do scripts[script.name .. ".lua"] = true end
    local always = {}
    for _, name in ipairs(OWN_FILES) do
        if not scripts[name] then always[#always + 1] = scriptMark(name:sub(1, -5)) end
    end
    row("scripts", table.concat(always))
    row("group", "system", "System", "")
    local listed = {}
    for _, item in ipairs(items) do listed[item.group] = true end
    for _, character in ipairs(order) do
        local name, problem = NAMES[character] or character, ""
        local who = culprits(others, character)
        if state.foreign[character] then
            problem = (who ~= "" and who or "Another mod, or a removed copy of this one,") .. " changed " .. name
                .. ". Only one mod can change a character, so these patches are not in the game."
        elseif who ~= "" then
            problem = who .. " also changes " .. name .. ". Only one mod can change a character. Remove one of them, or turn these patches off."
        end
        -- A character with system changes only has nothing of its own to list.
        if listed[character] or problem ~= "" then row("group", character, name, problem) end
        if state.foreign[character] then
            row("item", "takeover." .. character, character, 0, 0, "Replace the other mod's " .. name,
                "Puts @NAME@'s " .. name .. " in the game instead. Nothing else in data02 is touched, and there is no need to clear it.", "", "", "", "", "")
        end
    end
    for _, item in ipairs(items) do
        local clashes, seen = {}, state.fresh or state.seen[item.key]
        for _, key in ipairs(item.was) do seen = seen or state.seen[key] end
        for key, reason in pairs(item.clashes) do if byKey[key] then clashes[#clashes + 1] = key .. "=" .. clean(reason):gsub("|", "/") end end
        table.sort(clashes)
        local needs = {}
        for index, need in ipairs(item.needs) do
            needs[index] = need.key .. "=" .. (need.stock and "*" or "") .. clean(need.reason):gsub("|", "/")
        end
        row("item", item.key, item.group, settings.values[item.key] and not settings.off and 1 or 0, item.default and 1 or 0, item.label, item.title,
            table.concat(needs, "|"), table.concat(clashes, "|"), item.problem or scriptProblem(item) or "",
            seen and "" or "new", item.tags, item.mark or "", (item.own or own[(item.file or ""):lower()]) and 1 or 0)
    end
    writeFile(dir .. "window.txt", table.concat(out, "\n") .. "\n")
end

-- Takes over what was chosen in the window. Returns "done" for Play, "closed" (nothing changed, and the
-- game does not start), or nil without an answer.
local function readChoices(items, byKey, settings)
    local text = readFile(dir .. "choices.txt")
    os.remove(dir .. "choices.txt")
    if not text then return nil end
    if not text:find("\ndone", 1, true) then return "closed" end
    settings.off, settings.hold, settings.held, settings.takeover = nil, nil, {}, {}
    for key, value in text:gmatch("([%w%.%-_]+)=(%d)") do
        if key == "window" then settings.window = value == "1"
        elseif key:find("^takeover%.") then settings.takeover[key:sub(10)] = value == "1"
        elseif byKey[key] then settings.values[key] = value == "1" end
    end
    writeSettings(items, settings)
    return "done"
end

local function showWindow(items, byKey, order, settings, state, others, message)
    local program = dir .. "PatchWindow.exe"
    local file = io.open(program, "rb")
    if not file then return nil end
    file:close()
    writeRows(items, byKey, order, settings, state, others, message)
    -- The command line waits for the window; its outer quotes are needed around quoted paths.
    os.execute('""' .. program .. '" "' .. dir:sub(1, -2) .. '""')
    local answer = readChoices(items, byKey, settings)
    if not answer then say("The window before the game could not be shown, so settings.txt was used as it is") end
    return answer
end

-- Returns true if the player closed the window instead of pressing Play.
local function run()
    local packs = readPatches()
    local items, byKey, order = listItems(packs)
    local state, others = readState(), otherMods()
    local settings = readSettings(packs, byKey)
    settings.takeover = {}
    local added = false
    for _, item in ipairs(items) do
        if settings.values[item.key] == nil then
            settings.values[item.key] = item.default
            added = true
        end
    end
    if added and not settings.hold and not next(settings.held) and not settings.off then writeSettings(items, settings) end
    readChoices(items, byKey, settings) -- from the window opened without the game
    for _, other in ipairs(others) do
        if other.replaced and byKey[other.replaced] then
            say("Conflict: mods\\" .. other.file .. " is now part of @NAME@ (" .. other.replaced .. "). Delete the separate one.")
        end
    end

    local on, why = settle(items, byKey, settings)
    local clashing = false
    for _, text in ipairs(why) do clashing = clashing or text:find("^Conflict") ~= nil end
    if (settings.window or clashing) and showWindow(items, byKey, order, settings, state, others) == "closed" then return true end
    local writes, current, active, results
    for attempt = 1, 4 do
        on, why = settle(items, byKey, settings)
        writes, current, active, results = {}, {}, {}, {}
        local message = nil
        for _, character in ipairs(CHARACTERS) do
            local known, found = state.foreign[character], {}
            local ok, write, text, crc, names = pcall(plan, character, packs[character], on, settings, state, found)
            if not ok then
                results[#results + 1] = character .. ": left alone, " .. tostring(write)
            elseif write then
                write.character, write.temp = character, dir .. character .. ".tmp"
                writes[#writes + 1] = write
            else
                results[#results + 1] = character .. ": " .. text
                if crc then state.applied[character], current[character], active[character] = crc, crc, names end
            end
            if found.foreign and not known then
                message = "Another mod changed " .. (NAMES[character] or character) .. ". Choose which one to use."
            elseif found.clash then
                local a, b = byKey[found.clash[1]], byKey[found.clash[2]]
                if a and b then
                    a.clashes[b.key] = "Both change the same part of " .. (NAMES[character] or character) .. "."
                    b.clashes[a.key] = a.clashes[b.key]
                    message = a.label .. " and " .. b.label .. " conflict. Turn one of them off."
                end
            elseif found.missing and byKey[found.missing] then
                message = byKey[found.missing].label .. " was not made for the other patches that are on. Turn it off, or some of them."
            end
        end
        if not message or attempt == 4 then break end
        local answer = showWindow(items, byKey, order, settings, state, others, message)
        if answer == "closed" then return true end
        if not answer then
            -- Without the window the settled choice is used: the later of two clashing changes stays off.
            on, why = settle(items, byKey, settings)
            local again = false
            for _, text in ipairs(why) do again = again or text:find("^Conflict") ~= nil end
            if not again then break end
        end
    end
    for _, text in ipairs(why) do say(text) end
    for _, text in ipairs(results) do say(text) end
    if #writes > 0 then
        for _, write in ipairs(writes) do writeFile(write.temp, write.data) end
        -- The loader cannot start a commit over a file left by an interrupted one.
        os.remove(livePath .. ".tmp")
        local ok, problem = pcall(function()
            for _, write in ipairs(writes) do CCLib.gfsAddFile(ARCHIVE, write.asset, write.temp) end
            CCLib.gfsCommitChanges()
        end)
        for _, write in ipairs(writes) do
            os.remove(write.temp)
            local read, data = pcall(readAsset, livePath, write.asset)
            if ok and read and data == write.data then
                state.applied[write.character], current[write.character] = write.crc, write.crc
                active[write.character] = write.active
                say(write.character .. ": " .. write.text)
            else
                say(write.character .. ": could not be changed, " .. (ok and "the game file did not update" or tostring(problem)))
            end
        end
    end
    writeState(state, items)
    pcall(writeRows, items, byKey, order, settings, state, others)
    os.remove(dir .. "applied.txt")
    for _, character in ipairs(CHARACTERS) do os.remove(dir .. character .. ".pack") end -- where changes were before
    for _, character in ipairs(SOUNDS) do
        if current[character] then
            local ok, problem = pcall(updateSounds, character, active[character] or {})
            if not ok then say(character .. " sounds: left alone, " .. tostring(problem)) end
        end
    end
end

-- The game's own start options, chosen in the window and kept in launch-options.txt. SkullLoader's
-- functions cannot reach the game's memory this early, so GameStart.dll (mod/window/game_start.c) gives
-- the options to the game. It also brings the game's window to the front, and adds both to log.txt.
local START_PROBLEMS = {
    "this game version is not supported",
    "something else changed this part of the game",
    "the game had already read its options",
    "the text in launch-options.txt is too long",
    "the game could not be changed",
}

local function startGame()
    local wanted = (readFile(dir .. "launch-options.txt") or ""):match("^[^\r\n]*"):find("%S")
    local start, problem = package.loadlib(dir .. "GameStart.dll", "start")
    if start then
        -- The number the function returns arrives here as a count of results.
        problem = START_PROBLEMS[select("#", start(1, 2, 3, 4, 5, 6))]
    end
    if problem and wanted then say("Launch options: not used, " .. tostring(problem):gsub("%s+$", "")) end
end

-- SkullLoader runs this while the game is still loading, when a normal exit can hang or crash.
-- GameStart.dll ends the game at once; nothing of it is open yet.
local function quitGame()
    local quit = package.loadlib(dir .. "GameStart.dll", "quit")
    if quit then quit() end
    os.exit(0)
end

local function guarded()
    local ok, problem = pcall(run)
    local closed = ok and problem
    if not ok then say("Stopped: " .. tostring(problem)) end
    if closed then
        say("The patch window was closed without Play, so the game was not started and no fighter was changed")
    else
        local started, trouble = pcall(startGame)
        if not started then say("Launch options: not used, " .. tostring(trouble)) end
    end
    local file = io.open(dir .. "log.txt", "w")
    if file then
        file:write("Last launch: ", os.date("%Y-%m-%d %H:%M"), "\n", table.concat(lines, "\n"), "\n")
        file:close()
    end
    if closed then quitGame() end
end

Mod = { install = function() return true end, update = function() return true end, init = guarded }
