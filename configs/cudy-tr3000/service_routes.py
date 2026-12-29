"""PassWall2 name lists for both initial setup and existing routers."""

import json
from pathlib import Path

SHARED = json.loads(Path(__file__).with_name('shared-rules.json').read_text())['passwall']

# Keep existing exit choices separate from the public destination lists.
DESTINATIONS = {
    'Telegram': {
        'domain_list': '\n'.join(['geosite:telegram', *('domain:' + h for h in SHARED['telegram'])]),
        'ip_list': '\n'.join(['geoip:telegram', *SHARED['telegramNetworks']]),
    },
    'AI': {'domain_list': '\n'.join(('full:' if d == 'cdn.openaimerge.com' else 'domain:') + d
                                    for d in SHARED['ai'])},
    'Notion': {'domain_list': '\n'.join('domain:' + h for h in SHARED['notion'])},
    'FluxerSignal': {'domain_list': 'domain:' + SHARED['fluxer']},
}


def _exact(service):
    return tuple('full:' + host for host in SHARED[service])


# Retain the router's existing suffix semantics for these names only.
# Other Google services use the exact names from profiles/services.json.
_GOOGLE_SUFFIXES = {
    'ai.studio',
    'aistudio.google.com',
    'accounts.google.com',
    'waa-pa.clients6.google.com',
    'generativelanguage.googleapis.com',
    'daily-cloudcode-pa.googleapis.com',
    'alkalimakersuite-pa.clients6.google.com',
    'webchannel-alkalimakersuite-pa.clients6.google.com',
    'alkalimakersuiteapplets.pa.clients6.google.com',
}
SERVICES = {
    'AIStudio': ('Google AI Studio', tuple(('domain:' if h in _GOOGLE_SUFFIXES else 'full:') + h
                                         for h in SHARED['google'])),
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
        # PortWatch must resolve to the real address for zapret2 on the LAN.
        options[name] = '_direct' if name == 'PortWatch' else node
        options[f'{name}_fakedns'] = '0' if name == 'PortWatch' else '1'
    return options
