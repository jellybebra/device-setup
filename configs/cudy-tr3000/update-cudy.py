"""Check or update an existing TR3000 fixed relay and its maintenance tools on OpenWrt."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid


SOURCE = Path(__file__).resolve().parent
RUNTIME = Path('/opt/vpn-chain')
INIT = Path('/etc/init.d/reality-chain')
CONFIG = Path('/etc/vpn-chain/chain.json')
DATA = Path('/tmp/reality-chain')
FILES = {
    'vpn-chain/chain_support.py': RUNTIME / 'chain_support.py',
    'vpn-chain/router_chain.py': RUNTIME / 'router_chain.py',
    'vpn-chain/reality-chain.init': INIT,
    'cudy-health.py': Path('/root/cudy-health.py'),
    'youtube_dns.py': Path('/root/youtube_dns.py'),
    'cudy-backup.sh': Path('/root/cudy-backup.sh'),
    'smoke.sh': Path('/root/cudy-smoke.sh'),
    'forwarding-smoke.sh': Path('/root/cudy-forwarding-smoke.sh'),
}


def ready(folder, port, *, child=None, previous=None, all_nodes=False, timeout=65):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if child and child.poll() is not None:
            raise RuntimeError('Trial relay exited prematurely')
        try:
            s = json.loads((folder / 'status.json').read_text())
            valid = (s['port'] == port and s['pid'] != previous and (not child or s['pid'] == child.pid)
                     and 0 <= time.time() - s['updated_at'] < 30 and s['active'] is not None)
            if valid and (not all_nodes or all(n['healthy'] and n['https'] and n['udp'] for n in s['nodes'])):
                os.kill(s['pid'], 0)
                os.kill(s['core_pid'], 0)
                return s
        except (FileNotFoundError, ProcessLookupError, json.JSONDecodeError):
            pass
        time.sleep(1)
    raise RuntimeError('VPN chain did not become ready')


def trial(config):
    # Private node definitions stay on the router. No production ports, API,
    # status directory, database, service or routing rules are shared.
    sys.path.insert(0, str(RUNTIME))
    from storage import free_port
    config['profile'] = {**config['profile'], 'port': free_port(), 'uuid': str(uuid.uuid4())}
    with tempfile.TemporaryDirectory(prefix='cudy-trial.', dir='/tmp') as tmp:
        root = Path(tmp)
        path = root / 'trial.json'
        path.write_text(json.dumps(config))
        with subprocess.Popen([sys.executable, '-B', str(SOURCE / 'vpn-chain/router_chain.py'),
                               'serve', '--config', str(path), '--data', str(root)],
                              env={**os.environ, 'PYTHONPATH': str(RUNTIME), 'PYTHONDONTWRITEBYTECODE': '1'},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
            try:
                ready(root, config['profile']['port'], child=proc, all_nodes=True)
            finally:
                proc.terminate()
                try:
                    proc.wait(40)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        if proc.returncode:
            raise RuntimeError('Trial relay failed')
    print('Trial passed. All configured providers passed HTTPS and UDP.')


def replace(target, content, mode):
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        staged = Path(out.name)
        try:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            staged.chmod(mode)
            staged.replace(target)
        finally:
            staged.unlink(missing_ok=True)


def restart(port, previous):
    subprocess.run([INIT, 'restart'], check=True, timeout=65)
    ready(DATA, port, previous=previous)
    for url, expected in [('https://www.gstatic.com/generate_204', '204'),
                          ('https://www.cloudflare.com/cdn-cgi/trace', '200')]:
        result = subprocess.run(['curl', '-4fsS', '--noproxy', '', '--proxy', 'http://127.0.0.1:18080',
                                 '--max-time', '10', '-o', '/dev/null', '-w', '%{http_code}', url],
                                capture_output=True, text=True)
        if result.returncode == 0 and result.stdout == expected:
            return
    raise RuntimeError('Both HTTPS checks via the local VPN proxy failed')


def update(apply):
    if Path('/tmp/sysinfo/board_name').read_text().strip() != 'cudy,tr3000-256mb-v1':
        raise RuntimeError('Unexpected router board')
    sys.path.insert(0, str(RUNTIME))
    from router_subscription import load_private
    config = load_private(CONFIG)
    port = config['profile']['port']
    current = ready(DATA, port, timeout=12)
    changes = {}
    # Older local smoke scripts embedded an additional private test hostname.
    # Keep the existing probe without copying a private domain into Git.
    host_file = Path('/etc/cudy-test-host')
    if not host_file.exists():
        hosts = {h for p in (FILES['smoke.sh'], FILES['forwarding-smoke.sh']) if p.exists()
                 for h in re.findall(r"Cloudflare-macro\|https://([\w.-]+)/", p.read_text())}
        if hosts:
            host, = hosts
            changes[host_file] = (host + '\n').encode()
    for source, target in FILES.items():
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise RuntimeError(f'Unexpected target {target}')
        data = (SOURCE / source).read_bytes()
        if source.endswith('.py'):
            compile(data, source, 'exec')
        else:
            subprocess.run(['sh', '-n', SOURCE / source], check=True)
        if not target.exists() or target.read_bytes() != data:
            print('Update', target)
            changes[target] = data
    relay_change = any(p.parent == RUNTIME or p == INIT for p in changes)
    if relay_change:
        trial(config)
    if not apply:
        return
    install(changes, port, current['pid'], relay_change)


def install(changes, port, previous_pid, relay_change, manifest=Path('/etc/sysupgrade.conf')):
    # Only small code and manifest files are replaced. Keep exact originals
    # through validation, including private modifications to the smoke scripts.
    saved = {p: (p.read_bytes(), p.stat().st_mode & 0o777) if p.exists() else None
             for p in [*changes, manifest]}
    restarting = False
    try:
        for target, data in changes.items():
            mode = {RUNTIME: 0o644, INIT.parent: 0o755, Path('/etc'): 0o600}.get(target.parent, 0o700)
            replace(target, data, mode)
        subprocess.run(['sh', '/root/cudy-backup.sh', '--register'], check=True, timeout=45)
        if relay_change:
            restarting = True
            restart(port, previous_pid)
        print('Update verified.')
    except BaseException:
        print('Restoring previous installation.', file=sys.stderr)
        for target, original in saved.items():
            if original is None:
                target.unlink(missing_ok=True)
            elif not target.exists() or target.read_bytes() != original[0]:
                replace(target, *original)
        if restarting:
            restart(port, None)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Install after passing the trial')
    os.umask(0o077)
    sys.dont_write_bytecode = True
    with open('/var/lock/cudy-maintenance.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        update(parser.parse_args().apply)
