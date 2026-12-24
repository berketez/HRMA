#!/usr/bin/env python3
"""Görsel kabul denetimleri G1–G6 ve G8 (CV-10; ölçüt ``OLCUTLER.md``).

    python tools/cad_kabul/denetim.py <kare dizini> <ağ.npz> <montaj.json>
        [--tekrar <ikinci kare dizini>]

Sayılar kimlik karesinden ve kesit ağlarından ölçülür; ışıklı kareye ve
hedef görsellere piksel benzerliği (SSIM vb.) uygulanmaz.
Çıktı: ``<kare dizini>/denetim.json``; kırmızı varsa çıkış kodu 1.
"""

import json
import pathlib
import sys

import numpy as np

_BU = pathlib.Path(__file__).resolve()
sys.path[:0] = [str(_BU.parent), str(_BU.parents[2])]
from gorunum import H, VIEWS, W, WHOLE  # noqa: E402
from onizleme import decode  # noqa: E402

MIN_PART_PX = 60
MIN_MARGIN, MIN_FILL = 0.03, 0.50
MIN_TEXT_PX, MIN_CONTRAST = 14, 4.5
#: Kanal sayımında gürültü tabanı: bundan küçük leke kanal değildir [piksel].
MIN_VOID_PX = 8


def _karar(ok, deger, sinir, **ek):
    return {'ok': None if ok is None else bool(ok), 'value': deger,
            'limit': sinir, **ek}


def g1_no_lost_parts(kimlikler, parcalar):
    """Her parça kaydı en az bir görünümde yeterince görünür mü?"""
    en = {}
    for ad, sira in kimlikler.items():
        say = np.bincount(sira[sira >= 0], minlength=len(parcalar))
        for pid in {p['id'] for p in parcalar}:
            n = int(sum(say[i] for i, p in enumerate(parcalar)
                        if p['id'] == pid))
            if n > en.get(pid, (-1, ''))[0]:
                en[pid] = (n, ad)
    kayip = sorted(p for p, (n, _a) in en.items() if n < MIN_PART_PX)
    az = min(en.items(), key=lambda q: q[1][0]) if en else None
    return _karar(bool(en) and not kayip, kayip, f'>= {MIN_PART_PX} px',
                  smallest=az and {'part': az[0], 'px': az[1][0],
                                   'view': az[1][1]}, parts=len(en))


def g2_framing(kimlikler):
    kotu, deger = [], {}
    for ad in WHOLE:
        if ad not in kimlikler:
            continue
        ys, xs = np.nonzero(kimlikler[ad] >= 0)
        if not len(xs):
            kotu.append(ad)
            continue
        kenar = min(xs.min() / W, 1 - (xs.max() + 1) / W,
                    ys.min() / H, 1 - (ys.max() + 1) / H)
        dolu = max(np.ptp(xs) / W, np.ptp(ys) / H)
        deger[ad] = [round(float(kenar), 4), round(float(dolu), 4)]
        if kenar < MIN_MARGIN or dolu < MIN_FILL:
            kotu.append(ad)
    return _karar(bool(deger) and not kotu, deger,
                  [MIN_MARGIN, MIN_FILL], bad=kotu)


def count_voids(kapak):
    """Kesit yüzünün iç boşlukları: ``[piksel]`` (dışa açılan sayılmaz)."""
    from scipy import ndimage
    et, n = ndimage.label(~kapak)
    if not n:
        return []
    dis = set(np.concatenate([et[0], et[-1], et[:, 0], et[:, -1]]))
    say = np.bincount(et.ravel())
    return sorted(int(say[i]) for i in range(1, n + 1)
                  if i not in dis and say[i] >= MIN_VOID_PX)


def g3_channels(kapak, beklenen):
    """Enine kesitte sayılan kanal = planın kanal sayısı. En büyük iç
    boşluk yanma odasıdır, sayılmaz."""
    if beklenen is None:
        return _karar(None, None, None, note='no channels in this motor')
    q = count_voids(kapak)
    n = len(q) - 1 if q else 0
    return _karar(n == beklenen, n, beklenen,
                  void_px=[q[0], q[-2]] if n > 0 else None)


def g4_capped(parcalar):
    """Kesilen her katının ağı kapalı ve kesit yüzü var mı?"""
    acik = sorted({p['leaf'] for p in parcalar for a in
                   ('open_yarim', 'open_enine') if p.get(a, 0) > 0})
    kapaksiz = sorted(p['leaf'] for p in parcalar
                      if p['cut_expected'] and not p['cap_tris'])
    return _karar(not acik and not kapaksiz, acik + kapaksiz, 0,
                  cut_solids=sum(p['cut_expected'] for p in parcalar))


def luminance(c):
    q = [v / 255 for v in c]
    q = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in q]
    return .2126 * q[0] + .7152 * q[1] + .0722 * q[2]


def contrast(a, b):
    """WCAG 2.x karşıtlık oranı."""
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return (x + .05) / (y + .05)


def g5_labels(etiketler, kimlikler, parcalar):
    """Örtüşme, taşma, yazı boyu, karşıtlık ve çapanın kendi parçasında
    oluşu. ``etiketler``: görünüm -> ``annotate`` kaydı."""
    sorun, sayi, boy, kar = [], 0, 1e9, 1e9
    for ad, e in etiketler.items():
        sayi += len(e['boxes'])
        boy = min(boy, e['font_px'])
        kar = min(kar, contrast(e['ink'], e['paper']))
        sorun += [f'{ad}: {p} yerleşmedi' for p in e['not_placed']]
        ks = e['boxes']
        for i, a in enumerate(ks):
            if a['x'] < 0 or a['x'] + a['w'] > W:
                sorun.append(f"{ad}: {a['id']} kare dışında")
            for b in ks[i + 1:]:
                if a['x'] < b['x'] + b['w'] and b['x'] < a['x'] + a['w'] \
                        and a['y'] < b['y'] + b['h'] \
                        and b['y'] < a['y'] + a['h']:
                    sorun.append(f"{ad}: {a['id']} / {b['id']} örtüşüyor")
            x, y = a['anchor']
            k = kimlikler[ad][y, x]
            if k < 0 or parcalar[k]['id'] != a['id']:
                sorun.append(f"{ad}: {a['id']} çapası başka yerde")
    if not etiketler:
        return _karar(False, ['etiket yok'], 0)
    return _karar(not sorun and boy >= MIN_TEXT_PX and kar >= MIN_CONTRAST,
                  sorun, 0, labels=sayi, text_px=boy,
                  contrast=round(kar, 1))


def g8_deterministic(a, b):
    """İki koşunun kimlik kareleri bit-aynı mı?"""
    fark = {ad: int((a[ad] != b[ad]).sum()) for ad in a if ad in b}
    return _karar(bool(fark) and not any(fark.values()), fark, 0)


def run(kare, npz, montaj, tekrar=None):
    kare = pathlib.Path(kare)
    bilgi = json.loads(str(np.load(npz)['bilgi']))
    parca = bilgi['parts']
    d = json.load(open(montaj, encoding='utf-8'))
    ham = {ad: decode(kare / f'{ad}_kimlik.png') for ad in VIEWS
           if (kare / f'{ad}_kimlik.png').exists()}
    kim = {ad: q[0] for ad, q in ham.items()}
    et = {ad: json.loads((kare / f'{ad}_etiketli.json').read_text('utf-8'))
          for ad in kim if (kare / f'{ad}_etiketli.json').exists()}
    plan = {p['id'] for p in d['plan']['parts']
            if p['geometry']['kind'] != 'groove'}
    agda = {p['id'] for p in parca}
    eksik = [m for m in d['montaj']['bom']['missing']
             if m.get('reason_code') not in ('not_applicable', 'superseded')]
    out = {
        'G1': g1_no_lost_parts(kim, parca), 'G2': g2_framing(kim),
        'G3': g3_channels(ham['enine_kesit'][1] if 'enine_kesit' in ham
                          else np.zeros((H, W), bool), bilgi['channels']),
        'G4': g4_capped(parca), 'G5': g5_labels(et, kim, parca),
        'G6': _karar(plan <= agda, sorted(plan - agda), 0,
                     not_drawn=[{k: m.get(k) for k in (
                         'id', 'name', 'reason_code', 'reason')}
                         for m in eksik])}
    if tekrar:
        ikinci = {ad: decode(pathlib.Path(tekrar) / f'{ad}_kimlik.png')[0]
                  for ad in kim
                  if (pathlib.Path(tekrar) / f'{ad}_kimlik.png').exists()}
        out['G8'] = g8_deterministic(kim, ikinci)
    (kare / 'denetim.json').write_text(json.dumps(
        out, ensure_ascii=False, indent=1), encoding='utf-8')
    return out


if __name__ == '__main__':
    a = sys.argv[1:]
    tek = None
    if '--tekrar' in a:
        i = a.index('--tekrar')
        tek = a[i + 1]
        a = a[:i] + a[i + 2:]
    s = run(*a, tekrar=tek)
    for k, v in s.items():
        print(k, {True: 'geçti', False: 'KIRMIZI', None: 'uygulanmaz'}[
            v['ok']], json.dumps(v['value'], ensure_ascii=False)[:200])
    sys.exit(any(v['ok'] is False for v in s.values()))
