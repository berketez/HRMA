"""Aynı ada sahip kayıtların ayrılan değerleri (yer yer)."""
import json
import re
import sys

from tools.tutarlilik.liste import satirlar
from tools.tutarlilik.okuma import ayni


def ana():
    o = json.load(open(sys.argv[1], encoding='utf-8'))
    d = {}
    for s in satirlar(o):
        if s['y'] not in ('dl', 'alt', 'tablo', 'dosya') or not s['a']:
            continue
        if s['yer'].startswith(('calisma/form', 'ucus/form')):
            continue
        ad = re.sub(r'\(.*?\)|[^\wçğıöşü* ]', ' ', s['a'].lower())
        ad = re.sub(r'\s+', ' ', ad).strip()
        d.setdefault((ad, s['boyut']), []).append(s)
    for (ad, b), l in sorted(d.items(), key=lambda q: str(q[0])):
        u = []
        for s in l:
            if not any(ayni(s, q) for q in u):
                u.append(s)
        if len(u) > 1 and len({s['yer'] for s in u}) > 1:
            print('%s [%s]' % (ad[:60], b))
            for s in u[:7]:
                print('     %-12s %-26s %s' % (s['ham'] + ' ' + (s['birim'] or ''), s['yer'][:26], (s['b'][:30] + ' > ' + s['m'][:70])))


if __name__ == '__main__':
    ana()
