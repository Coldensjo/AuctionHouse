#!/bin/sh
# Sets up the Blizzard API site on the web server (Ubuntu, run as root). Safe to run again.
#   sh tools/server/install.sh
# Then put the Battle.net API client in /etc/auctionhouse/blizzard.credentials (id on line 1, secret on line 2)
# and add tools/server/nginx-blizzard.conf to the ah.patella.dev server block.
set -e
REPO=https://github.com/Coldensjo/AuctionHouse.git
id auctionhouse >/dev/null 2>&1 || useradd --system --home /var/lib/auctionhouse-blizzard --shell /usr/sbin/nologin auctionhouse
install -d -o auctionhouse -g auctionhouse /var/lib/auctionhouse-blizzard /var/lib/auctionhouse-blizzard/state /var/www/auctionhouse-blizzard
[ -d /opt/auctionhouse/.git ] || git clone -q "$REPO" /opt/auctionhouse
chown -R auctionhouse:auctionhouse /opt/auctionhouse
install -d -m 750 -g auctionhouse /etc/auctionhouse
[ -f /etc/auctionhouse/blizzard.json ] || install -m 644 /opt/auctionhouse/tools/server/blizzard.json /etc/auctionhouse/blizzard.json
install -m 644 /opt/auctionhouse/tools/server/auctionhouse-blizzard.service /opt/auctionhouse/tools/server/auctionhouse-blizzard.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q --now auctionhouse-blizzard.timer
echo "installed; credentials: /etc/auctionhouse/blizzard.credentials (root:auctionhouse, mode 640)"
