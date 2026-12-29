"""Update AI Studio or all managed service routes on a Cudy router."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

from service_routes import DESTINATIONS, SERVICES, rule_options, split_options


# Match only the former catalog entries in their original PassWall2 groups.
RETIRED = {
    'AIStudio.domain_list': 'full:play.googleapis.com',
    'AI.domain_list': 'domain:auth0.com',
    'Telegram.domain_list': 'domain:telegramdownload.com',
}


def merge_lists(desired):
    """Keep local destinations on their existing exits."""
    for name, options in DESTINATIONS.items():
        if current(name) != 'shunt_rules':
            continue
        if name == 'FluxerSignal' and (current(name + '.network'), current(name + '.port')) != ('tcp', '443'):
            raise SystemExit('Review FluxerSignal port and protocol before syncing')
        for field, names in options.items():
            desired[name + '.' + field] = names
    for key in list(desired):
        if not key.endswith(('.domain_list', '.ip_list')):
            continue
        existing = [line for line in (current(key) or '').splitlines()
                    if line != RETIRED.get(key)]
        managed = desired[key].splitlines()
        if key == 'PortWatch.domain_list':
            # The stock shunt changes from VPN to direct. Leave a customized
            # shunt on its previous exit and use the LAN default for PortWatch.
            extra = [line for line in existing if line not in managed]
            if any(line.strip() and not line.lstrip().startswith('#') for line in extra) or current('PortWatch.ip_list'):
                for option in list(desired):
                    if option in ('PortWatch', 'split.PortWatch', 'split.PortWatch_fakedns') or option.startswith('PortWatch.'):
                        del desired[option]
                if existing != extra:
                    desired[key] = '\n'.join(extra) or '# PortWatch uses the direct LAN route'
                continue
        missing = [line for line in managed if line not in existing]
        desired[key] = '\n'.join(existing + missing)


def settings(names=('AIStudio',)):
    node = current('split.AI')
    group = current('split.shunt_group')
    if not node or current(f'{node}.protocol') != 'vless' or not group:
        raise SystemExit('Expected a VLESS node for AI and an active shunt group')
    desired = {}
    for name in names:
        desired[name] = 'shunt_rules'
        for key, value in rule_options(name, group).items():
            desired[f'{name}.{key}'] = value
    desired.update({f'split.{k}': v for k, v in split_options(node, names).items()})
    return desired


def current(key):
    result = subprocess.run(['uci', '-q', 'get', 'passwall2.' + key],
                            capture_output=True, text=True)
    return result.stdout.rstrip('\n') if result.returncode == 0 else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--all', action='store_true', help='Include all shared destination groups')
    parser.add_argument('--check', action='store_true', help='Report UCI differences without applying them')
    args = parser.parse_args()
    if current('main.node') != 'split' or current('split.protocol') != '_shunt':
        raise SystemExit('Expected active split routing')
    if subprocess.check_output(['uci', 'changes', 'passwall2']).strip():
        raise SystemExit('Apply or revert pending PassWall2 changes first')
    desired = settings(SERVICES if args.all else ('AIStudio',))
    if args.all:
        merge_lists(desired)
    changes = {k: v for k, v in desired.items() if current(k) != v}
    if args.check:
        if changes:
            raise SystemExit('Settings differ: ' + ', '.join(changes))
        print('Selected service routes match the catalog.')
        return
    remove_old_node = False
    if current('ai_studio_fi.remarks') == 'AI Studio Finland':
        # Keep the old node if another PassWall2 setting still references it.
        config_lines = subprocess.check_output(['uci', 'show', 'passwall2'], text=True)
        remove_old_node = not any(
            "'ai_studio_fi'" in line.partition('=')[2].split()
            for line in config_lines.splitlines()
            if not (line.startswith('passwall2.split.AIStudio=') and 'split.AIStudio' in changes)
        )
    if not changes and not remove_old_node:
        print('Selected routes already configured.')
        return
    config = Path('/etc/config/passwall2')
    backup = Path(tempfile.mkdtemp(prefix='aistudio-backup.', dir='/root')) / config.name
    shutil.copy2(config, backup)
    backup.chmod(0o600)
    print(f'Backup: {backup}', flush=True)
    try:
        for key, value in changes.items():
            if subprocess.run(['uci', 'set', f'passwall2.{key}={value}']).returncode:
                raise RuntimeError(f'Could not set {key}')
        if remove_old_node:
            subprocess.run(['uci', 'delete', 'passwall2.ai_studio_fi'], check=True)
        subprocess.run(['uci', 'commit', 'passwall2'], check=True)
        if any(current(k) != v for k, v in desired.items()):
            raise RuntimeError('Unexpected UCI configuration after commit')
        for service in ('passwall2', 'dnsmasq'):
            subprocess.run([f'/etc/init.d/{service}', 'restart'], check=True, umask=0o022)
    except BaseException:
        subprocess.run(['uci', 'revert', 'passwall2'], check=False)
        shutil.copy2(backup, config)
        for service in ('passwall2', 'dnsmasq'):
            subprocess.run([f'/etc/init.d/{service}', 'restart'], check=False, umask=0o022)
        raise


if __name__ == '__main__':
    main()
