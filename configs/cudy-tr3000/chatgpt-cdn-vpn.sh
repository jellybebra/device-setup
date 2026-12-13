#!/bin/sh
# Keep ChatGPT Sites and the OpenAI CDN on the ChatGPT route.
set -eu

test "$(uci get passwall2.main.node)" = split
test "$(uci get passwall2.main.client_proxy)" = 1
test "$(uci get passwall2.split.protocol)" = '_shunt'
node=$(uci get passwall2.split.AI)
test "$(uci get "passwall2.$node.protocol")" = vless
test -z "$(uci changes passwall2)"
domains=$(uci get passwall2.AI.domain_list)
updated=$domains
for entry in full:cdn.openaimerge.com domain:chatgpt.site; do
    if ! printf '%s\n' "$domains" | grep -qxF "$entry"; then
        updated="$updated
$entry"
    fi
done
exclude=/opt/zapret2/ipset/exclude-hosts.txt
test -r "$exclude"
if [ "$updated" = "$domains" ] && grep -qxF chatgpt.site "$exclude"; then
    echo 'ChatGPT Sites and CDN routes already configured.'
    exit 0
fi

umask 077
backup=$(mktemp -d /root/chatgpt-cdn-backup.XXXXXX)
cp /etc/config/passwall2 "$backup/passwall2"
cp -p "$exclude" "$backup/exclude-hosts.txt"
echo "Backup: $backup"
grep -qxF chatgpt.site "$exclude" || echo chatgpt.site >> "$exclude"
[ "$updated" != "$domains" ] || exit 0
if [ -x /opt/xray/cudy-routes ]; then
    if /opt/xray/cudy-routes vpn full:cdn.openaimerge.com domain:chatgpt.site; then
        exit 0
    fi
    cp -p "$backup/exclude-hosts.txt" "$exclude"
    exit 1
fi
if ! uci set passwall2.AI.domain_list="$updated" || ! uci commit passwall2; then
    cp -p "$backup/exclude-hosts.txt" "$exclude"
    uci revert passwall2
    exit 1
fi
# Keep the log private but let lease2hosts create dnsmasq-readable files.
restart() {
    umask 022
    /etc/init.d/passwall2 restart && /etc/init.d/dnsmasq restart
}
if ! restart >"$backup/restart.log" 2>&1; then
    cp -p "$backup/passwall2" /etc/config/passwall2
    cp -p "$backup/exclude-hosts.txt" "$exclude"
    restart >"$backup/rollback.log" 2>&1
    exit 1
fi
