"""Repair the running PassWall2 lease publisher without restarting PassWall2."""
import fcntl
import grp
import os
from pathlib import Path
import signal
import stat
import subprocess
import time


WORKER = '/usr/share/passwall2/lease2hosts.sh'
HOSTS = Path('/tmp/etc/passwall2_tmp/dhcp-hosts')
ACL = Path('/tmp/etc/passwall2/acl')


def command(pid):
    try:
        return Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')[:-1]
    except (FileNotFoundError, ProcessLookupError):
        return []


def publishers():
    return [int(p.name) for p in Path('/proc').glob('[0-9]*')
            if command(p.name) in ([b'/bin/sh', WORKER.encode()], [WORKER.encode()])]


def repair():
    pid = int((ACL / 'acl_default_dnsmasq.pid').read_text())
    args = command(pid)
    if not args or args[0] != b'/tmp/etc/passwall2/bin/dnsmasq_acl_default':
        raise RuntimeError('Unexpected DNS instance')
    group = grp.getgrnam('dnsmasq').gr_gid
    workers = publishers()
    if len(workers) > 1:
        raise RuntimeError('Multiple DHCP lease publishers')
    if workers:
        old = workers[0]
        status = Path(f'/proc/{old}/status').read_text().splitlines()
        mask = int(next(line.split()[1] for line in status if line.startswith('Umask:')), 8)
        gid = int(next(line.split()[2] for line in status if line.startswith('Gid:')))
        if mask & (0o040 if gid == group else 0o004):
            stop_publisher(old)
    if not publishers():
        proc = subprocess.Popen([WORKER], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True,
                                group=group, umask=0o027)
        time.sleep(1)
        if proc.poll() is not None or proc.pid not in publishers():
            raise RuntimeError('Lease publisher failed to start')
    reload_names(pid, args, group)


def stop_publisher(old):
    # Leave the package, proxy, firewall and active DHCP leases untouched.
    if not os.access(WORKER, os.X_OK) or old not in publishers():
        raise RuntimeError('Publisher changed')
    os.kill(old, signal.SIGTERM)
    for _ in range(50):
        if old not in publishers():
            return
        time.sleep(.1)
    raise RuntimeError('Lease publisher did not stop')


def reload_names(pid, args, group):
    # Unchanged lease contents do not trigger a rewrite in lease2hosts.sh.
    with open(HOSTS, 'rb', opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW)) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1:
            raise RuntimeError('Unexpected DHCP hosts file')
        os.fchown(stream.fileno(), 0, group)
        os.fchmod(stream.fileno(), 0o640)
    if command(pid) != args:
        raise RuntimeError('DNS instance changed')
    os.kill(pid, signal.SIGHUP)
    print('Reloaded PassWall2 DHCP names. Check a current lease via LAN DNS.')


if __name__ == '__main__':
    with open('/var/lock/passwall2.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        repair()
