#!/bin/sh
# Route only the PortWatch hostname through the configured VLESS exit.
set -eu

test "$(uci get passwall2.main.node)" = split
test "$(uci get passwall2.split.protocol)" = _shunt
test "$(uci get passwall2.split.default_node)" = _direct
node=$(uci get passwall2.split.AI)
test "$(uci get "passwall2.$node.protocol")" = vless
group=$(uci get passwall2.split.shunt_group)
test -n "$group"
test -z "$(uci changes passwall2)"
trap 'uci revert passwall2' EXIT
uci set passwall2.PortWatch=shunt_rules
uci set passwall2.PortWatch.remarks='PortWatch VI'
uci set "passwall2.PortWatch.group=$group"
uci set passwall2.PortWatch.network='tcp,udp'
uci set passwall2.PortWatch.domain_list='full:portwatch-vi.xyz'
uci set "passwall2.split.PortWatch=$node"
uci set passwall2.split.fakedns=1
uci set passwall2.split.PortWatch_fakedns=1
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
