#!/usr/bin/python3 -B
"""Install or refresh PassWall2 launch and firewall hooks on a Cudy router."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

import live_routes as live

APP = Path('/usr/share/passwall2/app.sh')
INIT = Path('/etc/init.d/passwall2')
NFT = APP.with_name('nftables.sh')
# Match the default LAN ACL after explicit destinations have set their mark.
# Keep already proxied sessions on the original socket until they expire.
P2P = ('iifname "br-lan" udp sport 7777-7785 udp dport 1024-65535 '
       'ct mark != 0x50535732 meta mark != 0x50535732 counter return comment "Bodycam P2P"')
UDP_DEFAULT = ('nft "add rule $NFTABLE_NAME PSW2_MANGLE ip protocol udp ${_ipt_source} '
               '$(factor $udp_redir_ports "udp dport") counter jump PSW2_RULE')
TOOL = Path('/opt/xray/cudy-routes')
PREPARE = '''
	if [ "$flag" = acl_default ] && [ -x /opt/xray/cudy-routes ]; then
		/opt/xray/cudy-routes prepare || logger -t cudy-routes "Live routing unavailable, using native config"
	fi
'''
DNS = '''
	if [ "$flag" = acl_default ] && [ -f "$TMP_ACL_PATH/live.servers" ]; then
		echo "servers-file=$TMP_ACL_PATH/live.servers" >> "$dnsmasq_conf"
	fi
'''
AUTO = '''
	if [ -z "$action" ] && [ -x /opt/xray/cudy-routes ] && [ -f /tmp/etc/passwall2/acl/live.json ]; then
		local hot_status=0
		/opt/xray/cudy-routes auto 9>&- || hot_status=$?
		if [ "$hot_status" != 42 ]; then
			[ "$hot_status" = 0 ] || logger -t cudy-routes "Live update failed, check cudy-routes status"
			unset_lock
			return "$hot_status"
		fi
	fi
'''


def insert(source, marker, hook):
    if hook in source:
        return source
    live.require(source.count(marker) == 1, 'Unknown PassWall2 layout, no changes made')
    return source.replace(marker, hook + marker)


def patch_firewall(source):
    live.require('FWMARK="0x50535732"' in source, 'Unexpected PassWall2 mark')
    indent = '\n' + '\t' * 5
    hook = indent + ('[ "$sid" = acl_default ] && [ "$node" = split ] && '
                     '[ "$(uci -q get passwall2.split.default_node)" = _direct ] && '
                     'nft \'add rule inet passwall2 PSW2_MANGLE ' + P2P + "\'")
    patched = insert(source, indent + UDP_DEFAULT, hook)
    live.run('sh', '-n', data=patched)
    return patched


def patch(app, init):
    app = insert(app, '\n\ttest_log_file=$log_file\n\t[ "$test_log_file" = "/dev/null" ] && '
                 'test_log_file="${TMP_PATH}/test.log"\n\n\t$XRAY_BIN run -test', PREPARE)
    app = insert(app, '\n\tln_run 0 "$(first_type dnsmasq)" "dnsmasq_${flag}"', DNS)
    init = insert(init, '\n\t"$APP_FILE" stop "$action" 9>&-\n\t"$APP_FILE" start "$action" 9>&-', AUTO)
    warning = ('\techo "Warning: This service does not support configuration reloading"\n'
               '\techo "Performing full restart instead..."\n\trestart\n')
    init = init.replace(warning, '\tCUDY_LIVE_RELOAD=1 restart\n')
    live.run('sh', '-n', data=app)
    live.run('sh', '-n', data=init)
    return app, init


def check():
    live.require(live.run('uci', 'get', 'passwall2.main.node').strip() == 'split' and
                 live.run('uci', 'get', 'passwall2.main.client_proxy').strip() == '1' and
                 live.run('uci', 'get', 'passwall2.split.default_node').strip() == '_direct',
                 'Expected the default Cudy split policy')
    app, init = patch(APP.read_text(), INIT.read_text())
    tool = Path(live.__file__).read_text()
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        # Validate a private copy. Never touch the live ACL files during preflight.
        original = live.CONFIG, live.SERVERS, live.STATE
        try:
            conf = json.loads(original[0].read_text())
            if TOOL.exists() and 'api' in conf:
                live.verify(conf)
                live.dns_pid()
                cold = live.youtube_tls(conf)
                candidate = Path(tmp) / 'candidate.json'
                live.write(candidate, json.dumps(conf))
                live.run(live.XRAY, 'run', '-test', '-c', str(candidate))
            else:
                live.CONFIG, live.SERVERS, live.STATE = [Path(tmp) / p.name for p in original]
                live.write(live.CONFIG, json.dumps(conf))
                cold = True
                live.prepare()
                live.run(live.XRAY, 'run', '-test', '-c', str(live.CONFIG))
                live.run('dnsmasq', '--test', '-C', str(live.DNS), '--servers-file=' + str(live.SERVERS))
        finally:
            live.CONFIG, live.SERVERS, live.STATE = original
    return {TOOL: tool, APP: app, INIT: init}, cold


def restart():
    live.run(str(INIT), 'restart', 'maintenance', timeout=60)
    for _ in range(20):
        try:
            live.run(str(TOOL), 'status')
            live.require(live.resolve(2004, 'chatgpt.com'), 'No ChatGPT address')
            return
        except (RuntimeError, ValueError, OSError):
            time.sleep(.5)
    raise RuntimeError('Live routing readiness check failed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    os.environ['XRAY_LOCATION_ASSET'] = '/usr/share/v2ray/'
    os.umask(0o022)
    with open('/var/lock/passwall2.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        files, cold = check()
        files[NFT] = patch_firewall(NFT.read_text())
        updates = {p: text for p, text in files.items() if not p.exists() or p.read_text() != text}
        cold = cold or APP in updates or NFT in updates
        if cold:
            print('PassWall2 restart required for the new routing configuration')
        print('Preflight passed. Changes:', ', '.join(map(str, updates)) or 'none', flush=True)
        if not args.apply or not (updates or cold):
            return
        backup = Path(tempfile.mkdtemp(dir='/root', prefix='cudy-live-backup.'))
        print('Backup:', backup, flush=True)
        for path in updates:
            if path.exists():
                shutil.copy2(path, backup / path.name)
        try:
            for path, text in updates.items():
                live.write(path, text, 0o755)
            fcntl.flock(lock, fcntl.LOCK_UN)
            if cold:
                restart()
            print(live.run(str(TOOL), 'status'), flush=True)
        except BaseException:
            for path in updates:
                saved = backup / path.name
                if saved.exists():
                    live.write(path, saved.read_text(), saved.stat().st_mode & 0o777)
                else:
                    path.unlink(missing_ok=True)
            fcntl.flock(lock, fcntl.LOCK_UN)
            if cold:
                live.run(str(INIT), 'restart', 'maintenance', timeout=60)
            raise


if __name__ == '__main__':
    main()
