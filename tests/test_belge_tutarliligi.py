# -*- coding: utf-8 -*-
"""Belge ⟷ kod tutarlılığı bekçisi (kart G-1, 3.1.0).

Kapattığı sürüklenme (ölçüldü, 23 Ara 2026, v310/birlesik c583649cd):

* README proje ağacında "~73 routes", "7 element types", "27,000+ automated
  tests" yazıyordu; kodda 151 adres, 8 eleman tipi vardı.
* ``docs/kapsam/ne-yapmaz.md`` "HRMA bir CFD çözücüsü değildir" diyordu; program
  2B ve 3B nozul akışını çözüyordu. ``ne-yapar.md`` 91 rota, 219 test dosyası
  sayıyordu.
* ``docs/VALIDATION_STATUS.md`` başlığı otomatik bloğun 21 Ekim'de üretildiğini
  söylüyordu; blok 23 Aralık tarihliydi.

Sayılar ``tools/belge_sayilari.py`` ile koddan üretilir; bu dosya üreticinin
eskiyi yakaladığını ve belgedeki kod atıflarının ağaçta durduğunu sınar.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

DEPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPO / 'tools'))
import belge_sayilari as bs  # noqa: E402

NE_YAPAR = 'docs/kapsam/ne-yapar.md'
NE_YAPMAZ = 'docs/kapsam/ne-yapmaz.md'
DURUM = 'docs/VALIDATION_STATUS.md'


def oku(yol: str) -> str:
    return (DEPO / yol).read_text(encoding='utf-8')


@pytest.fixture(scope='module')
def olcum():
    return bs.Olcum(DEPO)


@pytest.fixture(scope='module')
def uygulama():
    from hrma.app import app
    return app


# ---------------------------------------------------------------------------
# 1) Üretici
# ---------------------------------------------------------------------------
class TestSayilar:
    def test_belgeler_kodla_ayni(self):
        assert bs.calistir(DEPO, yaz=False) == [], (
            'Belgede eski sayı var: python3 tools/belge_sayilari.py')

    def test_rota_sayisi_calisan_uygulamayla_ayni(self, olcum, uygulama):
        """Bezeklerden okunan sayı, uygulamanın adres tablosuyla aynıdır."""
        canli = [r for r in uygulama.url_map.iter_rules() if r.endpoint != 'static']
        assert len(olcum.rotalar) == len(canli)

    def test_iki_kez_kosunca_degismez(self, olcum):
        for yol, dil in bs.BELGELER.items():
            bir, _ = bs.isle(oku(yol), dil, olcum)
            iki, fark = bs.isle(bir, dil, olcum)
            assert iki == bir and fark == [], yol

    def test_bozulan_her_sayi_yakalanir(self, olcum):
        """TERS MUTASYON: her işaret tek tek bozulur."""
        sayac = 0
        for yol, dil in bs.BELGELER.items():
            metin = oku(yol)
            for m in bs.ISARET.finditer(metin):
                if olc_yok(olcum, m['anahtar']):
                    continue                     # sığ klon: geçmiş ölçülemez
                bas, son = m.span('metin')
                bozuk = metin[:bas] + '7777777' + metin[son:]
                _, fark = bs.isle(bozuk, dil, olcum)
                assert len(fark) == 1 and m['anahtar'] in fark[0], (yol, m[0])
                sayac += 1
        assert sayac > 60

    @pytest.mark.parametrize('metin,parca', [
        ('<!--s:olmayan_anahtar-->1<!--/s-->', 'bilinmeyen anahtar'),
        ('<!--s:malzeme-->24', 'eşleşmiyor'),
        ('24<!--/s-->', 'eşleşmiyor'),
        ('<!--s:malzeme renk=mavi-->24<!--/s-->', 'bilinmeyen seçenek'),
        ('<!--s:bagli:hrma.yok.boyle_modul-->evet<!--/s-->', 'böyle bir modül yok'),
        ('<!--s:kor:hybrid/isp/main:olmayan-->1<!--/s-->', 'böyle bir satır ya da alan yok'),
    ])
    def test_bozuk_isaret_reddedilir(self, olcum, metin, parca):
        with pytest.raises(bs.BelgeHatasi, match=parca):
            bs.isle(metin, 'tr', olcum)

    def test_komut_satiri(self, tmp_path):
        """Tutarlı ağaçta çıkış 0; depo olmayan dizinde açık hata ve çıkış 1."""
        def kos(*arg):
            return subprocess.run([sys.executable, str(DEPO / 'tools/belge_sayilari.py'), *arg],
                                  capture_output=True, text=True, timeout=180)
        temiz = kos('--denetle')
        assert temiz.returncode == 0, temiz.stdout + temiz.stderr
        bos = kos('--denetle', '--kok', str(tmp_path))
        assert bos.returncode == 1 and 'HATA' in bos.stdout

    def test_bicim(self):
        assert bs.bicimle(24349, 'en', {'taban': '1000'}) == '24,000+'
        assert bs.bicimle(24349, 'tr', {'taban': '1000'}) == '24 000+'
        assert bs.bicimle('-24.9', 'tr', {}) == '−24,9'
        assert bs.bicimle('+0.7', 'tr', {'mutlak': '1'}) == '0,7'
        assert (bs.bicimle(True, 'tr', {}), bs.bicimle(False, 'en', {})) == ('evet', 'not yet')


def olc_yok(olcum, anahtar) -> bool:
    return bs.olc(olcum, anahtar) is None


# ---------------------------------------------------------------------------
# 2) İşaretsiz sayım yazılamaz
# ---------------------------------------------------------------------------
SAYIM = re.compile(
    r'(?:\b\d[\d,.  ]*\+?|\b(?:six|seven|eight|nine|ten|altı|yedi|sekiz|dokuz|on)\b)\s+'
    r'(?:URL routes?|routes\b|(?:automated )?tests\b|test functions|engineering materials|'
    r'element types|validation records|rota\b|test dosyası|test fonksiyonu|test işlevi|'
    r'ayrı teorem|kayıtlı teorem|Lean dosyası)', re.I)


def isaretsiz_sayimlar(metin: str) -> list[str]:
    return [m[0] for m in SAYIM.finditer(bs.ISARET.sub('§', metin))]


@pytest.mark.parametrize('yol', sorted(bs.BELGELER))
def test_sayim_isaret_disinda_yazilmaz(yol):
    assert isaretsiz_sayimlar(oku(yol)) == [], (
        f'{yol}: sayımı <!--s:anahtar--> içine alın (tools/belge_sayilari.py --liste)')


@pytest.mark.parametrize('metin', [
    'Flask web application (~73 routes)', 'eight element types', '27,000+ automated tests',
    '24 engineering materials', '64 ayrı teorem', 'altı Lean dosyası'])
def test_isaretsiz_sayim_yakalanir(metin):
    assert isaretsiz_sayimlar(metin)


# ---------------------------------------------------------------------------
# 3) Kod atıfları: dosya, sembol, uç, uyarı kodu
# ---------------------------------------------------------------------------
@pytest.fixture(scope='module')
def kod(uygulama):
    return dict(rotalar={re.sub(r'<(?:\w+:)?(\w+)>', r'<\1>', r.rule)
                         for r in uygulama.url_map.iter_rules()},
                i18n=oku('hrma/static/js/i18n_common.js'))


def atif_hatalari(metin: str, *, rotalar: set, i18n: str) -> list[str]:
    hatalar = [f'satır numaralı atıf {m!r}: sembol adıyla verin'
               for m in re.findall(r'[\w/]+\.py:\d+', metin)]
    for yol in re.findall(r'`((?:hrma|tests|tools)/[\w/.-]+)`', metin):
        if not (DEPO / yol).exists():
            hatalar.append(f'atıf dosyası yok: {yol}')
    for yol, semboller in re.findall(r'`(hrma/[\w/]+\.py)`((?:,\s+`[A-Za-z_][\w.]*`)+)', metin):
        if not (DEPO / yol).is_file():
            continue
        kaynak = oku(yol)
        for sembol in re.findall(r'`([\w.]+)`', semboller):
            for parca in sembol.split('.'):
                if not re.search(rf'\b{re.escape(parca)}\b', kaynak):
                    hatalar.append(f'{yol} içinde {parca!r} yok')
    for uc in re.findall(r'`(?:POST |GET )?(/api/[\w\-/<>]+)`', metin):
        if uc not in rotalar:
            hatalar.append(f'uç yok: {uc}')
    for uyari in re.findall(r'`(warn\.[\w.]+)`', metin):
        if f"'{uyari}'" not in i18n:
            hatalar.append(f'uyarı kodu yok: {uyari}')
    return hatalar


@pytest.mark.parametrize('yol', [NE_YAPAR, NE_YAPMAZ, DURUM])
def test_kod_atiflari_yerinde(yol, kod):
    assert atif_hatalari(oku(yol), **kod) == []


@pytest.mark.parametrize('metin,parca', [
    ('`hrma/flow/quasi1d.py:123`', 'satır numaralı'),
    ('`hrma/analysis/cfd_analysis.py`', 'dosyası yok'),
    ('`hrma/flow/quasi1d.py`, `OLMAYAN_SEMBOL`', 'OLMAYAN_SEMBOL'),
    ('`POST /api/cfd/nozzle2`', 'uç yok'),
    ('`warn.liquid.boyle_uyari_yok`', 'uyarı kodu yok'),
])
def test_bozuk_atif_yakalanir(metin, parca, kod):
    assert any(parca in h for h in atif_hatalari(metin, **kod))


def test_kapsam_degerleri_kodla_ayni():
    """Belgede adı geçen kapalı listeler kodun listesiyle birebir."""
    import hrma.app as uyg
    from hrma.fea import MODULE_STATUS
    from hrma.fea.bridge import PLANAR_GRAIN_SUPPORTED_TYPES
    metin = ' '.join(oku(NE_YAPMAZ).split())
    for ad, (ni, nj) in uyg.CFD_RESOLUTION_LEVELS.items():
        assert f'`{ad}` {ni}×{nj}' in metin, ad
    tipler = re.search(r'Desteklenen kesitler (.*?);', metin).group(1)
    assert tuple(re.findall(r'`(\w+)`', tipler)) == tuple(PLANAR_GRAIN_SUPPORTED_TYPES)
    for ad, durum in re.findall(r"MODULE_STATUS\['(\w+)'\] = '(\w+)'", metin):
        assert MODULE_STATUS[ad] == durum


@pytest.mark.parametrize('yol', [NE_YAPAR, NE_YAPMAZ])
def test_belge_surumu_programin_gerisinde_degil(yol, olcum):
    """Program belgenin anlattığı sürümü geçerse belge yeniden okunur."""
    m = re.search(r'\*\*Belgenin anlattığı sürüm: (\d+)\.(\d+)\.(\d+)\*\*', oku(yol))
    assert m, 'sürüm damgası yok'
    program = tuple(int(p) for p in olcum.sabit('hrma', '__version__').split('.'))
    assert tuple(int(p) for p in m.groups()) >= program, (
        f'{yol} eski sürümü anlatıyor: belgeyi yeniden okuyup damgayı yenileyin')


# ---------------------------------------------------------------------------
# 4) Yetenek tablosu ve üslup
# ---------------------------------------------------------------------------
def tablo(metin: str, baslik: str) -> list[list[str]]:
    satirlar = metin[metin.index(baslik):].splitlines()[2:]
    sonuc = []
    for s in satirlar:
        if not s.startswith('|'):
            break
        sonuc.append([h.strip() for h in s.strip('|').split('|')])
    return sonuc


@pytest.mark.parametrize('yol,baslik,durumlar', [
    (NE_YAPAR, '| Yetenek | Programda |', ('evet', 'henüz değil')),
    (DURUM, '| Analysis | In the program |', ('yes', 'not yet')),
])
def test_yetenek_tablosu_programda_ve_sinandi_ayri(yol, baslik, durumlar):
    """"Programda" koddan üretilir; "sınandı" ve "tutmayan" boş bırakılamaz."""
    satirlar = tablo(oku(yol), baslik)
    assert len(satirlar) >= 8
    for h in satirlar:
        assert len(h) == 4, h
        m = bs.ISARET.fullmatch(h[1])
        assert m and m['anahtar'].split(':')[0] in ('bagli', 'gecer', 'yerel') and m['metin'] in durumlar, h
        assert len(h[2]) > 10 and len(h[3]) > 10, h


def test_yerel_cekirdek_adi_gecmek_kullanmak_degildir(tmp_path):
    """Yükleyicinin listesindeki ad 'programda' saydırmaz; load() çağrısı saydırır."""
    o = bs.Olcum()
    assert o.gecer('hrma_liquid_native') and not o.yerel('liquid')
    sahte = tmp_path / 'kullanan.py'
    sahte.write_text("from hrma import cfd_native\nm = cfd_native.load('liquid')\n", encoding='utf-8')
    o.moduller['hrma.kullanan'] = sahte
    o.ulasilan.add('hrma.kullanan')
    assert o.yerel('liquid')
    with pytest.raises(bs.BelgeHatasi):
        o.yerel('olmayan')


#: Kılavuz üslubu: ürün tanımı "ön tasarım ve analiz"; başka yazılım önerilmez,
#: ilke cümlesi yazılmaz.
USLUP = re.compile(r'eğitim amaç|eğitim aracı|educational|uydur|openMotor|\bRPA\b|'
                   r'Combustion Toolbox|dürüst|honest', re.I)


@pytest.mark.parametrize('yol', sorted(bs.BELGELER))
def test_uslup(yol):
    assert USLUP.findall(oku(yol)) == []


def test_defter_dizini_butun_lean_dosyalarini_anar():
    metin = oku('formal/README.md')
    for d in sorted((DEPO / 'formal' / 'LeanLab').glob('*.lean')):
        assert f'`LeanLab/{d.name}`' in metin, d.name


def test_eski_htpb_teshisi_gecerli_hukum_degil():
    """K1: "belgelenmiş model sınırı / kod hatası değil" hükmü geri çekildi."""
    metin = ' '.join(oku(DURUM).split())
    for eski in ('not a code error', 'documented model limit', '~32 %', 'under-predicts the Rezaei'):
        assert eski not in metin, eski
    assert '0.417·G^0.347' in metin
