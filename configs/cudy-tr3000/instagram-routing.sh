#!/bin/sh
# Route Instagram for clients of the default Cudy LAN policy.
set -eu

[ "$#" -eq 0 ] || { echo "Usage: sh instagram-routing.sh" >&2; exit 2; }
test "$(uci get passwall2.main.node)" = split
test "$(uci get passwall2.main.client_proxy)" = 1
test "$(uci get passwall2.split.protocol)" = _shunt
test "$(uci get passwall2.split.default_node)" = _direct
node=$(uci get passwall2.split.AI)
test "$(uci get "passwall2.$node.protocol")" = vless
group=$(uci get passwall2.split.shunt_group)
test -z "$(uci changes passwall2)"

domains='domain:instagram.com
domain:cdninstagram.com
domain:ig.me'
trap 'uci revert passwall2' EXIT
# Remove the earlier per-PC installation in the same commit.
for key in InstagramPC split.InstagramPC split.InstagramPC_fakedns; do
    if uci -q get "passwall2.$key" >/dev/null; then
        uci delete "passwall2.$key"
    fi
done
uci set passwall2.Instagram=shunt_rules
uci set passwall2.Instagram.remarks='Instagram'
uci set "passwall2.Instagram.group=$group"
uci set passwall2.Instagram.network='tcp,udp'
uci set "passwall2.Instagram.domain_list=$domains"
uci set "passwall2.split.Instagram=$node"
uci set passwall2.split.Instagram_fakedns=1
uci set passwall2.split.fakedns=1
restart() {
    /etc/init.d/passwall2 restart && /etc/init.d/dnsmasq restart
}
verify() {
    python3 - "$domains" <<'PY'
import json
import sys

with open('/tmp/etc/passwall2/acl/acl_default.json') as config:
    active = json.load(config)
protocols = {o['tag']: o['protocol'] for o in active['outbounds']}
rules = active['routing']['rules']
for rule in rules:
    if set(sys.argv[1].splitlines()) == set(rule.get('domains', rule.get('domain', []))):
        if (not rule.get('source') and rule.get('network') == 'tcp,udp'
                and protocols.get(rule.get('outboundTag')) == 'vless'
                and protocols.get(rules[-1].get('outboundTag')) == 'freedom'):
            sys.exit(0)
sys.exit('Instagram route missing from generated Xray configuration')
PY
}
if [ -z "$(uci changes passwall2)" ]; then
    verify
    exit
fi

umask 077
backup=$(mktemp -d /root/instagram-routing-backup.XXXXXX)
cp -p /etc/config/passwall2 "$backup/passwall2"
uci commit passwall2
trap - EXIT
if ! restart || ! verify; then
    cp -p "$backup/passwall2" /etc/config/passwall2
    restart
    exit 1
fi
