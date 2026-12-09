-- Allocation-heavy: build and drop many small binary trees (the classic
-- binary-trees shape), so malloc, free and the garbage collector dominate.
local function make(depth)
  if depth == 0 then return {} end
  depth = depth - 1
  return { make(depth), make(depth) }
end
local function check(tree)
  if tree[1] then return 1 + check(tree[1]) + check(tree[2]) end
  return 1
end
local depth = tonumber(arg and arg[1]) or 15
local total = 0
for _ = 1, 10 do total = total + check(make(depth)) end
print(total)
