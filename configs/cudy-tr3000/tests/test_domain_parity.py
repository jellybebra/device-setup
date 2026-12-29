"""Compare the mixed V2DPI service catalog with generated LAN rules offline."""
import ipaddress
import json
from pathlib import Path
import tempfile
import unittest

if __package__:
    from .test_routing import render
else:
    from test_routing import render

CATALOG = Path(__file__).resolve().parents[4] / 'V2DPI/profiles/services.json'

# Existing PassWall2 suffix matches also cover child hosts. V2DPI is exact.
CUDY_SUFFIXES = {
    'ai.studio', 'aistudio.google.com', 'accounts.google.com',
    'waa-pa.clients6.google.com', 'generativelanguage.googleapis.com',
    'daily-cloudcode-pa.googleapis.com', 'alkalimakersuite-pa.clients6.google.com',
    'webchannel-alkalimakersuite-pa.clients6.google.com',
    'alkalimakersuiteapplets.pa.clients6.google.com',
}


@unittest.skipUnless(CATALOG.is_file(), 'requires adjacent V2DPI')
class DomainParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            cls.router = render(Path(tmp))
        cls.services = json.loads(CATALOG.read_text())
        cls.groups = json.loads(CATALOG.with_name('domains.json').read_text())

    def desktop(self, key, field):
        rule = self.services[key]
        self.assertEqual(set(rule), {field, 'outbound'}, key)
        self.assertEqual(rule['outbound'], 'vless', key)
        values = rule[field]
        values = values if isinstance(values, list) else [values]
        return [host for v in values for host in (self.groups[v[1:]] if v.startswith('@') else [v])]

    def lan(self, key):
        self.assertEqual(self.router['split.' + key], 'vpn')
        self.assertEqual(self.router[key + '.network'], 'tcp,udp')
        self.assertNotIn(key + '.port', self.router)
        return self.router[key + '.domain_list'].splitlines()

    def test_google_names_and_suffix_scope(self):
        names = self.desktop('google', 'domain')
        self.assertIn('accounts.google.com', names)
        self.assertIn('www.googleapis.com', names)
        self.assertNotIn('play.googleapis.com', names)
        self.assertTrue(CUDY_SUFFIXES <= set(names))
        expected = [('domain:' if h in CUDY_SUFFIXES else 'full:') + h
                    for h in names]
        self.assertCountEqual(self.lan('AIStudio'), expected)

    def test_telegram_chat_and_file_endpoints(self):
        # Native clients can contact a DC without making any DNS query.
        self.assertCountEqual(self.lan('Telegram'), ['geosite:telegram'] +
                              ['domain:' + h for h in self.groups['telegram']])
        self.assertCountEqual(self.router['Telegram.ip_list'].splitlines(),
                              ['geoip:telegram'] + self.desktop('telegram', 'ip_cidr'))
        networks = [ipaddress.ip_network(n) for n in self.desktop('telegram', 'ip_cidr')]
        # Include both previously issued peers and help.getConfig on 2026-12-27.
        for peer in ('149.154.167.41', '149.154.167.51', '149.154.167.91', '149.154.167.92',
                     '149.154.167.222', '149.154.167.223', '149.154.165.120', '149.154.166.120',
                     '149.154.175.53', '149.154.175.56', '91.108.56.113', '95.161.76.100'):
            with self.subTest(peer=peer):
                self.assertTrue(any(ipaddress.ip_address(peer) in net for net in networks))

    def test_ai_notion_and_cdn_scope(self):
        names = self.desktop('tunnelDomains', 'domain_suffix')
        # auth0.openai.com is covered by openai.com. Unrelated tenants are not.
        self.assertIn('domain:openai.com', self.lan('AI'))
        self.assertNotIn('domain:auth0.com', self.lan('AI'))
        self.assertTrue(set(self.groups['telegram']) <= set(names))
        # Cudy deliberately limits the OpenAI CDN rule to the observed host.
        expected = [('full:' if h == 'cdn.openaimerge.com' else 'domain:') + h
                    for h in names if h not in self.groups['telegram']]
        self.assertCountEqual(self.lan('AI') + self.lan('Notion'), expected)

    def test_exact_services(self):
        for desktop, lan in [('twitchApi', 'TwitchPlayback'), ('office', 'OfficeSetup')]:
            with self.subTest(service=desktop):
                self.assertCountEqual(self.lan(lan), ['full:' + h for h in self.desktop(desktop, 'domain')])

    def test_portwatch_uses_real_dns_and_the_exact_https_rule(self):
        names = self.groups['portwatch']
        self.assertEqual(self.router['split.PortWatch'], '_direct')
        self.assertEqual(self.router['split.PortWatch_fakedns'], '0')
        self.assertEqual(self.router['PortWatch.domain_list'].splitlines(), ['full:' + h for h in names])
        routes = [r for r in self.services['zapretWeb'] if '@portwatch' in r.get('domain', [])]
        self.assertEqual([(r['network'], r['port'], r.get('outbound', r.get('action'))) for r in routes],
                         [('udp', 443, 'reject'), ('tcp', 443, 'dpi')])
        self.assertEqual([r for r in self.services['tunnelWeb'] if '@portwatch' in r['domain']],
                         [{'domain': ['@portwatch'], 'outbound': 'vless'}])

    def test_fluxer_signaling_only(self):
        self.assertEqual(self.services['fluxerSignaling'],
                         dict(domain_suffix='fluxer.media', network='tcp', port=443, outbound='vless'))
        self.assertEqual(self.router['split.FluxerSignal'], 'vpn')
        self.assertEqual(self.router['FluxerSignal.network'], 'tcp')
        self.assertEqual(self.router['FluxerSignal.port'], '443')
        self.assertEqual(self.router['FluxerSignal.domain_list'], 'domain:fluxer.media')
