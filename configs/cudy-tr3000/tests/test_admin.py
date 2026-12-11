"""Offline recovery, transfer and health checks with fake SSH and networking."""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


with patch.dict(sys.modules, paramiko=Mock(SSHException=OSError)):
    recovery = sys.modules['recover_lan'] = load('recover_lan')
    router = load('router')
    reboot = load('reboot-verify')


class AdminTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_upload_checks_source_and_stages_until_complete(self):
        ssh = Mock()
        source = self.root / 'local'
        target = self.root / "router's config"
        target.write_bytes(b'old')
        target.chmod(0o750)
        with self.assertRaises(FileNotFoundError):
            router.upload(ssh, source, str(target))
        ssh.open_session.assert_not_called()
        source.write_bytes(b'new')
        channel = ssh.open_session.return_value
        channel.recv_exit_status.return_value = 0
        channel.makefile_stderr.return_value.read.return_value = b''
        router.upload(ssh, source, str(target))
        shell = channel.exec_command.call_args.args[0]
        self.assertNotEqual(subprocess.run(['sh', '-c', shell], input=b'ne').returncode, 0)
        self.assertEqual(target.read_bytes(), b'old')
        subprocess.run(['sh', '-c', shell], input=b'new', check=True)
        self.assertEqual(target.read_bytes(), b'new')
        self.assertEqual(target.stat().st_mode & 0o777, 0o750)
        self.assertEqual(set(self.root.iterdir()), {source, target})

    def test_failed_download_keeps_previous_backup(self):
        ssh = Mock()
        channel = ssh.open_session.return_value
        channel.recv.side_effect = [b'partial', b'']
        channel.recv_exit_status.return_value = 1
        channel.makefile_stderr.return_value.read.return_value = b'failed'
        backup = self.root / 'backup'
        backup.write_bytes(b'old')
        with self.assertRaises(RuntimeError):
            router.download(ssh, 'missing', backup)
        self.assertEqual(backup.read_bytes(), b'old')
        self.assertEqual(list(self.root.iterdir()), [backup])

    def test_stale_trigger_discarded_and_new_one_consumed(self):
        signal = self.root / 'recovery-go'
        signal.touch()
        with patch.object(recovery.time, 'sleep', side_effect=lambda _: signal.touch()) as sleep:
            recovery.wait_for_signal(self.root)
        sleep.assert_called_once()
        self.assertFalse(signal.exists())
        self.assertFalse((self.root / 'recovery-ready').exists())

    def test_static_adapter_never_reconfigured(self):
        with patch.object(recovery, 'run', side_effect=RuntimeError('static')) as run:
            with self.assertRaisesRegex(RuntimeError, 'static'), recovery.temporary_address('LAN'):
                self.fail('unexpected recovery')
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][0], 'powershell.exe')

    def test_renew_failure_propagates(self):
        with patch.object(recovery, 'run', side_effect=[None, None, None, RuntimeError('renew')]) as run:
            with self.assertRaisesRegex(RuntimeError, 'renew'), recovery.temporary_address('LAN'):
                pass
        self.assertEqual(run.call_args_list[-2].args[0][-1], 'source=dhcp')
        self.assertEqual(run.call_args.args[0], ['ipconfig', '/renew', 'LAN'])

    def test_existing_authorized_keys_survive_reruns(self):
        board = '{"board_name":"cudy,tr3000-256mb-v1"}'
        with patch.object(recovery, 'connect'), patch.object(recovery.time, 'sleep'), \
                patch.object(recovery, 'command', return_value=board) as command:
            recovery.restore_router(self.root, 'test', Mock(), 'newkey')
        _, shell, data = command.call_args_list[1].args
        keys = self.root / 'authorized_keys'
        keys.write_text('oldkey')
        for _ in range(2):
            subprocess.run(['sh', '-c', shell.replace('/etc/dropbear', '.')], cwd=self.root,
                           input=data, text=True, check=True)
        self.assertEqual(keys.read_text().splitlines(), ['oldkey', 'newkey'])

    def test_reboot_rejects_unchanged_boot_id(self):
        with patch.object(reboot, 'command', return_value='1' * 32), \
                patch.object(reboot.time, 'sleep'), patch.object(reboot.time, 'monotonic', side_effect=[0, 1, 200]), \
                self.assertRaisesRegex(SystemExit, 'New boot'):
            reboot.verify(self.root, Mock())

    def test_reboot_fails_when_services_never_start(self):
        results = ['1' * 32, '', '2' * 32] + [''] * 30
        with patch.object(reboot, 'command', side_effect=results), patch.object(reboot.time, 'sleep'), \
                self.assertRaisesRegex(SystemExit, 'did not start'):
            reboot.verify(self.root, Mock())

    def test_reboot_saves_failed_smoke_output(self):
        results = ['1' * 32, '', '2' * 32, 'ready\n', 'details\nsmoke_exit=1\n']
        with patch.object(reboot, 'command', side_effect=results), patch.object(reboot.time, 'sleep'), \
                self.assertRaisesRegex(SystemExit, 'smoke checks'):
            reboot.verify(self.root, Mock())
        self.assertEqual((self.root / 'smoke-after-reboot.txt').read_text(), results[-1])

    def test_smoke_wrapper_preserves_status_and_log(self):
        wrapper = reboot.SMOKE.replace('/root/', './').replace('/tmp/', './')
        for status in (0, 1):
            (self.root / 'cudy-smoke.sh').write_text(f'echo smoke-details >&2\nexit {status}\n')
            result = subprocess.run(['sh', '-c', 'ip() { :; }; uptime() { :; }; ' + wrapper],
                                    cwd=self.root, text=True, capture_output=True, check=True)
            self.assertEqual(result.stdout, f'smoke-details\n\nsmoke_exit={status}\n')

    def test_exit_and_queue_checks(self):
        mocks = """
ip() { case "$*" in *cdn-cgi/trace) curl "$@";; esac; }
pidof() { echo 123; }
free() { :; }
curl() {
    case "$*" in
        *--proxy*) echo "loc=$VPN";;
        *cdn-cgi/trace) echo "loc=$DIRECT"; return "$STATUS";;
        *x.com/*) echo 'https://abs.twimg.com/a.js' > "$x_home";;
    esac
}
"""
        for script in ('smoke.sh', 'forwarding-smoke.sh'):
            source = (ROOT / script).read_text().replace('/proc/net/netfilter/nfnetlink_queue', 'queues')
            source = source.replace('/etc/netns/', './').replace('/var/run/netns/', './')
            for direct, vpn, status, queues, ok in [
                    ('RU', 'DE', 0, '300 325', True), ('RU', 'NL', 0, '300 325', True),
                    ('NL', 'DE', 0, '300 325', False), ('RU', 'DE', 1, '300 325', False),
                    ('RU', 'RU', 0, '300 325', script != 'smoke.sh'),
                    ('RU', 'DE', 0, '325', script != 'smoke.sh')]:
                with self.subTest(script=script, direct=direct, vpn=vpn, status=status, queues=queues):
                    (self.root / 'queues').write_text(queues.replace(' ', '\n') + '\n')
                    env = {'DIRECT': direct, 'VPN': vpn, 'STATUS': str(status)}
                    result = subprocess.run(['sh', '-c', mocks + source], cwd=self.root,
                                            env=env, text=True, capture_output=True)
                    self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
