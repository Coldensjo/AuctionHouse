"""What each crafted item takes to make, for the "Crafted For" and "Profit" columns on Top Sellers.

Run by hand to rebuild recipes.json (committed, like crafted.json):

	python tools/recipes.py [items.json]

items.json is the site's data/items.json (by default the live site's); its "crafted" lists give the items. For each,
Wowhead's item XML ("created by") gives the crafting spells with their reagents and how many one craft makes, and
each reagent's XML whether a vendor sells it and for how much. Cached in tools/cache/xml/.

recipes.json: {"recipes": {itemID: [[made per craft, [[reagentID, count], ...]], ...]},
               "vendor": {reagentID: lowest vendor price in copper}}
"""
import json, os, re, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import crafted, wowhead

OUT = os.path.join(HERE, "recipes.json")
LIVE_ITEMS = "https://ah.patella.dev/data/items.json"
SPELL = re.compile(r'<spell id="(\d+)"[^>]*?minCount="(\d+)" maxCount="(\d+)"\s*>(.*?)</spell>', re.S)
REAGENT = re.compile(r'<reagent id="(\d+)"[^>]*?count="(\d+)"')

def crafted_ids(path):
	if path:
		with open(path, encoding="utf-8") as f:
			data = json.load(f)
	else:
		req = urllib.request.Request(LIVE_ITEMS, headers={"User-Agent": wowhead.UA})
		with urllib.request.urlopen(req, timeout=60) as r:
			data = json.load(r)
	ids = {int(i) for v in (data.get("crafted") or {}).values() for i in v} | {int(i) for i in crafted.load()}
	return sorted(ids)

def cached(kind, key, url):
	path = os.path.join(wowhead.CACHE, kind, key)
	if os.path.exists(path):
		with open(path, encoding="utf-8") as f:
			return f.read()
	try:
		text = wowhead.fetch(url, tries=3) or ""
	except Exception as e: # Wowhead blocking for a while: left for the next run (the cache keeps what is done)
		print(f"  {url}: {e}", file=sys.stderr)
		return None
	os.makedirs(os.path.dirname(path), exist_ok=True)
	with open(path, "w", encoding="utf-8") as f:
		f.write(text)
	return text

def recipes_of(item_id):
	"""[[made per craft, [[reagent, count], ...]], ...] from the item's "created by" spells."""
	xml = cached("xml", f"{item_id}.xml", f"https://www.wowhead.com/forever/item={item_id}&xml")
	if xml is None:
		return None
	m = re.search(r"<createdBy>(.*?)</createdBy>", xml, re.S)
	out = []
	for _, lo, hi, body in SPELL.findall(m.group(1) if m else ""):
		reagents = [[int(r), int(n)] for r, n in REAGENT.findall(body)]
		if reagents:
			made = (int(lo) + int(hi)) / 2 or 1
			out.append([made, reagents])
	return out

VENDOR_SOURCE = 5 # Wowhead's "source" code for "sold by a vendor"
# Only items vendors are the source of count (threads, dyes, vials, flux, spices): herbs, leather, potions and the like
# that a few vendors also sell are limited stock or special vendors (Black Lotus for 40s), so the auction house prices them.
VENDOR_ONLY = {5, 16} # 16: contained in another item (a bag of them)

def vendor_price(item_id):
	"""What a vendor charges for the item (copper; Wowhead's buy price when only vendors sell it), None when not,
	False when Wowhead could not be read."""
	xml = cached("xml", f"{item_id}.xml", f"https://www.wowhead.com/forever/item={item_id}&xml")
	if xml is None:
		return False
	j = re.search(r"<json><!\[CDATA\[(.*?)\]\]></json>", xml, re.S)
	eq = re.search(r"<jsonEquip><!\[CDATA\[(.*?)\]\]></jsonEquip>", xml, re.S)
	try:
		source = json.loads("{" + j.group(1) + "}").get("source") or [] if j else []
		buy = json.loads("{" + eq.group(1) + "}").get("buyprice") if eq else None
	except ValueError:
		return None
	return buy if VENDOR_SOURCE in source and set(source) <= VENDOR_ONLY and isinstance(buy, int) and buy > 0 else None

def main():
	ids = crafted_ids(sys.argv[1] if len(sys.argv) > 1 else None)
	print(f"{len(ids)} crafted items: reading their recipes from Wowhead (cached)...")
	wowhead._rate["delay"] = max(wowhead._rate["delay"], 1.0)
	recipes, missing = {}, 0
	for n, i in enumerate(ids, 1):
		r = recipes_of(i)
		missing += r is None
		if r:
			recipes[str(i)] = r
		if n % 100 == 0:
			print(f"  {n}/{len(ids)}")
	reagents = sorted({r for rs in recipes.values() for _, regs in rs for r, _ in regs})
	print(f"{len(reagents)} reagents: checking which vendors sell them...")
	vendor = {}
	for n, r in enumerate(reagents, 1):
		p = vendor_price(r)
		missing += p is False
		if p:
			vendor[str(r)] = p
		if n % 50 == 0:
			print(f"  {n}/{len(reagents)}")
	with open(OUT, "w", encoding="utf-8") as f:
		json.dump({"recipes": recipes, "vendor": vendor}, f, separators=(",", ":"))
	print(f"{len(recipes)} recipes and {len(vendor)} vendor reagents written to {OUT}")
	if missing:
		print(f"{missing} Wowhead pages could not be read: run it again to fill them in")

if __name__ == "__main__":
	main()
