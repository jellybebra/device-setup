"""Synthetic Cudy routing tests. No network, root or UCI needed."""
import copy
import json
import os
import re
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live_routes as live


def export(host='example.org'):
    return f"""package passwall2
config global 'main'
    option enabled '1'
config shunt_rules 'AI'
    option domain_list 'domain:example.net
domain:{host}'
config nodes 'vpn'
    option protocol 'vless'
    option password 'test private string'
"""


class LiveRoutes(unittest.TestCase):
    def setUp(self):
        self.current = live.snapshot(export())
        self.state = dict(self.current, base=self.current['values'], pins={})
        self.desired = live.snapshot(export('example.com'))
        self.config = {
            'api': {'listen': live.API, 'tag': 'live-api', 'services': ['RoutingService']},
            'dns': {'servers': [{'tag': 'dns-in-AI', 'address': 'https://dns.example.org',
                                 'domains': ['domain:example.net', 'domain:example.org']}]},
            'outbounds': [{'tag': 'AI:exit', 'protocol': 'vless'}],
            'routing': {'rules': [
                {'outboundTag': 'AI:exit', 'inboundTag': ['dns-in-AI']},
                {'outboundTag': 'AI:exit', 'ruleTag': 'AI', 'network': 'tcp,udp',
                 'domains': ['domain:example.net', 'domain:example.org']},
                {'outboundTag': 'direct', 'ruleTag': 'default', 'port': '1-65535'}]}}

    def test_youtube_cache_route_survives_hot_reload(self):
        direct = {'protocol': 'freedom', 'tag': 'direct',
                  'streamSettings': {'sockopt': {'mark': 255}}}
        self.config['outbounds'].append(copy.deepcopy(direct))
        original = copy.deepcopy(self.config)
        self.assertTrue(live.youtube_tls(self.config))
        self.assertFalse(live.youtube_tls(self.config))
        self.assertEqual(self.config['outbounds'][:-1], original['outbounds'])
        target = self.config['outbounds'][-1]
        self.assertEqual(target['protocol'], 'freedom')
        self.assertEqual(target['streamSettings']['sockopt'], direct['streamSettings']['sockopt'])
        self.assertEqual(target['streamSettings']['finalmask']['tcp'], [
            {'type': 'fragment', 'settings': {'packets': 'tlshello', 'lengths': [20, 32], 'delay': 0}}])
        rules = self.config['routing']['rules']
        self.assertEqual(rules[:-2] + rules[-1:], original['routing']['rules'])
        pattern = (r'^rr[0-9]{1,2}---sn-(8ph2xajvh-3ggl|8ph2xajvh-3ggs|'
                   r'8ph2xajvh-8vbl|ug5onuxaxjvh-n8v6)\.googlevideo\.com$')
        self.assertEqual(rules[-2], {'ruleTag': live.YOUTUBE_TAG, 'outboundTag': target['tag'],
                                     'port': '443', 'network': 'tcp',
                                     'domains': ['full:' + h for h in live.YOUTUBE_TCP] + ['regexp:' + pattern]})
        for host in ('rr3---sn-8ph2xajvh-3ggl.googlevideo.com',
                     'rr1---sn-ug5onuxaxjvh-n8v6.googlevideo.com',
                     'rr2---sn-8ph2xajvh-3ggs.googlevideo.com',
                     'rr4---sn-8ph2xajvh-8vbl.googlevideo.com'):
            self.assertRegex(host, pattern)
            self.assertRegex(host.replace('rr', 'rr1'), pattern)
            for other in (host + '.example.org', 'sub.' + host, host[1:], host.replace('rr', 'rr99'),
                          host.replace('.googlevideo.', '.c.youtube.'), 'rr4---sn-aj5go5-53.googlevideo.com'):
                self.assertIsNone(re.search(pattern, other), other)
        candidate, _, _ = live.plan(self.config, self.state, self.desired)
        self.assertFalse(live.youtube_tls(candidate))
        self.assertEqual(candidate['routing']['rules'][-2], rules[-2])

    def test_upgrade_exact_cache_rule_only_if_the_original_matches(self):
        self.config['outbounds'].append({'protocol': 'freedom', 'tag': 'direct'})
        live.youtube_tls(self.config)
        original = copy.deepcopy(self.config)
        self.config['routing']['rules'][-2]['domains'].pop()
        self.assertTrue(live.youtube_tls(self.config))
        self.assertEqual(self.config, original)
        # On the installed LAN profile the TLS regex follows four exact hosts.
        self.config['routing']['rules'][-2]['domains'].pop(-2)
        self.assertTrue(live.youtube_tls(self.config))
        self.assertEqual(self.config, original)
        self.config['routing']['rules'][-2]['domains'][-1] = 'full:example.org'
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            live.youtube_tls(self.config)

    def test_youtube_never_replaces_a_non_direct_exit_or_an_unrelated_rule(self):
        for direct in [{'protocol': 'vless', 'tag': 'direct'},
                       {'protocol': 'freedom', 'tag': 'direct', 'settings': {'fragment': {'length': 10}}}]:
            config = copy.deepcopy(self.config)
            config['outbounds'].append(direct)
            with self.assertRaises(ValueError):
                live.youtube_tls(config)
        self.config['outbounds'].append({'protocol': 'freedom', 'tag': 'direct'})
        self.config['routing']['rules'].insert(0, {'ruleTag': live.YOUTUBE_TAG, 'outboundTag': 'AI:exit'})
        with self.assertRaises(ValueError):
            live.youtube_tls(self.config)

    def test_bodycam_only_bypasses_the_default_udp_interception(self):
        import install_live_routes as installer
        source = ('FWMARK="0x50535732"\nshunt_rules\n' + '\t' * 5 +
                  installer.UDP_DEFAULT + '"\n')
        updated = installer.patch_firewall(source)
        self.assertEqual(installer.patch_firewall(updated), updated)
        self.assertLess(updated.index('shunt_rules'), updated.index(installer.P2P))
        self.assertLess(updated.index(installer.P2P), updated.index(installer.UDP_DEFAULT))
        self.assertIn('iifname "br-lan" udp sport 7777-7785 udp dport 1024-65535', updated)
        self.assertIn('ct mark != 0x50535732 meta mark != 0x50535732', updated)
        self.assertIn('[ "$sid" = acl_default ]', updated)
        with self.assertRaises(ValueError):
            installer.patch_firewall(source * 2)

    def test_existing_installation_preflights_new_outbound_without_touching_running_config(self):
        import install_live_routes as installer
        self.config['outbounds'].append({'protocol': 'freedom', 'tag': 'direct'})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.json'
            path.write_text(json.dumps(self.config))
            checked = []

            def command(*args):
                if args[:2] == ('uci', 'get'):
                    return {'passwall2.main.node': 'split', 'passwall2.main.client_proxy': '1',
                            'passwall2.split.default_node': '_direct'}[args[2]]
                self.assertEqual(args[:4], (live.XRAY, 'run', '-test', '-c'))
                checked.append(json.loads(Path(args[4]).read_text()))

            with patch.object(installer, 'APP', path), patch.object(installer, 'INIT', path), \
                    patch.object(installer, 'TOOL', path), patch.object(installer, 'patch', return_value=('', '')), \
                    patch.object(live, 'CONFIG', path), patch.object(live, 'run', side_effect=command), \
                    patch.object(live, 'verify'), patch.object(live, 'dns_pid'):
                self.assertTrue(installer.check()[1])
                self.assertEqual(json.loads(path.read_text()), self.config)
                self.assertFalse(live.youtube_tls(checked[0]))
                path.write_text(json.dumps(checked[0]))
                self.assertFalse(installer.check()[1])
                self.assertEqual(checked[0], checked[1])

    def test_hot_then_restore(self):
        candidate, servers, changed = live.plan(self.config, self.state, self.desired)
        self.assertEqual(changed, {'domain:example.org', 'domain:example.com'})
        self.assertEqual(servers, 'server=/example.com/127.0.0.1#15353\nserver=/example.org/127.0.0.1#2003\n')
        self.assertEqual(candidate['routing']['rules'][0], self.config['routing']['rules'][0])
        self.assertEqual(candidate['routing']['rules'][-1], self.config['routing']['rules'][-1])
        self.assertNotEqual(candidate['routing']['rules'][1]['ruleTag'], 'AI')
        restored, servers, _ = live.plan(candidate, dict(self.state, values=self.desired['values']), self.current)
        self.assertEqual((restored, servers), (self.config, ''))

    def test_reject_unsafe_or_structural_edits(self):
        self.assertNotIn('private', str(self.state))
        for bad in ['example.net', 'foo/#/127.0.0.1', 'a\nserver=foo', 'sub.example.net', '127.0.0.1']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                live.plan(self.config, self.state, live.snapshot(export(bad)))
        for text in [export().replace('vless', 'freedom'), export().replace('enabled', 'disabled'),
                     export().replace('domain:example.org', 'geosite:telegram')]:
            with self.assertRaises(ValueError):
                live.plan(self.config, self.state, live.snapshot(text))
        bad = copy.deepcopy(self.config)
        bad['dns']['servers'][0]['address'] = 'fakedns'
        with self.assertRaises(ValueError):
            live.plan(bad, self.state, self.desired)

    def test_nft_batch_retains_shared_addresses(self):
        item = ['AI', ['192.0.2.1', '192.0.2.2']]
        with patch.object(live, 'run') as command:
            live.update_sets({'a': item, 'b': item}, {'b': ['AI', ['192.0.2.1', '192.0.2.3']]})
            command.assert_called_once_with('nft', '-f', '-', data=(
                'delete element inet passwall2 psw2_split_AI { 192.0.2.2 }\n'
                'add element inet passwall2 psw2_split_AI { 192.0.2.3 }\n'))

    def test_reload_without_changes_is_a_noop_but_restart_still_works(self):
        args = SimpleNamespace(action='auto')
        with patch.object(live, 'STATE') as state, patch.object(live, 'CONFIG') as config, \
                patch.object(live, 'current', return_value=self.current) as current, \
                patch.object(live, 'verify') as verify, patch.object(live, 'update') as update, \
                patch.dict(os.environ, CUDY_LIVE_RELOAD='1'), patch('builtins.print'):
            state.read_text.return_value = json.dumps(self.state)
            config.read_text.return_value = json.dumps(self.config)
            self.assertIsNone(live.execute(args))
            verify.assert_called_once()
            current.return_value = dict(self.current, shape='another node')
            self.assertEqual(live.execute(args), live.COLD)
            current.return_value = self.current
            del os.environ['CUDY_LIVE_RELOAD']
            self.assertEqual(live.execute(args), live.COLD)
            current.return_value = self.desired
            self.assertIsNone(live.execute(args))
            update.assert_called_once_with(self.config, self.state, self.desired, True)

    def test_full_host_preserves_dns_for_subdomains(self):
        target = copy.deepcopy(self.current)
        target['values']['AI'] += '\nfull:host.example.com'
        _, servers, _ = live.plan(self.config, self.state, target)
        self.assertEqual(servers, 'server=/host.example.com/127.0.0.1#15353\n'
                                  'server=/*.host.example.com/127.0.0.1#2002\n')

    def test_rollback_after_dns_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            servers = Path(tmp) / 'servers'
            servers.write_text('old')
            with patch.object(live, 'SERVERS', servers), patch.object(live, 'verify'), \
                    patch.object(live, 'current', return_value=self.current), \
                    patch.object(live, 'dns_pid'), patch.object(live, 'pin_changes', return_value={'new': []}), \
                    patch.object(live, 'update_sets') as nft, patch.object(live, 'apply_rules') as apply, \
                    patch.object(live, 'reload_dns', side_effect=[RuntimeError('test'), None]) as dns, \
                    patch.object(live, 'commit') as commit:
                with self.assertRaisesRegex(RuntimeError, 'test'):
                    live.update(self.config, self.state, self.desired, external=False)
                commit.assert_not_called()
                self.assertEqual(dns.call_args, call('old'))
                self.assertEqual(nft.call_args_list, [call({}, {'new': []}), call({'new': []}, {})])
                self.assertEqual(apply.call_count, 2)
                self.assertEqual(apply.call_args, call(self.config))


if __name__ == '__main__':
    unittest.main()
