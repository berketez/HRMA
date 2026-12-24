#!/usr/bin/env python3
"""Parça etiketleri: ad + ana ölçü + kaynak kısaltması (CV-10).

    python tools/cad_kabul/etiket_bindir.py <kare dizini> <ağ.npz>
        <montaj.json> [görünüm ...] [--en]

Etiketin çapası parçanın kimlik karesindeki piksel kümesinin en iç noktasıdır,
yani çizgi her zaman gerçekten görünen parçaya gider. Metin uydurulmaz: ad
``gorunum.NAMES``ten, ölçü plan kaydından okunur. Etiketler görüntünün üstüne
değil, üst ve alt bantlara yazılır; kutular birbirini kesmez.
"""

import json
import pathlib
import sys

import numpy as np

_BU = pathlib.Path(__file__).resolve()
sys.path[:0] = [str(_BU.parent), str(_BU.parents[2])]
from gorunum import H, KEY_DIMS, VIEWS, W, title  # noqa: E402

FONT_PX = 19
ROW_H, GAP, BAND_ROWS = 30, 12, 5
MIN_ANCHOR_PX = 60
INK, PAPER, LINE = (22, 27, 33), (255, 255, 255), (92, 104, 118)
FONTS = ('/System/Library/Fonts/Supplemental/Arial.ttf',
         '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')


def font(px=FONT_PX):
    from PIL import ImageFont
    for f in FONTS:
        if pathlib.Path(f).exists():
            return ImageFont.truetype(f, px)
    raise SystemExit('yazı tipi bulunamadı')


def source_tag(kaynak):
    """[H]/[K]/[S]/[Y]/[T]: tablo üründen okunur (tek kaynak)."""
    from hrma.export.bom_export import source_tag as t
    return t(kaynak)


def label_text(part, dil=0):
    ad = title(part['name'], dil)
    for alan, tr, en in KEY_DIMS:
        q = (part.get('dims') or {}).get(alan)
        if isinstance(q, dict) and isinstance(q.get('value'), (int, float)):
            v = f"{q['value']:.2f}".rstrip('0').rstrip('.')
            if not dil:
                v = v.replace('.', ',')
            on = (tr, en)[dil]
            on = f'{on}{v}' if on in ('M', 'Ø') else f'{on} {v}'
            return f"{ad} · {on}{'' if on.startswith('M') else ' mm'} " \
                   f"[{source_tag(q.get('source'))}]"
    return ad


def anchors(sira, parcalar):
    """Parça kimliği -> (x, y, piksel): kümenin kenardan en uzak pikseli."""
    from scipy import ndimage
    out = {}
    kimlik = sorted({p['id'] for p in parcalar})
    no = np.array([kimlik.index(p['id']) for p in parcalar] + [-1])
    alan = no[sira]                    # -1 -> son öge (-1)
    for k, pid in enumerate(kimlik):
        m = alan == k
        n = int(m.sum())
        if n < MIN_ANCHOR_PX:
            continue
        et, say = ndimage.label(m)
        b = np.bincount(et.ravel())[1:].argmax() + 1
        ys, xs = np.nonzero(et == b)
        y0, x0 = ys.min(), xs.min()
        alt = np.pad(et[y0:ys.max() + 1, x0:xs.max() + 1] == b, 1)
        u = ndimage.distance_transform_edt(alt)
        y, x = np.unravel_index(u.argmax(), u.shape)
        out[pid] = (int(x + x0 - 1), int(y + y0 - 1), n)
    return out


def _row_with(row, yeni, en):
    """Satıra bir kutu daha: ``(sıralı x listesi, kayma)`` ya da ``None``.
    Kutular isteklerine en yakın yerde, sıra bozulmadan, boşlukla durur."""
    q = sorted(row + [yeni], key=lambda k: (k['want'] + k['w'] / 2, k['id']))
    if sum(k['w'] + GAP for k in q) + GAP > en:
        return None
    x, sol = [], GAP
    for k in q:
        sol = max(sol, k['want'])
        x.append(sol)
        sol += k['w'] + GAP
    sag = en - GAP
    for i in range(len(q) - 1, -1, -1):
        x[i] = min(x[i], sag - q[i]['w'])
        sag = x[i] - GAP
    return q, x, sum(abs(a - k['want']) for a, k in zip(x, q))


def place(ogeler, olc, en=W, satir=BAND_ROWS):
    """``[(x, y, metin, pid)]`` -> kutular. Kutular örtüşmez ve kareden
    taşmaz; hiçbir banda sığmayan etiketin kimliği ayrıca döner."""
    sirali = sorted(ogeler, key=lambda q: (q[1], q[0]))
    yari = (len(sirali) + 1) // 2
    satirlar = {(b, r): [] for b in (0, 1) for r in range(satir)}
    sigmayan = []
    for b, qs in ((0, sirali[:yari]), (1, sirali[yari:])):
        for ax, ay, metin, pid in sorted(qs, key=lambda q: q[0]):
            w = olc(metin) + 16
            yeni = {'w': w, 'text': metin, 'id': pid, 'anchor': (ax, ay),
                    'want': min(max(ax - w / 2, GAP), en - w - GAP)}
            for bant in (b, 1 - b):
                aday = []
                for r in range(satir):
                    d = _row_with(satirlar[bant, r], yeni, en)
                    if d:
                        eski = sum(abs(k['x'] - k['want'])
                                   for k in satirlar[bant, r])
                        aday.append((d[2] - eski, r, d))
                if aday:
                    _m, r, (q, x, _k) = min(aday, key=lambda c: c[:2])
                    for k, xx in zip(q, x):
                        k['x'] = xx
                    satirlar[bant, r] = q
                    break
            else:
                sigmayan.append(pid)
    kutular = []
    for (bant, r), q in satirlar.items():
        for k in q:
            k.update(row=r, band=bant, h=ROW_H - 4, y=6 + ROW_H * (
                r if bant == 0 else satir - 1 - r))
            del k['want']
            kutular.append(k)
    return kutular, sigmayan


def annotate(kare_dizini, npz, montaj, ad, dil=0):
    from PIL import Image, ImageDraw
    from onizleme import decode
    kare = pathlib.Path(kare_dizini)
    plan = json.load(open(montaj, encoding='utf-8'))['plan']
    kayit = {p['id']: p for p in plan['parts']}
    bilgi = json.loads(str(np.load(npz)['bilgi']))
    sira, _k = decode(kare / f'{ad}_kimlik.png')
    capa = anchors(sira, bilgi['parts'])
    f = font()
    ogeler = [(x, y, label_text(kayit[pid], dil), pid)
              for pid, (x, y, _n) in capa.items()]
    kutular, sigmayan = place(ogeler, lambda m: f.getlength(m))
    B = BAND_ROWS * ROW_H + 12
    im = Image.new('RGB', (W, H + 2 * B), (247, 248, 250))
    im.paste(Image.open(kare / f'{ad}.png').convert('RGB'), (0, B))
    c = ImageDraw.Draw(im)
    for k in kutular:
        k['y'] += 0 if k['band'] == 0 else B + H
        ax, ay = k['anchor'][0], k['anchor'][1] + B
        cx = min(max(ax, k['x'] + 8), k['x'] + k['w'] - 8)
        cy = k['y'] + (k['h'] if k['band'] == 0 else 0)
        c.line([(cx, cy), (ax, ay)], fill=(255, 255, 255), width=4)
        c.line([(cx, cy), (ax, ay)], fill=LINE, width=2)
        c.ellipse([ax - 5, ay - 5, ax + 5, ay + 5], fill=(200, 60, 30),
                  outline=(255, 255, 255), width=2)
    for k in kutular:
        c.rounded_rectangle([k['x'], k['y'], k['x'] + k['w'],
                             k['y'] + k['h']], 5, fill=PAPER, outline=LINE)
        c.text((k['x'] + 8, k['y'] + k['h'] / 2), k['text'], font=f,
               fill=INK, anchor='lm')
    son = '_etiketli_en' if dil else '_etiketli'
    im.save(kare / f'{ad}{son}.png', optimize=True)
    kayitlar = {'boxes': kutular, 'not_placed': sigmayan, 'font_px': FONT_PX,
                'ink': INK, 'paper': PAPER, 'band_px': B,
                'cap_height_px': round(f.getbbox('H')[3] - f.getbbox('H')[1])}
    (kare / f'{ad}{son}.json').write_text(json.dumps(
        kayitlar, ensure_ascii=False), encoding='utf-8')
    return kayitlar


if __name__ == '__main__':
    a = [q for q in sys.argv[1:] if q != '--en']
    for gor in a[3:] or ('yarim_kesit', 'kafa', 'patlatilmis'):
        r = annotate(a[0], a[1], a[2], gor, int('--en' in sys.argv))
        print(gor, len(r['boxes']), 'etiket; sığmayan', r['not_placed'],
              VIEWS[gor][3])
