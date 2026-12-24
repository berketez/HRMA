"""Kavram kıyası: aynı adlı gösterimler yanıtın değeriyle ve birbiriyle aynı mı?

  python -m tools.tutarlilik.kiyas DOKUM.json [...]     tablo + bulgular
"""
import json
import re
import sys

from tools.tutarlilik.kavram import LISTE
from tools.tutarlilik.liste import satirlar
from tools.tutarlilik.okuma import ayni

#: T7'nin kasıtlı ayrı basamakları: (yer deseni, gerekçe)
KASITLI = [
    (r'^dosya/', 'dosya kendi biçimini taşır (çizim ölçüsü, PDF, Excel ham değer)'),
    (r'^sonuc/cea|^calisma/cea', 'CEA kıyası: fark ancak fazla basamakla görünür'),
    (r'^sonuc/enjHesap', 'elle hesap: tasarımla fark 0,01 altında'),
    (r'^sonuc/imalat', 'işleme toleransı'),
    (r'^analiz/', 'analiz kendi yakınsama basamağını yazar'),
    (r'^ucus/form', 'uçuş formu kütleleri 0,01 kg basamakla toplar'),
]
#: uçuş formu kalemleri 0,01 kg'a yuvarlayıp toplar: toplam bu kadar oynar
FORM_PAYI_KG = .01


def _yer(y):
    return re.sub(r':.*', '', y)


def kiyasla(o):
    """``[{id, beklenen, kayit, ayrilan, yerler, basamak}]``; değer yoksa atlar."""
    dil, l = o.get('dil', 'tr'), list(satirlar(o))
    # aynı metnin ilk uygun sayısı okunur ("2,36 s (2,32–2,57)" -> 2,36)
    out = []
    for k in LISTE[o['motor']]:
        bek = k['beklenen'](o['yanit'])
        if bek is None:
            continue
        ad = re.compile('(?:%s)$' % (k[dil] if dil == 'tr' else k['en'] + '|' + k['tr']))
        tur = set(k['y'].split()) if k['y'] else {'dl', 'tablo', 'dosya'}
        if 'dl' in tur:
            tur |= {'cizim', 'button'}
        kayit, gorulen = [], set()
        for s in l:
            if s['y'] not in tur or s['boyut'] != k['boyut'] or not ad.match(s['a']):
                continue
            if k['yer'] and not re.search(k['yer'], s['yer']):
                continue
            a = (s['yer'], s['b'], s['a'], s['m'])
            if a in gorulen:
                continue
            gorulen.add(a)
            if s['yer'].startswith('ucus/form') and s['boyut'] == 'kg':
                s = dict(s, yari=s['yari'] + FORM_PAYI_KG)
            kayit.append(s)
        b = {'si': bek, 'yari': 0.0}
        bas = {}
        for s in kayit:
            if not any(re.search(d, s['yer']) for d, _ in KASITLI) and not (
                    k['ayrik'] and re.search(k['ayrik'], s['yer'])):
                bas.setdefault((s['birim'], s['ondalik']), set()).add(_yer(s['yer']))
        birim = {}
        for (u, d), y in bas.items():
            birim.setdefault(u, {})[d] = sorted(y)
        out.append({'id': k['id'], 'beklenen': bek, 'kayit': kayit,
                    'ayrilan': [s for s in kayit if not ayni(b, s)],
                    'yerler': sorted({_yer(s['yer']) for s in kayit}),
                    'basamak': {u: d for u, d in birim.items() if len(d) > 1}})
    return out


def main():
    for d in sys.argv[1:]:
        o = json.load(open(d, encoding='utf-8'))
        r = kiyasla(o)
        print('== %s %s: %d kavram, %d gösterim, tek yerli %s' % (
            o['motor'], o['dil'], len(r), sum(len(k['kayit']) for k in r),
            [k['id'] for k in r if len(k['yerler']) < 2]))
        for k in r:
            for s in k['ayrilan']:
                print('  AYRI %-16s beklenen %.6g | %s: %s > %s = %s' % (
                    k['id'], k['beklenen'], s['yer'], s['b'][:24], s['a'][:40], s['m'][:60]))
            for u, d2 in k['basamak'].items():
                print('  BASAMAK %-13s %s %s' % (k['id'], u, d2))


if __name__ == '__main__':
    main()
