"""Relay helpers without importing the discovery controller."""
import ipaddress
import json
import subprocess
import time
from urllib.parse import urlencode

from runtime import Core


class RelayStore:
    """Only the fixed profile and runtime directory are needed by Core."""

    def __init__(self, directory, profile):
        self.directory = directory
        self._profile = profile

    def profile(self):
        return self._profile

    def traffic(self, count, kind):
        # Discovery budgets are unused here. Never let accounting break a probe.
        pass


class ResolutionError(ConnectionError):
    """No usable IPv4 answer from an independent resolver."""


class RouterCore(Core):
    def __init__(self, *args, mark=255, **kwargs):
        self.mark = mark
        super().__init__(*args, **kwargs)

    def configuration(self):
        config = super().configuration()
        config['outbounds'][1]['streamSettings']['sockopt']['mark'] = self.mark
        return config

    def resolve(self, hostname, timeout=5):
        try:
            return str(ipaddress.ip_address(hostname))
        except ValueError:
            pass
        cached = self.cache.get(hostname)
        if cached and cached[1] > time.monotonic():
            return cached[0]

        # Core.request charges DNS to the HTTPS deadline. Leave at least 40%
        # for TLS/HTTP and give Google its turn before the second Cloudflare IP.
        budget = timeout * 0.6
        deadline = time.monotonic() + budget
        query = urlencode({'name': hostname, 'type': 'A'})
        for name, ip, path in (
            ('cloudflare-dns.com', '1.1.1.1', '/dns-query'),
            ('dns.google', '8.8.8.8', '/resolve'),
            ('cloudflare-dns.com', '1.0.0.1', '/dns-query'),
        ):
            remaining = deadline - time.monotonic()
            if remaining < 0.1:
                break
            try:
                reply = self.request(
                    self.maintenance_port, f'https://{name}{path}?{query}',
                    timeout=min(budget / 2, remaining),
                    extra=['--connect-to', f'{name}:443:{ip}:443', '-H', 'Accept: application/dns-json'])
                if not reply['ok'] or reply['http'] != 200:
                    continue
                answer = json.loads(reply['body'])
                if not isinstance(answer, dict) or answer.get('Status') != 0:
                    continue
                record = next(a for a in answer['Answer'] if a['type'] == 1)
                address = str(ipaddress.IPv4Address(record['data']))
                ttl = max(30, min(int(record.get('TTL', 60)), 600))
                self.cache[hostname] = address, time.monotonic() + ttl
                return address
            except (ValueError, KeyError, TypeError, StopIteration, OSError, subprocess.TimeoutExpired):
                continue
        raise ResolutionError('No valid DoH response')

    def outbound(self, node):
        config = super().outbound(node)
        config['streamSettings'].setdefault('sockopt', {})['mark'] = self.mark
        return config


class DataLock:
    def __init__(self, directory):
        import fcntl
        self.stream = (directory / 'service.lock').open('a')
        try:
            fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise RuntimeError('Сервис с этой папкой данных уже запущен') from None

    def close(self):
        self.stream.close()
