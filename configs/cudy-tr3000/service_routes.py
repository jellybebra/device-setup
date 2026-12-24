"""PassWall2 rules that share the AI exit but need distinct FakeDNS addresses."""

import json
from pathlib import Path

_SHARED = json.loads(Path(__file__).with_name('shared-rules.json').read_text())['passwall']


def _exact(service):
    return tuple('full:' + host for host in _SHARED[service])


SERVICES = {
    'AIStudio': ('Google AI Studio', (
        'domain:ai.studio',
        'domain:aistudio.google.com',
        'domain:accounts.google.com',
        'domain:waa-pa.clients6.google.com',
        'domain:generativelanguage.googleapis.com',
        'domain:daily-cloudcode-pa.googleapis.com',
        'domain:alkalimakersuite-pa.clients6.google.com',
        'domain:webchannel-alkalimakersuite-pa.clients6.google.com',
        'domain:alkalimakersuiteapplets.pa.clients6.google.com',
        'full:cloudcode-pa.googleapis.com',
        'full:aicode.googleapis.com',
        'full:www.googleapis.com',
        'full:play.googleapis.com',
    )),
    'TwitchPlayback': ('Twitch playback API and playlist', _exact('twitchApi')),
    'OfficeSetup': ('Microsoft Office Click-to-Run', _exact('office')),
    'PortWatch': ('PortWatch VI', _exact('portwatch')),
}


def rule_options(name, group):
    remarks, domains = SERVICES[name]
    return {
        'remarks': remarks, 'group': group, 'network': 'tcp,udp',
        'domain_list': '\n'.join(domains),
    }


def split_options(node, names=SERVICES):
    # Distinguish shared CDN addresses from entries in PassWall's direct IP cache.
    options = {'fakedns': '1'}
    for name in names:
        options[name] = node
        options[f'{name}_fakedns'] = '1'
    return options
