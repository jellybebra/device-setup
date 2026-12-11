#!/bin/sh
# Run from macOS/Linux with a previously verified SSH host alias.
set -eu
case "$#:${1:-}" in
    0:|1:--apply) ;;
    *) echo 'Usage: sh update-cudy.sh [--apply]' >&2; exit 2 ;;
esac
cd "$(dirname "$0")"
router() {
    ssh -o StrictHostKeyChecking=yes -o BatchMode=yes -o ConnectTimeout=8 \
        -o ClearAllForwardings=yes -o ForwardAgent=no "${CUDY_SSH_HOST:-cudy}" "$@"
}
stage=$(router 'set -eu
    test "$(cat /tmp/sysinfo/board_name)" = cudy,tr3000-256mb-v1
    umask 077
    mktemp -d /tmp/cudy-update.XXXXXX')
case "$stage" in
    /tmp/cudy-update.??????) ;;
    *) exit 1 ;;
esac
case "$stage" in *[!a-zA-Z0-9./-]*) exit 1 ;; esac
files="vpn-chain/chain_support.py vpn-chain/router_chain.py vpn-chain/reality-chain.init"
files="$files update-cudy.py cudy-health.py youtube_dns.py cudy-backup.sh smoke.sh forwarding-smoke.sh"
cleanup() {
    router "cd '$stage' && rm -f $files && rmdir vpn-chain && rmdir '$stage'" </dev/null
}
trap cleanup EXIT
trap 'exit 1' INT TERM
COPYFILE_DISABLE=1 tar -cf - $files | router "umask 077; cd '$stage' && tar xf -"
router "cd '$stage' && python3 -B -u update-cudy.py ${1:-}" </dev/null
