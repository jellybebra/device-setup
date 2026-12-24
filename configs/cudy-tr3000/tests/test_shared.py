"""Offline catalog checks. Full sync tests also run in adjacent worktrees."""
import importlib.util
import json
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
    def test_domain_validation(self):
        for text in ['x.example\n--new', 'test;echo', '*.example', 'example.com,other']:
            with self.assertRaises(ValueError):
                sync.domain(text)

    def test_unknown_strategy_never_silently_translated(self):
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
            for name in ('profiles/domains.json','profiles/zapret.json','profiles/services.json',
                         'profiles/lists/vercel-ipv4.txt','resources/cloudfront-ipv4.txt',
                         'resources/cloudflare-ipv4.txt'):
                (repo / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(REPO / name, repo / name)
            path = repo / 'profiles/domains.json'
            domains = json.loads(path.read_text())
            domains['instagram'].append('images.example.org')
            domains['rutracker'].append('downloads.example.org')
            path.write_text(json.dumps(domains))
            files = sync.compile_rules(repo)
            data = json.loads(files['shared-rules.json'])
            self.assertIn('images.example.org', data['social'])
            self.assertIn('images.example.org', data['quic'])
            self.assertIn('/images.example.org/', files['dns-select.conf'])
            self.assertIn('^downloads.example.org', data['web']['names'])
            path = repo / 'profiles/zapret.json'
            options = json.loads(path.read_text())
            options.insert(options.index('--filter-tcp=80'), '--filter-l7=http')
            path.write_text(json.dumps(options))
            with self.assertRaisesRegex(ValueError, 'Unsupported filters'):
                sync.compile_rules(repo)
