"""Verify dnsmasq's actual wildcard precedence without touching public DNS."""
from contextlib import contextmanager
from pathlib import Path
import shutil
import socket
import subprocess
import time
import unittest

CONFIG = Path(__file__).resolve().parents[1] / 'dns-select.conf'
DNSMASQ = shutil.which('dnsmasq')
DIG = shutil.which('dig')


@contextmanager
def resolver(*options):
    with socket.socket() as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
        tcp.bind(('127.0.0.1', 0))
        port = tcp.getsockname()[1]
        udp.bind(('127.0.0.1', port))
    with subprocess.Popen([DNSMASQ, '--no-daemon', '--conf-file=/dev/null', '--bind-interfaces',
                           '--listen-address=127.0.0.1', '--no-resolv', '--no-hosts',
                           f'--port={port}', *options], stderr=subprocess.PIPE, text=True) as server:
        try:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError(server.stderr.read())
                with socket.socket() as sock:
                    sock.settimeout(0.1)
                    if sock.connect_ex(('127.0.0.1', port)) == 0:
                        break
                time.sleep(0.01)
            else:
                raise TimeoutError('dnsmasq did not start')
            yield str(port)
        finally:
            server.terminate()
            server.wait(timeout=3)


@unittest.skipUnless(DNSMASQ and DIG, 'requires dnsmasq and dig')
class MetaDNS(unittest.TestCase):
    def test_exact_cache_exceptions_win_over_groups(self):
        # Two local dnsmasq processes, no requests to external servers.
        with resolver('--address=/#/192.0.2.1') as direct:
            flags = ['--' + line.replace('#15357', '#' + direct)
                     for line in CONFIG.read_text().splitlines()
                     if line.startswith(('local=/', 'server=/rr', 'server=127.'))]
            with resolver(*flags) as selector:
                blocked = ('rr5---sn-u14g55-5m', 'r1---sn-aj5go5-5i', 'r4---sn-aj5go5-53',
                           'rr3---sn-5goeen7y', 'rr4---sn-aj5goc-5j',
                           'rr3---sn-5go7yner', 'rr4---sn-5go7yner', 'rr3---sn-aj5go5-5p',
                           'r1---sn-5goeen7y', 'rr1---sn-5goeen7y', 'r2---sn-aj5goc-5j',
                           'r3---sn-5go7yner', 'rr5---sn-aj5go5-5p')
                denied_neighbors = ('rr3---sn-hxb54vo-3gg6', 'rr4---sn-gvnuxaxjvh-3ggz',
                                    'rr6---sn-gvnuxaxjvh-3ggz')
                for prefix in ('rr1---sn-hxb54vo-3gg6', 'rr2---sn-hxb54vo-3gg6',
                               'rr5---sn-gvnuxaxjvh-3ggz',
                               'rr2---sn-gvnuxaxjvh-3gg6', 'rr4---sn-gvnuxaxjvh-3ggl',
                               'rr4---sn-8ph2xajvh-8vbl', 'rr1---sn-8ph2xajvh-3ggs',
                               'rr1---sn-8ph2xajvh-3ggl', 'rr3---sn-8ph2xajvh-3ggl',
                               'rr1---sn-ug5onuxaxjvh-n8v6', 'redirector', *denied_neighbors,
                               'rr1---sn-aj5go5-53', 'rr5---sn-5go7yner',
                               'rr1---sn-aj5goc-5j', 'rr5---sn-5goeen7y', 'rr4---sn-aj5go5-53',
                               'rr8---sn-gvnuxaxjvh-3ggl', 'rr6---sn-8ph2xajvh-3ggl',
                               'rr3---sn-ug5onuxaxjvh-n8v6', *blocked):
                    with self.subTest(prefix=prefix):
                        answer = subprocess.check_output(
                            [DIG, '@127.0.0.1', '-p', selector, prefix + '.googlevideo.com.',
                             'A', '+noall', '+comments', '+answer', '+time=1', '+tries=1'],
                            text=True, timeout=3)
                        if prefix in blocked or prefix in denied_neighbors:
                            self.assertIn('status: NXDOMAIN', answer)
                        else:
                            self.assertIn('192.0.2.1', answer)
                for prefix in (*blocked, 'rr4---sn-aj5go5-53'):
                    with self.subTest(probe=prefix):
                        probe = subprocess.check_output(
                            [DIG, '@127.0.0.1', '-p', selector, prefix + '.c.youtube.com.',
                             'A', '+noall', '+comments', '+time=1', '+tries=1'], text=True, timeout=3)
                        self.assertIn('status: NXDOMAIN', probe)

    def test_meta_and_steam_resolver_selection(self):
        routes = [line for line in CONFIG.read_text().splitlines() if line.startswith('server=')]
        with resolver('--address=/#/192.0.2.1') as direct, resolver('--address=/#/192.0.2.2') as meta, \
                resolver('--address=/#/192.0.2.3') as steam:
            flags = []
            for line in routes:
                target, port = line.rsplit('#', 1)
                self.assertTrue(target.endswith('127.0.0.1'))
                flags.append('--' + target + '#' + {'15357': direct, '15358': meta, '15359': steam}[port])
            with resolver(*flags) as selector:
                ordinary = ('static.cdninstagram.com', 'outside.example', 'api.steampowered.com',
                            'cdn.steamcontent.com', 'notsteamcommunity.com', 'steamcommunity.com.example')
                pages = ('store.steampowered.com', 'steamcommunity.com', 'www.steamcommunity.com')
                for host in (*ordinary, *pages, 'www.instagram.com',
                             'cdninstagram.com', 'img.cdninstagram.com', 'notstatic.cdninstagram.com',
                             'img.static.cdninstagram.com', 'nested.img.static.cdninstagram.com',
                             'instagram.com', 'facebook.com', 'fbcdn.net', 'fbsbx.com', 'ig.me'):
                    with self.subTest(host=host):
                        result = subprocess.check_output(
                            [DIG, '@127.0.0.1', '-p', selector, host + '.', 'A', '+short',
                             '+time=1', '+tries=1'], text=True, timeout=3).strip()
                        expected = '192.0.2.1' if host in ordinary else '192.0.2.3' if host in pages else '192.0.2.2'
                        self.assertEqual(result, expected)
