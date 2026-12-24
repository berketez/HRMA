#!/usr/bin/env python3
"""Natural Earth yerleşim alanları ve ana yollar -> HMV1 (şehir vektörleri).

V3.1.0 / DÜNYA (22 Ara 2026). Girdi (Natural Earth v5.1.2, kamu malı):

* ``ne_10m_urban_areas.geojson`` — yerleşim alanı çokgenleri,
* ``ne_10m_roads.geojson`` — ana yol çizgileri.

Çıktı iki dosyadır: ``vectors_city_10m.bin`` ve
``vectors_city_manifest.json``. Biçim HMV1'dir (tek tanım:
``build_map_detail_assets.py``; yazıcı, nicemleme, hücre ızgarası ve
``min_zoom`` kodlaması ORADAN çağrılır, kopyalanmaz). İstemci
``hrma/static/js/launch_site_cities.js`` (LaunchSiteCityVectors) okur; dosya
pakette yoksa katman ekranda hiç görünmez.

HMV1 yalnız çizgi taşır. Çokgenler şu sözleşmeyle halka olarak yazılır
(manifestte ``geometry: polygon_rings``): dış halka saat yönünün tersine,
delikleri hemen ardından saat yönünde, her halka kapalı (ilk köşe = son köşe).
Bir çokgenin bütün halkaları TEK hücrededir (dış halkanın ilk köşesinin
hücresi); halka hücre sınırında bölünmez, hücre kutusu gerçek köşelerden gelir.

Kanıt: kaynak dosya ``SHA256SUMS.txt`` listesinde yoksa ya da özeti tutmazsa
üretim yapılmaz, hiçbir dosya yazılmaz (çıkış kodu 3). ``--deneme`` listede
olmayan dosyayla yalnız paket DIŞI bir dizine yazar ve bunu künyeye işler.

Kullanım::

    python tools/harita_sehir_uret.py --olcum                 # yalnız ölç
    python tools/harita_sehir_uret.py --cikti <dizin>
    python tools/harita_sehir_uret.py --deneme --cikti <scratch>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from contextlib import contextmanager
from typing import Dict, List, Optional, Sequence, Tuple

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import build_map_detail_assets as hat  # noqa: E402

YERLESIM_DOSYASI = 'ne_10m_urban_areas.geojson'
YOL_DOSYASI = 'ne_10m_roads.geojson'
IKILI_ADI = 'vectors_city_10m.bin'
MANIFEST_ADI = 'vectors_city_manifest.json'
BASAMAK = '10m'
#: Hücre ızgarası: z5 (9°). Çizgi varlığının z3 (36°) hücresi bu veride 100
#: binlerce köşelik bloklar veriyordu; küçük hücre istemcide hem kurma
#: takılmasını önler hem görünmeyen bölgeyi eler. İstemci ızgarayı bilmez,
#: hücre kutusunu manifestten okur.
SEHIR_HUCRE_Z = 5
#: Paket bütçesi (HRMA seçimi): çizgi ikilisinin (10,9 MB) altında kalsın.
BOYUT_BUTCESI_BAYT = 12_000_000
#: Yazılan yolların en büyük NE ``min_zoom`` değeri. Ölçüldü (22 Ara 2026,
#: v5.1.2): tavansız çıktı 13 388 220 B (bütçe dışı); 7,0 tavanı NE'nin 7,1-7,7
#: düzeyindeki 22 303 ikincil yol kaydını dışarıda bırakır, çıktı bütçeye sığar.
YOL_ZOOM_TAVANI = 7.0
#: NE ``type`` alanında kara yolu olmayan kayıtlar (deniz hattı) çizilmez.
YOL_OLMAYAN = ('Ferry Route', 'Ferry, seasonal')

Nokta = Tuple[int, int]


@contextmanager
def sehir_izgarasi():
    """HMV1 yazıcısının hücre düzeyini yalnız bu üretim süresince değiştirir."""
    eski = hat.HUCRE_Z
    hat.HUCRE_Z = SEHIR_HUCRE_Z
    try:
        yield
    finally:
        hat.HUCRE_Z = eski


def halka_alani2(p: Sequence[Nokta]) -> int:
    """Kapalı halkanın işaretli alanının iki katı (nicemlenmiş birim², tam sayı)."""
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, list(p[1:]) + [p[0]]))


def halka_nicemle(koord: Sequence, dis: bool) -> Optional[List[Nokta]]:
    """Halkayı nicemler, ardışık tekrarları atar, yönünü sözleşmeye çevirir,
    kapatır. Alanı sıfıra inen halka için None."""
    p: List[Nokta] = []
    for k in koord:
        q = (hat.nicemle(k[0]), hat.nicemle(k[1]))
        if not p or p[-1] != q:
            p.append(q)
    if len(p) > 1 and p[0] == p[-1]:
        p.pop()
    if len(p) < 3:
        return None
    a2 = halka_alani2(p)
    if a2 == 0:
        return None
    if (a2 > 0) != dis:
        p.reverse()
    return p + [p[0]]


class AlanToplayici(hat.KatmanToplayici):
    """Çokgen halkalarını bölmeden hücre bloklarına toplar."""

    def __init__(self) -> None:
        super().__init__()
        self.cokgen = 0
        self.delik = 0

    def ekle_cokgen(self, halkalar: Sequence, mz: int) -> None:
        self.kaynak_cizgi += len(halkalar)
        self.kaynak_kose += sum(len(h) for h in halkalar)
        dis = halka_nicemle(halkalar[0], True) if halkalar else None
        if dis is None:
            self.atilan_kisa += len(halkalar)
            return
        yazilacak = [dis]
        for h in halkalar[1:]:
            d = halka_nicemle(h, False)
            if d is None:
                self.atilan_kisa += 1
            else:
                yazilacak.append(d)
        blok = self.bloklar.setdefault(hat.hucre(*dis[0]), {
            'koseler': [], 'uzunluklar': [], 'min_zoom': []})
        for h in yazilacak:
            for lon_q, lat_q in h:
                blok['koseler'] += (lon_q, lat_q)
            blok['uzunluklar'].append(len(h))
            blok['min_zoom'].append(mz)
        self.cokgen += 1
        self.delik += len(yazilacak) - 1
        if mz == hat.MIN_ZOOM_YOK:
            self.min_zoom_yok += 1


def yerlesim_katmani(yol: Path) -> AlanToplayici:
    veri = json.loads(yol.read_text(encoding='utf-8'))
    t = AlanToplayici()
    for oz in veri.get('features', []):
        g = oz.get('geometry')
        if not g:
            t.geometrisiz += 1
            continue
        mz = hat.min_zoom_kodla(oz.get('properties') or {})
        if g.get('type') == 'Polygon':
            t.ekle_cokgen(g['coordinates'], mz)
        elif g.get('type') == 'MultiPolygon':
            for c in g['coordinates']:
                t.ekle_cokgen(c, mz)
        else:
            raise hat.KaynakHatasi('%s: çokgen olmayan geometri %r' % (yol.name, g.get('type')))
    return t


def yol_katmani(yol: Path, zoom_tavani: Optional[float] = None) -> Tuple[hat.KatmanToplayici, dict]:
    """Yol çizgileri; ``zoom_tavani`` verilirse NE min_zoom'u bunun üstündeki
    yollar yazılmaz ve sayılır (bütçe için)."""
    veri = json.loads(yol.read_text(encoding='utf-8'))
    t, atlanan, feribot = hat.KatmanToplayici(), 0, 0
    for oz in veri.get('features', []):
        g = oz.get('geometry')
        if not g:
            t.geometrisiz += 1
            continue
        ozellik = oz.get('properties') or {}
        if ozellik.get('type') in YOL_OLMAYAN:
            feribot += 1
            continue
        mz = hat.min_zoom_kodla(ozellik)
        if zoom_tavani is not None and mz != hat.MIN_ZOOM_YOK \
                and mz > round(zoom_tavani * hat.MIN_ZOOM_OLCEGI):
            atlanan += 1
            continue
        for c in hat.cizgileri_ayikla(g):
            t.ekle(c, mz)
    return t, {'dropped_above_max_min_zoom': atlanan, 'dropped_ferry': feribot}


def uret(yerlesim: Path, yollar: Path, kaynak_kunyesi: List[dict],
         zoom_tavani: Optional[float] = None, listede: bool = True) -> Tuple[Dict[str, bytes], dict]:
    """İki GeoJSON'dan {dosya adı: bayt} ve ölçüm özeti."""
    with sehir_izgarasi():
        alan = yerlesim_katmani(yerlesim)
        yol, atlanan = yol_katmani(yollar, zoom_tavani)
        ikili, parca = hat.basamak_ikilisi({'urban_areas': alan, 'roads': yol})
    if len(ikili) > BOYUT_BUTCESI_BAYT:
        raise hat.ButceAsildi('%d bayt > bütçe %d; --yol-zoom-tavani ile küçült (dosya yazılmadı)'
                              % (len(ikili), BOYUT_BUTCESI_BAYT))
    parca['layers']['urban_areas'].update({
        'geometry': 'polygon_rings',
        'ring_order': 'outer ring counter-clockwise, its holes follow clockwise; rings closed',
        'polygon_count': alan.cokgen, 'hole_count': alan.delik, 'source': YERLESIM_DOSYASI})
    parca['layers']['roads'].update({
        'geometry': 'lines', 'max_min_zoom': zoom_tavani,
        'source': YOL_DOSYASI}, **atlanan)
    parca.update({'file': IKILI_ADI, 'bytes': len(ikili), 'sha256': hat._sha(ikili),
                  'nominal_scale': '1:10m'})
    mw, mh = hat.tile_cache.matrix_size(SEHIR_HUCRE_Z)
    manifest = {
        'format': hat.SIHIRLI.decode('ascii'), 'byte_order': 'little',
        'coord_scale': hat.KOORDINAT_OLCEGI, 'min_zoom_scale': hat.MIN_ZOOM_OLCEGI,
        'min_zoom_absent': hat.MIN_ZOOM_YOK,
        'cell_grid': {'tile_matrix_zoom': SEHIR_HUCRE_Z,
                      'span_deg': hat.tile_cache.tile_span_deg(SEHIR_HUCRE_Z),
                      'matrix_width': mw, 'matrix_height': mh},
        'levels': {BASAMAK: parca},
        'sources': kaynak_kunyesi,
        'provenance': {'source': 'Natural Earth %s (%s)' % (hat.NE_SURUM, hat.NE_DEPO),
                       'license': hat.NE_LISANS, 'attribution': hat.NE_ATIF,
                       'source_hash_listed': bool(listede),
                       'generator': 'tools/harita_sehir_uret.py'},
    }
    dosyalar = {IKILI_ADI: ikili, MANIFEST_ADI: hat._json_bayt(manifest)}
    olcum = {'bayt': {ad: len(v) for ad, v in dosyalar.items()},
             'cokgen': alan.cokgen, 'delik': alan.delik,
             'yol_cizgisi': parca['layers']['roads']['line_count'],
             'kose': parca['vertex_count'], 'atlanan_yol': atlanan}
    return dosyalar, olcum


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--kaynak', type=Path, default=hat.VARSAYILAN_KAYNAK)
    ap.add_argument('--cikti', type=Path, default=hat.CIKTI_DIZIN)
    ap.add_argument('--yol-zoom-tavani', type=float, default=YOL_ZOOM_TAVANI,
                    help='NE min_zoom değeri bunun üstündeki yolları yazma (varsayılan %(default)s)')
    ap.add_argument('--olcum', action='store_true', help='yalnız ölç, dosya yazma')
    ap.add_argument('--deneme', action='store_true',
                    help='SHA256SUMS listesinde olmayan kaynakla, paket dışına yaz')
    arg = ap.parse_args(argv)
    try:
        if arg.deneme and arg.cikti.resolve() == hat.CIKTI_DIZIN.resolve():
            raise hat.KaynakHatasi('--deneme paket dizinine yazamaz')
        liste = hat.sha_listesini_oku(arg.kaynak)
        yollar, kunye = [], []
        for ad in (YERLESIM_DOSYASI, YOL_DOSYASI):
            goreli = '%s/%s' % (hat.NE_ALT_DIZIN, ad)
            if arg.deneme and goreli not in liste and (arg.kaynak / goreli).is_file():
                yol = arg.kaynak / goreli
                liste[goreli] = hat.sha256_dosya(yol)
                listede = False
            else:
                listede = goreli in liste
            yol, ozet = hat.kaynak_dogrula(arg.kaynak, ad, liste)
            yollar.append(yol)
            kunye.append({'file': ad, 'sha256': ozet, 'bytes': yol.stat().st_size, 'listed': listede})
        dosyalar, olcum = uret(yollar[0], yollar[1], kunye, arg.yol_zoom_tavani,
                               all(k['listed'] for k in kunye))
    except hat.ButceAsildi as e:
        print('DUR: %s' % e, file=sys.stderr)
        return 2
    except hat.KaynakHatasi as e:
        print('DUR (kaynak kanıtı): %s' % e, file=sys.stderr)
        return 3
    print(json.dumps(olcum, ensure_ascii=False, indent=1))
    if not arg.olcum:
        hat.yaz(dosyalar, arg.cikti)
        for ad, veri in sorted(dosyalar.items()):
            print('  yazıldı: %s (%d bayt)' % (arg.cikti / ad, len(veri)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
