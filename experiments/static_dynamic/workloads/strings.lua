-- String-heavy: format, concatenate, search and replace, which lean on
-- the C library's memory and string routines.
local n = tonumber(arg and arg[1]) or 200000
local parts = {}
for i = 1, n do parts[#parts + 1] = string.format("item-%06d:%x", i, i * 2654435761 % 2^32) end
local text = table.concat(parts, ",")
local count = 0
for _ in text:gmatch("item%-%d+:%x+") do count = count + 1 end
local replaced, hits = text:gsub("item", "row")
print(count, hits, #replaced)
