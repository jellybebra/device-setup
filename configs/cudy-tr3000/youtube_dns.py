"""Verify YouTube DNS policy and optionally restore missing timed nft entries."""
import argparse
from ipaddress import IPv4Address
import re
import subprocess
import time


# BEGIN V2DPI caches
BLOCKED = (
    'rr4---sn-5goeen7y.googlevideo.com.',
    'rr5---sn-u14g55-5m.googlevideo.com.',
)
REGIONAL = (
    'rr1---sn-hxb54vo-3gg6.googlevideo.com.',
    'rr2---sn-hxb54vo-3gg6.googlevideo.com.',
    'rr1---sn-gvnuxaxjvh-3gg6.googlevideo.com.',
    'rr2---sn-gvnuxaxjvh-3gg6.googlevideo.com.',
    'rr5---sn-gvnuxaxjvh-3ggz.googlevideo.com.',
)
REGIONAL_BLOCKED = (
    'rr3---sn-gvnuxaxjvh-3gg6.googlevideo.com.',
    'rr1---sn-gvnuxaxjvh-3ggz.googlevideo.com.',
    'rr3---sn-hxb54vo-3gg6.googlevideo.com.',
)
BACKUP = (
    'rr4---sn-aj5go5-53.googlevideo.com.',
)
# END V2DPI caches
SET = ('inet', 'fw4', 'youtube_video_v4')


def run(*args):
    return subprocess.run(args, timeout=6, capture_output=True, text=True, check=True).stdout


def query(name, expected):
    output = run('dig', '@127.0.0.1', '-p', '2004', name, 'A', '+time=4', '+tries=1',
                 '+noall', '+comments', '+answer', '+ttlid')
    if not re.search(r'^;; ->>HEADER<<- .*status: ' + expected + ',', output, re.M):
        raise ValueError
    return [line.lower().split() for line in output.splitlines() if line and not line.startswith(';')]


def allowed(name):
    if name not in REGIONAL + BACKUP and not re.fullmatch(
            r'rr[1-8]---sn-(?:8ph2xajvh-3ggl|ug5onuxaxjvh-n8v6)\.googlevideo\.com\.', name):
        raise ValueError
    rows = query(name, 'NOERROR')
    now = time.monotonic()
    # Accept a direct A or the same cache's dotted alias. Never import an
    # unrelated A from the answer, or keep an address longer than its CNAME.
    owner = name
    expiry = now + 1800
    addresses = set()
    for source, ttl, cls, kind, value in rows:
        if source != owner or cls != 'in' or not ttl.isdecimal() or int(ttl) < 1:
            raise ValueError
        expiry = min(expiry, now + int(ttl))
        if kind == 'cname' and owner == name and not addresses and value == name.replace('---', '.'):
            owner = value
        elif kind == 'a':
            address = IPv4Address(value)
            if not address.is_global or address.is_multicast:
                raise ValueError
            addresses.add(str(address))
        else:
            raise ValueError
    if not addresses:
        raise ValueError
    return addresses, expiry


def members():
    output = run('nft', 'list', 'set', *SET)
    # OpenWrt nft omits "flags timeout" when a default timeout is present.
    if 'type ipv4_addr' not in output or not re.search(r'^\s*timeout\s+\d', output, re.M):
        raise ValueError
    elements = re.search(r'elements\s*=\s*\{([^}]*)\}', output)
    if not elements:
        if 'elements' in output:
            raise ValueError
        return set()
    return {entry.split()[0] for entry in elements[1].split(',') if entry.strip()}


def check(repair=False, *, extra_rr=(), regional=False):
    stage = 'NXDOMAIN policy'
    try:
        neighbors = REGIONAL_BLOCKED if regional else ()
        if regional:
            neighbors += tuple(h.replace('.googlevideo.com.', '.c.youtube.com.') for h in BACKUP)
        numbers = sorted({4, *extra_rr})
        group = '8ph2xajvh-3ggl'
        for name in BLOCKED + neighbors:
            if query(name, 'NXDOMAIN'):
                raise ValueError
        stage = 'allowed cache answers'
        deadlines = {}
        caches = [f'rr{rr}---sn-{group}.googlevideo.com.' for rr in numbers]
        if regional:
            caches.extend(REGIONAL + BACKUP)
        for name in caches:
            addresses, expiry = allowed(name)
            for address in addresses:
                deadlines[address] = min(expiry, deadlines.get(address, expiry))
        stage = 'firewall set'
        missing = deadlines.keys() - members()
        if repair and missing:
            for address in sorted(missing):
                seconds = int(deadlines[address] - time.monotonic())
                if seconds > 0:
                    try:
                        run('nft', 'add', 'element', *SET, '{', address, 'timeout', f'{seconds}s', '}')
                    except subprocess.CalledProcessError:
                        # A concurrent DNS lookup may have inserted it. Verify below.
                        pass
            missing = deadlines.keys() - members()
    except (ValueError, OSError, subprocess.SubprocessError):
        print(f'YouTube DNS failed during {stage}')
        return False
    print(f'YouTube DNS exclusions OK, {len(deadlines)} public addresses, {len(missing)} missing from set')
    return not missing


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repair', action='store_true', help='Add missing allowed addresses until DNS expiry or 30 minutes')
    parser.add_argument('--rr', type=int, choices=range(1, 9), action='append', default=[],
                        help='Also check this cache number under the active DNS policy (repeatable)')
    parser.add_argument('--regional', action='store_true',
                        help='Also check regional and backup TCP exceptions, their blocked neighbors and probes')
    args = parser.parse_args()
    raise SystemExit(0 if check(args.repair, extra_rr=args.rr, regional=args.regional) else 1)
