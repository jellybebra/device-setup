#!/bin/sh
# Install direct-doh.config, dns-direct.conf, dns-instagram.conf, dns-steam.conf,
# steam-assets.sh and dns-select.conf/init first.
set -eu
test -z "$(uci changes passwall2)"
test -z "$(uci changes dhcp)"
test -x /etc/init.d/https-dns-proxy
test -r /etc/steam-assets.sh
test -r /etc/dns-steam.conf
/etc/init.d/https-dns-proxy restart
/etc/init.d/dns-select restart
vpn_host=$(cat /etc/vpn-host.txt)
for port in 15354 15356 15355; do
    ready=0
    for attempt in 1 2 3; do
        if dig @127.0.0.1 -p "$port" "$vpn_host" A +short +time=4 +tries=1 |
            grep -Eq '^([0-9]{1,3}\.){3}[0-9]{1,3}$'; then ready=1; break; fi
        sleep 1
    done
    [ "$ready" = 1 ] || { echo "DNS check failed on port $port" >&2; exit 1; }
done
dig @127.0.0.1 -p 15358 www.instagram.com A +short +time=4 +tries=2 |
    grep -Eq '^([0-9]{1,3}\.){3}[0-9]{1,3}$' || { echo 'Instagram DNS check failed' >&2; exit 1; }
for host in store.steampowered.com steamcommunity.com; do
    dig @127.0.0.1 -p 15359 "$host" A +short +time=4 +tries=2 |
        grep -Eq '^([0-9]{1,3}\.){3}[0-9]{1,3}$' || { echo "Steam DNS check failed for $host" >&2; exit 1; }
done
/etc/init.d/https-dns-proxy enable
/etc/init.d/dns-select enable
uci set passwall2.main.direct_dns_protocol=udp
uci set passwall2.main.direct_dns='127.0.0.1:15355'
# Do not change any explicit Cloudflare routing override during a DNS update.
# Remove only the old endpoint override and superseded default resolvers.
uci -q del_list dhcp.@dnsmasq[0].server="/$vpn_host/192.168.60.1" || true
uci set dhcp.@dnsmasq[0].noresolv=1
uci -q del_list dhcp.@dnsmasq[0].server='127.0.0.1#15353' || true
uci -q del_list dhcp.@dnsmasq[0].server='127.0.0.1#15354' || true
uci -q del_list dhcp.@dnsmasq[0].server='127.0.0.1#15355' || true
uci add_list dhcp.@dnsmasq[0].server='127.0.0.1#15355'
uci commit passwall2
uci commit dhcp
sed -i 's|^server=/trycloudflare\.com/127\.0\.0\.1#15354$|server=/trycloudflare.com/127.0.0.1#15355|' /etc/dnsmasq.conf
umask 022
/etc/init.d/dnsmasq restart
umask 077
{
    umask 022
    /etc/init.d/passwall2 restart
} >/tmp/passwall-direct-doh.log 2>&1
/etc/init.d/dnsmasq restart
for path in /etc/dns-select.conf /etc/dns-direct.conf /etc/dns-instagram.conf /etc/dns-steam.conf /etc/steam-assets.sh /etc/init.d/dns-select; do
    grep -qxF "$path" /etc/sysupgrade.conf || echo "$path" >> /etc/sysupgrade.conf
done
