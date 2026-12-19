# Roblox Luau and Rojo layout

## Rojo project (default.project.json)
{"name": "...", "tree": {"Server": {"$path": "src/server/server.luau", "$type": "script"}}}
$path is relative to the project file OR to the parent node's folder (both valid).

## Luau scripts
print("hello"); local x = 1; local function f(a, b) return a + b end
Tables: local t = {key = "value"}; t.key. Arrays: {1, 2, 3} with table.insert(t, v).

## Events and players
game.Players.PlayerAdded:Connect(function(player) ... end)
player.CharacterAdded:Connect(function(character) ... end)

## Instances
Instance.new("Part"); part.Position = Vector3.new(0, 10, 0); part.Parent = workspace
Touched:Connect(function(hit) ... end) for collision reactions.

## Leaderstats
local stats = Instance.new("Folder"); stats.Name = "leaderstats"; stats.Parent = player
local points = Instance.new("IntValue"); points.Name = "Points"; points.Parent = stats
