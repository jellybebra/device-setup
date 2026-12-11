#!/bin/sh
# Restore direct Instagram with zapret2 for the default Cudy LAN policy.
set -eu

[ "$#" -eq 0 ] || { echo "Usage: sh instagram-routing.sh" >&2; exit 2; }
test "$(uci get passwall2.main.node)" = split
test "$(uci get passwall2.main.client_proxy)" = 1
test "$(uci get passwall2.split.protocol)" = _shunt
test "$(uci get passwall2.split.default_node)" = _direct
test -z "$(uci changes passwall2)"
/etc/init.d/zapret2 running

# Instagram uses the default direct shunt and the social host list in zapret2.
# Global FakeDNS is also used by AI Studio and Twitch.
trap 'uci revert passwall2' EXIT
for rule in InstagramPC Instagram; do
    for key in "split.${rule}_fakedns" "split.$rule" "$rule"; do
        if uci -q get "passwall2.$key" >/dev/null; then
            uci delete "passwall2.$key"
        fi
    done
done
restart() {
    # lease2hosts must create files readable by the unprivileged dnsmasq.
    umask 022
    /etc/init.d/passwall2 restart && /etc/init.d/dnsmasq restart
}
verify() {
    python3 - <<'PYVERIFY'
import json

with open('/tmp/etc/passwall2/acl/acl_default.json') as config:
    active = json.load(config)
protocols = {o['tag']: o['protocol'] for o in active['outbounds']}
rules = active['routing']['rules']
if protocols.get(rules[-1].get('outboundTag')) != 'freedom':
    raise SystemExit('Default direct route missing from generated Xray configuration')
for rule in rules:
    domains = rule.get('domains', rule.get('domain', []))
    if (protocols.get(rule.get('outboundTag')) == 'vless'
            and {'domain:instagram.com', 'domain:cdninstagram.com', 'domain:ig.me'}.intersection(domains)):
        raise SystemExit('Instagram still has a VLESS route')
PYVERIFY
}
if [ -z "$(uci changes passwall2)" ]; then
    verify
    exit
fi

umask 077
backup=$(mktemp -d /root/instagram-routing-backup.XXXXXX)
cp /etc/config/passwall2 "$backup/passwall2"
uci commit passwall2
trap - EXIT
if ! restart || ! verify; then
    cp -p "$backup/passwall2" /etc/config/passwall2
    restart
    exit 1
fi
