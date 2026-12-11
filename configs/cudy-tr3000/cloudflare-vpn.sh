#!/bin/sh
# Use the official Cloudflare IPv4 ranges, not per-site DNS overrides.
# IPv6 forwarding is disabled in this router configuration.
set -eu
if [ "$#" -ne 1 ] || [ "$1" != "--route-all-cloudflare" ]; then
    echo "Legacy override: --route-all-cloudflare sends all Cloudflare IPv4 ranges via VPN." >&2
    exit 2
fi
test -z "$(uci changes passwall2)"
test -z "$(uci changes dhcp)"
list=/opt/zapret2/ipset/cloudflare.txt
test -s "$list"
test "$(grep -c '/' "$list")" -eq 15
uci set passwall2.Cloudflare=shunt_rules
uci set passwall2.Cloudflare.remarks='Cloudflare official IPv4 ranges'
uci set passwall2.Cloudflare.group=Custom
uci set passwall2.Cloudflare.network=tcp,udp
uci set passwall2.Cloudflare.ip_list="$(cat "$list")"
uci set passwall2.split.Cloudflare=vpn
# Remove the temporary diagnostic pin while preserving unrelated overrides.
hosts=$(uci -q get passwall2.main.dns_hosts || true)
pin_host=${CUDY_TEST_HOST:-$(uci -q get dhcp.macro_cloudflare.name || true)}
hosts=$(printf '%s\n' "$hosts" | awk -v host="$pin_host" 'NF && $1 != host')
if [ -n "$hosts" ]; then
    uci set passwall2.main.dns_hosts="$hosts"
else
    uci -q delete passwall2.main.dns_hosts || true
fi
uci -q delete dhcp.macro_cloudflare || true
uci commit passwall2
uci commit dhcp
umask 077
{
    umask 022
    /etc/init.d/passwall2 restart
} >/tmp/passwall-cloudflare-restart.log 2>&1
/etc/init.d/dnsmasq restart
