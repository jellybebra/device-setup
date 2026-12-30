"""Offline catalog checks. Full sync tests also run in adjacent worktrees."""
import importlib.util
import json
import re
from pathlib import Path
import tempfile
import unittest
import shutil

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[2] / 'V2DPI'
spec = importlib.util.spec_from_file_location('sync', ROOT / 'sync-v2dpi.py')
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


class SharedRules(unittest.TestCase):
    def test_youtube_dns_and_sni_exceptions_match_for_all_lan_clients(self):
        dns = (ROOT / 'dns-select.conf').read_text()
        line, = [v for v in dns.splitlines() if v.startswith('server=/rr1---sn-')]
        allowed = set(line.split('/')[1:-1])
        live = (ROOT / 'live_routes.py').read_text().split('# BEGIN V2DPI caches')[1].split('# END V2DPI caches')[0]
        self.assertEqual(set(re.findall(r"'(rr[^']+)'", live)), allowed)
        self.assertEqual(allowed, {
            'rr1---sn-hxb54vo-3gg6.googlevideo.com',
            'rr2---sn-hxb54vo-3gg6.googlevideo.com',
            'rr1---sn-gvnuxaxjvh-3gg6.googlevideo.com',
            'rr2---sn-gvnuxaxjvh-3gg6.googlevideo.com',
            'rr5---sn-gvnuxaxjvh-3ggz.googlevideo.com',
        })
        sni = (ROOT / 'youtube-cache-sni.sh').read_text()
        patterns = re.findall(r"regexp:([^'\n]+)", sni)
        self.assertEqual(len(patterns), 3)
        for group in ('gvnuxaxjvh-3gg6', 'gvnuxaxjvh-3ggz', 'hxb54vo-3gg6'):
            self.assertIn('*---sn-' + group + '.googlevideo.com/', dns)
            for i in (*range(1, 33), '01', '02', '100', '203', '10x'):
                host = f'rr{i}---sn-{group}.googlevideo.com'
                self.assertEqual(any(re.fullmatch(r, host) for r in patterns), host not in allowed, host)
        nft = (ROOT / '34-youtube-cache-sni.nft').read_text()
        self.assertIn('iifname "br-lan" ip daddr @youtube_video_v4 tcp dport 443 counter redirect to :2001', nft)
        for prefix in ('r4---sn-aj5go5-53', 'rr3---sn-5goeen7y', 'rr4---sn-aj5goc-5j',
                       'rr3---sn-5go7yner', 'rr4---sn-5go7yner', 'rr3---sn-aj5go5-5p',
                       'r1---sn-5goeen7y', 'rr1---sn-5goeen7y', 'r2---sn-aj5goc-5j',
                       'r3---sn-5go7yner', 'rr5---sn-aj5go5-5p'):
            self.assertIn(f'full:{prefix}.googlevideo.com', sni)
            self.assertIn(f'local=/{prefix}.c.youtube.com/', dns)
        self.assertNotIn('8ph2', dns + sni)
        self.assertNotIn('full:rr4---sn-aj5go5-53.googlevideo.com', sni)
        self.assertIn('full:rr4---sn-aj5go5-53.c.youtube.com', sni)
        self.assertIn('local=/rr4---sn-aj5go5-53.c.youtube.com/', dns)
        self.assertNotIn('local=/rr4---sn-aj5go5-53.googlevideo.com/', dns)

    @unittest.skipUnless((REPO / 'profiles/dns.json').exists(), 'requires adjacent V2DPI')
    def test_tls_groups_must_be_literals_and_must_not_overlap_denied_groups(self):
        for groups in [[], ['.*'], ['name', 'name'], ['hxb54vo-3gg6']]:
            dns = json.loads((REPO / 'profiles/dns.json').read_text())
            dns['youtubeTls']['groups'] = groups
            with self.assertRaisesRegex(ValueError, 'TLS groups'):
                sync.youtube_files(ROOT, dns)

    def test_re2_exceptions_keep_neighbors_even_with_multiple_digits(self):
        numbers = ['1', '11', '13', '203', '301']
        pattern = re.compile(sync.except_numbers(numbers))
        for value in [str(i) for i in range(500)] + ['01', '', '1111', '20', '1x']:
            self.assertEqual(bool(pattern.fullmatch(value)), value not in numbers, value)

    def test_cached_and_dns_decisions_match(self):
        dns = (ROOT / 'dns-select.conf').read_text()
        blocked = {v[7:-1] for v in dns.splitlines() if v.startswith('local=/r')}
        sni = (ROOT / 'youtube-cache-sni.sh').read_text()
        self.assertEqual(set(re.findall(r"full:([^'\n]+)", sni)), blocked)
        self.assertIn('rr5---sn-u14g55-5m.googlevideo.com', blocked)
        self.assertIn('r1---sn-aj5go5-5i.googlevideo.com', blocked)
        self.assertNotIn('gvnuxaxjvh-3ggl', dns + sni)

    @unittest.skipUnless((REPO / 'profiles/dns.json').exists(), 'requires adjacent V2DPI')
    def test_cache_window_rejects_broader_matches_and_unknown_options(self):
        profiles = REPO / 'profiles'
        flags = json.loads((profiles / 'zapret.json').read_text())
        dns = json.loads((profiles / 'dns.json').read_text())
        for old, new in [('--ipset-ip=173.194.164.209/32', '--ipset-ip=173.194.164.0/24'),
                         ('--ipset-ip=173.194.151.68/32', '--ipset-ip=127.0.0.1/32'),
                         ('--ipset-ip=173.194.151.68/32', '--ipset-ip=8.8.8.8/32'),
                         ('--dpi-desync-split-pos=1,midsld', '--ip-id=zero')]:
            sections = [[]]
            for f in flags:
                if f == '--new':
                    sections.append([])
                else:
                    sections[-1].append(new if f == old else f)
            with self.assertRaises(ValueError):
                sync.youtube_tcp(profiles, sections, dns)
        for override in [[], ['rr2---sn-aj5go5-5p.googlevideo.com', 'rr4---sn-aj5go5-53.googlevideo.com']]:
            dns['youtubeBackupTcp']['domain'] = override
            with self.assertRaises(ValueError):
                sync.youtube_files(ROOT, dns)

    def test_domain_validation(self):
        for text in ['x.example\n--new', 'test;echo', '*.example', 'example.com,other']:
            with self.assertRaises(ValueError):
                sync.domain(text)

    def test_unknown_strategy_never_silently_translated(self):
        with self.assertRaises(ValueError):
            sync.portwatch_tls(['--dpi-desync=fake,multisplit', '--dpi-desync-fake-tls=other.bin'])
        with self.assertRaises(ValueError):
            sync.strategy(['--dpi-desync=fake','--dpi-desync-repeats=5',
                           '--dpi-desync-fake-quic=[списки]/quic_initial_www_google_com.bin',
                           '--filter-l7=quic', '--dpi-desync-other=1'])

    @unittest.skipUnless((REPO / 'profiles/domains.json').exists(), 'requires adjacent V2DPI')
    def test_generated_files_current(self):
        for name, rendered in sync.compile_rules(REPO).items():
            self.assertEqual((ROOT / name).read_text(), rendered, name)

    @unittest.skipUnless((REPO / 'profiles/domains.json').exists(), 'requires adjacent V2DPI')
    def test_new_domains_propagate(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            for name in ('profiles/revision','profiles/domains.json','profiles/dns.json','profiles/zapret.json','profiles/services.json',
                         'profiles/lists/vercel-ipv4.txt', 'profiles/lists/youtube-multidisorder.txt',
                         'resources/cloudfront-ipv4.txt',
                         'resources/cloudflare-ipv4.txt'):
                (repo / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(REPO / name, repo / name)
            path = repo / 'profiles/domains.json'
            domains = json.loads(path.read_text())
            domains['instagram'].append('images.example.org')
            domains['openai'].append('files.example.org')
            domains['gemini'].append('studio.example.org')
            domains['telegram'].append('chat.example.org')
            domains['rutracker'].append('downloads.example.org')
            path.write_text(json.dumps(domains))
            files = sync.compile_rules(repo)
            data = json.loads(files['shared-rules.json'])
            self.assertIn('files.example.org', data['passwall']['ai'])
            self.assertIn('studio.example.org', data['passwall']['google'])
            self.assertIn('chat.example.org', data['passwall']['telegram'])
            self.assertIn('images.example.org', data['social'])
            self.assertIn('images.example.org', data['quic'])
            self.assertIn('/images.example.org/', files['dns-select.conf'])
            self.assertIn('^downloads.example.org', data['web']['names'])
            # Older V2DPI catalogs lacked this rule. They must not roll back
            # the Cudy exception, or silently broaden it to a whole suffix.
            path = repo / 'profiles/dns.json'
            dns = json.loads(path.read_text())
            dns.pop('metaDirect', None)
            path.write_text(json.dumps(dns))
            previous = sync.compile_rules(repo)['dns-select.conf']
            self.assertEqual(previous, files['dns-select.conf'])
            self.assertIn('server=/static.cdninstagram.com/127.0.0.1#15357', previous)
            self.assertIn('/*.static.cdninstagram.com/127.0.0.1#15358', previous)
            dns['metaDirect'] = {'action': 'route', 'domain_suffix': ['cdninstagram.com'],
                                 'server': 'direct-doh'}
            path.write_text(json.dumps(dns))
            with self.assertRaisesRegex(ValueError, 'exact Meta DNS exception'):
                sync.compile_rules(repo)
            del dns['metaDirect']
            path.write_text(json.dumps(dns))
            path = repo / 'profiles/zapret.json'
            options = json.loads(path.read_text())
            options.insert(options.index('--filter-tcp=80'), '--filter-l7=http')
            path.write_text(json.dumps(options))
            with self.assertRaisesRegex(ValueError, 'Unsupported filters'):
                sync.compile_rules(repo)
