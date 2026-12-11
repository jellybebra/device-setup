"""Exercise sysupgrade registration against a disposable router filesystem."""
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = r"""
sysupgrade() {
    test "$1" = -l || return 2
    echo 'private output' >&2
    echo /etc/config/passwall2
    test ! -f broken || return 1
    test ! -f ignored || return 0
    while IFS= read -r line; do
        case "$line" in
            /*/) find ".${line%/}" \( -type f -o -type l \) -print | sed 's/^\.//' ;;
            /*) printf '%s\n' "$line" ;;
        esac
    done <etc/sysupgrade.conf
}
"""


class CudyBackup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.install('/etc/sysupgrade.conf', '# keep this\n/user/unknown')
        self.config.chmod(0o640)
        self.install('/root/cudy-backup.sh')
        self.install('/etc/config/passwall2')

    def install(self, path, value='private contents'):
        destination = self.root / path.lstrip('/')
        destination.parent.mkdir(exist_ok=True, parents=True)
        destination.write_text(value)
        return destination

    def run_helper(self, *args):
        source = (ROOT / 'cudy-backup.sh').read_text().replace('\nroot=\n', '\nroot=.\n')
        result = subprocess.run(['sh', '-c', MANIFEST + source, 'test', *args], cwd=self.root,
                                capture_output=True, text=True)
        self.assertNotIn('private', result.stdout + result.stderr)
        self.assertEqual(list(self.config.parent.glob('sysupgrade.conf.*')), [])
        return result

    def test_check_is_read_only_and_register_preserves_unknown_settings(self):
        for path in ('/opt/zapret2/lua/youtube-window.lua', '/opt/xray/xray',
                     '/etc/nftables.d/33-youtube-video.nft', '/etc/init.d/youtube-window',
                     '/root/cudy-health.py', '/root/youtube_dns.py'):
            self.install(path)
        original = self.config.read_bytes()
        self.assertNotEqual(self.run_helper().returncode, 0)
        self.assertEqual(self.config.read_bytes(), original)
        result = self.run_helper('--register')
        self.assertEqual(result.returncode, 0, result.stderr)
        registered = self.config.read_text()
        self.assertTrue(registered.startswith(original.decode() + '\n'))
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o640)
        self.assertIn('/opt/zapret2/\n', registered)
        self.assertIn('/opt/xray/\n', registered)
        self.assertIn('/root/youtube_dns.py\n', registered)
        self.assertIn('/etc/nftables.d/33-youtube-video.nft\n', registered)
        self.assertNotIn('/etc/config/passwall2', registered)
        self.assertNotIn('/etc/vpn-chain/', registered)
        self.assertNotIn('/root/cudy-smoke.sh', registered)
        self.assertEqual(self.run_helper().returncode, 0)
        self.assertEqual(self.run_helper('--register').returncode, 0)
        self.assertEqual(self.config.read_text(), registered)

    def test_relay_requires_complete_runtime_and_only_registers_known_files(self):
        original = self.config.read_bytes()
        self.install('/etc/vpn-chain/chain.json')
        self.install('/etc/vpn-chain/extra.json')
        self.install('/etc/init.d/reality-chain')
        for module in ('router_chain', 'chain_support', 'runtime', 'storage', 'finder',
                       'platform_runtime', 'windows_runtime', 'core_assets', 'app_paths'):
            self.install(f'/opt/vpn-chain/{module}.py')
        self.assertNotEqual(self.run_helper('--register').returncode, 0)
        self.assertEqual(self.config.read_bytes(), original)
        self.install('/opt/vpn-chain/router_subscription.py')
        result = self.run_helper('--register')
        self.assertEqual(result.returncode, 0, result.stderr)
        paths = self.config.read_text().splitlines()
        self.assertEqual(len([p for p in paths if p.startswith('/opt/vpn-chain/')]), 10)
        self.assertIn('/etc/init.d/reality-chain', paths)
        self.assertIn('/etc/vpn-chain/chain.json', paths)
        self.assertNotIn('/etc/vpn-chain/', paths)
        self.assertNotIn('/etc/vpn-chain/extra.json', paths)

    def test_failed_manifest_verification_does_not_change_config(self):
        original = self.config.read_bytes()
        for condition in ('ignored', 'broken'):
            self.install(condition)
            self.assertNotEqual(self.run_helper('--register').returncode, 0)
            self.assertEqual(self.config.read_bytes(), original)
