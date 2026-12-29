#!/bin/sh
# Use the LAN's zapret2 HTTPS profile for the exact PortWatch hostname.
set -eu

test "$(uci get passwall2.main.node)" = split
test "$(uci get passwall2.split.protocol)" = _shunt
test "$(uci get passwall2.split.default_node)" = _direct
group=$(uci get passwall2.split.shunt_group)
test -n "$group"
test -z "$(uci changes passwall2)"
/etc/init.d/zapret2 running
trap 'uci revert passwall2' EXIT
existing=$(uci -q get passwall2.PortWatch.domain_list || true)
extra=$(printf '%s\n' "$existing" | sed '/^full:portwatch-vi\.xyz$/d')
if [ -n "$extra" ] || [ -n "$(uci -q get passwall2.PortWatch.ip_list || true)" ]; then
    # Keep personal entries on their chosen exit.
    [ "$extra" != "$existing" ] || exit 0
    uci set "passwall2.PortWatch.domain_list=${extra:-# PortWatch uses the direct LAN route}"
else
    uci set passwall2.PortWatch=shunt_rules
    uci set passwall2.PortWatch.remarks='PortWatch VI'
    uci set "passwall2.PortWatch.group=$group"
    uci set passwall2.PortWatch.network='tcp,udp'
    uci set passwall2.PortWatch.domain_list='full:portwatch-vi.xyz'
    uci set passwall2.split.PortWatch=_direct
    uci set passwall2.split.PortWatch_fakedns=0
fi
[ -n "$(uci changes passwall2)" ] || exit 0
umask 077
backup=$(mktemp -d /root/portwatch-routing-backup.XXXXXX)
cp /etc/config/passwall2 "$backup/passwall2"
echo "Backup: $backup/passwall2"
uci commit passwall2
trap - EXIT
# lease2hosts must create files readable by dnsmasq after it drops privileges.
umask 022
if ! /etc/init.d/passwall2 restart || ! /etc/init.d/dnsmasq restart; then
    cp -p "$backup/passwall2" /etc/config/passwall2
    /etc/init.d/passwall2 restart
    /etc/init.d/dnsmasq restart
    exit 1
fi
