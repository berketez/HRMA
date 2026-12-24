#!/usr/bin/env python3
"""Motor başına tek dosyalık HTML karne (CV-10 §6.5).

    python tools/cad_kabul/kontak_sayfasi.py --motor liquid
        --kare <kare dizini> --karne <x.karne.json> --eski <x_eski.karne.json>
        --montaj <montaj.json> --bulgular docs/kabul/cad-v2/bulgular.json
        --cikti docs/kabul/cad-v2/liquid.html [--blender <dizin>]
        [--hedef <hedef görsel dizini>]

Sayfa yalnız ölçülmüş dosyaları okur; hiçbir sayı burada üretilmez. Hedef
görseller üçüncü tarafındır: ``--hedef`` yalnız yerel kopyada kullanılır,
depodaki sayfaya girmez.
"""

import argparse
import base64
import html
import io
import json
import pathlib
import re
import sys

_BU = pathlib.Path(__file__).resolve()
sys.path[:0] = [str(_BU.parent), str(_BU.parents[1])]
from gorunum import VIEWS, title  # noqa: E402
from step_karne import INVENTORY_TEXT  # noqa: E402

GATE_TEXT = {
    'G1': 'Her parça en az bir karede görünüyor',
    'G2': 'Gövde kareye oturuyor',
    'G3': 'Enine kesitte sayılan kanal = plandaki kanal',
    'G4': 'Kesilen her parçanın kesit yüzü kapalı',
    'G5': 'Etiketler okunuyor, örtüşmüyor, kendi parçasını gösteriyor',
    'G6': 'Planda çizilen her parça dosyada var',
    'G8': 'Aynı girdi aynı kareyi veriyor'}
WARN_TEXT = {
    'hole_below_limit': 'Delik imal ve tıkanma sınırının altında',
    'hole_plugging': 'Delik tıkanma eğilimi sınırının altında',
    'wall_too_thin': 'Et, ince cidar sınırının altında'}

CSS = """
:root{--ink:#1a1f26;--soft:#5b6673;--line:#dfe3e8;--bad:#b3261e;--ok:#1d6b3a}
*{box-sizing:border-box}
body{margin:0;background:#fff;color:var(--ink);font:16px/1.55 -apple-system,
"Segoe UI",Roboto,Arial,sans-serif}
main{max-width:1180px;margin:0 auto;padding:40px 24px 80px}
h1{font-size:30px;line-height:1.2;margin:0 0 12px;letter-spacing:-.01em}
h2{font-size:21px;margin:48px 0 14px}
p{max-width:74ch;margin:0 0 12px}
.soft{color:var(--soft);font-size:14px}
figure{margin:0 0 26px}
figure img{width:100%;height:auto;display:block;border:1px solid var(--line)}
figcaption{color:var(--soft);font-size:14px;padding-top:6px}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));
gap:20px}
.wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:15px}
th,td{text-align:left;padding:7px 14px 7px 0;border-bottom:1px solid
var(--line);vertical-align:top}
th{font-weight:600;color:var(--soft);font-size:13px}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;
white-space:nowrap}
.bad{color:var(--bad);font-weight:600}.ok{color:var(--ok)}
li{margin:0 0 8px;max-width:78ch}
@media(max-width:520px){.two{grid-template-columns:1fr}}
"""


def img(yol, en=1400, kalite=82):
    from PIL import Image
    im = Image.open(yol).convert('RGB')
    if im.width > en:
        im = im.resize((en, round(im.height * en / im.width)),
                       Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, 'JPEG', quality=kalite, optimize=True, progressive=True)
    return 'data:image/jpeg;base64,' + base64.b64encode(b.getvalue()).decode()


def e(s):
    return html.escape(str(s))


def tr(v, n=2):
    """Türkçe ondalık yazım."""
    s = f'{v:.{n}f}'
    return s.replace('.', ',')


def leaf_title(ad):
    return title(re.sub(r'^(.*_washers|.*_bolts|.*_nuts)_\d+$', r'\1', ad))


def figure(yol, alt, en=1400):
    return (f'<figure><img alt="{e(alt)}" src="{img(yol, en)}">'
            f'<figcaption>{e(alt)}</figcaption></figure>')


def kod(s):
    """`` `ad` `` -> <code>."""
    return re.sub(r'`([^`]+)`', r'<code>\1</code>', e(s))


def page(a):
    k = json.load(open(a.karne, encoding='utf-8'))
    o = json.load(open(a.eski, encoding='utf-8'))
    d = json.load(open(a.montaj, encoding='utf-8'))
    kare = pathlib.Path(a.kare)
    dn = json.loads((kare / 'denetim.json').read_text('utf-8'))
    b = json.load(open(a.bulgular, encoding='utf-8'))
    m = b['motorlar'][a.motor]
    g = d['montaj']
    s = ['<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width,'
         f'initial-scale=1"><title>CAD karnesi: {e(m["ad"])}</title>'
         f'<style>{CSS}</style></head><body><main>',
         f'<h1>{e(m["ad"])}</h1>', f'<p>{e(m["hukum"])}</p>']
    kutle = (g['mass']['empty'] or {}).get('mass_kg')
    s.append(
        f'<p class="soft">{k["tree"]["leaves"]} katı, '
        f'{k["tree"]["families"]} ayrı parça. Geçersiz katı '
        f'{len(k["validity"]["invalid"])}, kapalı olmayan '
        f'{len(k["validity"]["open"])}, parça çakışması '
        f'{g["interference"]["interferences"]}. Boş kütle '
        f'{tr(kutle) if kutle else "yazılmadı"} kg. Dosya '
        f'{e(k["header"]["ap"])}, {tr(k["bytes"] / 1e6, 1)} MB. '
        f'Ölçüm: {e(b["tarih"])}.</p>')
    bl = pathlib.Path(a.blender) if a.blender else None

    def goruntu(ad):
        q = bl / f'{a.motor}_{ad}.png' if bl else None
        return q if q and q.exists() else kare / f'{ad}.png'
    s.append(figure(goruntu('izometrik'), VIEWS['izometrik'][3]))
    s.append(figure(goruntu('yarim_kesit'), VIEWS['yarim_kesit'][3]))
    s.append('<h2>Parçalar</h2><p class="soft">Ölçünün yanındaki harf '
             'kaynağını söyler: [H] hesap, [K] kullanıcı, [S] standart, '
             '[Y] yerleşim kuralı, [T] tipik değer.</p>')
    for ad in ('yarim_kesit', 'kafa', 'patlatilmis'):
        s.append(figure(kare / f'{ad}_etiketli.png',
                        VIEWS[ad][3] + ', parça adlarıyla', 1600))
    s.append('<div class="two">')
    for ad in ('enjektor_yuzu', 'enine_kesit', 'yan'):
        if (kare / f'{ad}.png').exists():
            s.append(figure(kare / f'{ad}.png', VIEWS[ad][3], 1000))
    s.append('</div>')
    if a.hedef:
        s.append('<h2>Hedef görseller</h2><div class="two">')
        for f in sorted(pathlib.Path(a.hedef).glob('*')):
            if f.suffix.lower() in ('.png', '.jpg', '.jpeg'):
                s.append(figure(f, f.stem, 900))
        s.append('</div>')
    s.append('<h2>Hedef görsellerden farkı</h2><ul>')
    s += [f'<li>{kod(q)}</li>' for q in m['fark']] + ['</ul>']
    s.append('<h2>Ne eklersek gerçek motora benzer</h2><div class="wrap">'
             '<table><tr><th>Sıra</th><th>Ne</th><th>Hesap mı, görünüş mü'
             '</th><th>Neden</th><th>Bugünkü durum</th></tr>')
    for q in b['liste']:
        if q['no'] in m['eklenecek']:
            s.append(f'<tr><td class="n">{q["no"]}</td><td>{e(q["ne"])}</td>'
                     f'<td>{e(q["tur"])}</td><td>{kod(q["neden"])}</td>'
                     f'<td>{kod(q["durum"])}</td></tr>')
    s.append('</table></div><p class="soft">Sıra numaraları dört motorun '
             'ortak listesindendir; bu motora uymayan satırlar atlandı.</p>')
    s.append('<h2>Ayrıntı sayımı: yayındaki 3.0.7 dosyası ve bugünkü tam '
             'montaj</h2><div class="wrap"><table><tr><th>Ayrıntı</th>'
             '<th class="n">3.0.7</th><th class="n">Tam montaj</th></tr>'
             f'<tr><td>Katı</td><td class="n">{o["tree"]["leaves"]}</td>'
             f'<td class="n">{k["tree"]["leaves"]}</td></tr>')
    for ad, (t, _en) in INVENTORY_TEXT.items():
        x, y = o['inventory'][ad], k['inventory'][ad]
        kotu = ad.startswith('faceted') and y or ad in (
            'chamfers', 'fillets') and not y
        s.append(f'<tr><td>{e(t)}</td><td class="n">{x}</td><td class="n'
                 f'{" bad" if kotu else ""}">{y}</td></tr>')
    s.append(f'<tr><td>100 cm² yüzeye düşen ayrıntı</td><td class="n">'
             f'{tr(o["density"]["per_100cm2"])}</td><td class="n">'
             f'{tr(k["density"]["per_100cm2"])}</td></tr></table></div>')
    f = k['fabrication']
    s.append('<h2>İmal edilebilirlik</h2><div class="two"><div><table>'
             '<tr><th>En ince etler</th><th class="n">mm</th></tr>')
    s += [f'<tr><td>{e(leaf_title(q["part"]))}</td><td class="n">'
          f'{tr(q["mm"])}</td></tr>' for q in f['thinnest_walls'][:6]]
    s.append('</table></div><div><table><tr><th>En küçük delikler</th>'
             '<th class="n">mm</th></tr>')
    s += [f'<tr><td>{e(leaf_title(q["part"]))}</td><td class="n">'
          f'{tr(q["mm"])}</td></tr>' for q in f['smallest_holes'][:5]]
    s.append('</table></div></div>')
    s.append(f'<p>Yarıçapı sıfır iç köşe: {f["sharp_internal_turned"]} '
             f'tornalanan, {f["sharp_internal_milled"]} frezelenen. '
             'Tornada takım ucu, frezede çakı yarıçapı kadar yuvarlaklık '
             'kalır; dosyada bu yarıçap yazmıyor.</p>')
    for u in f['warnings']:
        s.append(f'<p class="bad">{WARN_TEXT[u["code"]]}: '
                 f'{e(leaf_title(u["part"]))}, {tr(u["value_mm"])} mm '
                 f'(sınır {tr(u["limit_mm"])} mm).</p>')
    s += [f'<p class="bad">{kod(q)}</p>' for q in m.get('uyari', ())]
    if f.get('wall_note'):
        s.append(f'<p class="bad">Et ölçülmedi: {e(f["wall_note"])}</p>')
    if not f['warnings']:
        s.append('<p>Kaynaklı sınırların altında kalan et ya da delik yok '
                 '(delik 0,51 mm: NASA SP-8089; et 0,25 mm: NASA SP-8087).'
                 '</p>')
    yok = dn['G6']['not_drawn']
    s.append('<h2>Çizilmeyen parçalar</h2>')
    s += [f'<p><b>{e(title(q["name"]))}</b>: {e(q["reason"])}</p>'
          for q in yok] or ['<p>Planda adı geçip çizilmeyen parça yok.</p>']
    s.append('<h2>Görüntü denetimleri</h2><div class="wrap"><table>')
    for g_, t in GATE_TEXT.items():
        if g_ in dn:
            v = dn[g_]['ok']
            s.append(f'<tr><td>{g_}</td><td>{e(t)}</td><td class="'
                     f'{"ok" if v else "bad" if v is False else "soft"}">'
                     f'{ {True: "geçti", False: "kırmızı"}.get(v, "bu motorda uygulanmaz")}'
                     '</td></tr>')
    s.append('</table></div></main></body></html>')
    return '\n'.join(s)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for ad in ('motor', 'kare', 'karne', 'eski', 'montaj', 'bulgular',
               'cikti'):
        p.add_argument('--' + ad, required=True)
    p.add_argument('--blender')
    p.add_argument('--hedef')
    a = p.parse_args(argv)
    t = page(a)
    pathlib.Path(a.cikti).write_text(t, encoding='utf-8')
    print(a.cikti, round(len(t) / 1e6, 2), 'MB')


if __name__ == '__main__':
    main()
