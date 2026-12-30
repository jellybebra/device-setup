"""Generate explicit zapret2 candidates; no broad automatic host list."""
import argparse
import json
from pathlib import Path

# Generated offline by sync-v2dpi.py. Local strategy differences stay here.
SHARED = json.loads(Path(__file__).with_name('shared-rules.json').read_text())
GOOGLE = SHARED['google']
SOCIAL = SHARED['social']
MEDIA = SHARED['media']
WEB = SHARED['web']
CERT = SHARED['certificate']
CDN = SHARED['cloudfront']

WEB_GENERAL = ','.join(SHARED['webGeneral'])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    cloudfront = Path(__file__).with_name('cloudfront-ipv4.txt').read_text().splitlines()
    for name, values in [('google',GOOGLE),('social',SOCIAL),('web',SHARED['quic']),
                         ('cloudfront', cloudfront)]:
        (a.output / f'{name}.txt').write_text('\n'.join(values)+'\n', newline='\n')
    base = '/opt/zapret2'
    ip_exclusions = f'--ipset-exclude={base}/ipset/vpn-endpoints.txt'
    exclusions = f'{ip_exclusions} --hostlist-exclude={base}/ipset/exclude-hosts.txt'
    # Same MIT-licensed payload as V2DPI's pinned Flowseal engine. Embed it in
    # each generated config so the router can load the profile on its own.
    general_pattern = Path(__file__).with_name('tls_clienthello_4pda_to.bin').read_bytes()
    portwatch_pattern = Path(__file__).with_name('tls_clienthello_max_ru.bin').read_bytes()
    portwatch_names = ','.join('^' + host for host in SHARED['passwall']['portwatch'])
    portwatch_tls = ' '.join('--lua-desync=' + action for action in SHARED['portwatchTls'])
    for mode in ['alt9','alt11','exp']:
        blobs = ' '.join(f'--blob={name}:@{base}/files/{file}' for name,file in {
            'flow_quic':'quic_initial_www_google_com.bin','flow_google':'tls_clienthello_www_google_com.bin',
            'flow_sferum':'tls_clienthello_www_sferum_ru.bin','flow_stun':'stun2.bin','flow_discord':'ACTIVE_DISCORD_UDP.bin',
        }.items())
        blobs += ' --blob=flow_4pda:0x' + general_pattern.hex()
        blobs += ' --blob=flow_max:0x' + portwatch_pattern.hex()
        def tcp(google=False, cloudflare=False):
            if mode == 'alt9' or (mode == 'exp' and google):
                host = 'www.google.com' if google else 'ozon.ru'
                md5 = ':tcp_md5' if not google and not cloudflare else ''
                return f'--lua-desync=hostfakesplit:host={host}:repeats=4:tcp_ts=-600000{md5}'
            blob = 'flow_google' if google else 'flow_sferum'
            repeat = 8 if mode == 'alt11' else 4
            overlap = 681 if google else (664 if mode == 'alt11' else 480)
            fake = '' if google else f'--lua-desync=fake:blob=flow_stun:repeats={repeat}:tcp_ts=-600000 '
            return fake + f'--lua-desync=fake:blob={blob}:repeats={repeat}:tcp_ts=-600000 --lua-desync=multisplit:pos=1:seqovl={overlap}:seqovl_pattern={blob}'
        quic = f'--payload=quic_initial --lua-desync=fake:blob=flow_quic:repeats={11 if mode == "alt11" else 6}'
        general_tls = '--payload=tls_client_hello --lua-desync=multisplit:pos=1:seqovl=568:seqovl_pattern=flow_4pda'
        # Match the exact cache before the general Google policy. Queue 325
        # handles the TCP window separately, including the SYN before SNI.
        youtube = SHARED['youtubeTcp']
        video_rules = [
            f'--filter-tcp=443 --ipset-ip={ip}/32 --hostlist-domains=^{name} {exclusions} '
            '--payload=tls_client_hello --lua-desync=multidisorder:pos=1,midsld'
            for name, ip in youtube['pins'].items()
        ]
        profiles = [
            # Leave the EOS handshake intact before matching Cloudflare by IP.
            f'--filter-tcp=443 --hostlist-domains=^{SHARED["epicApi"]}',
            *video_rules,
            f'--filter-tcp=443 --hostlist-domains=^{youtube["regional"]} {exclusions} '
            '--payload=tls_client_hello --lua-desync=multidisorder:pos=1,midsld',
            f'--filter-tcp=443 --hostlist-domains={portwatch_names} {exclusions} '
            f'--payload=tls_client_hello {portwatch_tls}',
            f'--filter-tcp=443 --hostlist-domains={",".join(WEB["names"])} {exclusions} --payload=tls_client_hello '
            f'--lua-desync={WEB["action"]}',
            # Windows downloads Let's Encrypt CRLs over HTTP.
            f'--filter-tcp=80 --hostlist-domains={",".join(CERT["names"])} {exclusions} --payload=http_req '
            f'--lua-desync={CERT["action"]}',
            f'--filter-tcp=443 --hostlist-domains=discord.media {exclusions} {general_tls}',
            '--filter-tcp=2053,2083,2087,2096,8443 --hostlist-domains=discord.media',
            f'--filter-tcp=443 --hostlist-domains={",".join(MEDIA["names"])} {exclusions} --payload=tls_client_hello --lua-desync={MEDIA["action"]}',
            f'--filter-tcp=7844 --ipset={base}/ipset/cloudflare.txt {exclusions} --payload=tls_client_hello --lua-desync=fake:blob=flow_google:repeats=12:tcp_ts=-600000',
            f'--filter-udp=7844 --filter-l7=quic --ipset={base}/ipset/cloudflare.txt {exclusions} --payload=quic_initial --lua-desync=fake:blob=flow_quic:repeats=6',
            f'--filter-tcp=443 --hostlist-domains=playlist.ttvnw.net,hls.ttvnw.net,hls.live-video.net {exclusions} {general_tls}',
            f'--filter-tcp=443 --hostlist-domains={WEB_GENERAL} {exclusions} {general_tls}',
            f'--filter-tcp=443 --ipset={base}/ipset/cloudflare.txt {exclusions} {general_tls}',
            f'--filter-tcp=8443 --ipset={base}/ipset/cloudflare.txt {exclusions} --payload=tls_client_hello --lua-desync=fake:blob=flow_google:repeats=12:tcp_ts=-600000',
            # Discord discovery/STUN have no hostname. Even a hostlist exclusion
            # prevents nfqws2 from selecting this profile for those packets.
            f'--filter-udp=19294-19344,50000-50100 --filter-l7=discord,stun {ip_exclusions} --payload=discord_ip_discovery,stun --lua-desync=fake:blob=flow_quic:repeats=6',
            f'--filter-udp=443 --filter-l7=quic --hostlist={base}/ipset/web.txt {exclusions} {quic}',
            f'--filter-udp=443 --filter-l7=quic --ipset={base}/ipset/cloudflare.txt {exclusions} {quic}',
            f'--filter-tcp=443 --hostlist={base}/ipset/google.txt {exclusions} --payload=tls_client_hello {tcp(True)}',
            f'--filter-tcp=80,443 --hostlist={base}/ipset/social.txt {exclusions} --payload=tls_client_hello,http_req {tcp()}',
            f'--filter-tcp=80,443,8443 --ipset={base}/ipset/cloudflare.txt {exclusions} --payload=tls_client_hello,http_req {tcp(cloudflare=True)}',
        ]
        for match in ('--ipset-ip=' + ','.join(SHARED['ingress']), '--hostlist-domains=' + ','.join(SHARED['vercel'])):
            profiles.extend([
                f'--filter-tcp=443 {match} {exclusions} --payload=tls_client_hello '
                '--lua-desync=hostfakesplit:host=www.google.com:repeats=4:tcp_ts=-600000',
                f'--filter-udp=443 --filter-l7=quic {match} {exclusions} {quic}',
            ])
        # Match CloudFront only after the service-specific strategies above.
        cdn = f'--ipset={base}/ipset/cloudfront.txt {exclusions}'
        for transport, action in CDN.items():
            payload = {'tcp=443': 'tls_client_hello', 'udp=443': 'quic_initial', 'tcp=80': 'http_req'}[transport]
            protocol = ' --filter-l7=quic' if transport == 'udp=443' else ''
            profiles.append(f'--filter-{transport}{protocol} {cdn} --payload={payload} --lua-desync={action}')
        config = '\n'.join([
            'FWTYPE=nftables', 'NFQWS2_ENABLE=1', 'MODE_FILTER=none', 'FLOWOFFLOAD=none',
            'DISABLE_IPV6=1','INIT_APPLY_FW=1','POSTNAT=1','OPENWRT_WAN4=wan',
            'INIT_FW_PRE_UP_HOOK=/opt/zapret2/refresh-endpoint.sh',
            'INIT_FW_POST_UP_HOOK=/opt/zapret2/zapret-guard.sh',
            'DESYNC_MARK=0x40000000','DESYNC_MARK_POSTNAT=0x20000000',
            'NFQWS2_PORTS_TCP=80,443,2053,2083,2087,2096,7844,8443',
            'NFQWS2_PORTS_UDP=443,7844,19294-19344,50000-50100',
            'NFQWS2_TCP_PKT_OUT=20','NFQWS2_TCP_PKT_IN=10',
            'NFQWS2_UDP_PKT_OUT=5','NFQWS2_UDP_PKT_IN=3',
            'FILTER_TTL_EXPIRED_ICMP=1', 'SET_MAXELEM=16384',
            f'NFQWS2_OPT="{blobs}\n' + ' --new\n'.join(profiles) + '\n"',
        ])+'\n'
        (a.output / f'config.{mode}').write_text(config, newline='\n')
    print('Generated three candidates and domain lists.')


if __name__ == '__main__':
    main()
