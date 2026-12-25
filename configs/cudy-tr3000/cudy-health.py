#!/usr/bin/python3 -B
"""Live checks for the Cudy split-routing installation. Never print private names or IPs."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import time


def output(*args):
    return subprocess.check_output(args, text=True, timeout=12, stderr=subprocess.DEVNULL)


def resolve(port, name):
    data = output('dig', '@127.0.0.1', '-p', str(port), name + '.', 'A',
                  '+short', '+tries=1', '+time=4')
    return {ipaddress.IPv4Address(x) for x in data.splitlines() if re.fullmatch(r'[0-9.]+', x)}


def dhcp_names():
    output('busybox', 'pgrep', '-f', r'^(/bin/sh )?/usr/share/passwall2/lease2hosts\.sh$')
    leases = {}
    for row in Path('/tmp/etc/passwall2_tmp/dhcp-hosts').read_text().splitlines():
        fields = row.split()
        if len(fields) == 2 and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]*', fields[1]):
            ip = ipaddress.ip_address(fields[0])
            if ip.version == 4:
                leases.setdefault(fields[1].lower(), set()).add(ip)
    if not leases:
        return 'no named IPv4 leases'
    # Query only local names, never pass a client-supplied domain upstream.
    matches = sum(bool(ips & resolve(2004, name + '.lan')) for name, ips in leases.items())
    if matches != len(leases):
        raise ValueError(f'{matches}/{len(leases)} names resolved')
    return f'{matches}/{len(leases)} names resolved'


def relay():
    state = json.loads(Path('/tmp/reality-chain/status.json').read_text())
    if not 0 <= time.time() - state['updated_at'] <= 60:
        raise ValueError('stale status')
    for key in ('pid', 'core_pid'):
        os.kill(state[key], 0)
    active = None
    for i, node in enumerate(state['nodes']):
        if node['name'] == state['active']:
            active = i
        print(f"  node {i}  HTTPS={node['https']} UDP={node['udp']} stable={node['stable_seconds']}s")
    if active is None or not all(n['healthy'] and n['https'] and n['udp'] for n in state['nodes']):
        raise ValueError('no active node or degraded provider')
    return f'node {active} selected'


def queues():
    lines = Path('/proc/net/netfilter/nfnetlink_queue').read_text().splitlines()
    stats = {int(row[0]): int(row[5]) + int(row[6]) for row in map(str.split, lines)}
    if not {300, 325} <= stats.keys():
        raise ValueError('expected queues 300 and 325')
    output('nft', '-t', 'list', 'chain', 'inet', 'passwall2', 'PSW2_NAT')
    for proto, status in [('tcp', '0A'), ('udp', '07')]:
        sockets = [row.split() for suffix in ('', '6')
                   for row in Path('/proc/net/' + proto + suffix).read_text().splitlines()[1:]]
        if not any(int(row[1].split(':')[-1], 16) == 2001 and row[3] == status for row in sockets):
            raise ValueError(f'missing {proto}/2001')
    return f'drops since start, queue 300={stats[300]}, 325={stats[325]}'


def dns():
    for port in (15354, 15356, 15355, 15353):
        if not any(ip.is_global for ip in resolve(port, 'example.com')):
            raise ValueError(f'no public IPv4 on {port}')
    fake = ipaddress.ip_network('198.18.0.0/16')
    for name in ('aistudio.google.com', 'portwatch-vi.xyz', 'ecs.office.com', 'gql.twitch.tv'):
        addresses = resolve(2004, name)
        if not addresses or any(ip not in fake for ip in addresses):
            raise ValueError(f'FakeDNS rule missing for {name}')
    for name in ('www.instagram.com', 'static.cdninstagram.com'):
        if not any(ip.is_global for ip in resolve(2004, name)):
            raise ValueError(f'Instagram DNS missing for {name}')
    return 'DoH, VPN DNS, selector and service rules'


def exits():
    def country(name, proxy):
        for attempt in range(2):
            try:
                body = output('curl', '-4fsS', '--connect-timeout', '4', '--max-time', '8',
                              '--noproxy', '', '--proxy', proxy, 'https://www.cloudflare.com/cdn-cgi/trace')
                break
            except subprocess.CalledProcessError as error:
                if attempt or error.returncode not in (6, 7, 18, 28, 52, 55, 56, 92):
                    raise ValueError(f'{name} curl exit {error.returncode}') from None
                print(f'WARN {name} curl exit {error.returncode}, retrying once')
        match = re.search(r'^loc=([A-Z]{2})$', body, re.M)
        if not match:
            raise ValueError(f'{name} missing exit country')
        return match[1]
    direct, vpn = country('direct', ''), country('VPN', 'http://127.0.0.1:18080')
    if direct != os.environ.get('CUDY_DIRECT_COUNTRY', 'RU') or direct == vpn:
        raise ValueError(f'unexpected exits, direct={direct} VPN={vpn}')
    return f'direct={direct} VPN={vpn}'


def main():
    import youtube_dns
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repair-youtube', action='store_true',
                        help='Restore a missing public address of the allowed test cache')
    args = parser.parse_args()
    failed = False
    checks = [('VPN', relay), ('Firewall', queues), ('DHCP', dhcp_names),
              ('DNS', dns), ('Exits', exits)]
    tool = Path('/opt/xray/cudy-routes')
    if tool.exists():
        checks.append(('Live routes', lambda: output(str(tool), 'status').strip()))
    for name, check in checks:
        try:
            print(f'OK {name}  {check()}')
        except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
            reason = str(error) if type(error) is ValueError else type(error).__name__
            print(f'FAIL {name}  {reason}')
            failed = True
    if not youtube_dns.check(repair=args.repair_youtube):
        failed = True
    result = subprocess.run(['sh', Path(__file__).with_name('cudy-backup.sh')], timeout=45)
    return int(failed or result.returncode != 0)


if __name__ == '__main__':
    raise SystemExit(main())
