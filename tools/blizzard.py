"""WoW: Forever auction houses from Blizzard's Game Data API.

Blizzard publishes a snapshot of every Forever auction house about once an hour. This reads them and turns
each new snapshot into a full scan in the same form as the AuctionhouseSync addon's, so export.py builds the
site from it the same way (see "source": "blizzard" in export.py). It runs on the web server, not in the game.

Forever has no realms: the auction houses sit under rulesets, in the "dynamic-forever-<region>" namespace.
Blizzard has not documented these endpoints (they changed during the season); what is used here:

	/data/wow/ruleset/{ruleset}/auctions/                   the houses (the trailing slash is required)
	/data/wow/ruleset/{ruleset}/auctions/{house}            {id, name, auctions?, commodities, ruleset}
	/data/wow/ruleset/{ruleset}/auctions/{house}/commodities {auctions: [...]}

Every ruleset lists the same houses with the same auctions, so one ruleset is asked. The API does not say which
house is which ruleset and faction: "houses" in the config maps them (the defaults are the community's mapping).
Auctions carry no seller names.

Credentials: a Battle.net API client (develop.battle.net), from the environment (BLIZZARD_CLIENT_ID and
BLIZZARD_CLIENT_SECRET) or from the file "credentials_file" in the config (two lines: id, then secret).

	python tools/blizzard.py --config <file> houses     list the houses and how many auctions each has
"""
import argparse, base64, email.utils, gzip, json, os, sys, time, urllib.error, urllib.parse, urllib.request

UA = "auctionhouse-exporter"
TOKEN_URL = "https://oauth.battle.net/token"
# Blizzard's time left on the modern auction house, as the addon stores it (sales.TIME_LEFT 11-14)
TIME_LEFT = {"SHORT": 11, "MEDIUM": 12, "LONG": 13, "VERY_LONG": 14}

DEFAULTS = {
	"regions": ["eu", "us"],
	"ruleset": 1, # any ruleset lists every house
	"credentials_file": "",
	# house id -> [ruleset, faction] (the same IDs in every region)
	"houses": {
		"110": ["PvP", "Alliance"], "113": ["PvP", "Horde"], "116": ["PvP", "Blackwater"],
		"111": ["PvE", "Alliance"], "114": ["PvE", "Horde"], "117": ["PvE", "Blackwater"],
		"112": ["Hardcore", "Alliance"], "115": ["Hardcore", "Horde"], "118": ["Hardcore", "Blackwater"],
		"119": ["RP", "Alliance"], "120": ["RP", "Horde"], "121": ["RP", "Blackwater"],
		"123": ["RP PvP", "Alliance"], "124": ["RP PvP", "Horde"], "125": ["RP PvP", "Blackwater"],
	},
	"realm_name": "{region} {ruleset} {faction}",
}
# the order of the site's region, ruleset and faction pickers
ORDER = {"region": ["EU", "US", "KR", "TW"], "ruleset": ["PvP", "PvE", "RP PvP", "RP", "Hardcore"], "faction": ["Alliance", "Horde", "Blackwater"]}

def settings(cfg):
	b = dict(DEFAULTS)
	b.update(cfg.get("blizzard") or {})
	if (cfg.get("blizzard") or {}).get("region") and "regions" not in (cfg.get("blizzard") or {}):
		b["regions"] = [b["region"]]
	return b

class Client:
	def __init__(self, b, region):
		self.region = region.lower()
		self.host = f"https://{self.region}.api.blizzard.com"
		self.namespace = f"dynamic-forever-{self.region}"
		self.client_id, self.secret = credentials(b)
		self.token, self.token_until = None, 0

	def auth(self):
		if self.token and time.time() < self.token_until - 300:
			return self.token
		basic = base64.b64encode(f"{self.client_id}:{self.secret}".encode()).decode()
		req = urllib.request.Request(TOKEN_URL, data=b"grant_type=client_credentials", headers={
			"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA})
		with urllib.request.urlopen(req, timeout=30) as r:
			tok = json.load(r)
		self.token, self.token_until = tok["access_token"], time.time() + int(tok.get("expires_in") or 3600)
		return self.token

	def get(self, path, since=None, tries=4):
		"""(data, Last-Modified time) for an API path or href; (None, since) when not modified since `since`."""
		url = path if path.startswith("http") else self.host + path
		parts = urllib.parse.urlsplit(url)
		q = dict(urllib.parse.parse_qsl(parts.query))
		q["namespace"] = self.namespace
		q.setdefault("locale", "en_GB" if self.region == "eu" else "en_US")
		url = urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(q)))
		for i in range(tries):
			headers = {"Authorization": f"Bearer {self.auth()}", "User-Agent": UA, "Accept-Encoding": "gzip"}
			if since:
				headers["If-Modified-Since"] = email.utils.formatdate(since, usegmt=True)
			try:
				with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as r:
					body = r.read()
					if r.headers.get("Content-Encoding") == "gzip":
						body = gzip.decompress(body)
					lm = r.headers.get("Last-Modified")
					return json.loads(body), int(email.utils.parsedate_to_datetime(lm).timestamp()) if lm else int(time.time())
			except urllib.error.HTTPError as e:
				if e.code == 304:
					return None, since
				if e.code == 401:
					self.token = None
				elif e.code == 404 or i == tries - 1:
					raise
				time.sleep(10 * (i + 1) if e.code == 429 else 3)
			except (urllib.error.URLError, TimeoutError, ConnectionError):
				if i == tries - 1:
					raise
				time.sleep(5 * (i + 1))

def credentials(b):
	cid, secret = os.environ.get("BLIZZARD_CLIENT_ID"), os.environ.get("BLIZZARD_CLIENT_SECRET")
	if not (cid and secret) and b.get("credentials_file"):
		with open(b["credentials_file"], encoding="utf-8") as f:
			lines = [l.strip() for l in f if l.strip()]
		cid, secret = (lines + ["", ""])[:2]
	if not (cid and secret):
		raise SystemExit("No Battle.net API client: set BLIZZARD_CLIENT_ID and BLIZZARD_CLIENT_SECRET, or \"credentials_file\" under \"blizzard\" in the config")
	return cid, secret

def house_paths(client, b):
	"""{house id: API path} of every house the ruleset lists."""
	base = f"/data/wow/ruleset/{b['ruleset']}/auctions/"
	index, _ = client.get(base)
	out = {}
	for h in index.get("auctions") or []:
		hid = h.get("id") or (h.get("key") or {}).get("id")
		href = (h.get("key") or {}).get("href")
		if hid:
			out[str(hid)] = href or f"{base}{hid}"
	return out

def auction_lists(client, path, since):
	"""(time, auctions, commodities) of one house, or None when it has not changed since `since`."""
	house, t = client.get(path, since)
	if house is None:
		return None
	auctions = house.get("auctions")
	if isinstance(auctions, dict): # a link rather than the list
		auctions = (client.get(auctions["href"])[0] or {}).get("auctions")
	commodities = house.get("commodities")
	if isinstance(commodities, dict):
		commodities = (client.get(commodities["href"])[0] or {}).get("auctions") if commodities.get("href") else commodities.get("auctions")
	elif commodities is None:
		try:
			commodities = (client.get(path.split("?")[0].rstrip("/") + "/commodities")[0] or {}).get("auctions")
		except urllib.error.HTTPError:
			commodities = None
	return t, auctions or [], commodities or []

def summarize(entries):
	"""[lowest unit price, quantity, auctions, median unit price] of [(unit price, count)]."""
	entries.sort()
	qty = sum(c for _, c in entries)
	median, seen = entries[0][0], 0
	for price, c in entries:
		seen += c
		if seen * 2 >= qty:
			median = price
			break
	return [entries[0][0], qty, len(entries), median]

def to_scan(auctions, commodities):
	"""The addon's scan form plus the random enchantments: ({itemID: [lowest unit price, quantity, auctions, median]},
	[[itemID, count, buyout, seller, timeLeft, bid, suffix, auction ID]], {"itemID:suffix": [lowest, quantity, auctions, median]}).
	A random-enchant item ("of the Eagle") carries its suffix as its one bonus ID; 0 for every other item. The auction ID
	lets sales.py follow each auction from one snapshot to the next."""
	rows = []
	for a in auctions:
		item = (a.get("item") or {}).get("id")
		count = int(a.get("quantity") or 1)
		bonus = (a.get("item") or {}).get("bonus_lists") or [0]
		if item:
			rows.append([int(item), count, int(a.get("buyout") or 0), "", TIME_LEFT.get(a.get("time_left"), 0), int(a.get("bid") or 0), int(bonus[0]), int(a.get("id") or 0)])
	for a in commodities:
		item = (a.get("item") or {}).get("id")
		count = int(a.get("quantity") or 1)
		if item:
			rows.append([int(item), count, int(a.get("unit_price") or 0) * count, "", TIME_LEFT.get(a.get("time_left"), 0), 0, 0, int(a.get("id") or 0)])
	by_item, by_suffix = {}, {}
	for item, count, buyout, _, _, _, bonus, _ in rows:
		if buyout > 0 and count > 0:
			unit = (-(-buyout // count), count)
			by_item.setdefault(item, []).append(unit)
			if bonus:
				by_suffix.setdefault(f"{item}:{bonus}", []).append(unit)
	items = {str(i): summarize(e) for i, e in by_item.items()}
	suffixes = {k: summarize(e) for k, e in by_suffix.items()}
	return items, rows, suffixes

def fetch(cfg, state_file):
	"""Yields (realm name, time, faction, items, auctions, {region, ruleset, faction}, suffixes) for every house snapshot newer
	than the last one read. state_file keeps each house's last snapshot time ("<region>:<house>")."""
	b = settings(cfg)
	seen = {}
	try:
		with open(state_file, encoding="utf-8") as f:
			seen = json.load(f)
	except (OSError, ValueError):
		pass
	def save():
		os.makedirs(os.path.dirname(state_file), exist_ok=True)
		with open(state_file + ".tmp", "w", encoding="utf-8") as f:
			json.dump(seen, f)
		os.replace(state_file + ".tmp", state_file)
	for region in b["regions"]:
		try:
			client = Client(b, region)
			paths = house_paths(client, b)
		except Exception as e:
			print(f"  {region.upper()}: {e}", file=sys.stderr)
			continue
		for hid, path in sorted(paths.items()):
			key = f"{region.lower()}:{hid}"
			ruleset, faction = (b["houses"].get(hid) or [f"House {hid}", ""])
			meta = {"region": region.upper(), "ruleset": ruleset, "faction": faction or hid}
			name = b["realm_name"].format(**meta).replace("  ", " ")
			try:
				got = auction_lists(client, path, seen.get(key))
			except Exception as e:
				print(f"  house {hid} ({name}): {e}", file=sys.stderr)
				continue
			if got is None:
				continue
			t, auctions, commodities = got
			if seen.get(key) and t <= seen[key]:
				continue
			if not auctions and not commodities:
				seen[key] = t
				save()
				continue
			items, rows, suffixes = to_scan(auctions, commodities)
			print(f"  {name}: {len(rows)} auctions of {len(items)} items, snapshot {time.strftime('%Y-%m-%d %H:%M', time.localtime(t))}")
			yield name, t, faction or hid, items, rows, meta, suffixes
			seen[key] = t
			save()

def main():
	ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	ap.add_argument("--config", required=True)
	ap.add_argument("command", choices=["houses"])
	args = ap.parse_args()
	with open(args.config, encoding="utf-8") as f:
		cfg = json.load(f)
	b = settings(cfg)
	for region in b["regions"]:
		client = Client(b, region)
		for hid, path in sorted(house_paths(client, b).items()):
			house, t = client.get(path)
			got = auction_lists(client, path, None)
			n = (len(got[1]), len(got[2])) if got else (0, 0)
			print(f"{region.upper()} {hid}: {house.get('name')!r} -> {b['houses'].get(hid)}, {n[0]} auctions, {n[1]} commodities, {time.strftime('%Y-%m-%d %H:%M', time.localtime(t))}")

if __name__ == "__main__":
	main()
