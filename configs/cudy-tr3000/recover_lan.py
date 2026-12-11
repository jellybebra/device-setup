"""Bounded, offline Windows recovery after installing stock-layout OpenWrt.

Run elevated BEFORE flashing. It waits for an explicit local signal, temporarily
addresses only the designated Ethernet adapter, verifies the router board over
SSH, restores LAN 192.168.10.1 and finally restores Windows DHCP. No flashing.
"""
import argparse
import ctypes
import json
import logging
import os
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import paramiko


def run(argv, *, env=None):
    result = subprocess.run(argv, capture_output=True, text=True, errors='replace',
                            env=env, timeout=60)
    logging.info('%s -> %s: %s', argv, result.returncode, result.stdout.strip())
    if result.returncode:
        raise RuntimeError('Network configuration command failed: ' + result.stderr.strip())


def check_dhcp(adapter, *, renewed=False):
    # netsh output is localized. Use the interface properties and a literal name.
    if not adapter or '*' in adapter or '?' in adapter:
        raise ValueError('Specify one Ethernet adapter by name')
    check = """
$ErrorActionPreference = 'Stop'
$nic = @(Get-NetIPInterface -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -eq $env:CUDY_ADAPTER })
if ($nic.Count -ne 1 -or $nic[0].Dhcp -ne 'Enabled') { throw 'Expected one DHCP adapter' }
$ips = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceIndex -eq $nic[0].InterfaceIndex }
if ($ips.PrefixOrigin -contains 'Manual') { throw 'Refusing to overwrite static IPv4 settings' }
"""
    if renewed:
        check += "if ($ips.PrefixOrigin -notcontains 'Dhcp') { throw 'No DHCP lease acquired' }"
    run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', check],
        env={**os.environ, 'CUDY_ADAPTER': adapter})


@contextmanager
def temporary_address(adapter):
    check_dhcp(adapter)
    netsh = ['netsh', 'interface', 'ipv4', 'set', 'address', f'name={adapter}']
    try:
        run([*netsh, 'source=static', 'address=192.168.1.2', 'mask=255.255.255.0', 'gateway=none'])
        yield
    finally:
        run([*netsh, 'source=dhcp'])
        run(['ipconfig', '/renew', adapter])
        check_dhcp(adapter, renewed=True)
        logging.info('Windows DHCP restored')


def wait_for_signal(root):
    ready = root / 'recovery-ready'
    signal = root / 'recovery-go'
    signal.unlink(missing_ok=True)
    ready.write_text('ready')
    logging.info('Ready; no network changes until recovery-go is created')
    deadline = time.monotonic() + 1800
    try:
        while time.monotonic() < deadline:
            try:
                signal.unlink()
                return
            except FileNotFoundError:
                time.sleep(2)
        raise TimeoutError('No fresh recovery-go signal within 30 minutes')
    finally:
        ready.unlink(missing_ok=True)


def connect(host, password, key, expected_hostkey=None):
    sock = socket.create_connection((host, 22), timeout=3)
    transport = paramiko.Transport(sock)
    try:
        transport.banner_timeout = 4
        transport.start_client(timeout=5)
        if expected_hostkey is not None:
            observed = transport.get_remote_server_key()
            if observed.get_name() + ' ' + observed.get_base64() != expected_hostkey:
                raise RuntimeError('SSH host key changed; authentication refused')
        try:
            transport.auth_publickey('root', key)
        except paramiko.AuthenticationException:
            try:
                transport.auth_none('root')
            except paramiko.AuthenticationException:
                transport.auth_password('root', password, fallback=False)
        return transport
    except BaseException:
        transport.close()
        raise


def command(transport, text, input_data=None):
    channel = transport.open_session(timeout=8)
    channel.settimeout(180)
    channel.exec_command(text)
    if input_data is not None:
        channel.sendall(input_data.encode())
        channel.shutdown_write()
    output = channel.makefile('rb').read().decode(errors='replace')
    error = channel.makefile_stderr('rb').read().decode(errors='replace')
    rc = channel.recv_exit_status()
    if rc:
        raise RuntimeError('Router command failed: ' + error[:300])
    return output


def restore_router(root, password, key, pubkey):
    deadline = time.monotonic() + 360
    while time.monotonic() < deadline:
        try:
            transport = connect('192.168.1.1', password, key)
            break
        except (OSError, EOFError, paramiko.SSHException):
            time.sleep(5)
    else:
        raise RuntimeError('OpenWrt SSH did not become ready at 192.168.1.1')
    try:
        board = json.loads(command(transport, 'ubus call system board'))
        (root / 'recovered-board.json').write_text(json.dumps(board, indent=2))
        if board.get('board_name') != 'cudy,tr3000-256mb-v1':
            raise RuntimeError('Wrong board: refusing any router changes')
        logging.info('Verified board: %s', board.get('model'))
        command(transport, r"""set -eu
umask 077
mkdir -p /etc/dropbear
keys=/etc/dropbear/authorized_keys
IFS= read -r key
touch "$keys"
if ! grep -Fxq "$key" "$keys"; then printf '\n%s\n' "$key" >> "$keys"; fi
""", pubkey + '\n')
        command(transport, 'passwd root', password + '\n' + password + '\n')
        command(transport, """set -e
uci set network.lan.ipaddr='192.168.10.1'
uci set network.lan.netmask='255.255.255.0'
uci set network.wan.proto='dhcp'
uci set system.@system[0].hostname='Cudy'
uci set system.@system[0].zonename='Europe/Moscow'
uci set system.@system[0].timezone='MSK-3'
uci commit network
uci commit system
sync""")
        command(transport, "sh -c 'trap \"\" HUP; (sleep 2; /etc/init.d/network restart; /etc/init.d/dnsmasq restart) >/tmp/recover-network.log 2>&1 </dev/null &'")
    finally:
        transport.close()
    logging.info('LAN restore requested')
    time.sleep(12)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--adapter', default='Ethernet')
    args = parser.parse_args()
    root = args.state_dir
    logging.basicConfig(filename=root / 'recover-lan.log', level=logging.INFO,
                        format='%(asctime)s %(message)s')
    if not ctypes.windll.shell32.IsUserAnAdmin():
        raise SystemExit('Administrator privileges required for temporary IPv4 and DHCP restore')
    for marker in ('recovery-ready', 'recovery-failed', 'recovery-finished'):
        (root / marker).unlink(missing_ok=True)
    try:
        state = json.loads((root / 'stock-session.json').read_text())
        key = paramiko.RSAKey.from_private_key_file(str(root / 'router-key'))
        pubkey = (root / 'router-key.pub').read_text().strip()
        if not pubkey or len(pubkey.splitlines()) != 1:
            raise ValueError('Expected a single SSH public key')
        check_dhcp(args.adapter)
        wait_for_signal(root)
        time.sleep(35)
        with temporary_address(args.adapter):
            restore_router(root, state['password'], key, pubkey)
    except Exception:
        logging.exception('Recovery failed')
        (root / 'recovery-failed').write_text('See recover-lan.log')
        raise
    (root / 'recovery-finished').write_text('finished')


if __name__ == '__main__':
    main()
