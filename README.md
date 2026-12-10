# Auction House

A World of Warcraft Classic styled website for your Auctionator scan data, hosted on your own web server
(or GitHub Pages).

## Uploading scans automatically

1. Run **`install-autostart.bat`** once. The sync program then runs hidden every time you log in to Windows.
   It also installs the **AuctionhouseSync** addon into WoW, so restart WoW or `/reload` once afterwards.
2. Open the auction house and click **Full Scan** (top right of the auction house window, or `/ahsync scan`).
   It reads every auction with its seller, and also updates Auctionator's prices. A full scan is allowed
   once every 15 minutes. When it finishes, the addon asks **Reload & Upload**. Click it, and the scan is on
   the website a minute or two later. (Auctionator's own Full Scan button works too.)
3. For sellers, click **Scan Sellers** next to Full Scan (or `/ahsync sellers`). The modern auction house leaves
   other players' names out of the full scan, but item searches have them, so this searches every item of the
   latest full scan one by one, most valuable first. The server limits searches, so it takes a while (roughly
   20 to 60 minutes for everything). It runs while the auction house is open, can be stopped and resumed,
   and offers **Reload & Upload** when it is done.

WoW only writes addon data to disk on `/reload`, logout or exit, so that is when a scan can be uploaded.
If you click **Later**, the scan is kept and uploaded on your next reload, logout or exit.

| Script | What it does |
| --- | --- |
| `install-autostart.bat` | Start the sync hidden at every Windows login (and now) |
| `uninstall-autostart.bat` | Stop it and remove it from startup |
| `sync.bat` | Run the sync in a window instead (close the window to stop) |
| `upload.bat` | Export and upload once |
| `preview.bat` | Export without uploading and open the site locally |

The sync log is `state/sync.log`. In game, `/ahsync` shows how many scans are stored, `/ahsync scan` runs a
full scan, `/ahsync sellers` starts, pauses or resumes the seller scan, `/ahsync popup` turns the reload
question on or off.

## What the site shows

- **Browse**: the Classic auction house browser. Category tree, name, level, rarity, price and crafting-profession
  filters, sortable columns. Which profession makes an item comes from `tools/crafted.json` (the 1.12 crafting spells,
  rebuilt with `python tools/crafted.py <mangos.sql>` from a VMaNGOS dump) plus what this server's recipe tooltips teach.
- **Item pages**: current price, auctions and median in the latest scan, every current auction with its seller,
  estimated sales (sold per day, sell-through, sale price), 3/7/14/30 day and all-time averages,
  lowest and highest ever, volatility, price history per scan and per day, best time of day and best weekday
  to buy and sell, every scan and every day in tables, disenchant breakdown (era table and your own results
  from DisenchantValue), vendor prices and vendors, and your own postings.
- **Market**: items, listings, auctions, market value, a price index and estimated sales per scan and per day, recent scans,
  a category breakdown, best sellers, the biggest risers and fallers, the most listed, valuable, expensive and volatile
  items, and items new to or gone from the market.
- **Top Sellers**: estimated sales per item, with the same category tree and filters as Browse (name, level, item level,
  rarity). Sortable by sold in 7 days, sales value, sold per day, sell-through and average sale price. Every item page
  also shows the top sellers in its category.
- **Disenchant**: items worth more disenchanted than their buyout, enchanting material prices, and value per item level.
- **Crates**: what it costs to fill each Waylaid Crate for Merchant's Favor (the crate plus its cheapest bundle, minus the
  silver paid at turn-in), ranked by net cost per Favor, with every bundle each crate accepts. Uses the 7 day average or the latest scan, filters by level and
  crate quality, and can leave the crate's price out for crates you already have.

Hover any item for its in-game tooltip with auction, average, disenchant and vendor prices. Press `/` to search.

## How it works

- Auctionator keeps one low/high price and quantity per item per day, for 21 days. The **AuctionhouseSync**
  addon (`addon/`) hooks Auctionator's scan processing and records every scan with its time and, per item,
  the lowest price, quantity, number of auctions and median price.
- A full scan also stores every auction (item, stack, buyout, bid, time left, seller). `tools/sales.py` compares
  each scan with the one before from the same auction house: an auction that is gone while it still had time
  left was most likely bought, unless its seller listed the item again (cancelled). The time left decides how
  likely, and a gone auction with a bid that may have expired went to the bidder. Auctions listed and bought
  between two scans are never seen, so the estimates are a lower bound and get better with more scans.
  Auction lists are kept for 3 days in `state/archive/<realm>/auctions/`; the estimates (`sales.json`) and
  what each seller listed (`sellers.json`) are kept.
- `tools/sync.py` watches WoW's saved variables and runs `tools/export.py` whenever they change.
- `tools/export.py` reads `WTF/Account/*/SavedVariables/` for every account and merges everything into
  `state/archive/<realm>/`. `daily.json` keeps every day forever. `scans/<day>.json` keeps per-scan detail for
  `scan_history_days`, and each day's scan average and count are kept in the daily history after that.
- Item names, tooltips, classes and icons come from Wowhead's `forever` database and are fetched once.
  They are stored in `state/items.json` and `state/icons/`. Which vendors sell each recipe comes from the
  recipe's Wowhead page. That is stored in `state/vendors.json` and rechecked every 30 days.
- The site is built into `site/` from `docs/` (plain HTML, CSS and JS, no build step) plus the data, split
  into small files so pages load fast. `site/` is published to the `gh-pages` branch of `publish_remote` as a
  single commit that is replaced on every upload, so frequent uploads do not grow the repository.
- `state/` is not in git. A copy is published with the site under `_state/` (the web server does not serve it),
  and a fresh clone restores it from there automatically on its first export.

## Blizzard API site (ah.patella.dev, on the web server)

ah.patella.dev is built on the server from Blizzard's own WoW: Forever auction house
snapshots: every EU and US house (Alliance, Horde and Blackwater per ruleset, picked on the site by region, ruleset and faction), about once an hour, without the game.
`tools/blizzard.py` reads the API and turns each snapshot into a full scan, and `tools/export.py` builds the site from
them when its config says `"source": "blizzard"`. The snapshots carry no seller names. Blizzard's API terms ask for no
more than 30 days of their data, so `history_days` is 30 there (daily history and sales too).

- Set up with `sh tools/server/install.sh` (as root): a system user `auctionhouse`, this repository cloned to
  `/opt/auctionhouse` (it pulls `master` before every run), state in `/var/lib/auctionhouse-blizzard`, the site in
  `/var/www/auctionhouse-blizzard`, settings in `/etc/auctionhouse/blizzard.json` (from `tools/server/blizzard.json`),
  and a systemd timer that checks every 15 minutes (`journalctl -u auctionhouse-blizzard` shows each run).
- Battle.net API client (develop.battle.net): `/etc/auctionhouse/blizzard.credentials`, the client ID on the first
  line and the secret on the second (`root:auctionhouse`, mode 640).
- nginx: `tools/server/nginx-ah.conf` (the `ah.patella.dev` server block). The PC site upload (`push`) is off;
  turn it on and point nginx back at `/var/www/auctionhouse` to serve the addon site instead.
- `python3 tools/blizzard.py --config /etc/auctionhouse/blizzard.json houses` lists the houses with their names and
  auction counts. Which house is which ruleset and faction is not in the API: `"houses"` under `"blizzard"` maps them.

## Auctionator prices without scanning (AuctionhousePrices addon)

The `AuctionhousePrices` addon keeps Auctionator's prices current from Blizzard's hourly snapshots, so its tooltips and
posting prices are right without a scan. An addon cannot go online, so the sync program does the download: every 10
minutes it fetches the newest prices of your auction houses from ah.patella.dev into the addon's `Data.lua`. WoW reads
that on login and `/reload`, and the addon then loads the prices of the house you are on into Auctionator.

* The sync program installs the addon into WoW, like AuctionhouseSync. It only downloads the houses you play on.
* Each snapshot is loaded once. Your own full scan wins when it is newer.
* `/ahprices` shows what is loaded; `/ahprices load` loads it again.
* `python tools/prices.py` downloads once by hand. Settings: `prices_interval_seconds` (default 600, 0 turns it off),
  `prices_url`, `prices_region` (default EU, for the first download before the addon has seen your character).

## Settings (`config.json`)

- `wow_path`: your WoW install folder (the one containing `WTF`).
- `publish_remote`: where the site is uploaded, as a git remote. Empty means this repository's `origin`
  (GitHub Pages). For your own server, a bare repository over ssh (e.g. `wiki:/srv/git/auctionhouse.git`, with
  `wiki` a `Host` in `~/.ssh/config` and key login, since the sync runs hidden) whose `post-receive` hook checks
  `gh-pages` out into the web root:
  `git --work-tree=/var/www/auctionhouse checkout -f gh-pages && git --work-tree=/var/www/auctionhouse clean -fd`.
  Have the web server refuse `/_state/`.
- `realm_aliases`: merge realms, for example `{"ClassicBetaPvP": "PvP"}` if a realm was renamed.
- `hide_realms`: realm names to leave off the site.
- `realm_order`: order of the realm dropdown.
- `scan_history_days`: how long per-scan detail is kept (daily history is kept forever).
- `hideable_period`: `{"from": "2026-11-05", "to": "2026-11-15", "label": "first week"}` (both days included) puts a
  "Hide first week" checkbox in the site's header, on by default. When it is on, those scans are left out of every
  statistic, chart and estimate (the export writes `index-x.json` and `market-x.json` without them). Leave it empty for no checkbox.
- `check_interval_seconds`: how often the sync looks for new data.
- `troll_filter`: joke listings (an item worth nothing put up for thousands or millions of gold) are left out
  of every price, average, chart and market total. The archive keeps them, so changing these settings
  recalculates everything. A price is ignored when it is
  - above `max_price_gold` (5,000g), or above the item's own cap in `item_max_gold` (`{"itemID": gold}`),
  - a grey item at `trash_min_gold` (10g) or more and over `trash_vendor_multiple` (200) times its vendor price,
  - more than `spike_factor` (20) times the item's usual price while `spike_max_quantity` (5) or fewer are
    listed, or `extreme_factor` (100) times its usual price whatever the quantity.
  The usual price is the lower median of all the item's prices, so a lasting real price change soon becomes
  the new usual price. Item pages list every ignored price and why.
- `site_title`: header title.
- `push`: set `false` to only export.

Requires Python 3.10+ and git. There are no other dependencies.
