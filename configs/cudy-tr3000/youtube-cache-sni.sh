#!/bin/sh
set -eu

# Load the matching fw4 include after PassWall regenerates its Xray rules.
[ "$(uci -q get passwall2.split.protocol)" = "_shunt" ]
group=$(uci get passwall2.split.shunt_group)
uci set passwall2.YouTubeCacheSNI=shunt_rules
uci set passwall2.YouTubeCacheSNI.remarks='YouTube local cache TLS'
uci set passwall2.YouTubeCacheSNI.group="$group"
uci set passwall2.YouTubeCacheSNI.inbound='tproxy'
uci set passwall2.YouTubeCacheSNI.network='tcp'
uci set passwall2.YouTubeCacheSNI.port='443'
# BEGIN V2DPI caches
uci set passwall2.YouTubeCacheSNI.domain_list='regexp:^rr([^12.][^.]*|1[^.]+|2[^.]+)?---sn-gvnuxaxjvh-3gg6\.googlevideo\.com$
regexp:^rr([^5.][^.]*|5[^.]+)?---sn-gvnuxaxjvh-3ggz\.googlevideo\.com$
regexp:^rr([^12.][^.]*|1[^.]+|2[^.]+)?---sn-hxb54vo-3gg6\.googlevideo\.com$
full:rr4---sn-5goeen7y.googlevideo.com
full:rr5---sn-u14g55-5m.googlevideo.com
full:rr5---sn-aj5go5-5i.googlevideo.com
full:rr4---sn-aj5goc-5x.googlevideo.com
full:rr2---sn-aj5go5-5p.googlevideo.com
full:rr2---sn-aj5go5-53.googlevideo.com
full:rr5---sn-aj5goc-5j.googlevideo.com
full:rr3---sn-aj5goc-5j.googlevideo.com
full:rr1---sn-aj5go5-5i.googlevideo.com
full:rr3---sn-aj5go5-5i.googlevideo.com
full:rr1---sn-5go7yner.googlevideo.com
full:rr3---sn-aj5goc-5x.googlevideo.com
full:rr5---sn-aj5goc-5x.googlevideo.com
full:rr2---sn-5goeen7y.googlevideo.com
full:rr2---sn-aj5goc-5j.googlevideo.com
full:rr5---sn-aj5go5-53.googlevideo.com
full:rr2---sn-aj5goc-5x.googlevideo.com
full:rr3---sn-aj5go5-53.googlevideo.com
full:rr4---sn-aj5go5-53.googlevideo.com
full:rr2---sn-5go7yner.googlevideo.com
full:rr3---sn-aj5go5-5p.googlevideo.com
full:rr3---sn-5goeen7y.googlevideo.com
full:rr3---sn-5go7yner.googlevideo.com
full:rr4---sn-5go7yner.googlevideo.com
full:rr4---sn-aj5goc-5j.googlevideo.com
full:r1---sn-aj5go5-5i.googlevideo.com
full:r1---sn-5goeen7y.googlevideo.com
full:r2---sn-5go7yner.googlevideo.com
full:r2---sn-aj5go5-5i.googlevideo.com
full:r2---sn-aj5goc-5j.googlevideo.com
full:r3---sn-5go7yner.googlevideo.com
full:r3---sn-5goeen7y.googlevideo.com
full:r3---sn-aj5go5-5p.googlevideo.com
full:r4---sn-5go7yner.googlevideo.com
full:r4---sn-aj5go5-53.googlevideo.com
full:rr1---sn-5goeen7y.googlevideo.com
full:rr5---sn-aj5go5-5p.googlevideo.com
full:rr4---sn-5goeen7y.c.youtube.com
full:rr5---sn-u14g55-5m.c.youtube.com
full:rr5---sn-aj5go5-5i.c.youtube.com
full:rr4---sn-aj5goc-5x.c.youtube.com
full:rr2---sn-aj5go5-5p.c.youtube.com
full:rr2---sn-aj5go5-53.c.youtube.com
full:rr5---sn-aj5goc-5j.c.youtube.com
full:rr3---sn-aj5goc-5j.c.youtube.com
full:rr1---sn-aj5go5-5i.c.youtube.com
full:rr3---sn-aj5go5-5i.c.youtube.com
full:rr1---sn-5go7yner.c.youtube.com
full:rr3---sn-aj5goc-5x.c.youtube.com
full:rr5---sn-aj5goc-5x.c.youtube.com
full:rr2---sn-5goeen7y.c.youtube.com
full:rr2---sn-aj5goc-5j.c.youtube.com
full:rr5---sn-aj5go5-53.c.youtube.com
full:rr2---sn-aj5goc-5x.c.youtube.com
full:rr3---sn-aj5go5-53.c.youtube.com
full:rr4---sn-aj5go5-53.c.youtube.com
full:rr2---sn-5go7yner.c.youtube.com
full:rr3---sn-aj5go5-5p.c.youtube.com
full:rr3---sn-5goeen7y.c.youtube.com
full:rr3---sn-5go7yner.c.youtube.com
full:rr4---sn-5go7yner.c.youtube.com
full:rr4---sn-aj5goc-5j.c.youtube.com
full:r1---sn-aj5go5-5i.c.youtube.com
full:r1---sn-5goeen7y.c.youtube.com
full:r2---sn-5go7yner.c.youtube.com
full:r2---sn-aj5go5-5i.c.youtube.com
full:r2---sn-aj5goc-5j.c.youtube.com
full:r3---sn-5go7yner.c.youtube.com
full:r3---sn-5goeen7y.c.youtube.com
full:r3---sn-aj5go5-5p.c.youtube.com
full:r4---sn-5go7yner.c.youtube.com
full:r4---sn-aj5go5-53.c.youtube.com
full:rr1---sn-5goeen7y.c.youtube.com
full:rr5---sn-aj5go5-5p.c.youtube.com'
# END V2DPI caches
uci set passwall2.split.YouTubeCacheSNI='_blackhole'
uci commit passwall2
