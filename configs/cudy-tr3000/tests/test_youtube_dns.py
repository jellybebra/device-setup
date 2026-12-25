"""Offline DNS policy and bounded nft repairs, with no external commands."""
import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


path = Path(__file__).resolve().parents[1] / 'youtube_dns.py'
spec = importlib.util.spec_from_file_location('youtube_dns', path)
dns = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dns)

NAME = 'rr4---sn-8ph2xajvh-3ggl.googlevideo.com.'
ALIAS = 'rr4.sn-8ph2xajvh-3ggl.googlevideo.com.'
ANSWER = f'{NAME} 1580 IN CNAME {ALIAS}\n{ALIAS} 3600 IN A 1.1.1.1'


class YouTubeDnsTests(unittest.TestCase):
    def setUp(self):
        self.startup = self.enterContext(patch.object(dns, 'STARTUP'))
        self.startup.is_file.return_value = False
        self.answers = {NAME: ANSWER}
        self.blocked = set(dns.BLOCKED)
        self.elements = []
        self.adds = []
        self.status = 'NXDOMAIN'
        self.clock = self.enterContext(patch.object(dns.time, 'monotonic', return_value=100))
        self.output = self.enterContext(patch('builtins.print'))
        self.run = self.enterContext(patch.object(dns, 'run', side_effect=self.command))

    def command(self, *args):
        if args[0] == 'dig':
            self.assertEqual(args[1:4], ('@127.0.0.1', '-p', '2004'))
            name = args[4]
            blocked = name in self.blocked
            code = self.status if blocked else 'NOERROR'
            rows = '' if blocked else self.answers[name]
            return f';; ->>HEADER<<- opcode: QUERY, status: {code}, id: 1\n;; ANSWER SECTION:\n{rows}\n'
        self.assertEqual(args[3:6], ('inet', 'fw4', 'youtube_video_v4'))
        if args[:3] == ('nft', 'list', 'set'):
            entries = ',\n'.join(f'{ip} expires 2m4s' for ip in self.elements)
            return 'type ipv4_addr\ntimeout 30m\n' + ('elements = { ' + entries + ' }' if entries else '')
        self.assertEqual(args[:3], ('nft', 'add', 'element'))
        self.adds.append(args[6:])
        self.elements.append(args[7])
        return ''

    def test_default_reports_missing_without_writes_or_addresses(self):
        self.elements = ['11.1.1.1']
        self.assertFalse(dns.check())
        self.assertNotIn('1.1.1.1', str(self.output.call_args))
        self.assertEqual(self.adds, [])
        self.assertTrue(all(any(call.args[4] == name for call in self.run.call_args_list)
                            for name in dns.BLOCKED))

    def test_regional_dns_checks_all_exceptions_and_neighbors_before_any_repair(self):
        config = (path.parent / 'dns-select.conf').read_text().splitlines()
        line, = [v for v in config if v.startswith('server=/rr1---sn-')]
        self.assertEqual({name + '.' for name in line.split('/')[1:-1]}, set(dns.REGIONAL))
        self.elements = ['1.1.1.1']
        expected = ('1.0.0.1', '8.8.8.8', '9.9.9.9')
        for name, ip in zip(dns.REGIONAL, expected, strict=True):
            self.answers[name] = f'{name} 90 IN A {ip}'
        self.assertEqual(set(dns.REGIONAL_BLOCKED), {
            'rr2---sn-hxb54vo-3gg6.googlevideo.com.',
            'rr3---sn-gvnuxaxjvh-3gg6.googlevideo.com.',
        })
        self.blocked.update(dns.REGIONAL_BLOCKED)
        self.assertFalse(dns.check(regional=True))
        self.assertEqual(self.adds, [])
        for neighbor in dns.REGIONAL_BLOCKED:
            self.blocked.remove(neighbor)
            self.answers[neighbor] = f'{neighbor} 90 IN A 8.8.8.8'
            self.assertFalse(dns.check(repair=True, regional=True))
            self.assertEqual(self.adds, [])
            self.blocked.add(neighbor)
        self.assertTrue(dns.check(repair=True, regional=True))
        self.assertEqual([row[1:4] for row in self.adds],
                         [(ip, 'timeout', '90s') for ip in sorted(expected)])
        self.assertTrue(dns.check(regional=True))

    def test_optional_startup_policy_checks_both_groups_and_only_repairs_backup(self):
        self.startup.is_file.return_value = True
        self.blocked.update([NAME, NAME.replace('3ggl', '3ggs')])
        backup = NAME.replace('8ph2xajvh-3ggl', 'ug5onuxaxjvh-n8v6')
        self.answers[backup] = f'{backup} 70 IN A 8.8.8.8'
        self.assertTrue(dns.check(repair=True))
        self.assertEqual(self.adds, [('{', '8.8.8.8', 'timeout', '70s', '}')])
        self.blocked.remove(NAME)
        self.assertFalse(dns.check(repair=True))
        self.assertEqual(len(self.adds), 1)

    def test_dns_repair_refuses_unknown_names(self):
        with self.assertRaises(ValueError):
            dns.allowed('rr2---sn-hxb54vo-3gg6.googlevideo.com.')
        self.run.assert_not_called()

    def test_repair_only_missing_honors_alias_ttl_and_is_idempotent(self):
        self.elements = ['8.8.8.8']
        self.answers[NAME] += f'\n{ALIAS} 3600 IN A 8.8.8.8'
        self.clock.side_effect = [100, 104.2, 110]
        self.assertTrue(dns.check(repair=True))
        self.assertTrue(dns.check(repair=True))
        self.assertEqual(self.adds, [('{', '1.1.1.1', 'timeout', '1575s', '}')])

    def test_direct_answers_use_shorter_of_ttl_and_30_minutes(self):
        rr3 = NAME.replace('rr4', 'rr3')
        self.answers = {NAME: f'{NAME} 7200 IN A 1.1.1.1', rr3: f'{rr3} 25 IN A 8.8.8.8'}
        self.assertTrue(dns.check(repair=True, extra_rr=[3]))
        self.assertEqual([add[3] for add in self.adds], ['1800s', '25s'])

    def test_no_repair_on_invalid_dns_or_unrelated_owner(self):
        for answer in ('', ANSWER.replace('1580', '0'), ANSWER.replace('1.1.1.1', '198.18.1.1'),
                       ANSWER.replace('1.1.1.1', '224.0.0.1'), ANSWER.replace(ALIAS, 'cdn.example.com.'),
                       ANSWER + '\nextra.example.com. 123 IN A 8.8.8.8'):
            with self.subTest(answer=answer):
                self.answers[NAME] = answer
                self.assertFalse(dns.check(repair=True))
        self.answers[NAME] = ANSWER
        self.status = 'SERVFAIL'
        self.assertFalse(dns.check(repair=True))
        self.assertEqual(self.adds, [])

    def test_membership_is_rechecked_after_write(self):
        with patch.object(dns, 'members', return_value=set()):
            self.assertFalse(dns.check(repair=True))
        self.assertEqual(len(self.adds), 1)

    def test_command_error_does_not_expose_raw_response(self):
        self.run.side_effect = subprocess.TimeoutExpired(['dig', '1.1.1.1'], 6)
        self.assertFalse(dns.check(repair=True))
        self.assertNotIn('1.1.1.1', str(self.output.call_args))


if __name__ == '__main__':
    unittest.main()
