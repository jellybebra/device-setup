"""Reboot once, wait for a new boot and verify routing with online smoke checks."""
import argparse
import json
import logging
import time
from pathlib import Path
from uuid import UUID

import paramiko
from recover_lan import connect, command


READY = """if awk '$1 == 300 {main=1} $1 == 325 {yt=1} END {exit !(main && yt)}' /proc/net/netfilter/nfnetlink_queue &&
    test -s /tmp/etc/passwall2/acl/acl_default.json &&
    nft list chain inet passwall2 PSW2_NAT >/dev/null 2>&1
then echo ready; fi"""
SMOKE = """log=/tmp/cudy-smoke-after-reboot.log
sh /root/cudy-smoke.sh >"$log" 2>&1
result=$?
cat "$log"
uptime
ip -6 route show default
printf '\\nsmoke_exit=%s\\n' "$result"
"""


def boot_id(transport):
    return UUID(command(transport, 'cat /proc/sys/kernel/random/boot_id').strip())


def verify(root, login):
    t = login()
    try:
        old_boot = boot_id(t)
        command(t, """trap '' HUP; (sleep 2; reboot) >/tmp/cudy-reboot.log 2>&1 </dev/null &""")
    finally:
        t.close()
    print('Reboot requested. Waiting for a new boot with the same SSH host key.', flush=True)
    time.sleep(15)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        t = None
        restarted = False
        try:
            t = login()
            restarted = boot_id(t) != old_boot
            if restarted:
                break
        except (OSError, EOFError, paramiko.SSHException):
            pass
        finally:
            if t is not None and not restarted:
                t.close()
        time.sleep(4)
    else:
        raise SystemExit('New boot not observed within 195 seconds. See offline recovery notes.')
    try:
        print('SSH restored. Waiting for startup services.', flush=True)
        for _ in range(30):
            if command(t, READY).strip() == 'ready':
                break
            time.sleep(2)
        else:
            raise SystemExit('PassWall2 or packet queues 300 and 325 did not start.')
        result = command(t, SMOKE)
        (root / 'smoke-after-reboot.txt').write_text(result, newline='\n')
        print(result)
        if not result.endswith('\nsmoke_exit=0\n'):
            raise SystemExit('Router smoke checks failed. See smoke-after-reboot.txt.')
    finally:
        t.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--state-dir', type=Path, required=True)
    root = parser.parse_args().state_dir
    logging.basicConfig(filename=root / 'reboot-verify.log', level=logging.WARNING)
    state = json.loads((root / 'stock-session.json').read_text())
    key = paramiko.RSAKey.from_private_key_file(str(root / 'router-key'))
    pin = (root / 'router-hostkey.pub').read_text().strip()
    verify(root, lambda: connect('192.168.10.1', state['password'], key, pin))


if __name__ == '__main__':
    main()
