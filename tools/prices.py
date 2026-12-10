"""Downloads the latest auction house prices from the site into the AuctionhousePrices addon (Data.lua).

An addon cannot go online, so this does it for the AuctionhousePrices addon: it reads the newest prices of your
auction houses from the site (ah.patella.dev, built from Blizzard's hourly snapshots) and writes them into the
addon's Data.lua, which WoW reads on login and /reload. The addon then loads them into Auctionator.

The sync program (sync.py) runs this every "prices_interval_seconds" (default 600). By hand:
	python tools/prices.py

Which houses: the ones the addon saw you on (its saved variables), else your Auctionator price databases
("PvP Horde" and the like) in "prices_region" (default EU).

config.json: "prices_url" (default https://ah.patella.dev), "prices_region", "prices_interval_seconds" (0: off).
"""
import json, os, re, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import export, luasv

ADDON = "AuctionhousePrices"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) auctionhouse-prices"
DEFAULT_URL = "https://ah.patella.dev"
STATE_FILE = os.path.join(export.STATE, "prices.json")
# the site's ruleset names -> Auctionator's (its price database is "<ruleset> <faction>" on WoW: Forever)
RULESETS = {"RP PvP": "RPPvP", "Hardcore": "HC"}

def get_json(url):
	req = urllib.request.Request(url, headers={"User-Agent": UA})
	with urllib.request.urlopen(req, timeout=60) as r:
		return json.load(r)

def auctionator_key(meta):
	return f"{meta['region']}|{RULESETS.get(meta['ruleset'], meta['ruleset'])} {meta['faction']}"

def wanted_houses(cfg):
	"""House keys ("EU|PvP Horde") to download."""
	keys = set()
	for path in export.saved_variables(cfg, ADDON):
		try:
			keys.update((luasv.load(path).get("AuctionhousePricesDB") or {}).get("houses") or {})
		except Exception:
			pass
	if keys:
		return keys
	region = (cfg.get("prices_region") or "EU").upper()
	for path in export.saved_variables(cfg, "Auctionator"):
		with open(path, "rb") as f:
			head = f.read()
		start = head.find(b"AUCTIONATOR_PRICE_DATABASE = {")
		if start < 0:
			continue
		# its realm tables are "<ruleset> <faction>" keys of that table: ["PvP Horde"] = {
		for m in re.finditer(rb'^\["([^"]+ (?:Horde|Alliance))"\] = \{', head[start:], re.M):
			keys.add(f"{region}|{m.group(1).decode('utf-8', 'replace')}")
	return keys

def lua_string(s):
	return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

def update(cfg, force=False):
	"""Downloads new prices into the addon's Data.lua. Returns the number of houses written (0: nothing new)."""
	addon_dir = os.path.join(cfg["wow_path"], "Interface", "AddOns", ADDON)
	if not os.path.isdir(addon_dir):
		return 0
	base = (cfg.get("prices_url") or DEFAULT_URL).rstrip("/")
	realms = get_json(f"{base}/data/realms.json?t={int(time.time())}")
	keys = wanted_houses(cfg)
	houses = {auctionator_key(r["meta"]): r for r in realms.get("realms", []) if r.get("meta")}
	pick = {k: houses[k] for k in sorted(keys) if k in houses}
	if not pick:
		return 0
	state = export.load_json(STATE_FILE, {})
	if not force and all(state.get(k) == r["lastScan"] for k, r in pick.items()):
		return 0
	out = ["-- Written by the sync program on your PC (tools/prices.py) from " + base + ": the latest prices of your",
		"-- auction houses. Do not edit; it is replaced every few minutes.", "AuctionhousePricesData = {"]
	for key, r in pick.items():
		idx = get_json(f"{base}/data/{r['slug']}/index.json?t={r['lastScan']}")
		col = {c: i for i, c in enumerate(idx["cols"])}
		parts = []
		for row in idx["rows"]:
			# listed in the newest snapshot, with a real price (joke listings left out)
			if row[col["inScan"]] and row[col["cur"]] and not row[col["troll"]]:
				parts.append(f"{row[col['id']]}:{row[col['cur']]}:{row[col['av']] or 0}")
		out.append(f"\t[{lua_string(key)}] = {{ t = {int(r['lastScan'])}, name = {lua_string(r['name'])}, p = {lua_string(','.join(parts))} }},")
		state[key] = r["lastScan"]
		print(f"prices: {r['name']}: {len(parts)} items from the snapshot of {time.strftime('%Y-%m-%d %H:%M', time.localtime(r['lastScan']))}")
	out.append("}")
	path = os.path.join(addon_dir, "Data.lua")
	with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
		f.write("\n".join(out) + "\n")
	os.replace(path + ".tmp", path)
	export.save_json(STATE_FILE, state)
	missing = sorted(k for k in keys if k not in houses)
	if missing:
		print(f"prices: the site has no auction house for {', '.join(k.replace('|', ' ') for k in missing)}")
	return len(pick)

if __name__ == "__main__":
	cfg = export.load_config()
	import sync
	sync.install_addons(cfg)
	n = update(cfg, force=True)
	print(f"{n} auction houses written; /reload in WoW to load them into Auctionator" if n else "no auction houses to write")
