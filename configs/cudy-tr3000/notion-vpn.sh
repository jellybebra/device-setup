#!/bin/sh
# Route Notion and its image CDN through the existing VLESS node.
set -eu

test "$(uci get passwall2.split.protocol)" = '_shunt'
node=$(uci get passwall2.split.AI)
test "$(uci get "passwall2.$node.protocol")" = 'vless'
group=$(uci get passwall2.split.shunt_group)
test -n "$group"
test -z "$(uci changes passwall2)"
if [ -x /opt/xray/cudy-routes ] && [ "$(uci -q get passwall2.split.Notion)" = "$node" ]; then
    exec /opt/xray/cudy-routes vpn --group Notion notion.com notion.so notion.site notionusercontent.com notion-static.com
fi
umask 077
backup=$(mktemp -d /root/notion-routing-backup.XXXXXX)
cp /etc/config/passwall2 "$backup/passwall2"
echo "Backup: $backup/passwall2"

uci set passwall2.Notion=shunt_rules
uci set passwall2.Notion.remarks='Notion including images'
uci set "passwall2.Notion.group=$group"
uci set passwall2.Notion.network='tcp,udp'
uci set passwall2.Notion.domain_list='domain:notion.com
domain:notion.so
domain:notion.site
domain:notionusercontent.com
domain:notion-static.com'
uci set "passwall2.split.Notion=$node"
uci commit passwall2
# Keep the log private but let lease2hosts create dnsmasq-readable files.
{
    umask 022
    /etc/init.d/passwall2 restart
} >/tmp/passwall-notion-restart.log 2>&1
/etc/init.d/dnsmasq restart
