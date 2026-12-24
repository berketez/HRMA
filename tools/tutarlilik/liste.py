"""Tarama dökümünü okur: kayıtları yer/ad/sayı satırına çevirir, süzer.

  python -m tools.tutarlilik.liste DOKUM.json [--yer DESEN] [--ad DESEN] [--boyut N]
"""
import argparse
import json
import re

from tools.tutarlilik.okuma import BIRIM, sayilar

#: tablo adındaki birim: "Güç, kW | Oksitleyici pompası", "Sıcaklık, K"
_BIRIMLI = re.compile(r', ([^|,]+?)(?= \||$)')


def _tablo_birimi(s, ad):
    """Hücre birimsizse satır ya da sütun başlığının birimini uygular."""
    if s['boyut'] is None and s['birim'] is None:
        for b in _BIRIMLI.findall(ad):
            if b in BIRIM:
                boyut, k = BIRIM[b]
                return dict(s, boyut=boyut, birim=b, si=s['deger'] * k,
                            yari=s['yari'] * k)
    return s


def satirlar(o):
    for k in o['kayit']:
        for s in sayilar(k['m']):
            a = k['a']
            if k['y'] in ('cizim', 'button'):
                # çizim etiketi "Boğaz Ø29,99": ad sayıdan önceki sözcükler;
                # birimsiz çap yazısı çizimde mm'dir
                a = re.sub(r'[Ø\s]+$', '', k['m'].split(s['ham'])[0]).strip() or a
                if s['boyut'] is None and 'Ø' + s['ham'] in k['m']:
                    s = dict(s, boyut='m', birim='mm', si=s['deger'] * 1e-3,
                             yari=s['yari'] * 1e-3)
            if k['y'] == 'tablo':
                s = _tablo_birimi(s, a)
            yield dict(s, yer=k['yer'], y=k['y'], b=k['b'], a=a, m=k['m'])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('dokum')
    p.add_argument('--yer', default='')
    p.add_argument('--ad', default='')
    p.add_argument('--boyut')
    a = p.parse_args()
    o = json.load(open(a.dokum, encoding='utf-8'))
    for k in o['kayit']:
        t = '%s > %s' % (k['b'], k['a'])
        if re.search(a.yer, k['yer']) and re.search(a.ad, t + ' ' + k['m'], re.I):
            if a.boyut and not any(s['boyut'] == a.boyut for s in sayilar(k['m'])):
                continue
            print('%-24s %-6s %s = %s' % (k['yer'], k['y'], t[:70], k['m'][:110]))


if __name__ == '__main__':
    main()
