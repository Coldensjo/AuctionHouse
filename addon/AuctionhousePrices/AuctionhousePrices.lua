--[[
AuctionhousePrices
------------------
Keeps Auctionator's prices current without scanning: loads the latest prices of your auction house
into Auctionator's price database on login and /reload.

An addon cannot go online, so the sync program on your PC (tools/sync.py) does that part: every few
minutes it downloads the newest prices from ah.patella.dev (Blizzard's hourly auction house
snapshots) into Data.lua next to this file. WoW reads that file on login and /reload.

	* Prices go into the auction house you are on (region, ruleset and faction), each snapshot once.
	* Your own full scan wins when it is newer than the snapshot.
	* Each item gets the snapshot's lowest buyout and the quantity listed, as an Auctionator scan
	  would record it; items not listed are left alone.
	* This addon notes which auction houses you play on, so the sync program downloads only those.

/ahprices         status
/ahprices load    load the current prices again (even when they were loaded before)
]]

local ADDON = ...
local STEP = 500 -- items written per frame
local REGIONS = { "US", "KR", "EU", "TW" } -- GetCurrentRegion()
local db

local function Print(msg)
	print("|cff33ccffAuctionhouse Prices:|r " .. msg)
end

local function HouseKey()
	local realm = Auctionator and Auctionator.State and Auctionator.State.CurrentRealm
	if not realm then return nil end
	return (REGIONS[GetCurrentRegion and GetCurrentRegion() or 3] or "EU") .. "|" .. realm
end

local function Ago(t)
	local m = math.floor((time() - t) / 60)
	if m < 60 then return m .. " min ago" end
	local h = math.floor(m / 60)
	if h < 48 then return h .. " h ago" end
	return math.floor(h / 24) .. " days ago"
end

local function OwnScan()
	local s = Auctionator and Auctionator.SavedState
	return s and math.max(s.TimeOfLastReplicateScan or 0, s.TimeOfLastGetAllScan or 0) or 0
end

local loading = false

local function Load(force)
	local key = HouseKey()
	local database = Auctionator and Auctionator.Database
	if not (key and database and database.SetPrice) then
		Print("Auctionator's price database is not ready.")
		return
	end
	db.houses[key] = time() -- the sync program downloads the houses you play on
	local data = AuctionhousePricesData and AuctionhousePricesData[key]
	if not data or not data.p then
		Print(("no prices for %s yet. The sync program on your PC downloads them within a few minutes; /reload after that."):format(key:gsub("|", " ")))
		return
	end
	if loading or (not force and (db.loaded[key] or 0) >= data.t) then return end
	if not force and OwnScan() > data.t then
		db.loaded[key] = data.t
		Print(("your own scan is newer than the %s snapshot (%s); kept yours."):format(data.name or key, Ago(data.t)))
		return
	end
	-- write in steps, so a big house does not stall the frame
	local entries = {}
	for id, price, qty in data.p:gmatch("(%d+):(%d+):(%d+)") do
		entries[#entries + 1] = { id, tonumber(price), tonumber(qty) }
	end
	loading = true
	local i = 0
	local ticker
	ticker = C_Timer.NewTicker(0, function()
		for _ = 1, STEP do
			i = i + 1
			local e = entries[i]
			if not e then
				ticker:Cancel()
				loading = false
				db.loaded[key] = data.t
				Print(("%d prices from %s (snapshot %s) loaded into Auctionator."):format(#entries, data.name or key, Ago(data.t)))
				return
			end
			local ok, err = pcall(database.SetPrice, database, e[1], e[2], e[3])
			if not ok then
				ticker:Cancel()
				loading = false
				Print("could not update Auctionator's prices: " .. tostring(err))
				return
			end
		end
	end)
end

local frame = CreateFrame("Frame")
frame:RegisterEvent("ADDON_LOADED")
frame:RegisterEvent("PLAYER_LOGIN")
frame:SetScript("OnEvent", function(_, event, name)
	if event == "ADDON_LOADED" and name == ADDON then
		AuctionhousePricesDB = AuctionhousePricesDB or {}
		db = AuctionhousePricesDB
		db.houses = db.houses or {} -- house key -> last time you were there
		db.loaded = db.loaded or {} -- house key -> snapshot time loaded
	elseif event == "PLAYER_LOGIN" then
		C_Timer.After(2, function() Load(false) end) -- after Auctionator has set up its database
	end
end)

SLASH_AUCTIONHOUSEPRICES1 = "/ahprices"
SlashCmdList["AUCTIONHOUSEPRICES"] = function(msg)
	local cmd = (msg or ""):lower():match("^(%S*)")
	if cmd == "load" then
		Load(true)
		return
	end
	local key = HouseKey()
	local data = key and AuctionhousePricesData and AuctionhousePricesData[key]
	if not data then
		Print(("no prices for %s yet (the sync program on your PC downloads them; /reload after that)."):format(key and key:gsub("|", " ") or "this auction house"))
		return
	end
	local n = select(2, data.p:gsub(":%d+:%d+", ""))
	Print(("%s: %d prices from the snapshot %s, %s. /ahprices load loads them again."):format(
		data.name or key, n, Ago(data.t), (db.loaded[key] or 0) >= data.t and "loaded into Auctionator" or "not loaded yet"))
end
