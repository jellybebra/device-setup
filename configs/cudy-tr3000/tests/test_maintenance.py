"""Exercise update rollback and status validation without running router commands."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, call, patch


def load(name):
    source = Path(__file__).resolve().parents[1] / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


update = load('update-cudy')
health = load('cudy-health')


class Maintenance(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.manifest = self.root / 'sysupgrade.conf'
        self.manifest.write_text('/keep\n')
        self.original = self.root / 'router_chain.py'
        self.original.write_bytes(b'old')
        self.original.chmod(0o640)
        self.new = self.root / 'helper'
        self.changes = {self.original: b'new', self.new: b'created'}

    def test_rolls_back_service_files_permissions_and_manifest(self):
        def register(*args, **kwargs):
            self.manifest.write_text('/changed\n')
            self.assertEqual(self.original.read_bytes(), b'new')
            self.assertTrue(self.new.is_file())

        with patch.object(update.subprocess, 'run', side_effect=register), \
                patch.object(update, 'restart', side_effect=[RuntimeError('failed'), None]) as restart, \
                self.assertRaisesRegex(RuntimeError, 'failed'):
            update.install(self.changes, 1234, 99, True, self.manifest)
        self.assertEqual(restart.call_args_list, [call(1234, 99), call(1234, None)])
        self.assertEqual(self.original.read_bytes(), b'old')
        self.assertEqual(self.original.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.manifest.read_text(), '/keep\n')
        self.assertFalse(self.new.exists())

    def test_no_restart_if_backup_fails_or_only_tools_change(self):
        with patch.object(update.subprocess, 'run', side_effect=subprocess.TimeoutExpired('sh', 45)), \
                patch.object(update, 'restart') as restart, self.assertRaises(subprocess.TimeoutExpired):
            update.install(self.changes, 1234, 99, True, self.manifest)
        restart.assert_not_called()
        self.assertEqual(self.original.read_bytes(), b'old')
        with patch.object(update.subprocess, 'run'), patch.object(update, 'restart') as restart:
            update.install({self.new: b'new'}, 1234, 99, False, self.manifest)
        restart.assert_not_called()
        self.assertEqual(self.new.read_bytes(), b'new')

    def test_restart_tolerates_one_unavailable_target(self):
        responses = [Mock(), Mock(returncode=28, stdout='000'), Mock(returncode=0, stdout='200')]
        with patch.object(update.subprocess, 'run', side_effect=responses), patch.object(update, 'ready'):
            update.restart(1234, 99)
        with patch.object(update.subprocess, 'run', return_value=Mock(returncode=28)), \
                patch.object(update, 'ready'), self.assertRaises(RuntimeError):
            update.restart(1234, 99)

    def test_ready_rejects_stale_status_previous_pid_or_unhealthy_trial(self):
        state = {'port': 1234, 'pid': 12, 'core_pid': 13, 'active': 'test', 'updated_at': time.time(),
                 'nodes': [{'healthy': True, 'https': True, 'udp': True}]}
        path = self.root / 'status.json'
        path.write_text(json.dumps(state))
        with patch.object(update.os, 'kill') as check:
            self.assertEqual(update.ready(self.root, 1234, all_nodes=True), state)
            self.assertEqual(check.call_count, 2)
            for change in ({'updated_at': 0}, {'pid': 11}, {'active': None}, {'nodes': [{'healthy': False}]}):
                path.write_text(json.dumps({**state, **change}))
                with patch.object(update.time, 'sleep'), self.assertRaises(RuntimeError):
                    update.ready(self.root, 1234, previous=11, all_nodes=True, timeout=.005)

    def test_health_flags_missing_publisher_and_checks_only_local_dns(self):
        with patch.object(health, 'output', side_effect=subprocess.CalledProcessError(1, 'pgrep')), \
                self.assertRaises(subprocess.CalledProcessError):
            health.dhcp_names()
        with patch.object(health, 'output'), patch.object(Path, 'read_text',
                return_value='192.0.2.1 laptop\n192.0.2.2 untrusted.example.com\n'), \
                patch.object(health, 'resolve', return_value=set()) as resolve, self.assertRaises(ValueError):
            health.dhcp_names()
        resolve.assert_called_once_with(2004, 'laptop.lan')

    def test_trace_retries_one_timeout_and_reports_a_persistent_failure(self):
        timeout = subprocess.CalledProcessError(28, 'curl')
        with patch.dict(health.os.environ, CUDY_DIRECT_COUNTRY='RU'), \
                patch.object(health, 'output', side_effect=[timeout, 'loc=RU', 'loc=DE']), \
                patch('builtins.print') as log:
            self.assertEqual(health.exits(), 'direct=RU VPN=DE')
            log.assert_called_once()
        with patch.object(health, 'output', side_effect=['loc=RU', timeout, timeout]), \
                patch('builtins.print'), self.assertRaisesRegex(ValueError, 'VPN curl exit 28'):
            health.exits()
