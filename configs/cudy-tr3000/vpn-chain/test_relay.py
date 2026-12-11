"""Exercise the actual relay without sockets, curl, Xray or private files."""
import json
import pathlib
import sys
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'reality-finder-archive' / 'src')]
from chain_support import RelayStore, ResolutionError
from router_chain import ChainCore, Priority, probe, record_switch, refresh_routes, serve


def fake_core():
    core = ChainCore.__new__(ChainCore)
    core.interface, core.mark = 'wan', 255
    core.routes, core.cache, core.selected = {}, {}, None
    core.api, core.job = Mock(), Mock()
    core.maintenance_port = 1001
    core.lock = threading.RLock()
    core.store = RelayStore(HERE, {'port': 1002})
    return core


class RelayProbes(unittest.TestCase):
    def test_cloudflare_timeout_leaves_time_for_google_and_https(self):
        core = fake_core()
        clock = 0
        requests = []

        def fake_curl(args, **kwargs):
            nonlocal clock
            timeout = float(args[args.index('--max-time') + 1])
            url = args[args.index('--write-out') - 1]
            requests.append((url, timeout, args[args.index('--connect-to') + 1]))
            child = Mock(returncode=0)
            body, status = '', 200
            if url.startswith('https://cloudflare-dns.com/'):
                clock += timeout
                child.returncode = 28
                status = 0
            elif url.startswith('https://dns.google/'):
                clock += timeout
                body = json.dumps({'Status': 0, 'Answer': [{'type': 1, 'data': '192.0.2.1', 'TTL': 60}]})
            else:
                status = 204
            child.communicate.return_value = ((body + '\n__META__' + json.dumps({'http_code': status})).encode(), b'')
            return child

        with patch('runtime.time.monotonic', side_effect=lambda: clock), \
                patch('runtime.subprocess.Popen', side_effect=fake_curl), \
                patch('storage.sqlite3.connect', side_effect=AssertionError('unexpected database')):
            self.assertTrue(core.request(2001, 'https://www.example.com/', timeout=4)['ok'])
            self.assertEqual(core.resolve('www.example.com'), '192.0.2.1')
        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[0][0], 'https://cloudflare-dns.com/dns-query?name=www.example.com&type=A')
        self.assertEqual(requests[1][0], 'https://dns.google/resolve?name=www.example.com&type=A')
        self.assertEqual(requests[1][2], 'dns.google:443:8.8.8.8:443')
        self.assertEqual(requests[2][2], 'www.example.com:443:192.0.2.1:443')
        self.assertGreaterEqual(requests[2][1], 1.5)
        self.assertLessEqual(sum(t for _, t, _ in requests), 4)

    def test_malformed_and_unsuccessful_answers_do_not_poison_cache(self):
        core = fake_core()
        payload = '{"Status":0,"Answer":[{"type":1,"data":"192.0.2.2"}]}'
        core.request = Mock(side_effect=[
            {'ok': False, 'http': 200, 'body': payload},
            {'ok': True, 'http': 200, 'body': 'invalid'},
            {'ok': True, 'http': 200, 'body': '{"Status":3}'},
        ])
        with self.assertRaises(ResolutionError):
            core.resolve('example.com')
        self.assertEqual(core.cache, {})
        self.assertEqual(core.resolve('192.0.2.3'), '192.0.2.3')

    @patch('router_chain.udp_query')
    def test_probe_classifies_only_exhausted_transports(self, udp):
        core = fake_core()
        udp.return_value = {'ok': True}
        core.request = Mock(side_effect=ResolutionError('private detail'))
        self.assertEqual(probe(core, 2001, 4), (False, True, ('dns',)))
        core.request.side_effect = [ResolutionError(), {'ok': True, 'http': 204}]
        self.assertEqual(probe(core, 2001, 4), (True, True, ()))
        udp.side_effect = TimeoutError()
        core.request.side_effect = [{'ok': True, 'http': 500}, TimeoutError()]
        self.assertEqual(probe(core, 2001, 4), (False, False, ('https', 'udp')))


class RelayRotation(unittest.TestCase):
    def setUp(self):
        self.nodes = [{'name': 'private', 'outbound': {'settings': {'address': 'vpn.example.com'}}}]
        self.core = fake_core()
        self.core.routes = {0: {'address': '192.0.2.1', 'port': 2001}}
        self.core.resolve = Mock(return_value='192.0.2.2')
        self.policy = Priority(1)
        self.policy.states[0].observe(True, True, 0)
        self.policy.states[0].observe(True, True, 1)

    def refresh(self):
        return refresh_routes(self.core, self.nodes, self.policy, threading.Event())

    def test_block_before_removing_selected_and_require_two_new_successes(self):
        self.core.selected, self.policy.active = '0', 0
        self.assertEqual(self.refresh(), {})
        self.core.api.assert_not_called()
        self.core.resolve.assert_not_called()
        self.core.cache['vpn.example.com'] = ('192.0.2.1', 600)
        state = self.policy.states[0]
        state.observe(False, True, 2)
        state.observe(False, True, 3)
        state.issues = ('https',)
        changes = []
        with patch('builtins.print') as output:
            record_switch(self.core, self.policy, self.nodes, self.policy.choose(3), changes)
        self.assertNotIn('private', output.call_args.args[0])
        self.assertEqual(changes[0]['issues'], ('https',))
        self.assertEqual(self.core.cache, {})
        self.assertEqual(self.refresh(), {})
        calls = self.core.api.call_args_list
        self.assertEqual(calls[0].args, ('bo', '-b', 'managed', 'blocked'))
        self.assertEqual(calls[1].args, ('rmo', 'n-0'))
        self.assertEqual(calls[2].args, ('ado',))
        self.assertEqual(self.core.routes[0]['address'], '192.0.2.2')
        self.policy.states[0].observe(True, True, 4)
        self.assertIsNone(self.policy.choose(4))
        self.policy.states[0].observe(True, True, 5)
        self.assertEqual(self.policy.choose(5), 0)

    def test_failed_standby_add_cannot_inherit_healthy_state(self):
        self.core.api.side_effect = [None, RuntimeError('private details')]
        self.assertEqual(self.refresh(), {'private': 'prepare'})
        self.assertIsNone(self.core.routes[0]['address'])
        self.assertIsNone(self.policy.choose(2))
        self.core.api.side_effect = [RuntimeError('already removed'), None]
        self.assertEqual(self.refresh(), {})
        self.assertEqual(self.core.routes[0]['port'], 2001)
        self.assertIsNone(self.policy.choose(3))

    def test_service_loop_bounds_diagnostics_and_never_opens_sqlite(self):
        config = {'nodes': self.nodes, 'profile': {'port': 1002}, 'xray': 'unused', 'sha256': 'unused'}
        self.nodes[0]['outbound']['protocol'] = 'vless'
        core = self.core
        core.start, core.stop = Mock(), Mock()
        core.generation, core.process, core.profile = 1, Mock(pid=123), config['profile']
        stop, status = Mock(), Mock()
        stop.is_set.side_effect = lambda: status.call_count >= 80
        good, bad = (True, True, ()), (False, True, ('dns',))
        with patch('router_chain.load_private', return_value=config), \
                patch('router_chain.threading', Event=Mock(return_value=stop)), \
                patch('router_chain.DataLock'), patch('router_chain.signal.signal'), \
                patch('router_chain.ChainCore', return_value=core), patch('router_chain.free_port', return_value=2001), \
                patch('router_chain.probe', side_effect=[good, good, bad, bad] * 20), \
                patch('router_chain.write_status', status), patch('builtins.print'), \
                patch('storage.sqlite3.connect', side_effect=AssertionError('unexpected database')):
            serve(None, MagicMock())
        result = json.loads(json.dumps(status.call_args.args[1]))
        self.assertIsNone(result['active'])
        self.assertEqual(len(result['events']), 32)
        self.assertEqual(len(result['changes']), 20)
        self.assertEqual(result['changes'][-1]['issues'], ['dns'])
        self.assertEqual(result['nodes'][0]['issues'], ['dns'])
        self.assertNotIn('vpn.example.com', json.dumps(result))
