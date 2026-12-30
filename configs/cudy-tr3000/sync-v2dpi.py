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


def portwatch_tls(flags):
    # Keep both operations on a single TLS profile in nfqws2. The fake
    # ClientHello and the pattern used for the overlap are different blobs.
    modifiers = [f for f in flags if f.startswith('--dpi-desync')]
    opts = dict(f[2:].split('=', 1) for f in modifiers)
    if len(opts) != len(modifiers) or opts != {
            'dpi-desync': 'fake,multisplit', 'dpi-desync-split-pos': '1',
            'dpi-desync-split-seqovl': '480', 'dpi-desync-repeats': '4',
            'dpi-desync-fooling': 'ts', 'dpi-desync-ts-increment': '-600000',
            'dpi-desync-split-seqovl-pattern': '[списки]/stun2.bin',
            'dpi-desync-fake-tls': '[списки]/tls_clienthello_max_ru.bin'}:
        raise ValueError('Review the PortWatch HTTPS strategy')
    return ['fake:blob=flow_max:repeats=4:tcp_ts=-600000',
            'multisplit:pos=1:seqovl=480:seqovl_pattern=flow_stun']


def except_numbers(numbers):
    """RE2 prefix matching every non-dot string except the listed numbers."""
    if not numbers:
        return r'[^.]*'
    digits = sorted({n[0] for n in numbers if n})
    if not digits:
        return r'[^.]+'
    branches = ['[^' + ''.join(digits) + '.][^.]*']
    for digit in digits:
        tails = [n[1:] for n in numbers if n.startswith(digit)]
        branches.append(digit + except_numbers(tails))
    return '(' + '|'.join(branches) + ')' + ('' if '' in numbers else '?')


def youtube_tcp(profiles, sections, dns):
    """Import only the reviewed TCP cases. The router scales windows on queue 325."""
    pins = {}
    action = ['--dpi-desync=multidisorder', '--dpi-desync-split-pos=1,midsld']
    for section in sections:
        if '--wssize-ramp' not in section or '--dpi-desync=multidisorder' not in section:
            continue
        if (len(section) != 6 or section[0] != '--filter-tcp=443' or
                section[3:] != action + ['--wssize-ramp'] or
                not section[1].startswith('--ipset-ip=') or
                not section[2].startswith('--hostlist-domains=^')):
            raise ValueError('Review the YouTube TCP window strategy')
        network = ipaddress.IPv4Network(section[1].split('=', 1)[1])
        host = section[2].split('^', 1)[1]
        if (network.prefixlen != 32 or not network.is_global or network.is_multicast or host in pins or
                not re.fullmatch(r'rr?[0-9]{1,2}---sn-[a-z0-9-]+\.googlevideo\.com', host)):
            raise ValueError('Expected an exact YouTube cache and a public /32')
        pins[host] = str(network.network_address)
    selector = '--hostlist=[списки]/youtube-multidisorder.txt'
    if [s for s in sections if selector in s] != [['--filter-tcp=443', selector, *action]]:
        raise ValueError('Review the YouTube host strategy')
    hosts = (profiles / 'lists/youtube-multidisorder.txt').read_text().splitlines()
    # Do not import an untested 99-host family into the router profile.
    regional = 'rr8---sn-gvnuxaxjvh-3ggl.googlevideo.com'
    backup = 'rr4---sn-aj5go5-53.googlevideo.com'
    reviewed = {
        'r4---sn-aj5goc-5j.googlevideo.com': '173.194.164.212',
        'rr4---sn-4g5lzns7.googlevideo.com': '173.194.18.73',
        'r3---sn-aj5go5-5i.googlevideo.com': '173.194.160.163',
        'rr2---sn-aj5go5-5i.googlevideo.com': '173.194.160.162',
        'r1---sn-aj5goc-5j.googlevideo.com': '173.194.164.209',
        'rr2---sn-u14g55-cj.googlevideo.com': '74.125.99.18',
        'rr1---sn-aj5goc-5j.googlevideo.com': '173.194.164.209',
        'rr4---sn-aj5go5-53.googlevideo.com': '173.194.151.68',
    }
    if (pins != reviewed or
            dns.get('youtubeBackupTcp') != {'domain': [backup]} or
            {h for h in pins if h in dns['youtubeCaches']['domain']} != {backup} or
            regional in dns['youtubeCaches']['domain'] or
            not all('^' + h in hosts for h in (regional, backup))):
        raise ValueError('Review changed YouTube TCP exceptions')
    return {'pins': pins, 'regional': regional}


def youtube_files(root, dns):
    """Compile DNS, SNI exclusions and TLS transport from the same profile."""
    blocked = dns['youtubeCaches']['domain']
    allowed = dns['youtubeRegionalTcp']['domain']
    groups = dns['youtubeGroups']['groups']
    tls = dns['youtubeTls']['groups']
    if (dns['youtubeTls'] != dict(groups=tls) or not tls or len(set(tls)) != len(tls)
            or set(tls) & set(groups) or not all(re.fullmatch(r'[a-z0-9-]+', g) for g in tls)):
        raise ValueError('Conflicting or invalid YouTube TLS groups')
    # The desktop broker retries neighbors. Without it, preserve the five LAN
    # exceptions and fail closed on unreviewed changes to the broader matcher.
    regional = r'^rr[0-9]{1,2}---sn-(gvnuxaxjvh-3gg[6lz]|hxb54vo-3gg6)\.googlevideo\.com$'
    backup = dns['youtubeBackupTcp']['domain']
    if (dns['youtubeBackupTcp'] != dict(domain=backup) or len(backup) != 1 or backup[0] not in blocked):
        raise ValueError('Invalid YouTube backup exception')
    if (dns['youtubeCaches'] != dict(action='predefined', rcode='NXDOMAIN', domain=blocked) or
            dns['youtubeRegionalTcp'] != dict(action='route', server='direct-doh', domain=allowed,
                                               domain_regex=[regional]) or
            dns['youtubeGroups'] != dict(action='predefined', rcode='NXDOMAIN', groups=groups)):
        raise ValueError('Unsupported YouTube DNS action')
    if any(not names or len(set(names)) != len(names) for names in (blocked, allowed, groups)):
        raise ValueError('Missing or duplicate cache rules')
    if set(blocked) & set(allowed) or not all(re.fullmatch(r'[a-z0-9-]+', g) for g in groups):
        raise ValueError('Conflicting or invalid cache rules')
    if not all(re.fullmatch(r'rr?[0-9]+---sn-[a-z0-9-]+\.googlevideo\.com', h) for h in blocked):
        raise ValueError('Invalid cache name')
    exceptions = {g: [] for g in groups}
    for name in allowed:
        match = re.fullmatch(r'rr([0-9]+)---sn-([a-z0-9-]+)\.googlevideo\.com', name)
        if not match or match[2] not in groups:
            raise ValueError('Unmatched regional TCP exception')
        exceptions[match[2]].append(match[1])

    probes = [h.removesuffix('.googlevideo.com') + '.c.youtube.com' for h in blocked]
    # A backup can serve media while its optional c.youtube.com probe stays blocked.
    blocked = [h for h in blocked if h not in backup]
    routes = ['local=/*---sn-' + g + '.googlevideo.com/' for g in groups]
    # Keep lines below the dnsmasq configuration buffer even as the lists grow.
    routes += ['local=/' + h + '/' for h in blocked + probes]
    routes.append('server=/' + '/'.join(allowed) + '/127.0.0.1#15357')
    if any(len(line) >= 1024 for line in routes):
        raise ValueError('Split overlong dnsmasq route')
    patterns = [f'regexp:^rr{except_numbers(numbers)}---sn-{g}' + r'\.googlevideo\.com$'
                for g, numbers in exceptions.items()]
    patterns += ['full:' + h for h in blocked + probes]
    sni = "uci set passwall2.YouTubeCacheSNI.domain_list='" + '\n'.join(patterns) + "'"
    neighbors = [f'rr{next(n for n in range(1, 100) if str(n) not in numbers)}---sn-{g}.googlevideo.com'
                 for g, numbers in exceptions.items() if numbers]

    def constant(key, names, suffix='.'):
        return key + ' = (\n' + ''.join(f"    '{name}{suffix}',\n" for name in names) + ')'

    checks = '\n'.join([constant('BLOCKED', blocked[:2]), constant('REGIONAL', allowed),
                        constant('REGIONAL_BLOCKED', neighbors), constant('BACKUP', backup)])

    def update(name, text):
        data = (root / name).read_text()
        start, end = '# BEGIN V2DPI caches\n', '# END V2DPI caches\n'
        if data.count(start) != 1 or data.count(end) != 1 or data.index(start) >= data.index(end):
            raise ValueError(f'Invalid generated section in {name}')
        return data.split(start)[0] + start + text + '\n' + end + data.split(end)[1]

    transport = constant('YOUTUBE_TCP', allowed, '') + '\n' + constant('YOUTUBE_TLS_GROUPS', tls, '')
    return {'dns-select.conf': update('dns-select.conf', '\n'.join(routes)),
            'youtube-cache-sni.sh': update('youtube-cache-sni.sh', sni),
            'youtube_dns.py': update('youtube_dns.py', checks),
            'live_routes.py': update('live_routes.py', transport)}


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

    def common_service(name, field='domain'):
        rule = services[name]
        if set(rule) != {field, 'outbound'} or rule['outbound'] != 'vless':
            raise ValueError(f'Review the Cudy exit for {name}')
        names = rule[field]
        if isinstance(names, str):
            names = [names]
        result = [h for item in names for h in
                  (hosts(item[1:]) if item.startswith('@') else [domain(item)])]
        if not result or len(result) != len(set(result)):
            raise ValueError(f'Empty or duplicate names for {name}')
        return result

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
    revision = int((profiles / 'revision').read_text())
    if revision <= 0:
        raise ValueError('Invalid V2DPI revision')
    dns_rules = json.loads((profiles / 'dns.json').read_text())
    epic = services['epicApi']
    if epic != dict(domain='api.epicgames.dev', network='tcp', port=443, outbound='direct'):
        raise ValueError('Review the Epic HTTPS exception')
    data = {
        'revision': revision,
        'epicApi': epic['domain'],
        'youtubeTcp': youtube_tcp(profiles, sections, dns_rules),
        'quic': list(render(quic)),
        'google': hosts('youtube') + hosts('youtubeKids') + hosts('youtubeEmbed'),
        'social': sum((hosts(k) for k in ('discord', 'instagram', 'facebook', 'twitter')), []),
        'vercel': hosts('vercel'),
        'ingress': networks(profiles / 'lists/vercel-ipv4.txt'),
        'portwatchTls': portwatch_tls(section_for('tcp=443', '--hostlist-domains=^@portwatch')),
        'passwall': {k: common_service(k) for k in ('twitchApi', 'office')},
    }
    vpn = data['passwall']
    vpn['portwatch'] = hosts('portwatch')
    vpn['google'] = common_service('google')
    all_sites = common_service('tunnelDomains', 'domain_suffix')
    vpn['telegram'] = hosts('telegram')
    vpn['notion'] = hosts('notion')
    assigned = set(vpn['telegram'] + vpn['notion'])
    if not assigned.issubset(all_sites) or len(assigned) != len(vpn['telegram']) + len(vpn['notion']):
        raise ValueError('Inconsistent Telegram or Notion routes')
    vpn['ai'] = [name for name in all_sites if name not in assigned]
    if services['telegram'].get('outbound') != 'vless':
        raise ValueError('Review the Cudy Telegram exit')
    vpn['telegramNetworks'] = [str(ipaddress.IPv4Network(n)) for n in services['telegram']['ip_cidr']]
    if not vpn['telegramNetworks'] or any(int(n.split('/')[1]) < 8 for n in vpn['telegramNetworks']):
        raise ValueError('Unexpected Telegram networks')
    fluxer = services['fluxerSignaling']
    vpn['fluxer'] = domain(fluxer['domain_suffix'])
    if fluxer != dict(domain_suffix=vpn['fluxer'], network='tcp', port=443, outbound='vless'):
        raise ValueError('Review the Cudy signaling route')
    # Preserve the Cudy-specific TCP profile on discord.media.
    general, = [s for s in sections if '--filter-tcp=443' in s
                and any(f.startswith('--hostlist-domains=^discord.com,') for f in s)]
    # The router groups X media with the early TCP profile. The desktop
    # has a separate strategy for the media suffix and its individual hosts.
    media_hosts = {services[key][0]['domain'] for key in ('twitter', 'twitterVideo')}
    media_suffixes = [suffix for suffix in hosts('twitter')
                      if any(host.endswith('.' + suffix) for host in media_hosts)]
    data['webGeneral'] = list(dict.fromkeys([n for n in render(general) if n != 'discord.media']
                                            + media_suffixes))
    for key, port, selector in [
        ('web', '443', '^@rutracker,@protonVpn'),
        ('certificate', '80', '@protonVpn,^@protonCrl'),
        ('media', '443', 'trycloudflare.com,^@t3'),
    ]:
        section = section_for('tcp=' + port, '--hostlist-domains=' + selector)
        data[key] = {'names': list(render(section)), 'action': strategy(section)}
    # Desktop separated SoundCloud in catalog 44. Keep the existing router
    # transport until that service has been checked on a LAN client.
    sound = section_for('tcp=443', '--hostlist-domains=^pbs.twimg.com,^video.twimg.com,@soundcloud')
    if sound[2:] != ['--dpi-desync=multisplit', '--dpi-desync-split-seqovl=568',
                     '--dpi-desync-split-pos=1', '--dpi-desync-split-seqovl-pattern=[списки]/tls_clienthello_4pda_to.bin']:
        raise ValueError('Review the SoundCloud TCP strategy')
    data['media']['names'].extend(hosts('soundcloud'))
    data['cloudfront'] = {
        transport: strategy(section_for(transport, '--ipset=[списки]/cloudfront-ipv4.txt'))
        for transport in ('tcp=443', 'udp=443', 'tcp=80')
    }
    # Keep the LAN's resolver ports and credentials local.
    result = youtube_files(root, dns_rules)
    # r1 and rr1 share an IPv4. Keep both SNI matches but only one nft element.
    addresses = ', '.join(dict.fromkeys(data['youtubeTcp']['pins'].values()))
    nft, count = re.subn(r'^(    elements = )\{ [0-9., ]+ \}$', rf'\1{{ {addresses} }}',
                         (root / '33-youtube-video.nft').read_text(), flags=re.M)
    if count != 1:
        raise ValueError('Expected a single YouTube window address list')
    result['33-youtube-video.nft'] = nft
    dns = result['dns-select.conf']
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
    result.update({'shared-rules.json': json.dumps(data, ensure_ascii=False, indent=2) + '\n',
                   'dns-select.conf': dns})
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
