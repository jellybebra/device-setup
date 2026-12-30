"""Offline tests for generated PassWall2 configuration and standalone updates."""
import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

# Record the actual UCI arguments (including multiline domain lists) and masks.
MOCKS = r"""
uci() {
    case "$1" in
        get) case "$2" in
            *.main.node) echo split ;;
            *.main.client_proxy) echo 1 ;;
            *.split.protocol) echo _shunt ;;
            *.split.default_node) echo _direct ;;
            *.split.shunt_group) echo Custom ;;
            *.split.AI) echo vpn ;;
            *.vpn.protocol) echo vless ;;
            *.AI.domain_list) echo domain:chatgpt.com ;;
        esac ;;
        set|delete) printf '%s\0' "$2" >> changes ;;
        changes) if test -s changes; then echo pending; fi ;;
    esac
}
passwall2() { umask >> masks; }
dnsmasq() { umask >> masks; }
zapret2() { :; }
python3() { cat >/dev/null; }
"""


def render(root):
    node = {'address': 'vpn.example.com', 'port': 443, 'uuid': 'test', 'params': {}}
    dns = {'inbounds': [], 'outbounds': [{'streamSettings': {}}]}
    (root / 'vpn-node.json').write_text(json.dumps(node))
    (root / 'bootstrap-xray.json').write_text(json.dumps(dns))
    subprocess.run([sys.executable, '-B', ROOT / 'prepare-private.py', '--state-dir', root],
                   check=True, capture_output=True, umask=0o022)
    tokens = iter(shlex.split((root / 'passwall2.conf').read_text()))
    config = {}
    for kind in tokens:
        if kind == 'config':
            section_type, section = next(tokens), next(tokens)
            config[section] = section_type
        else:
            name, value = next(tokens), next(tokens)
            config[f'{section}.{name}'] = value
    return config


class RoutingTests(unittest.TestCase):
    def test_epic_api_https_skips_the_general_cloudflare_strategy(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, ROOT / 'make-zapret.py', '--output', tmp],
                           check=True, capture_output=True)
            for mode in ('alt9', 'alt11', 'exp'):
                config = (Path(tmp) / f'config.{mode}').read_text()
                rule, = [line for line in config.splitlines() if 'epicgames.dev' in line]
                self.assertEqual(rule, '--filter-tcp=443 --hostlist-domains=^api.epicgames.dev --new')
                self.assertLess(config.index(rule), config.index('/ipset/cloudflare.txt'))

    def test_portwatch_https_precedes_cdn_rules_and_uses_the_tested_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, ROOT / 'make-zapret.py', '--output', tmp],
                           check=True, capture_output=True)
            for mode in ('alt9', 'alt11', 'exp'):
                config = (Path(tmp) / f'config.{mode}').read_text()
                lines = config.splitlines()
                rule, = [line for line in lines if 'portwatch-vi.xyz' in line]
                self.assertTrue(rule.startswith('--filter-tcp=443 --hostlist-domains=^portwatch-vi.xyz '))
                self.assertIn('--payload=tls_client_hello --lua-desync=fake:blob=flow_max:repeats=4:tcp_ts=-600000 '
                              '--lua-desync=multisplit:pos=1:seqovl=480:seqovl_pattern=flow_stun', rule)
                self.assertIn('--blob=flow_max:0x' + (ROOT / 'tls_clienthello_max_ru.bin').read_bytes().hex(), config)
                self.assertLess(config.index(rule), config.index('/ipset/cloudflare.txt'))

    def test_youtube_window_is_scoped_to_seven_addresses_and_nine_names(self):
        names = {
            'r4---sn-aj5goc-5j.googlevideo.com': '173.194.164.212',
            'rr4---sn-4g5lzns7.googlevideo.com': '173.194.18.73',
            'r3---sn-aj5go5-5i.googlevideo.com': '173.194.160.163',
            'rr2---sn-aj5go5-5i.googlevideo.com': '173.194.160.162',
            'r1---sn-aj5goc-5j.googlevideo.com': '173.194.164.209',
            'rr2---sn-u14g55-cj.googlevideo.com': '74.125.99.18',
            'rr1---sn-aj5goc-5j.googlevideo.com': '173.194.164.209',
            'rr4---sn-aj5go5-53.googlevideo.com': '173.194.151.68',
            'rr8---sn-gvnuxaxjvh-3ggl.googlevideo.com': None,
        }
        nft = (ROOT / '33-youtube-video.nft').read_text()
        addresses = dict.fromkeys(ip for ip in names.values() if ip)
        self.assertEqual(len(addresses), 7)
        self.assertNotIn("flags constant", nft)  # fw4 reuses the table on reload.
        self.assertIn('elements = { ' + ', '.join(addresses) + ' }', nft)
        sni = (ROOT / '34-youtube-cache-sni.nft').read_text()
        for address_set in ('youtube_video_v4', 'youtube_tcp_pins_v4'):
            self.assertIn(f'iifname "br-lan" ip daddr @{address_set} tcp dport 443 counter redirect to :2001', sni)
            self.assertIn(f'ip daddr @{address_set} udp dport 443 counter reject', nft)
            self.assertIn(f'ip daddr @{address_set} tcp flags & (syn | ack) == syn ct label set ct label | 100', nft)
        self.assertIn('ct label 100 counter queue flags bypass to 325', nft)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, ROOT / 'make-zapret.py', '--output', tmp],
                           check=True, capture_output=True)
            for mode in ('alt9', 'alt11', 'exp'):
                config = (Path(tmp) / f'config.{mode}').read_text()
                rules = [r for r in config.splitlines() if 'multidisorder' in r]
                self.assertEqual(len(rules), len(names))
                for host, ip in names.items():
                    rule, = [r for r in rules if f'--hostlist-domains=^{host} ' in r]
                    self.assertIn('--filter-tcp=443 ', rule)
                    self.assertIn('--payload=tls_client_hello --lua-desync=multidisorder:pos=1,midsld ', rule)
                    self.assertIn('--ipset-exclude=/opt/zapret2/ipset/vpn-endpoints.txt', rule)
                    self.assertNotIn('ip_id', rule)
                    if ip:
                        self.assertIn(f'--ipset-ip={ip}/32 ', rule)
                    else:
                        self.assertNotIn('--ipset-ip=', rule)
                    self.assertLess(config.index(rule), config.index('/ipset/google.txt'))

    def test_x_video_uses_multisplit_before_generic_cdn_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, ROOT / 'make-zapret.py', '--output', tmp],
                           check=True, capture_output=True)
            for mode in ('alt9', 'alt11', 'exp'):
                with self.subTest(mode=mode):
                    lines = (Path(tmp) / f'config.{mode}').read_text().splitlines()
                    tls = [line for line in lines if line.startswith('--filter-tcp=443 ')]
                    media = next(line for line in tls if '--hostlist-domains=' in line
                                 and 'twimg.com' in line.split('--hostlist-domains=')[1].split()[0].split(','))
                    self.assertIn('--lua-desync=multisplit:pos=1:seqovl=568:seqovl_pattern=flow_4pda', media)
                    for pool in ('cloudflare', 'cloudfront'):
                        general = next(line for line in tls if f'/ipset/{pool}.txt ' in line)
                        self.assertLess(tls.index(media), tls.index(general))

    def test_proton_site_subdomains_and_certificate_revocation_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, ROOT / 'make-zapret.py', '--output', tmp],
                           check=True, capture_output=True)
            for mode in ('alt9', 'alt11', 'exp'):
                rules = (Path(tmp) / f'config.{mode}').read_text().splitlines()
                for port, payload, strategy in [
                    (443, 'tls_client_hello', 'hostfakesplit:host=www.google.com'),
                    (80, 'http_req', 'fake:blob=flow_google'),
                ]:
                    with self.subTest(mode=mode, port=port):
                        rule, = [line for line in rules if line.startswith(f'--filter-tcp={port} ')
                                 and 'protonvpn.com' in line]
                        domains = rule.split('--hostlist-domains=')[1].split()[0].split(',')
                        self.assertIn('protonvpn.com', domains)
                        crls = {f'^{issuer}.c.lencr.org' for issuer in ('yr2', 'ye2', 'ye1', 'yr1')}
                        self.assertEqual(crls.intersection(domains), crls if port == 80 else set())
                        self.assertIn(f'--payload={payload} --lua-desync={strategy}', rule)
                        self.assertIn('--ipset-exclude=/opt/zapret2/ipset/vpn-endpoints.txt', rule)
                        self.assertIn('--hostlist-exclude=/opt/zapret2/ipset/exclude-hosts.txt', rule)

    def test_t3_tls_precedes_vercel_for_all_lan_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, ROOT / 'make-zapret.py', '--output', tmp],
                           check=True, capture_output=True)
            for mode in ('alt9', 'alt11', 'exp'):
                rules = (Path(tmp) / f'config.{mode}').read_text().splitlines()
                rule, = [line for line in rules if '^t3.codes' in line]
                self.assertTrue(rule.startswith('--filter-tcp=443 '))
                self.assertIn('--lua-desync=fake:blob=flow_google:repeats=12:tcp_ts=-600000', rule)
                self.assertLess(rules.index(rule), next(i for i, line in enumerate(rules)
                                                       if '216.150.1.0/24' in line))

    def test_cloudfront_fallback_preserves_service_and_vpn_exceptions(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, ROOT / 'make-zapret.py', '--output', tmp],
                           check=True, capture_output=True)
            self.assertEqual((Path(tmp) / 'cloudfront.txt').read_text(),
                             (ROOT / 'cloudfront-ipv4.txt').read_text())
            for mode in ('alt9', 'alt11', 'exp'):
                config = (Path(tmp) / f'config.{mode}').read_text()
                lines = [line for line in config.splitlines() if '/ipset/cloudfront.txt' in line]
                self.assertEqual(len(lines), 3)
                udp, = [line for line in lines if line.startswith('--filter-udp=443 ')]
                self.assertIn('--filter-l7=quic ', udp)
                self.assertLess(config.index('soundcloud.com'), config.index(lines[0]))
                self.assertLess(config.index('/ipset/web.txt'), config.index(lines[0]))
                for line in lines:
                    self.assertIn('--ipset-exclude=/opt/zapret2/ipset/vpn-endpoints.txt', line)
                    self.assertIn('--hostlist-exclude=/opt/zapret2/ipset/exclude-hosts.txt', line)
                for port, strategy in [('tcp=443', 'fake:blob=flow_google:repeats=12'),
                                       ('udp=443', 'fake:blob=flow_quic:repeats=6'),
                                       ('tcp=80', 'hostfakesplit:host=ozon.ru')]:
                    rule = next(line for line in lines if line.startswith(f'--filter-{port} '))
                    self.assertIn('--lua-desync=' + strategy, rule)

    def test_check_all_routes_uses_live_ai_node_without_writes(self):
        spec = importlib.util.spec_from_file_location('ai_update', ROOT / 'ai-studio-vpn.py')
        app = importlib.util.module_from_spec(spec)
        with patch.object(sys, 'path', [str(ROOT), *sys.path]):
            spec.loader.exec_module(app)
        with tempfile.TemporaryDirectory() as tmp:
            config = render(Path(tmp))
        config['split.AI'] = 'another'
        config['another.protocol'] = 'vless'
        with patch.object(app, 'current', side_effect=config.get), \
                patch.object(sys, 'argv', ['ai-studio-vpn.py', '--all', '--check']), \
                patch.object(app.subprocess, 'check_output', return_value=b''), \
                patch.object(app.subprocess, 'run') as mutation, patch('builtins.print'):
            with self.assertRaisesRegex(SystemExit, 'split.AIStudio'):
                app.main()
            for name in app.SERVICES:
                if name != 'PortWatch':
                    config['split.' + name] = 'another'
            config.update({'split.PortWatch': 'vpn', 'split.PortWatch_fakedns': '1'})
            with self.assertRaisesRegex(SystemExit, 'split.PortWatch'):
                app.main()
            config.update({'split.PortWatch': '_direct', 'split.PortWatch_fakedns': '0'})
            app.main()
            mutation.assert_not_called()

    def test_sync_existing_router_keeps_personal_entries_and_telegram_exit(self):
        spec = importlib.util.spec_from_file_location('ai_update', ROOT / 'ai-studio-vpn.py')
        app = importlib.util.module_from_spec(spec)
        with patch.object(sys, 'path', [str(ROOT), *sys.path]):
            spec.loader.exec_module(app)
        existing = {
            'AI': 'shunt_rules',
            'AI.domain_list': 'domain:personal.example.org\ndomain:chatgpt.com\ndomain:auth0.com\nfull:login.auth0.com',
            'Telegram': 'shunt_rules', 'Telegram.domain_list': 'geosite:telegram\ndomain:telegramdownload.com',
            'Telegram.ip_list': 'geoip:telegram', 'split.Telegram': '_direct',
            'AIStudio.domain_list': 'full:work.example.org\nfull:play.googleapis.com\nfull:play.google.com',
        }
        with patch.object(app, 'current', side_effect=existing.get):
            desired = {'AIStudio.domain_list': 'full:gemini.google.com'}
            app.merge_lists(desired)
            self.assertNotIn('split.Telegram', desired)
            self.assertNotIn('Notion.domain_list', desired)
            self.assertIn('domain:personal.example.org', desired['AI.domain_list'])
            self.assertIn('full:work.example.org', desired['AIStudio.domain_list'])
            self.assertNotIn('domain:auth0.com', desired['AI.domain_list'].splitlines())
            self.assertIn('full:login.auth0.com', desired['AI.domain_list'].splitlines())
            self.assertNotIn('full:play.googleapis.com', desired['AIStudio.domain_list'].splitlines())
            self.assertIn('full:play.google.com', desired['AIStudio.domain_list'].splitlines())
            self.assertIn('domain:telegram-cdn.org', desired['Telegram.domain_list'])
            self.assertNotIn('domain:telegramdownload.com', desired['Telegram.domain_list'].splitlines())
            self.assertIn('95.161.76.100/32', desired['Telegram.ip_list'])
            self.assertEqual(desired['AI.domain_list'].splitlines().count('domain:chatgpt.com'), 1)
            existing.update(desired)
            once = desired.copy()
            app.merge_lists(desired)
            self.assertEqual(desired, once)
            existing['PortWatch.domain_list'] = 'full:work.example.org\nfull:portwatch-vi.xyz'
            desired = {'PortWatch.domain_list': 'full:portwatch-vi.xyz', 'split.PortWatch': '_direct',
                       'split.PortWatch_fakedns': '0'}
            app.merge_lists(desired)
            self.assertEqual(desired['PortWatch.domain_list'], 'full:work.example.org')
            self.assertNotIn('split.PortWatch', desired)
            self.assertNotIn('split.PortWatch_fakedns', desired)

    def test_render_replaces_old_public_files_and_keeps_routing_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = [root / name for name in ('vpn-dns.json', 'passwall2.conf', 'vpn-host.txt')]
            for path in files:
                path.touch()
                path.chmod(0o644)
            config = render(root)
            for path in files:
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(config['main.enabled'], '0')
            self.assertEqual(config['split.default_node'], '_direct')
            self.assertNotIn('split.Cloudflare', config)
            self.assertEqual(config['split.fakedns'], '1')
            self.assertIn('domain:chatgpt.site', config['AI.domain_list'].splitlines())
            self.assertEqual(config['split.PortWatch'], '_direct')
            self.assertEqual(config['split.PortWatch_fakedns'], '0')
            for name in ('AIStudio', 'TwitchPlayback', 'OfficeSetup'):
                self.assertEqual(config['split.' + name], config['split.AI'])
                self.assertEqual(config[f'split.{name}_fakedns'], '1')
            self.assertIn('domain:daily-cloudcode-pa.googleapis.com', config['AIStudio.domain_list'])

    def test_grok_patreon_and_medium_use_ai_exit_for_all_clients_and_both_transports(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = render(Path(tmp))
        self.assertEqual(config['AI.network'], 'tcp,udp')
        self.assertEqual(config[config['split.AI'] + '.protocol'], 'vless')
        domains = config['AI.domain_list'].splitlines()
        exclusions = (ROOT / 'activate-dns-zapret.sh').read_text().split('} > "$base/ipset/exclude-hosts.txt"')[0]
        for host in ('grok.com', 'grokusercontent.com', 'x.ai', 'patreon.com', 'patreonusercontent.com',
                     'medium.com', 'mediumcdn.com'):
            self.assertIn('domain:' + host, domains)
            self.assertIn(host, exclusions.split())
        self.assertNotIn('domain:x.com', domains)

    def test_private_backups_and_readable_dhcp_hosts(self):
        for script in ('portwatch-routing', 'office-routing', 'twitch-routing',
                       'instagram-routing', 'chatgpt-cdn-vpn', 'notion-vpn'):
            with self.subTest(script=script), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                config = render(root)
                (root / 'config').write_text('private')
                source = (ROOT / f'{script}.sh').read_text()
                source = source.replace('/etc/init.d/', '').replace('/etc/config/passwall2', 'config')
                source = source.replace('/root/', './').replace('/tmp/', './')
                source = source.replace('/opt/xray/cudy-routes', './cudy-routes')
                if script == 'chatgpt-cdn-vpn':
                    source = source.replace('/opt/zapret2/ipset/', './')
                    (root / 'exclude-hosts.txt').write_text('chatgpt.com\n')
                subprocess.run(['sh', '-c', MOCKS + source], cwd=root, check=True,
                               capture_output=True, umask=0o077)
                masks = (root / 'masks').read_text().splitlines()
                self.assertEqual([int(mask, 8) for mask in masks], [0o022, 0o022])
                backup, = root.glob('*backup.*/passwall2')
                self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
                if script == 'chatgpt-cdn-vpn':
                    domains = (root / 'changes').read_text().rstrip('\0').split('=', 1)[1]
                    self.assertEqual(domains.splitlines(), [
                        'domain:chatgpt.com', 'full:cdn.openaimerge.com', 'domain:chatgpt.site'])
                    self.assertEqual((root / 'exclude-hosts.txt').read_text(), 'chatgpt.com\nchatgpt.site\n')
                for log in root.glob('*.log'):
                    self.assertEqual(log.stat().st_mode & 0o777, 0o600)
                if script in ('portwatch-routing', 'office-routing', 'twitch-routing'):
                    for change in (root / 'changes').read_text().rstrip('\0').split('\0'):
                        key, value = change.removeprefix('passwall2.').split('=', 1)
                        self.assertEqual(config[key], value, key)

    def test_legacy_cloudflare_override_requires_explicit_opt_in(self):
        source = (ROOT / 'cloudflare-vpn.sh').read_text()
        result = subprocess.run(['sh', '-c', MOCKS + source], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--route-all-cloudflare', result.stderr)


if __name__ == '__main__':
    unittest.main()
