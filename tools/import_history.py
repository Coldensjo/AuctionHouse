"""Copies one realm's history from another archive into a realm of this one, for the days before it starts.

For the server's Blizzard site: Blizzard's API has no past data, so a house starts empty. Your own addon scans of the
same auction house fill in the days before it (daily history, kept scans and estimated sales). Those days are
marked as yours ("own_until" in daily.json), so "history_days" does not trim them.

	AH_STATE=<state> python3 tools/import_history.py <source archive realm folder> "<realm name>"
e.g. on the server, with your PC's state/archive/pvp copied to /tmp/pvp:
	AH_STATE=/var/lib/auctionhouse-blizzard/state python3 tools/import_history.py /tmp/pvp "PvP Horde (Blizzard)"
"""
import glob, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import export

def main():
	src, name = sys.argv[1], sys.argv[2]
	r = export.Realm(name)
	if not r.items:
		sys.exit(f"{name} has no data yet: let it take its first snapshot first")
	start = min(int(d) for e in r.items.values() for d in e["d"]) # first day of the realm's own data
	daily = export.load_json(os.path.join(src, "daily.json"), {})
	days = items = 0
	for item_id, e in (daily.get("items") or {}).items():
		old = {d: v for d, v in e["d"].items() if int(d) < start}
		if not old:
			continue
		# an item the house has not listed yet: its latest price is the last imported day's (the source's own
		# latest listing can be newer than `start`, and that day is not imported)
		last = max(old, key=int)
		dst = r.items.setdefault(item_id, {"m": old[last][0], "md": int(last), "d": {}})
		for d, v in old.items():
			if d not in dst["d"]:
				dst["d"][d] = v
				days += 1
		items += 1
	scans = 0
	for path in glob.glob(os.path.join(src, "scans", "*.json")):
		day = int(os.path.basename(path)[:-5])
		if day < start:
			store = r.scans.setdefault(day, {})
			for t, s in export.load_json(path, {}).items():
				if t not in store:
					store[t] = s
					scans += 1
			r.dirty_days.add(day)
	S, T = r.store.sales, export.load_json(os.path.join(src, "sales.json"), {})
	for k in ("days", "cover"):
		for d, v in (T.get(k) or {}).items():
			if int(d) < start:
				S[k].setdefault(d, v)
	for k, v in (T.get("pairs") or {}).items():
		if export.scan_day(v[2]) < start:
			S["pairs"].setdefault(k, v)
	r.store.dirty = True
	r.daily["own_until"] = max(r.daily.get("own_until", 0), start)
	r.fold_scans()
	r.save(10 ** 6) # keep_days: the next export applies scan_history_days
	r.store.save()
	print(f"{name}: {days} item days of {items} items and {scans} scans from before day {start}")

if __name__ == "__main__":
	main()
