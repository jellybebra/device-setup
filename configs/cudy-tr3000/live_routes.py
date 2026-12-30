#!/usr/bin/python3 -B
"""Update existing Cudy VLESS domain lists without restarting PassWall2."""
import argparse
import copy
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time

ACL = Path('/tmp/etc/passwall2/acl')
CONFIG = ACL / 'acl_default.json'
DNS = ACL / 'acl_default_dnsmasq.conf'
SERVERS = ACL / 'live.servers'
STATE = ACL / 'live.json'
XRAY = '/opt/xray/xray'
API = '127.0.0.1:19371'
GROUPS = ('AI', 'Notion')
# Only "auto" uses this code, to delegate an ordinary service action to PassWall2.
COLD = 42

# BEGIN V2DPI caches
YOUTUBE_TCP = (
    'rr1---sn-hxb54vo-3gg6.googlevideo.com',
    'rr2---sn-hxb54vo-3gg6.googlevideo.com',
    'rr1---sn-gvnuxaxjvh-3gg6.googlevideo.com',
    'rr2---sn-gvnuxaxjvh-3gg6.googlevideo.com',
    'rr5---sn-gvnuxaxjvh-3ggz.googlevideo.com',
)
YOUTUBE_TLS_GROUPS = (
    '8ph2xajvh-3ggl',
    '8ph2xajvh-3ggs',
    '8ph2xajvh-8vbl',
    'ug5onuxaxjvh-n8v6',
)
# END V2DPI caches
YOUTUBE_TAG = 'youtube-regional-tls'


def require(test, message):
    if not test:
        raise ValueError(message)


def run(*args, data=None, timeout=8):
    result = subprocess.run(args, input=data, text=True, capture_output=True, timeout=timeout)
    if result.returncode:
        # Arguments and subprocess logs can contain credentials.
        raise RuntimeError(f'{Path(args[0]).name} {args[1]} failed ({result.returncode})')
    return result.stdout


def write(path, text, mode=0o600):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(text)
            stream.close()
            tmp.chmod(mode)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def snapshot(export):
    # Keep only a digest of non-editable UCI options. Reject any structural change.
    tokens = shlex.split(export)
    values = {}
    section = None
    require(tokens[:2] == ['package', 'passwall2'], 'Unexpected UCI export')
    i = 2
    while i < len(tokens):
        if tokens[i] == 'config':
            named = i + 2 < len(tokens) and tokens[i + 2] not in ('option', 'list', 'config')
            section = tokens[i + 2] if named and tokens[i + 1] == 'shunt_rules' else None
            i += 3 if named else 2
            continue
        require(tokens[i] in ('option', 'list'), 'Unexpected UCI section')
        if section in GROUPS and tokens[i:i+2] == ['option', 'domain_list']:
            values[section] = tokens[i+2]
            tokens[i+2] = ''
        i += 3
    return {'shape': digest(tokens), 'values': values}


def current():
    require(not run('uci', 'changes', 'passwall2').strip(), 'Pending PassWall2 UCI changes')
    return snapshot(run('uci', 'export', 'passwall2'))


def domains(value):
    return [s for s in value.splitlines() if s and not s.startswith('#')]


def hostname(entry):
    kind, _, name = entry.partition(':')
    label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
    require(kind in ('domain', 'full') and len(name) <= 253 and
            re.fullmatch(rf'{label}(?:\.{label})+', name) and not name.rsplit('.', 1)[1].isdigit(),
            'Expected domain:example.org or full:host.example.org')
    return name


def group_rule(config, group):
    tags = {o['tag'] for o in config['outbounds']
            if o['protocol'] == 'vless' and o['tag'].startswith(group + ':')}
    rules = [r for r in config['routing']['rules'] if r.get('outboundTag') in tags and 'inboundTag' not in r]
    require(len(rules) == 1 and set(rules[0]) == {'domains', 'ruleTag', 'network', 'outboundTag'}
            and rules[0]['network'] == 'tcp,udp', f'Unsupported {group} route')
    return rules[0]


def youtube_tls(config):
    # The existing LAN redirect lets Xray match the SNI while preserving the original IP.
    # Clone direct so PassWall's routing mark and socket settings stay in effect.
    rules = config['routing']['rules']
    outputs = config['outbounds']
    require(rules[-1].get('outboundTag') == 'direct', 'Expected direct default')
    direct, = [o for o in outputs if o['tag'] == 'direct']
    require(direct['protocol'] == 'freedom' and not (direct.get('settings') or {}).get('fragment'),
            'Expected an unfragmented direct outbound')
    target = copy.deepcopy(direct)
    target['tag'] = YOUTUBE_TAG
    stream = target.setdefault('streamSettings', {})
    require('finalmask' not in stream, 'Unexpected direct mask')
    stream['finalmask'] = {'tcp': [{'type': 'fragment', 'settings': {
        'packets': 'tlshello', 'lengths': [20, 32], 'delay': 0}}]}
    exact = ['full:' + name for name in YOUTUBE_TCP]
    groups = r'regexp:^rr[0-9]{1,2}---sn-(' + '|'.join(YOUTUBE_TLS_GROUPS) + r')\.googlevideo\.com$'
    rule = {'ruleTag': YOUTUBE_TAG, 'outboundTag': YOUTUBE_TAG, 'network': 'tcp',
            'port': '443', 'domains': exact + [groups]}
    existing = [o for o in outputs if o['tag'] == YOUTUBE_TAG]
    bindings = [r for r in rules if r.get('outboundTag') == YOUTUBE_TAG or r.get('ruleTag') == YOUTUBE_TAG]
    if existing or bindings:
        # Accept the previous four exact names, with or without the TLS
        # suffix rule. Never silently replace a user's custom outbound.
        previous = [dict(rule, domains=exact)]
        if exact[-1] == 'full:rr5---sn-gvnuxaxjvh-3ggz.googlevideo.com':
            previous.extend([dict(rule, domains=exact[:-1]), dict(rule, domains=exact[:-1] + [groups])])
        if existing == [target] and rules[-2] in previous and bindings == [rules[-2]]:
            rules[-2] = rule
            return True
        require(existing == [target] and bindings == [rule] and rules[-2] == rule,
                'Conflicting YouTube TLS route')
        return False
    outputs.append(target)
    rules.insert(-1, rule)
    return True


def validate(config, state):
    require(config.get('api') == {'listen': API, 'tag': 'live-api', 'services': ['RoutingService']},
            'Missing local RoutingService')
    require(config['routing']['rules'][-1].get('outboundTag') == 'direct', 'Expected direct default')
    for group, value in state['values'].items():
        require(group_rule(config, group)['domains'] == domains(value), 'Routing configuration drift')
        dns = next(d for d in config['dns']['servers'] if d.get('tag') == 'dns-in-' + group)
        require(dns['address'].startswith('https://') and dns['domains'] == domains(state['base'][group]),
                'Unsupported DNS configuration')


def prepare():
    # Called only by the cold launch hook, before xray run -test.
    state = current()
    config = json.loads(CONFIG.read_text())
    require('api' not in config and 'AI' in state['values'], 'Unexpected PassWall2 configuration')
    with socket.socket() as test:
        test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        test.bind(('127.0.0.1', int(API.split(':')[1])))
    config['api'] = {'listen': API, 'tag': 'live-api', 'services': ['RoutingService']}
    youtube_tls(config)
    state.update(base=state['values'], pins={})
    validate(config, state)
    write(SERVERS, '', 0o644)
    write(STATE, json.dumps(state))
    write(CONFIG, json.dumps(config))


def plan(config, state, desired):
    require(desired['shape'] == state['shape'] and desired['values'].keys() == state['values'].keys(),
            'Change needs a planned PassWall2 restart')
    validate(config, state)
    candidate = copy.deepcopy(config)
    servers = []
    changed = set()
    for group, value in desired['values'].items():
        before = domains(state['values'][group])
        after = domains(value)
        require(after and len(after) == len(set(after)), 'Empty or duplicate domain list')
        changed.update(set(before) ^ set(after))
        rule = group_rule(candidate, group)
        rule['domains'] = after
        # lsrules reports tags, not match conditions. Stamp the exact applied revision.
        prefix = rule['ruleTag'].split(' @live-')[0]
        rule['ruleTag'] = prefix if after == domains(state['base'][group]) else prefix + ' @live-' + digest(after)[:16]
    # DNS policy is shared. Moving a host from AI to Notion must not create
    # two competing upstreams for that host.
    base = {d for v in state['base'].values() for d in domains(v)}
    target = {d for v in desired['values'].values() for d in domains(v)}
    for entry in sorted(base ^ target):
        name = hostname(entry)
        port = 15353 if entry in target else 2003
        servers.append(f'server=/{name}/127.0.0.1#{port}\n')
        if entry.startswith('full:'):
            servers.append(f'server=/*.{name}/127.0.0.1#2002\n')
    for entry in changed:
        name = hostname(entry)
        for rule in config['routing']['rules'] + candidate['routing']['rules']:
            for other in rule.get('domains', []):
                if not other.startswith(('domain:', 'full:')) or other == entry:
                    continue
                suffix = other.split(':', 1)[1]
                require(not (('.' + name).endswith('.' + suffix) or ('.' + suffix).endswith('.' + name)),
                        'Overlapping DNS policies need review')
        for c in (config, candidate):
            require(sum(entry in r.get('domains', []) for r in c['routing']['rules']) <= 1,
                    'Conflicting domain policies')
    return candidate, ''.join(servers), changed


def api(op, *args):
    return run(XRAY, 'api', op, '--server=' + API, *args)


def verify(config):
    actual = json.loads(api('lsrules'))['rules']
    require([(r.get('ruleTag'), r['tag']) for r in actual] ==
            [(r.get('ruleTag'), r['outboundTag']) for r in config['routing']['rules']],
            'Unexpected live Xray rule order or tags')


def apply_rules(config):
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', dir=ACL) as f:
        json.dump({'routing': config['routing']}, f)
        f.flush()
        api('adrules', f.name)
    verify(config)


def dns_pid():
    pid = int((ACL / 'acl_default_dnsmasq.pid').read_text())
    cmd = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
    require(cmd[0].endswith(b'/dnsmasq_acl_default') and bytes(DNS) in cmd, 'Unexpected DNS process')
    require('servers-file=' + str(SERVERS) in DNS.read_text(), 'Missing DNS reload hook')
    return pid


def reload_dns(text):
    pid = dns_pid()
    write(SERVERS, text, 0o644)
    os.kill(pid, signal.SIGHUP)
    time.sleep(.08)
    require(pid == dns_pid(), 'DNS helper changed during update')
    reply = run('dig', '@127.0.0.1', '-p', '2004', 'localhost.', 'A', '+time=2', '+tries=1')
    require('status: NOERROR' in reply, 'Local DNS check failed')


def resolve(port, name):
    out = run('dig', '@127.0.0.1', '-p', str(port), name + '.', 'A', '+time=3', '+tries=1')
    require('status: NOERROR' in out or 'status: NXDOMAIN' in out, 'DNS upstream check failed')
    return {ip for ip in re.findall(r'\sA\s+([0-9.]+)\s', out) if ipaddress.IPv4Address(ip).is_global}


def pin_changes(state, desired, changed):
    # A previous direct DNS answer can still bypass Xray via psw2_split_white.
    # These sets only steer packets to Xray; its domain matcher selects the exit.
    pins = dict(state['pins'])
    for entry in sorted(changed):
        pins.pop(entry, None)
        for group, value in desired['values'].items():
            if entry in domains(value):
                name = hostname(entry)
                addresses = resolve(2004, name) | resolve(15353, name)
                pins[entry] = [group, sorted(addresses)]
    return pins


def update_sets(old, new):
    if old == new:
        return

    def pairs(pins):
        return {(group, str(ipaddress.IPv4Address(ip))) for group, ips in pins.values() for ip in ips}

    previous, target = pairs(old), pairs(new)
    lines = []
    for op, pairs_ in (('delete', previous - target), ('add', target - previous)):
        for group, ip in sorted(pairs_):
            require(group in GROUPS, 'Unexpected nftables group')
            lines.append(f'{op} element inet passwall2 psw2_split_{group} {{ {ip} }}\n')
    if lines:
        run('nft', '-f', '-', data=''.join(lines))


def commit(values):
    # Never revert or commit an unrelated pending LuCI edit.
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        for group, value in values.items():
            run('uci', '-t', tmp, 'set', f'passwall2.{group}.domain_list={value}')
        require(not run('uci', 'changes', 'passwall2').strip(), 'Concurrent PassWall2 edit')
        run('uci', '-t', tmp, 'commit', 'passwall2')


def update(config, state, desired, external):
    old_dns = SERVERS.read_text()
    before = state['values']
    persist = external
    done = []
    try:
        candidate, servers, changed = plan(config, state, desired)
        verify(config)
        dns_pid()
        pins = pin_changes(state, desired, changed)
        require(current() == (desired if external else {'shape': state['shape'], 'values': before}),
                'UCI changed during preflight')
        if config != candidate:
            done.append((apply_rules, config))
            apply_rules(candidate)
        update_sets(state['pins'], pins)
        done.append((update_sets, pins, state['pins']))
        if servers != old_dns:
            done.append((reload_dns, old_dns))
            reload_dns(servers)
        done.append((write, CONFIG, json.dumps(config)))
        write(CONFIG, json.dumps(candidate))
        if not external:
            require(current() == {'shape': state['shape'], 'values': before}, 'Concurrent UCI change')
            persist = True
            commit({g: v for g, v in desired['values'].items() if v != before[g]})
        require(current() == desired, 'UCI verification failed')
        write(STATE, json.dumps(dict(state, values=desired['values'], pins=pins)))
    except BaseException as error:
        failures = []
        for func, *args in reversed(done):
            try:
                func(*args)
            except Exception:
                failures.append(func.__name__)
        if persist:
            try:
                if current() == desired:
                    commit(before)
            except Exception:
                failures.append('uci')
        if failures:
            raise RuntimeError('Rollback incomplete: ' + ', '.join(failures)) from error
        raise
    print(f'Live update OK: {len(changed)} domain changes, no service restart')


def execute(args):
    if args.action == 'prepare':
        prepare()
        return
    auto = args.action == 'auto'
    if auto and not STATE.exists():
        return COLD
    state = json.loads(STATE.read_text())
    desired = current()
    if auto and (desired['shape'] != state['shape'] or
                 (desired['values'] == state['values'] and os.environ.get('CUDY_LIVE_RELOAD') != '1')):
        return COLD
    config = json.loads(CONFIG.read_text())
    if args.action == 'status':
        require(not youtube_tls(config), 'Missing YouTube TLS route')
        validate(config, state)
        verify(config)
        pid = dns_pid()
        require(desired['shape'] == state['shape'] and desired['values'] == state['values'],
                'UCI differs from live state')
        require(plan(config, state, desired)[1] == SERVERS.read_text(), 'DNS overrides out of sync')
        print(f"OK: {len(config['routing']['rules'])} rules, dnsmasq PID {pid}, "
              f"{len(SERVERS.read_text().splitlines())} DNS overrides")
        return
    external = args.action in ('auto', 'sync')
    if not external:
        require(desired['values'] == state['values'], 'Run sync for existing UCI changes first')
        require(args.group in state['values'], 'Group not configured')
        entries = [e if ':' in e else 'domain:' + e for e in args.hosts]
        lines = desired['values'][args.group].splitlines()
        for entry in entries:
            hostname(entry)
            require(not any(entry in domains(value) for group, value in desired['values'].items()
                            if group != args.group), 'Domain belongs to a different group')
            if args.action == 'vpn' and entry not in lines:
                lines.append(entry)
            elif args.action == 'direct' and entry in lines:
                lines.remove(entry)
        desired['values'][args.group] = '\n'.join(lines)
    require(desired['shape'] == state['shape'], 'Non-domain change requires planned restart')
    if desired['values'] == state['values']:
        validate(config, state)
        verify(config)
        print('Already applied')
        return
    update(config, state, desired, external)


def main():
    import fcntl
    os.environ['XRAY_LOCATION_ASSET'] = '/usr/share/v2ray/'
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('vpn', 'direct'):
        command = sub.add_parser(name)
        command.add_argument('hosts', nargs='+')
        command.add_argument('--group', choices=GROUPS, default='AI')
    for name in ('status', 'sync', 'auto', 'prepare'):
        sub.add_parser(name)
    args = parser.parse_args()
    with open('/var/lock/passwall2.lock', 'a') as lock:
        # The init script already holds this lock for its own hooks.
        if args.action not in ('prepare', 'auto'):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return execute(args)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(f'cudy-routes: {exc}', file=sys.stderr)
        sys.exit(1)
