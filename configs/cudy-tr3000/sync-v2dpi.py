"""Compile the shared part of a local V2DPI checkout for offline Cudy builds."""
import argparse
import ipaddress
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent


def domain(value):
    if not re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+', value):
        raise ValueError(f'Unsupported domain: {value!r}')
    return value


def networks(path):
    rows = path.read_text().splitlines()
    if not rows or len(set(rows)) != len(rows):
        raise ValueError(f'Empty or duplicate networks in {path}')
    for row in rows:
        ipaddress.IPv4Network(row)
    return rows


def strategy(flags):
    # Only translate combinations supported by both engines. Reject a new
    # modifier instead of silently publishing a different strategy.
    modifiers = [f for f in flags if f.startswith('--dpi-desync')]
    opts = dict(f[2:].split('=', 1) for f in modifiers)
    if len(opts) != len(modifiers):
        raise ValueError('Duplicate strategy modifier')
    kind = opts.pop('dpi-desync')
    repeats = int(opts.pop('dpi-desync-repeats'))
    if not 1 <= repeats <= 64:
        raise ValueError('Unexpected packet count')
    if kind == 'hostfakesplit':
        host = opts.pop('dpi-desync-hostfakesplit-mod').removeprefix('host=')
        action = 'hostfakesplit:host=' + domain(host)
    elif kind == 'fake':
        if '--filter-l7=quic' in flags:
            if opts.pop('dpi-desync-fake-quic') != '[списки]/quic_initial_www_google_com.bin' or opts:
                raise ValueError('Unsupported QUIC strategy')
            return f'fake:blob=flow_quic:repeats={repeats}'
        key = 'dpi-desync-fake-http' if '--filter-tcp=80' in flags else 'dpi-desync-fake-tls'
        if opts.pop(key) != '[списки]/tls_clienthello_www_google_com.bin':
            raise ValueError('Unsupported template')
        action = 'fake:blob=flow_google'
    else:
        raise ValueError(f'Unsupported zapret2 strategy: {kind}')
    delta = int(opts.pop('dpi-desync-ts-increment'))
    if opts.pop('dpi-desync-fooling') != 'ts' or opts:
        raise ValueError('Unsupported TCP strategy')
    return f'{action}:repeats={repeats}:tcp_ts={delta}'


def compile_rules(repo, root=ROOT):
    profiles = repo / 'profiles'
    groups = json.loads((profiles / 'domains.json').read_text())
    services = json.loads((profiles / 'services.json').read_text())
    sections = [[]]
    for flag in json.loads((profiles / 'zapret.json').read_text()):
        if flag == '--new':
            sections.append([])
        else:
            sections[-1].append(flag)

    def hosts(name):
        values = groups[name]
        if not values:
            raise ValueError(f'Empty group: {name}')
        return [domain(v) for v in values]

    def render(section):
        args = next(f.split('=', 1)[1] for f in section if f.startswith('--hostlist-domains='))
        for token in args.split(','):
            value = token.removeprefix('^')
            for item in hosts(value[1:]) if value.startswith('@') else [domain(value)]:
                yield ('^' if token.startswith('^') else '') + item

    def common_service(name):
        rule = services[name]
        if set(rule) != {'domain', 'outbound'} or rule['outbound'] != 'vless':
            raise ValueError(f'Review the Cudy exit for {name}')
        names = rule['domain']
        return [domain(v) for v in (names if isinstance(names, list) else [names])]

    def section_for(transport, selector):
        result, = [s for s in sections if '--filter-' + transport in s and selector in s]
        allowed = {selector, '--filter-' + transport}
        if transport.startswith('udp='):
            allowed.add('--filter-l7=quic')
        # Global IP cache options are not part of the first strategy.
        used = [f for f in result if not f.startswith(('--ipcache-', '--dpi-desync'))]
        if sorted(used) != sorted(allowed):
            raise ValueError(f'Unsupported filters for {selector}: {used}')
        return result

    quic, = [s for s in sections if '--filter-udp=443' in s and '--filter-l7=quic' in s
             and any(f.startswith('--hostlist-domains=') and '@youtube' in f.split('=', 1)[1].split(',')
                     for f in s)]
    data = {
        'quic': list(render(quic)),
        'google': hosts('youtube'),
        'social': sum((hosts(k) for k in ('discord', 'instagram', 'facebook', 'twitter')), []),
        'vercel': hosts('vercel'),
        'ingress': networks(profiles / 'lists/vercel-ipv4.txt'),
        'passwall': {k: common_service(k) for k in ('twitchApi', 'office', 'portwatch')},
    }
    for key, port, selector in [
        ('web', '443', '^@rutracker,@protonVpn'),
        ('certificate', '80', '@protonVpn,^@protonCrl'),
        ('media', '443', 'trycloudflare.com,@soundcloud'),
    ]:
        section = section_for('tcp=' + port, '--hostlist-domains=' + selector)
        data[key] = {'names': list(render(section)), 'action': strategy(section)}
    data['cloudfront'] = {
        transport: strategy(section_for(transport, '--ipset=[списки]/cloudfront-ipv4.txt'))
        for transport in ('tcp=443', 'udp=443', 'tcp=80')
    }
    # Keep the Cudy-specific region, ports and cache exclusions intact.
    dns = (root / 'dns-select.conf').read_text()
    # Do not silently enable a new TCP route without its matching PassWall rule.
    dns_rules = json.loads((profiles / 'dns.json').read_text())
    youtube = dns_rules['youtubeRegionalTcp']['domain']
    if set(youtube) != {'rr1---sn-hxb54vo-3gg6.googlevideo.com',
                        'rr1---sn-gvnuxaxjvh-3gg6.googlevideo.com',
                        'rr2---sn-gvnuxaxjvh-3gg6.googlevideo.com'}:
        raise ValueError('Review YouTubeCacheSNI before changing regional TCP exceptions')
    dns, count = re.subn(r'^server=/rr1---sn-[^\n]+/127\.0\.0\.1#15357$',
                         'server=/' + '/'.join(youtube) + '/127.0.0.1#15357', dns, flags=re.M)
    if count != 1:
        raise ValueError('Expected exactly one regional YouTube DNS entry')
    # Older catalogs have no metaDirect. Keep this exact Cudy exception when
    # importing them, but require review before mirroring any broader policy.
    static = 'static.cdninstagram.com'
    if 'metaDirect' in dns_rules and dns_rules['metaDirect'] != {
            'domain': [static], 'action': 'route', 'server': 'direct-doh'}:
        raise ValueError('Review the exact Meta DNS exception before changing Cudy')
    # A dnsmasq /name/ also matches its descendants. The more specific
    # /*.name/ returns those to the Meta pool without changing other suffixes.
    meta = '/'.join(hosts('instagram') + hosts('facebook') + ['*.' + static])
    dns, count = re.subn(
        r'^server=/[^\n]+/127\.0\.0\.1#15358$(?:\nserver=/static\.cdninstagram\.com/127\.0\.0\.1#15357$)?',
        f'server=/{meta}/127.0.0.1#15358\nserver=/{static}/127.0.0.1#15357', dns, flags=re.M)
    if count != 1:
        raise ValueError('Expected exactly one Meta DNS entry')
    startup = json.loads((profiles / 'youtube-start.json').read_text())
    groups = startup['groups']
    if groups != ['8ph2xajvh-3ggl', '8ph2xajvh-3ggs'] or not all(
            re.fullmatch(startup['pattern'], f'rr1---sn-{group}.googlevideo.com') for group in groups):
        raise ValueError('Review the optional YouTube DNS policy and its backup cache checks')
    result = {'shared-rules.json': json.dumps(data, ensure_ascii=False, indent=2) + '\n',
              'dns-select.conf': dns,
              'dns-youtube-start.conf': 'local=/' + ''.join(
                  f'*---sn-{group}.googlevideo.com/' for group in groups) + '\n'}
    for key in ('cloudflare-ipv4.txt', 'cloudfront-ipv4.txt'):
        result[key] = '\n'.join(networks(repo / 'resources' / key)) + '\n'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('v2dpi', type=Path, help='V2DPI source checkout')
    parser.add_argument('--check', action='store_true', help='Only report drift')
    args = parser.parse_args()
    changed = []
    for name, content in compile_rules(args.v2dpi).items():
        path = ROOT / name
        if not path.exists() or path.read_text() != content:
            changed.append(name)
            if not args.check:
                path.write_text(content, newline='\n')
    if args.check and changed:
        raise SystemExit('Out of date: ' + ', '.join(changed))
    print('Updated: ' + ', '.join(changed) if changed else 'Shared rules match V2DPI.')


if __name__ == '__main__':
    main()
