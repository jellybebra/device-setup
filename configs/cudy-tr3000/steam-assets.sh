#!/bin/sh
# Only publish an Akamai edge after a complete HTTPS transfer past the stall.
# dnsmasq watches the directory. Removing a file restores ordinary DNS.
set -eu
dir=/var/run/steam-assets
mkdir -p "$dir"

refresh() {
    host=$1.akamai.steamstatic.com
    target="$dir/$host"
    if dig @127.0.0.1 -p 15357 "$host" A +short +time=3 +tries=1 |
        grep -Eq '^(184\.51\.252|2\.19\.183)\.'; then
        for ip in 164.215.74.25 164.215.74.26 164.215.74.24; do
            if bytes=$(curl -fs --noproxy '*' --resolve "$host:443:$ip" \
                --max-time 4 --range 0-32767 -o /dev/null -w '%{size_download}' "https://$host/$2") &&
                [ "$bytes" -ge 32768 ]; then
                if ! grep -qsFx "$ip $host" "$target"; then
                    printf '%s %s\n' "$ip" "$host" > "$dir/.next"
                    mv "$dir/.next" "$target"
                fi
                return
            fi
        done
    fi
    rm -f "$target"
}

while :; do
    refresh cdn steam/apps/730/library_600x900.jpg
    refresh shared store_item_assets/steam/apps/730/library_600x900.jpg
    refresh community public/shared/javascript/jquery-1.11.1.min.js
    refresh store public/shared/javascript/jquery-1.11.1.min.js
    [ "${1:-}" = --watch ] || exit 0
    sleep 900
done
