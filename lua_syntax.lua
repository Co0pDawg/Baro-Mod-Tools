-- Syntax check: compile each file given on the command line without running it.
-- Usage: lua lua_syntax.lua <file.lua> ...   Exit 0 when every file compiles, 1 otherwise.
local bad = 0
for i = 1, #arg do
    local fn, err = loadfile(arg[i])
    if not fn then
        bad = bad + 1
        io.stderr:write(err, "\n")
    end
end
print(string.format("%d file(s), %d with syntax errors", #arg, bad))
os.exit(bad == 0 and 0 or 1)
