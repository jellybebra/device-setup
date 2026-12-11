"""PassWall2 rules that share the AI exit but need distinct FakeDNS addresses."""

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
    'TwitchPlayback': ('Twitch playback API and playlist', (
        'full:usher.ttvnw.net',
        'full:gql.twitch.tv',
    )),
    'OfficeSetup': ('Microsoft Office Click-to-Run', (
        'full:ecs.office.com',
        'full:officecdn.microsoft.com',
        'full:f.c2r.ts.cdn.office.net',
        'full:mrodevicemgr.officeapps.live.com',
    )),
    'PortWatch': ('PortWatch VI', ('full:portwatch-vi.xyz',)),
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
