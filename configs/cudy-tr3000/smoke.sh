#!/bin/sh
# Runs on the router. Full GETs detect stalls beyond the first TLS records.
set -u
set --
if [ -z "${CUDY_TEST_HOST:-}" ] && [ -s /etc/cudy-test-host ]; then
    CUDY_TEST_HOST=$(cat /etc/cudy-test-host) || exit 1
fi
if [ -n "${CUDY_TEST_HOST:-}" ]; then
    set -- "Cloudflare-site|https://$CUDY_TEST_HOST/"
fi
failed=0
x_home=$(mktemp) || exit 1
trap 'rm -f "$x_home"' EXIT
for item in \
    'YouTube|https://www.youtube.com/' \
    'YouTube-image|https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg' \
    'Discord|https://discord.com/' \
    'Discord-gateway|https://discord.com/api/v9/gateway' \
    'Instagram|https://www.instagram.com/' \
    'X|https://x.com/' \
    'Cloudflare|https://www.cloudflare.com/' \
    "$@" \
    'Telegram|https://web.telegram.org/'; do
    name=${item%%|*}; url=${item#*|}
    dest=/dev/null
    [ "$name" = X ] && dest=$x_home
    curl -4 -fsSL --proto-redir '=https' --noproxy '*' --connect-timeout 4 --max-time 12 -o "$dest" \
        -w "$name code=%{http_code} bytes=%{size_download} seconds=%{time_total}\n" "$url" || failed=1
done
x_script=$(grep -oE 'https://abs[.]twimg[.]com/[a-zA-Z0-9_./-]+[.]js' "$x_home" | head -1)
if [ -n "$x_script" ]; then
    curl -4 -fsSL --proto-redir '=https' --noproxy '*' --connect-timeout 4 --max-time 12 -o /dev/null \
        -w 'X-JavaScript code=%{http_code} bytes=%{size_download} seconds=%{time_total}\n' "$x_script" || failed=1
else
    echo 'X-JavaScript: no script URL found on the X home page' >&2
    failed=1
fi
exit_country() {
    trace=$(curl -4 -fsS --max-time 10 "$@" https://www.cloudflare.com/cdn-cgi/trace) || return 1
    printf '%s\n' "$trace" | sed -n 's/^loc=\([A-Z][A-Z]\)$/\1/p'
}
expected=${CUDY_DIRECT_COUNTRY:-RU}
direct=$(exit_country --noproxy '*') || failed=1
vpn=$(exit_country --noproxy '' --proxy http://127.0.0.1:18080) || failed=1
printf 'Cloudflare exit: %s (expected %s)\nVPN exit: %s\n' "${direct:-unknown}" "$expected" "${vpn:-unknown}"
[ "$direct" = "$expected" ] || failed=1
# A failover can change the VPN country. It must still be a foreign exit.
case "$vpn" in
    [A-Z][A-Z]) [ "$vpn" != "$expected" ] || failed=1 ;;
    *) failed=1 ;;
esac
printf 'nfqws2 PID: '; pidof nfqws2 || failed=1
printf 'Xray PIDs: '; pidof xray || failed=1
awk '$1 == 300 {main=1} $1 == 325 {yt=1} {print} END {exit !(main && yt)}' \
    /proc/net/netfilter/nfnetlink_queue || { echo 'Missing NFQUEUE 300 or 325' >&2; failed=1; }
free -m
exit "$failed"
