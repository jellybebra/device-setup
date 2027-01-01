"""Exercise edge selection and withdrawal without external traffic."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SteamAssets(unittest.TestCase):
    def test_only_complete_downloads_override_the_affected_pool(self):
        source = (ROOT / 'steam-assets.sh').read_text().replace('dir=/var/run/steam-assets', 'dir=./edges')
        mocks = """
dig() { echo "$pool"; }
curl() {
    case "$*" in
        *:164.215.74.25*) echo 15976 ;;
        *:164.215.74.26*) return 28 ;;
        *:164.215.74.24*) echo "$size" ;;
        *) return 1 ;;
    esac
}
"""
        with tempfile.TemporaryDirectory() as work:
            def refresh(pool, size):
                subprocess.run(['sh', '-ec', f'pool={pool}\nsize={size}\n' + mocks + source], cwd=work, check=True)
                return {p.name: p.read_text().strip() for p in (Path(work) / 'edges').iterdir()}

            expected = {f'{name}.akamai.steamstatic.com': f'164.215.74.24 {name}.akamai.steamstatic.com'
                        for name in ('cdn', 'shared', 'community', 'store')}
            self.assertEqual(refresh('184.51.252.193', 32768), expected)
            self.assertEqual(refresh('184.51.252.193', 12000), {})
            self.assertEqual(refresh('2.19.183.169', 95000), expected)
            self.assertEqual(refresh('192.0.2.1', 95000), {})
