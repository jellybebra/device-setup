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
    def test_static_only_on_ordinary_dns(self):
        routes = [line for line in CONFIG.read_text().splitlines() if line.startswith('server=')]
        # Use reserved documentation addresses for the two local answer pools.
        with resolver('--address=/#/192.0.2.1') as direct, resolver('--address=/#/192.0.2.2') as meta:
            flags = []
            for line in routes:
                target, port = line.rsplit('#', 1)
                self.assertTrue(target.endswith('127.0.0.1'))
                flags.append('--' + target + '#' + {'15357': direct, '15358': meta}[port])
            with resolver(*flags) as selector:
                for host in ('static.cdninstagram.com', 'outside.example', 'www.instagram.com',
                             'cdninstagram.com', 'img.cdninstagram.com', 'notstatic.cdninstagram.com',
                             'img.static.cdninstagram.com', 'nested.img.static.cdninstagram.com',
                             'instagram.com', 'facebook.com', 'fbcdn.net', 'fbsbx.com', 'ig.me'):
                    with self.subTest(host=host):
                        result = subprocess.check_output(
                            [DIG, '@127.0.0.1', '-p', selector, host + '.', 'A', '+short',
                             '+time=1', '+tries=1'], text=True, timeout=3).strip()
                        normal = host in ('static.cdninstagram.com', 'outside.example')
                        self.assertEqual(result, '192.0.2.1' if normal else '192.0.2.2')
