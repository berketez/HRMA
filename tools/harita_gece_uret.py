#!/usr/bin/env python3
"""NASA Black Marble 2016 gece ışıkları -> küre için genel doku + 30° karolar.

V3.1.0 / ŞEHİR IŞIKLARI (A34, 23 Ara 2026). Girdi tek dosyadır:
``BlackMarble_2016_3km_gray_geo.tif`` (13500 × 6750 piksel, WGS 84 eş
dikdörtgensel, 0,026667°/piksel ≈ 2,97 km; NASA Earth Observatory, görüntüyü
hazırlayan Joshua Stevens, Suomi NPP VIIRS verisi Miguel Román, NASA GSFC).
İndirme izni: Berke, 22 Ara 2026 23:27. Çalışma anında ağ yoktur.

Çıktı (``hrma/static/map/gece/``):

* ``genel.webp`` — 4500 × 2250, kaynağın 3 × 3 kutu ortalaması (tam sayı
  aritmetiği, yarım yukarı yuvarlanır): uzak görünüm.
* ``k/<sütun>_<satır>.webp`` — 30° × 30° karo, 1125 × 1125 kaynak pikseli
  DEĞİŞTİRİLMEDEN + her yanda ``PAY`` piksel komşu payı (yumuşatma karonun
  kenarında komşuya bakar; boylamda sarar, kutupta kenar satır yinelenir).
  Sütun batıdan (-180°), satır kuzeyden (+90°) sayılır.
* ``manifest.json`` — ızgara, dosya boyutları, sha256, kaynak ve kullanım koşulu.

Bütün görüntüler KAYIPSIZ WebP'dir: ışık değeri kaynaktakiyle aynıdır, sıkıştırma
gürültüsü karanlığa sahte ışık koymaz. En parlak pikseli ``KARANLIK_ESIK``ten
büyük olmayan karo yazılmaz (Antarktika'da 8-12/255 düzeyinde kaynak gürültüsü);
istemci orada genel dokuyu çizmeyi sürdürür. Değerler kaynağın ekran için gerilmiş
gri tonudur, fiziksel ışıma birimi DEĞİLDİR.

Belirlenimcilik: rastgelelik ve saat yok; aynı girdi + aynı Pillow/libwebp aynı
baytı verir. Sürümden bağımsız denetim ``--denetle``dir: çözülen pikseller
kaynakla karşılaştırılır.

Kapılar (tutmazsa HİÇBİR DOSYA YAZILMAZ): kaynak özeti ya da boyutu farklı →
çıkış 3; toplam ``BUTCE_BAYT``ı ya da tek dosya ``DOSYA_BUTCE_BAYT``ı aşıyor → 2.

Kullanım::

    python tools/harita_gece_uret.py --kaynak <tif>             # pakete yaz
    python tools/harita_gece_uret.py --kaynak <tif> --cikti <dizin>
    python tools/harita_gece_uret.py --kaynak <tif> --denetle   # yazılanı sına
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
from PIL import Image, features

REPO = Path(__file__).resolve().parents[1]
VARSAYILAN_CIKTI = REPO / 'hrma' / 'static' / 'map' / 'gece'
KAYNAK_ADI = 'BlackMarble_2016_3km_gray_geo.tif'
KAYNAK_SHA256 = '3c1bc09978fa6a7f2c65453460fbd290b66441389f1135c111d699816b59b926'
KAYNAK_BOYUT = (13500, 6750)                      # genişlik, yükseklik [piksel]
KAYNAK_URL = ('https://assets.science.nasa.gov/content/dam/science/esd/eo/images/'
              'imagerecords/144000/144897/' + KAYNAK_ADI)
KAYNAK_SAYFA = 'https://science.nasa.gov/earth/earth-observatory/earth-at-night/maps'
#: Atıf satırı, NASA'nın kendi metni (okundu 23 Ara 2026).
KUNYE = ('NASA Earth Observatory images by Joshua Stevens, using Suomi NPP VIIRS data '
         'from Miguel Román, NASA GSFC')
KUNYE_SAYFA = ('https://science.nasa.gov/earth/earth-observatory/'
               'night-light-maps-open-up-new-applications-90008/')
KOSUL = ('NASA imagery: generally not subject to copyright in the United States; '
         'acknowledge NASA as the source; no NASA endorsement may be implied')
KOSUL_SAYFA = 'https://www.nasa.gov/nasa-brand-center/images-and-media/'
KOSUL_OKUMA = '2026-12-23'

KARO_DERECE = 30                                  # karo açıklığı
PAY = 8                                           # karo çevresindeki komşu payı [piksel]
GENEL_ORAN = 3                                    # genel doku = kaynak / 3
KARANLIK_ESIK = 12                                # bu değeri geçmeyen karo yazılmaz
BUTCE_BAYT = 6_000_000
DOSYA_BUTCE_BAYT = 512_000
WEBP = dict(lossless=True, quality=90, method=4, exact=True)


class UretimHatasi(RuntimeError):
    """Kapı tutmadı; ``kod`` süreç çıkış kodudur."""

    def __init__(self, kod: int, mesaj: str):
        super().__init__(mesaj)
        self.kod = kod


def kaynagi_oku(yol: Path) -> np.ndarray:
    """Kaynağı doğrular ve (6750, 13500) uint8 gri dizi verir."""
    if not yol.is_file():
        raise UretimHatasi(3, 'kaynak dosya yok: %s' % yol)
    ham = yol.read_bytes()
    ozet = hashlib.sha256(ham).hexdigest()
    if ozet != KAYNAK_SHA256:
        raise UretimHatasi(3, 'kaynak özeti tutmuyor: %s (beklenen %s)' % (ozet, KAYNAK_SHA256))
    eski, Image.MAX_IMAGE_PIXELS = Image.MAX_IMAGE_PIXELS, None   # boyut aşağıda sınanır
    try:
        with Image.open(io.BytesIO(ham)) as im:
            if im.size != KAYNAK_BOYUT:
                raise UretimHatasi(3, 'kaynak boyutu %s, beklenen %s' % (im.size, KAYNAK_BOYUT))
            a = np.asarray(im)
    finally:
        Image.MAX_IMAGE_PIXELS = eski
    if a.ndim == 3:
        if not ((a[..., 0] == a[..., 1]).all() and (a[..., 0] == a[..., 2]).all()):
            raise UretimHatasi(3, 'kaynak gri değil')
        a = a[..., 0]
    return np.ascontiguousarray(a)


def genel_doku(a: np.ndarray, oran: int = GENEL_ORAN) -> np.ndarray:
    """``oran`` × ``oran`` kutu ortalaması, tam sayı aritmetiği."""
    y, x = a.shape
    t = a.reshape(y // oran, oran, x // oran, oran).astype(np.uint32).sum(axis=(1, 3))
    n = oran * oran
    return ((2 * t + n) // (2 * n)).astype(np.uint8)


def karo_boyu(a: np.ndarray) -> int:
    return a.shape[1] * KARO_DERECE // 360


def karo(a: np.ndarray, sutun: int, satir: int, pay: int = PAY) -> np.ndarray:
    """Karo + komşu payı. Boylam sarar, enlem kenar satırda kırpılır."""
    b = karo_boyu(a)
    x = np.arange(sutun * b - pay, (sutun + 1) * b + pay) % a.shape[1]
    y = np.clip(np.arange(satir * b - pay, (satir + 1) * b + pay), 0, a.shape[0] - 1)
    return a[np.ix_(y, x)]


def _webp(p: np.ndarray) -> bytes:
    b = io.BytesIO()
    Image.fromarray(p).save(b, 'WEBP', **WEBP)
    return b.getvalue()


def _coz(ham: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(ham)) as im:
        d = np.asarray(im.convert('RGB'))
    return d[..., 0]


def uret(a: np.ndarray) -> Dict[str, bytes]:
    """Dosya adı -> bayt. Diske dokunmaz; bütçe burada sınanır."""
    b = karo_boyu(a)
    sutun_s, satir_s = 360 // KARO_DERECE, 180 // KARO_DERECE
    if b * sutun_s != a.shape[1] or b * satir_s != a.shape[0]:
        raise UretimHatasi(3, 'kaynak karo ızgarasına tam bölünmüyor')
    dosya: Dict[str, bytes] = {'genel.webp': _webp(genel_doku(a))}
    karolar, atlanan = [], []
    for r in range(satir_s):
        for c in range(sutun_s):
            enc = int(a[r * b:(r + 1) * b, c * b:(c + 1) * b].max())
            if enc <= KARANLIK_ESIK:
                atlanan.append([c, r, enc])
                continue
            ad = 'k/%d_%d.webp' % (c, r)
            dosya[ad] = _webp(karo(a, c, r))
            karolar.append([c, r])
    kayit = {ad: {'bytes': len(v), 'sha256': hashlib.sha256(v).hexdigest()}
             for ad, v in dosya.items()}
    manifest = {
        'format': 'HGECE1',
        'grid': {'tile_deg': KARO_DERECE, 'columns': sutun_s, 'rows': satir_s, 'tile_px': b, 'pad_px': PAY,
                 'origin': 'top-left (-180, +90); column east, row south'},
        'overview': {'file': 'genel.webp', 'width': a.shape[1] // GENEL_ORAN,
                     'height': a.shape[0] // GENEL_ORAN, 'reduction': '%dx%d box mean' % (GENEL_ORAN, GENEL_ORAN)},
        'tiles': karolar,
        'skipped_dark_tiles': {'threshold': KARANLIK_ESIK, 'tiles': atlanan},
        'files': kayit,
        'provenance': {'product': 'Earth at Night / Black Marble 2016, grayscale, 3 km', 'file': KAYNAK_ADI,
                       'sha256': KAYNAK_SHA256, 'url': KAYNAK_URL, 'page': KAYNAK_SAYFA, 'data_year': 2016,
                       'downloaded': '2026-12-22', 'credit': KUNYE, 'credit_page': KUNYE_SAYFA,
                       'license': KOSUL, 'license_page': KOSUL_SAYFA, 'license_read': KOSUL_OKUMA,
                       'value_note': 'display-stretched gray level 0-255, not a radiance unit'},
        'generator': {'script': 'tools/harita_gece_uret.py', 'pillow': Image.__version__,
                      'libwebp': features.version_module('webp')},
    }
    dosya['manifest.json'] = (json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True)
                              + '\n').encode('utf-8')
    toplam = sum(map(len, dosya.values()))
    buyuk = max(dosya, key=lambda k: len(dosya[k]))
    if toplam > BUTCE_BAYT or len(dosya[buyuk]) > DOSYA_BUTCE_BAYT:
        raise UretimHatasi(2, 'bütçe aşıldı: toplam %d, en büyük %s %d bayt' % (toplam, buyuk, len(dosya[buyuk])))
    return dosya


def yaz(dosya: Dict[str, bytes], hedef: Path) -> None:
    """Her dosya geçici adla yazılıp yerine taşınır; manifest en son."""
    for ad in sorted(dosya, key=lambda k: (k == 'manifest.json', k)):
        yol = hedef / ad
        yol.parent.mkdir(parents=True, exist_ok=True)
        fd, gecici = tempfile.mkstemp(prefix='.gece_', dir=str(yol.parent))
        with os.fdopen(fd, 'wb') as f:
            f.write(dosya[ad])
        os.chmod(gecici, 0o644)
        os.replace(gecici, yol)


def denetle(a: np.ndarray, hedef: Path) -> Tuple[int, int]:
    """Yazılmış dosyaların özetini ve piksellerini kaynakla sınar."""
    m = json.loads((hedef / 'manifest.json').read_text(encoding='utf-8'))
    toplam = 0
    for ad, k in m['files'].items():
        ham = (hedef / ad).read_bytes()
        if len(ham) != k['bytes'] or hashlib.sha256(ham).hexdigest() != k['sha256']:
            raise UretimHatasi(4, 'dosya künyeyle uyuşmuyor: ' + ad)
        if ad == 'genel.webp':
            beklenen = genel_doku(a)
        else:
            c, r = (int(v) for v in Path(ad).stem.split('_'))
            beklenen = karo(a, c, r)
        if not np.array_equal(_coz(ham), beklenen):
            raise UretimHatasi(4, 'pikseller kaynakla aynı değil: ' + ad)
        toplam += len(ham)
    return len(m['files']), toplam


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--kaynak', type=Path, required=True, help=KAYNAK_ADI)
    p.add_argument('--cikti', type=Path, default=VARSAYILAN_CIKTI)
    p.add_argument('--denetle', action='store_true', help='yazılmış dosyaları kaynakla karşılaştır')
    s = p.parse_args(argv)
    try:
        a = kaynagi_oku(s.kaynak)
        if s.denetle:
            print('denetlendi: %d dosya, %d bayt, pikseller kaynakla aynı' % denetle(a, s.cikti))
            return 0
        dosya = uret(a)
        yaz(dosya, s.cikti)
    except UretimHatasi as e:
        print('HATA: %s' % e, file=sys.stderr)
        return e.kod
    print('yazıldı: %d dosya, %d bayt -> %s' % (len(dosya), sum(map(len, dosya.values())), s.cikti))
    return 0


if __name__ == '__main__':
    sys.exit(main())
