"""Yakın ama ayrı değerler: aynı boyutta, yuvarlamanın ötesinde ve en çok
``--oran`` farklı iki gösterim. Ad aramaz; adı farklı olan aynı büyüklüğü de,
adı aynı olan iki büyüklüğü de gösterir. Eksen yazıları (birimsiz) dışarıdadır.
"""
import argparse
import json
from collections import OrderedDict

from tools.tutarlilik.liste import satirlar
from tools.tutarlilik.okuma import ayni


def obekler(o, oran=.12, yer=None):
    """[(boyut, [ {si, ondalik, birim, adlar: {(yer, ad)}} ])]: zincir öbekleri."""
    d = OrderedDict()
    for s in satirlar(o):
        if not s['boyut'] or s['y'] in ('cizim', 'hata') or not s['si']:
            continue
        ad = s['a'] or s['b'] or s['m'][:60]
        k = (s['boyut'], round(s['si'], 12), s['ondalik'], s['birim'])
        d.setdefault(k, dict(s, adlar=OrderedDict()))['adlar'][(s['yer'], ad)] = s['m'][:60]
    grup = {}
    for (b, *_), s in d.items():
        grup.setdefault(b, []).append(s)
    for b, l in grup.items():
        l.sort(key=lambda s: abs(s['si']))
        ob = [l[0]]
        for s in l[1:]:
            if abs(s['si']) <= abs(ob[-1]['si']) * (1 + oran):
                ob.append(s)
            else:
                yield b, ob
                ob = [s]
        yield b, ob


def main():
    p = argparse.ArgumentParser()
    p.add_argument('dokum')
    p.add_argument('--oran', type=float, default=.03)
    p.add_argument('--boyut', nargs='*')
    a = p.parse_args()
    o = json.load(open(a.dokum, encoding='utf-8'))
    for b, ob in obekler(o, a.oran):
        if a.boyut and b not in a.boyut:
            continue
        ayri = [ob[0]]
        for s in ob[1:]:
            if not all(ayni(s, q) for q in ob):
                ayri.append(s)
        if len(ayri) < 2:
            continue
        print('== %s' % b)
        for s in ob:
            y = {}
            for (yer, ad), m in s['adlar'].items():
                y.setdefault(ad[:44], []).append(yer.split('/')[-1][:16] if not yer.startswith('dosya') else yer[6:22])
            print('  %-14s %s' % ((s['ham'] + ' ' + s['birim']), ' ; '.join('%s [%s]' % (k, ','.join(sorted(set(v)))[:60]) for k, v in list(y.items())[:7])))


if __name__ == '__main__':
    main()
