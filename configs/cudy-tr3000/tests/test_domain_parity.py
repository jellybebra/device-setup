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

# Telegram is maintained by geosite/geoip on Cudy rather than a local list.
GEO_TELEGRAM = {
    'telegram.org', 't.me', 'telegram.me', 'telegram.dog', 'tdesktop.com',
    'telegra.ph', 'telesco.pe', 'telegram-cdn.org', 'telegramdownload.com',
}
# The Cudy AI Studio rule includes API and login traffic. Web Gemini has
# separate requirements and needs a LAN test before changing its exit.
DESKTOP_ONLY = {
    'gemini.google.com', 'geminiweb-pa.clients.google.com',
    'geminiweb-pa.clients6.google.com', 'gemini.gstatic.com',
}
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

    def desktop(self, key, field):
        rule = self.services[key]
        self.assertEqual(set(rule), {field, 'outbound'}, key)
        self.assertEqual(rule['outbound'], 'vless', key)
        values = rule[field]
        return values if isinstance(values, list) else [values]

    def lan(self, key):
        self.assertEqual(self.router['split.' + key], 'vpn')
        self.assertEqual(self.router[key + '.network'], 'tcp,udp')
        self.assertNotIn(key + '.port', self.router)
        return self.router[key + '.domain_list'].splitlines()

    def test_google_names_and_suffix_scope(self):
        names = self.desktop('google', 'domain')
        self.assertTrue(DESKTOP_ONLY | CUDY_SUFFIXES <= set(names))
        expected = [('domain:' if h in CUDY_SUFFIXES else 'full:') + h
                    for h in names if h not in DESKTOP_ONLY]
        self.assertCountEqual(self.lan('AIStudio'), expected)

    def test_telegram_chat_and_file_endpoints(self):
        # Native clients can contact a DC without making any DNS query.
        self.assertEqual(self.lan('Telegram'), ['geosite:telegram'])
        self.assertEqual(self.router['Telegram.ip_list'], 'geoip:telegram')
        networks = [ipaddress.ip_network(n) for n in self.desktop('telegram', 'ip_cidr')]
        # Include both previously issued peers and help.getConfig on 2026-12-27.
        for peer in ('149.154.167.41', '149.154.167.51', '149.154.167.91', '149.154.167.92',
                     '149.154.167.222', '149.154.167.223', '149.154.165.120', '149.154.166.120',
                     '149.154.175.53', '149.154.175.56', '91.108.56.113'):
            with self.subTest(peer=peer):
                self.assertTrue(any(ipaddress.ip_address(peer) in net for net in networks))

    def test_ai_notion_and_cdn_scope(self):
        names = self.desktop('tunnelDomains', 'domain_suffix')
        self.assertTrue(GEO_TELEGRAM <= set(names))
        # Cudy deliberately limits the OpenAI CDN rule to the observed host.
        expected = [('full:' if h == 'cdn.openaimerge.com' else 'domain:') + h
                    for h in names if h not in GEO_TELEGRAM]
        self.assertCountEqual(self.lan('AI') + self.lan('Notion'), expected)

    def test_exact_services(self):
        for desktop, lan in [('twitchApi', 'TwitchPlayback'), ('office', 'OfficeSetup'),
                             ('portwatch', 'PortWatch')]:
            with self.subTest(service=desktop):
                self.assertCountEqual(self.lan(lan), ['full:' + h for h in self.desktop(desktop, 'domain')])

    def test_fluxer_signaling_only(self):
        self.assertEqual(self.services['fluxerSignaling'],
                         dict(domain_suffix='fluxer.media', network='tcp', port=443, outbound='vless'))
        self.assertEqual(self.router['split.FluxerSignal'], 'vpn')
        self.assertEqual(self.router['FluxerSignal.network'], 'tcp')
        self.assertEqual(self.router['FluxerSignal.port'], '443')
        self.assertEqual(self.router['FluxerSignal.domain_list'], 'domain:fluxer.media')
