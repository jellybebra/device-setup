#!/bin/sh
# Check what a normal sysupgrade backup would include. Never print its contents.
set -eu
umask 077
case "$#:${1:-}" in
    0:|1:--register) ;;
    *) echo 'Usage: sh cudy-backup.sh [--register]' >&2; exit 2 ;;
esac
mode=${1:-}
root=
config=$root/etc/sysupgrade.conf
work=$(mktemp -d /tmp/cudy-backup.XXXXXX)
candidate=
rollback=
previous=
cleanup() {
    if [ -n "$rollback" ]; then mv "$rollback" "$config"; fi
    if [ -n "$previous" ]; then rm -f "$previous"; fi
    if [ -n "$candidate" ]; then rm -f "$candidate"; fi
    rm -f "$work"/expected "$work"/actual "$work"/missing "$work"/add
    rmdir "$work"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

set -- /etc/vpn-dns.json /etc/vpn-host.txt /etc/init.d/vpn-dns \
    /etc/init.d/zapret2 /etc/hotplug.d/iface/90-zapret2 /etc/init.d/dns-select \
    /etc/dns-select.conf /etc/dns-direct.conf /etc/dns-instagram.conf /etc/dns-steam.conf /etc/steam-assets.sh \
    /etc/config/passwall2 /etc/config/https-dns-proxy /etc/dnsmasq.conf \
    /etc/init.d/youtube-window /etc/nftables.d/30-vercel-ingress.nft \
    /etc/nftables.d/33-youtube-video.nft /etc/nftables.d/34-youtube-cache-sni.nft \
    /root/cudy-health.py /root/cudy-backup.sh /root/cudy-smoke.sh \
    /root/cudy-forwarding-smoke.sh /root/youtube_dns.py /etc/cudy-test-host
if [ -d "$root/opt/vpn-chain" ] || [ -d "$root/etc/vpn-chain" ] || [ -e "$root/etc/init.d/reality-chain" ]; then
    relay='/etc/vpn-chain/chain.json /etc/init.d/reality-chain'
    for module in router_chain chain_support runtime storage finder platform_runtime \
                  windows_runtime core_assets app_paths router_subscription; do
        relay="$relay /opt/vpn-chain/$module.py"
    done
    for path in $relay; do
        if [ ! -f "$root$path" ] || [ ! -s "$root$path" ]; then
            echo "Incomplete VPN relay, missing or empty $path" >&2
            exit 1
        fi
        set -- "$@" "$path"
    done
fi

for path in "$@"; do
    if [ -f "$root$path" ]; then echo "$path"; fi
done >"$work/expected"
# Keep the two original program trees, including the YouTube Lua handler.
for tree in /opt/zapret2 /opt/xray; do
    if [ -d "$root$tree" ]; then
        (cd "$root$tree" && find . \( -type f -o -type l \) -print) >"$work/actual"
        sed "s|^\.|$tree|" "$work/actual" >>"$work/expected"
    fi
done

check_manifest() {
    if ! sysupgrade -l >"$work/actual" 2>/dev/null; then
        echo 'Cannot read the OpenWrt backup manifest' >&2
        exit 1
    fi
    awk 'FILENAME == ARGV[1] { seen[$0]=1; next }
        !($0 in seen) {
            sub(/^\/opt\/zapret2\/.*/, "/opt/zapret2/")
            sub(/^\/opt\/xray\/.*/, "/opt/xray/")
            if (!missing[$0]++) print
        }' "$work/actual" "$work/expected" >"$work/missing"
}

check_manifest
if [ "$mode" = --register ] && [ -s "$work/missing" ]; then
    [ -f "$config" ] && [ ! -L "$config" ] || { echo 'Expected a regular sysupgrade.conf' >&2; exit 1; }
    while IFS= read -r path; do
        if ! grep -Fxq "$path" "$config"; then echo "$path"; fi
    done <"$work/missing" >"$work/add"
    if [ -s "$work/add" ]; then
        candidate=$(mktemp "$config.XXXXXX")
        cp -p "$config" "$candidate"
        printf '\n' >>"$candidate"
        cat "$work/add" >>"$candidate"
        previous=$(mktemp "$config.XXXXXX")
        cp -p "$config" "$previous"
        rollback=$previous
        mv "$candidate" "$config"
        candidate=
        check_manifest
    fi
fi
if [ -s "$work/missing" ]; then
    sed 's/^/Missing from backup: /' "$work/missing" >&2
    exit 1
fi
rollback=
echo 'Cudy backup manifest OK'
