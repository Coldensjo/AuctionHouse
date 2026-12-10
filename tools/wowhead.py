"""Item metadata (name, quality, icon, class, levels, vendor prices, tooltip) and icons from Wowhead.

Results are kept in data/items.json (committed) so each item is only fetched once.
Raw XML responses are cached in tools/cache/xml/ (not committed).
"""
import html, json, os, re, sys, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) auctionhouse-exporter"
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
RETRY_MISSING_DAYS = 3 # items Wowhead did not know are asked for again after this many days

_rate_lock = threading.Lock()
_rate = {"delay": 0.35, "next": 0.0}

def fetch(url, binary=False, tries=8, polite=True):
	for i in range(tries):
		if polite:
			with _rate_lock:
				wait = _rate["next"] - time.time()
				if wait > 0:
					time.sleep(wait)
				_rate["next"] = time.time() + _rate["delay"]
		try:
			req = urllib.request.Request(url, headers={"User-Agent": UA})
			with urllib.request.urlopen(req, timeout=30) as r:
				data = r.read()
				return data if binary else data.decode("utf-8", "replace")
		except urllib.error.HTTPError as e:
			if e.code == 404:
				return None
			if i == tries - 1:
				raise
			if e.code in (403, 429):
				with _rate_lock:
					_rate["delay"] = min(_rate["delay"] * 1.5, 5)
					print(f"  wowhead rate limit, pausing 60s (now 1 request per {_rate['delay']:.2f}s)", file=sys.stderr)
					time.sleep(60)
			else:
				time.sleep(3 * (i + 1))
		except Exception:
			if i == tries - 1:
				raise
			time.sleep(3 * (i + 1))

def _tag(xml, name):
	m = re.search(r"<%s\b([^>]*)>(.*?)</%s>" % (name, name), xml, re.S)
	if not m:
		return None, None
	attrs, body = m.group(1), m.group(2)
	body = re.sub(r"^<!\[CDATA\[(.*)\]\]>$", r"\1", body.strip(), flags=re.S)
	idm = re.search(r'id="(-?\d+)"', attrs)
	return (int(idm.group(1)) if idm else None), html.unescape(body) if "CDATA" not in m.group(2) else body

def _json_fragment(xml, name):
	_, body = _tag(xml, name)
	if not body:
		return {}
	try:
		return json.loads("{" + body + "}")
	except ValueError:
		return {}

# Wowhead tooltips link to its own pages and carry scripts hooks; keep only the markup.
def clean_tooltip(t):
	t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
	t = re.sub(r"<script.*?</script>", "", t, flags=re.S | re.I)
	t = re.sub(r"<a\b[^>]*>", "<span class=\"lnk\">", t, flags=re.I)
	t = re.sub(r"</a>", "</span>", t, flags=re.I)
	t = re.sub(r"\s(?:on\w+|href|target|id|rel)\s*=\s*(\"[^\"]*\"|'[^']*'|\S+)", "", t, flags=re.I)
	return t

def parse_xml(xml):
	if not xml or "<error>" in xml or "<item " not in xml:
		return None
	_, name = _tag(xml, "name")
	quality, _ = _tag(xml, "quality")
	cls, cls_name = _tag(xml, "class")
	sub, sub_name = _tag(xml, "subclass")
	slot, slot_name = _tag(xml, "inventorySlot")
	_, icon = _tag(xml, "icon")
	_, level = _tag(xml, "level")
	_, tooltip = _tag(xml, "htmlTooltip")
	j = _json_fragment(xml, "json")
	eq = _json_fragment(xml, "jsonEquip")
	return {
		"name": name,
		"q": quality or 0,
		"icon": (icon or "inv_misc_questionmark").strip().lower(),
		"c": cls if cls is not None else -1,
		"cn": cls_name or "",
		"s": sub if sub is not None else -1,
		"sn": sub_name or "",
		"slot": slot or 0,
		"slotn": slot_name or "",
		"ilvl": int(level or j.get("level") or 0),
		"req": int(j.get("reqlevel") or 0),
		"sell": int(eq.get("sellprice") or 0),
		"buy": int(eq.get("buyprice") or 0),
		"tt": clean_tooltip(tooltip or ""),
	}

# Item classes and subclasses as the Classic auction house shows them.
CLASSES = {0: "Consumable", 1: "Container", 2: "Weapon", 3: "Gem", 4: "Armor", 5: "Reagent", 6: "Projectile",
	7: "Trade Goods", 9: "Recipe", 11: "Quiver", 12: "Quest", 13: "Key", 15: "Miscellaneous", -1: "Unknown"}
SUBCLASSES = {
	0: {-3: "Weapon Enhancements", 14: "Devices", 0: "Consumable", 1: "Potion", 2: "Elixir", 3: "Flask", 4: "Scroll", 5: "Food & Drink", 6: "Item Enhancement", 7: "Bandage", 8: "Other"},
	1: {0: "Bag", 1: "Soul Bag", 2: "Herb Bag", 3: "Enchanting Bag", 4: "Engineering Bag", 5: "Gem Bag", 6: "Mining Bag", 7: "Leatherworking Bag", 11: "Reagent Bag"},
	2: {0: "One-Handed Axes", 1: "Two-Handed Axes", 2: "Bows", 3: "Guns", 4: "One-Handed Maces", 5: "Two-Handed Maces", 6: "Polearms",
		7: "One-Handed Swords", 8: "Two-Handed Swords", 10: "Staves", 13: "Fist Weapons", 14: "Miscellaneous", 15: "Daggers", 16: "Thrown",
		17: "Spears", 18: "Crossbows", 19: "Wands", 20: "Fishing Poles"},
	4: {-2: "Rings", -3: "Necks", -4: "Trinkets", -5: "Held In Off-hand", -6: "Cloaks", -7: "Tabards", -8: "Shirts",
		0: "Miscellaneous", 1: "Cloth", 2: "Leather", 3: "Mail", 4: "Plate", 5: "Bucklers", 6: "Shields", 7: "Librams", 8: "Idols", 9: "Totems", 11: "Relics"},
	6: {2: "Arrow", 3: "Bullet"},
	7: {0: "Trade Goods", 1: "Parts", 2: "Explosives", 3: "Devices", 4: "Jewelcrafting", 5: "Cloth", 6: "Leather", 7: "Metal & Stone",
		8: "Meat", 9: "Herb", 10: "Elemental", 11: "Other", 12: "Enchanting", 13: "Materials"},
	9: {0: "Book", 1: "Leatherworking", 2: "Tailoring", 3: "Engineering", 4: "Blacksmithing", 5: "Cooking", 6: "Alchemy", 7: "First Aid",
		8: "Enchanting", 9: "Fishing", 10: "Jewelcrafting"},
	11: {2: "Quiver", 3: "Ammo Pouch"},
	12: {0: "Quest"},
	13: {0: "Key"},
	15: {0: "Junk", 1: "Reagent", 2: "Pet", 3: "Holiday", 4: "Other", 5: "Mount"},
}
SLOTS = {1: "Head", 2: "Neck", 3: "Shoulder", 4: "Shirt", 5: "Chest", 6: "Waist", 7: "Legs", 8: "Feet", 9: "Wrist", 10: "Hands",
	11: "Finger", 12: "Trinket", 13: "One-Hand", 14: "Off Hand", 15: "Ranged", 16: "Back", 17: "Two-Hand", 18: "Bag", 19: "Tabard",
	20: "Chest", 21: "Main Hand", 22: "Off Hand", 23: "Held In Off-hand", 24: "Projectile", 25: "Thrown", 26: "Ranged", 28: "Relic"}
SLOT_IDS = {}
for _k, _v in SLOTS.items():
	SLOT_IDS.setdefault(_v, _k)

def set_class(meta, c, s, slot=None):
	meta["c"], meta["s"] = c, s
	meta["cn"] = CLASSES.get(c, meta.get("cn") or "Unknown")
	meta["sn"] = SUBCLASSES.get(c, {}).get(s) or meta.get("sn") or meta["cn"]
	if slot:
		meta["slot"], meta["slotn"] = slot, SLOTS.get(slot, meta.get("slotn", ""))

def parse_tooltip_json(text):
	"""Metadata from the nether.wowhead.com tooltip API (class/subclass only for gear; the rest comes from list pages)."""
	try:
		j = json.loads(text)
	except ValueError:
		return None
	if not j or not j.get("name"):
		return None
	tt = j.get("tooltip") or ""
	# A recipe's tooltip ends with the tooltip of the item it makes (its slot, armor type and class marker).
	# The item's own part ends with its sell price, so class and slot are read from that part only.
	sell_end = re.search(r'whtt-sellprice">.*?</div>', tt, re.S)
	own = tt[:sell_end.end()] if sell_end else tt
	num = lambda pat: int(m.group(1)) if (m := re.search(pat, own)) else 0
	sell_html = re.search(r'whtt-sellprice">(.*?)</div>', tt, re.S)
	sell = 0
	if sell_html:
		for unit, mult in (("gold", 10000), ("silver", 100), ("copper", 1)):
			m = re.search(r'money%s">(\d+)' % unit, sell_html.group(1))
			sell += int(m.group(1)) * mult if m else 0
	slot_m = re.search(r'<table width="100%"><tr><td>([^<]+)</td>', own)
	slotn = slot_m.group(1).strip() if slot_m else ""
	meta = {
		"name": j["name"], "q": int(j.get("quality") or 0), "icon": (j.get("icon") or "inv_misc_questionmark").lower(),
		"c": -1, "cn": "Unknown", "s": -1, "sn": "Unknown", "slot": SLOT_IDS.get(slotn, 0), "slotn": slotn,
		"ilvl": num(r"<!--ilvl-->(\d+)"), "req": num(r"<!--rlvl-->(\d+)"), "sell": sell, "buy": 0,
		"tt": clean_tooltip(tt),
		"tv": TOOLTIP_PARSE_VERSION,
	}
	sc = re.search(r"<!--scstart(\d+):(\d+)-->", own)
	if sc:
		set_class(meta, int(sc.group(1)), int(sc.group(2)))
	prof = re.search(r'Requires <a href="/forever/skill=\d+/([a-z-]+)', own)
	if prof and "Teaches you" in own: # a recipe: its profession is the subclass (other skills: Book)
		set_class(meta, 9, RECIPE_SUBCLASSES.get(prof.group(1), 0))
		meta["slot"], meta["slotn"] = 0, ""
	return meta

# Recipe subclass by the profession skill a recipe's tooltip links to.
RECIPE_SUBCLASSES = {"leatherworking": 1, "tailoring": 2, "engineering": 3, "blacksmithing": 4, "cooking": 5, "alchemy": 6,
	"first-aid": 7, "enchanting": 8, "fishing": 9, "jewelcrafting": 10}
# Raise when parse_tooltip_json changes: items parsed by an older version are parsed again from the cached tooltip.
TOOLTIP_PARSE_VERSION = 2

def reparse_tooltips(items):
	"""Parses again, from the cached tooltips, items an older parse_tooltip_json read (only those the
	list pages have not classified). Returns the number updated."""
	n = 0
	for i, meta in items.items():
		if not meta or meta.get("missing") or meta.get("classed") or meta.get("tv", 1) >= TOOLTIP_PARSE_VERSION:
			continue
		path = os.path.join(CACHE, "tt", i)
		if not os.path.exists(path):
			continue
		with open(path, encoding="utf-8") as f:
			new = parse_tooltip_json(f.read())
		if new:
			items[i] = new
			n += 1
	return n

# Stats read from tooltips, for the stat filters on Browse. Keys are what the site's STATS table names.
_PRIMARY = {"Strength": "str", "Agility": "agi", "Stamina": "sta", "Intellect": "int", "Spirit": "spi"}
_SCHOOLS = {"Fire": "fire", "Frost": "frost", "Shadow": "shadow", "Nature": "nature", "Arcane": "arcane", "Holy": "holy"}
_EQUIP = [ # (pattern on the text of an Equip: line, stat keys it adds to)
	(r"^Increases damage and healing done by magical spells and effects by up to (\d+)", ["sd", "heal", *("sd" + s for s in _SCHOOLS.values())]),
	(r"^Increases damage done by magical spells and effects by up to (\d+)", ["sd", *("sd" + s for s in _SCHOOLS.values())]),
	(r"^Increases healing done (?:by magical spells and effects )?by up to (\d+)", ["heal"]),
	*((r"^Increases damage done by %s spells and effects by up to (\d+)" % n, ["sd" + k]) for n, k in _SCHOOLS.items()),
	(r"^\+(\d+) Attack Power\.?$", ["ap"]),
	(r"^\+(\d+) ranged Attack Power\.?$", ["rap"]),
	(r"^Improves your chance to hit by ([\d.]+)%", ["hit"]),
	(r"^Improves your chance to get a critical strike by ([\d.]+)%", ["crit"]),
	(r"^Improves your chance to get a critical strike with spells by ([\d.]+)%", ["scrit"]),
	(r"^Improves your chance to hit with spells by ([\d.]+)%", ["shit"]),
	(r"^Increased Defense \+(\d+)", ["def"]),
	(r"^Increases your chance to dodge an attack by ([\d.]+)%", ["dodge"]),
	(r"^Increases your chance to parry an attack by ([\d.]+)%", ["parry"]),
	(r"^Increases your chance to block attacks with a shield by ([\d.]+)%", ["block"]),
	(r"^Increases the block value of your shield by (\d+)", ["bv"]),
	(r"^Restores (\d+) mana per 5 sec", ["mp5"]),
]

def tooltip_stats(tt):
	"""{stat: value} for an item's tooltip; {"re": 1} marks a random enchantment (stats vary per listing)."""
	own = re.split(r'whtt-sellprice|\(\d\) Set:', tt)[0] # the item's own part, without set bonuses
	text = re.sub(r"<br\s*/?>|</?(?:table|tr|td|th|div)\b[^>]*>", "\n", own, flags=re.I)
	text = html.unescape(re.sub(r"<[^>]+>", "", text))
	st = {}
	def add(k, v):
		v = round(st.get(k, 0) + v, 2)
		st[k] = int(v) if v == int(v) else v
	for line in (l.strip() for l in text.split("\n")):
		if not line:
			continue
		if line == "<Random enchantment>":
			st["re"] = 1
		elif m := re.fullmatch(r"([+-]\d+) (Strength|Agility|Stamina|Intellect|Spirit)", line):
			add(_PRIMARY[m.group(2)], int(m.group(1)))
		elif m := re.fullmatch(r"\+?(\d+) Armor", line):
			add("armor", int(m.group(1)))
		elif m := re.fullmatch(r"(\d+) Block", line):
			add("bv", int(m.group(1)))
		elif m := re.fullmatch(r"\+(\d+) (\w+) Resistance", line):
			if m.group(2) in _SCHOOLS:
				add("res" + _SCHOOLS[m.group(2)], int(m.group(1)))
		elif m := re.fullmatch(r"\+(\d+) All Resistances", line):
			for k in ("fire", "frost", "shadow", "nature", "arcane"):
				add("res" + k, int(m.group(1)))
		elif m := re.fullmatch(r"\(([\d.]+) damage per second\)", line):
			add("dps", float(m.group(1)))
		elif m := re.fullmatch(r"Speed ([\d.]+)", line):
			add("speed", float(m.group(1)))
		elif line.startswith("Equip: "):
			eq = line[7:].strip()
			for pat, keys in _EQUIP:
				if m := re.search(pat, eq, re.I):
					for k in keys:
						add(k, float(m.group(1)))
					break
	return st

def _cached(kind, item_id, url):
	path = os.path.join(CACHE, kind, f"{item_id}")
	if os.path.exists(path):
		with open(path, encoding="utf-8") as f:
			return f.read()
	text = fetch(url, polite=kind != "tt")
	if text is None:
		text = ""
	os.makedirs(os.path.dirname(path), exist_ok=True)
	with open(path, "w", encoding="utf-8") as f:
		f.write(text)
	return text

def item_meta(item_id):
	xml_path = os.path.join(CACHE, "xml", f"{item_id}.xml")
	if os.path.exists(xml_path):
		with open(xml_path, encoding="utf-8") as f:
			meta = parse_xml(f.read())
		if meta:
			set_class(meta, meta["c"], meta["s"], meta["slot"])
			meta["classed"] = True
			return meta
	return parse_tooltip_json(_cached("tt", item_id, f"https://nether.wowhead.com/forever/tooltip/item/{item_id}"))

def update_items(items, ids, workers=8):
	"""Fills `items` ({id: meta}) for every id not known yet. Returns the number fetched."""
	now = int(time.time())
	todo = []
	for i in ids:
		meta = items.get(str(i))
		if meta is None or (meta.get("missing") and now - meta.get("checked", 0) > RETRY_MISSING_DAYS * 86400):
			todo.append(str(i))
	if not todo:
		return 0
	print(f"fetching metadata for {len(todo)} items from Wowhead (one time, cached)...")
	done = [0]
	lock = threading.Lock()

	def one(i):
		if items.get(i, {}).get("missing"):
			p = os.path.join(CACHE, "tt", i)
			if os.path.exists(p):
				os.remove(p)
		meta = item_meta(i)
		with lock:
			items[i] = meta or {"missing": True, "checked": now}
			done[0] += 1
			if done[0] % 250 == 0 or done[0] == len(todo):
				print(f"  {done[0]}/{len(todo)}")

	with ThreadPoolExecutor(workers) as ex:
		list(ex.map(one, todo))
	return len(todo)

def _listview_rows(page, start=r"var listviewitems\s*=\s*\["):
	"""Rows of a Wowhead listview array that `start` leads up to, by default `var listviewitems = [...]`
	(a JS literal: mostly JSON plus a few bare keys)."""
	m = re.search(start, page, re.S)
	if not m:
		return []
	i = j = m.end() - 1
	depth, instr, esc = 0, False, False
	while j < len(page):
		c = page[j]
		if instr:
			if esc: esc = False
			elif c == "\\": esc = True
			elif c == '"': instr = False
		elif c == '"': instr = True
		elif c == "[": depth += 1
		elif c == "]":
			depth -= 1
			if depth == 0:
				break
		j += 1
	text = re.sub(r'([{,])\s*([A-Za-z_]\w*)\s*:', r'\1"\2":', page[i:j + 1])
	try:
		return json.loads(text)
	except ValueError as e:
		print(f"  could not read a Wowhead list page ({e})", file=sys.stderr)
		return []

def update_classes(items):
	"""Class, subclass and slot for items the tooltip API could not classify, from Wowhead's item list
	pages (one request covers up to 1000 item IDs). Returns the number of items classified."""
	need = sorted(int(i) for i, m in items.items() if m and not m.get("missing") and not m.get("classed"))
	if not need:
		return 0
	print(f"classifying {len(need)} items from Wowhead item lists...")

	def rows_for(lo, hi):
		page = fetch(f"https://www.wowhead.com/forever/items?filter=151:151;2:4;{lo}:{hi}", tries=2)
		rows = _listview_rows(page or "")
		if len(rows) >= 1000 and hi > lo: # Wowhead shows at most 1000 rows: split the range
			mid = (lo + hi) // 2
			return rows_for(lo, mid) + rows_for(mid + 1, hi)
		return rows

	got = 0
	while need:
		lo = need[0]
		hi = lo + 999
		chunk = [i for i in need if i <= hi]
		need = need[len(chunk):]
		try:
			rows = {r.get("id"): r for r in rows_for(lo, hi)}
		except Exception as e:
			print(f"  Wowhead list pages unavailable ({e}); will retry on the next export", file=sys.stderr)
			return got
		if not rows:
			continue # page did not parse; try again next time
		for i in chunk:
			r = rows.get(i)
			m = items[str(i)]
			if r:
				set_class(m, int(r.get("classs", -1)), int(r.get("subclass", -1)), int(r.get("slot") or 0) or None)
				if not m.get("req") and r.get("reqlevel"):
					m["req"] = int(r["reqlevel"])
				got += 1
			m["classed"] = True # not listed at all: keep what the tooltip gave
	return got

VENDOR_RECHECK_DAYS = 30 # vendor lists rarely change; ask again after this long

def update_vendors(items, vendors, zones):
	"""Fills `vendors` ({id: {"checked": t, "sold": [...]}}) with the NPCs that sell each recipe (item class 9),
	read from the "Sold by" tab of the recipe's Wowhead page. Returns the number of pages fetched."""
	now = int(time.time())
	todo = sorted((i for i, m in items.items() if m and m.get("c") == 9
		and now - vendors.get(i, {}).get("checked", 0) > VENDOR_RECHECK_DAYS * 86400), key=int)
	if not todo:
		return 0
	print(f"checking vendors for {len(todo)} recipes on Wowhead...")
	_rate["delay"] = max(_rate["delay"], 1.5) # full item pages: Wowhead blocks faster requests
	done = 0
	for i in todo:
		try:
			page = fetch(f"https://www.wowhead.com/forever/item={i}", tries=3)
		except Exception as e:
			print(f"  Wowhead unavailable ({e}); will continue on the next export", file=sys.stderr)
			break
		sold = []
		for npc in _listview_rows(page or "", r"id: 'sold-by'.*?data:\s*\[") if page else []:
			cost = (npc.get("cost") or [None])[0] # [[copper, ...]]
			if isinstance(cost, list):
				cost = cost[0] if cost else None
			copper = cost if isinstance(cost, int) else None
			react = npc.get("react") or [None, None]
			sold.append({
				"npc": npc.get("id"),
				"name": npc.get("name") or npc.get("displayName") or "",
				"tag": npc.get("tag") or "",
				"zone": next((zones[str(z)] for z in npc.get("location") or [] if str(z) in zones), ""),
				"a": react[0] == 1, # Alliance can buy (friendly)
				"h": len(react) > 1 and react[1] == 1, # Horde can buy
				"stock": npc.get("stock", -1), # -1 = unlimited
				"cost": copper,
			})
		vendors[i] = {"checked": now, "sold": sold}
		done += 1
		if done % 50 == 0:
			print(f"  {done}/{len(todo)}")
	return done

def update_icons(items, icon_dir):
	"""Downloads every icon the items use into icon_dir (56x56 jpg). Returns the number downloaded."""
	os.makedirs(icon_dir, exist_ok=True)
	wanted = {m["icon"] for m in items.values() if m and m.get("icon")} | {"inv_misc_questionmark", "inv_misc_coin_01"}
	todo = [n for n in sorted(wanted) if re.fullmatch(r"[a-z0-9_\-]+", n) and not os.path.exists(os.path.join(icon_dir, n + ".jpg"))]
	if not todo:
		return 0
	print(f"downloading {len(todo)} icons...")

	def one(n):
		data = fetch(f"https://wow.zamimg.com/images/wow/icons/large/{n}.jpg", binary=True, polite=False)
		if data:
			with open(os.path.join(icon_dir, n + ".jpg"), "wb") as f:
				f.write(data)

	with ThreadPoolExecutor(8) as ex:
		list(ex.map(one, todo))
	return len(todo)

def suffix_names(examples, names):
	"""Fills names {bonusID: "of the Eagle"} for random-enchant bonus IDs, from Wowhead's tooltip of one item with that
	bonus (examples {bonusID: itemID}): the tooltip's name minus the item's own name. Returns True when names changed."""
	changed = False
	for bonus, item_id in sorted(examples.items()):
		if str(bonus) in names:
			continue
		try:
			text = _cached("sfx", f"{item_id}-{bonus}", f"https://nether.wowhead.com/forever/tooltip/item/{item_id}?bonus={bonus}")
			d = json.loads(text) if text else {}
		except Exception as e:
			print(f"  suffix {bonus}: {e}", file=sys.stderr)
			continue
		full = re.search(r"<b[^>]*>(.*?)</b>", d.get("tooltip") or "", re.S)
		full = html.unescape(re.sub(r"<[^>]+>", "", full.group(1))).strip() if full else ""
		base = (d.get("name") or "").strip()
		if full and base and full.startswith(base) and full != base:
			names[str(bonus)] = full[len(base):].strip()
			changed = True
	return changed

STAT_SHORT = {"Strength": "Str", "Agility": "Agi", "Stamina": "Sta", "Intellect": "Int", "Spirit": "Spi", "Armor": "Armor",
	"Fire Resistance": "Fire Res", "Frost Resistance": "Frost Res", "Shadow Resistance": "Shadow Res",
	"Nature Resistance": "Nature Res", "Arcane Resistance": "Arcane Res", "Defense": "Def"}

def suffix_stats(item_id, bonus):
	"""What a random enchantment gives on this item, short ("+5 Int, +5 Spi, +12 Healing"), from Wowhead's tooltip."""
	try:
		text = _cached("sfx", f"{item_id}-{bonus}", f"https://nether.wowhead.com/forever/tooltip/item/{item_id}?bonus={bonus}")
		tt = (json.loads(text) if text else {}).get("tooltip") or ""
	except Exception:
		return ""
	t = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", tt)))
	out = [f"+{n} {STAT_SHORT[s]}" for n, s in re.findall(r"\+\s*(\d+) (" + "|".join(STAT_SHORT) + r")\b", t)]
	for pat, fmt in ((r"Increases healing done by up to (\d+)", "+{} Healing"),
			(r"damage and healing done by magical spells and effects by up to (\d+)", "+{} Spell Power"),
			(r"Increases damage done by (\w+) spells and effects by up to (\d+)", "+{1} {0} Dmg"),
			(r"\+\s*(\d+) Attack Power", "+{} AP"), (r"\+\s*(\d+) ranged Attack Power", "+{} RAP"),
			(r"Restores \+?\s*(\d+) mana per 5 sec", "+{} MP5"), (r"Restores \+?\s*(\d+) health per 5 sec", "+{} HP5"),
			(r"Increased Defense \+\s*(\d+)", "+{} Def"), (r"chance to dodge an attack by (\d+)%", "+{}% Dodge"),
			(r"chance to block attacks with a shield by (\d+)%", "+{}% Block")):
		for m in re.findall(pat, t):
			out.append(fmt.format(*(m if isinstance(m, tuple) else (m,))))
	return ", ".join(dict.fromkeys(out))
