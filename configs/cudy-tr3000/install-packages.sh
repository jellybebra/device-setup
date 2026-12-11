#!/bin/sh
set -eu
# The DNS selector uses nftset. Switching an existing dnsmasq installation
# requires a separate maintenance window to preserve working LAN DNS and DHCP.
if apk info -e dnsmasq >/dev/null 2>&1 && ! apk info -e dnsmasq-full >/dev/null 2>&1; then
    echo 'Migrate dnsmasq to dnsmasq-full before installing the Cudy packages.' >&2
    exit 1
fi
if ! command -v curl >/dev/null 2>&1; then
    apk add ca-bundle curl
fi
# This key and feed are documented by the upstream PassWall2 project.
curl --fail --location --max-time 60 --proxy http://127.0.0.1:18080 \
  https://sourceforge.net/projects/openwrt-passwall-build/files/apk.pub \
  -o /tmp/passwall.pub
grep -q 'BEGIN PUBLIC KEY' /tmp/passwall.pub
cp /tmp/passwall.pub /etc/apk/keys/passwall.pub
cat > /etc/apk/repositories.d/passwall.list <<'EOF'
https://sourceforge.net/projects/openwrt-passwall-build/files/releases/packages-25.12/aarch64_cortex-a53/passwall_packages/packages.adb
https://sourceforge.net/projects/openwrt-passwall-build/files/releases/packages-25.12/aarch64_cortex-a53/passwall2/packages.adb
EOF
apk update
apk add \
  luci-app-passwall2 xray-core chinadns-ng \
  kmod-nft-socket kmod-nft-tproxy kmod-nft-nat kmod-nft-queue \
  ca-bundle bind-dig curl dnsmasq-full https-dns-proxy \
  ip-full kmod-veth python3 python3-sqlite3
