"""A24 — API dili: FEA yanıtı İngilizce, Türkçesi ekran sözlüğünde.

Ölçütler: docs/scofield/raw/OH/V310/rapor-dili/OLCUTLER.md (A1, A4, D6)
"""
import ast
import glob
import os
import re
import shutil

import pytest

from hrma.export import rapor_sozluk as rs
from tests.test_v310_rapor_dili import _node_cevir

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEA = sorted(glob.glob(os.path.join(KOK, 'hrma', 'fea', '*.py')))
TR_HARF = re.compile('[çğışöüÇĞİŞÖÜ]')
#: Türkçe harf taşımayan Türkçe sözcükler (cümle içinde).
TR_SOZCUK = re.compile(
    r'\b(ve|ile|icin|bir|degil|yok|olarak|gore|ancak|serbest|gerilme|cidar'
    r'|basinc|sicaklik|eksenel|radyal|bilineer|dizileri|profili|atlanan'
    r'|adyabatik|burkulma)\b')
#: Metin değil, sözleşmedeki alan adı ya da kişi adı.
KOD_ADLARI = {'katı_notu'}
OZEL_ADLAR = ('Flügge', 'Lamé')


def sablonlar(yol):
    """Dosyadaki yayımlanabilir dizeler: ``(satır, metin)``; f-dizgisinin
    değerleri ``{1}``, ``{2}`` … olur. Belge dizgisi ve yorum hariç."""
    agac = ast.parse(open(yol, encoding='utf-8').read())
    atla = {id(n.value) for n in ast.walk(agac)
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    for n in ast.walk(agac):
        if isinstance(n, ast.JoinedStr):
            atla.update(id(x) for v in n.values for x in ast.walk(v))
    for n in ast.walk(agac):
        if id(n) in atla:
            continue
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            yield n.lineno, n.value
        elif isinstance(n, ast.JoinedStr):
            metin, sira = '', 0
            for v in n.values:
                if isinstance(v, ast.Constant):
                    metin += v.value
                else:
                    sira += 1
                    metin += '{%d}' % sira
            yield n.lineno, metin


def _nesir_mi(metin):
    duz = re.sub(r'\{\w+\}', ' ', metin)
    return ' ' in duz.strip() and len(re.findall(
        r"(?<![\w.])[A-Za-z][a-z'’-]{1,}(?![\w.(]*[_(])", duz)) >= 3


def turkce_kalanlar(yollar):
    kalan = []
    for yol in yollar:
        for satir, metin in sablonlar(yol):
            m = metin
            for ad in OZEL_ADLAR:
                m = m.replace(ad, '')
            if metin in KOD_ADLARI:
                continue
            if TR_HARF.search(m) or (' ' in m.strip()
                                     and TR_SOZCUK.search(m)):
                kalan.append('%s:%d %s' % (os.path.basename(yol), satir,
                                           metin[:120]))
    return kalan


def test_fea_turkce_metin_yayimlamaz():
    assert turkce_kalanlar(FEA) == []


def test_tarayici_turkceyi_yakaliyor(tmp_path):
    """Ters sınama: araya konan Türkçe cümle bulunmalı."""
    f = tmp_path / 'ornek.py'
    f.write_text('"""Belge dizgisi Türkçe olabilir."""\n'
                 'A = f"ağ {1} yakınsadı"\nB = "cidar ve gerilme"\n'
                 'C = "The mesh converged."\n', encoding='utf-8')
    assert len(turkce_kalanlar([str(f)])) == 2


def _numarala(metin):
    """Yer tutucuları soldan sağa numaralar (tablo serbest sırada yazar)."""
    ad = {}
    return re.sub(r'\{(\w+)\}', lambda m: '{%d}' % ad.setdefault(
        m.group(1), len(ad) + 1), metin)


def _bicimsiz(metin):
    """``%.3f`` yer tutucuya, ``%%`` yüzdeye iner (tablodaki yazım)."""
    if not re.search(r'%\.\d', metin) and '%%' not in metin:
        return metin.replace('{!r}', '{r}')
    return re.sub(r'%\.\d+[a-z]', '{x}', metin).replace('%%', '%')


def _anahtar(metin):
    """Kıyas anahtarı: yer tutucu adları silinir."""
    return re.sub(r'\{\w+\}', '{}', _bicimsiz(metin))


def test_her_fea_cumlesinin_turkcesi_var():
    """Karşılığı olmayan yeni cümle burada KIRMIZI olur."""
    tablo = {_anahtar(k) for k in rs.sunucu_metinleri('tr')}
    assert len(tablo) > 500
    eksik = sorted({'%s:%d %s' % (os.path.basename(yol), satir, metin[:150])
                    for yol in FEA for satir, metin in sablonlar(yol)
                    if _nesir_mi(metin) and _anahtar(metin) not in tablo})
    assert not eksik, '\n'.join(eksik)


def test_tabloda_yer_tutucular_esit_ve_turkce_temiz():
    for en, tr in rs.sunucu_metinleri('tr').items():
        assert sorted(set(re.findall(r'\{(\w+)\}', en))) == \
            sorted(set(re.findall(r'\{(\w+)\}', tr))), en
        assert not re.search('lüle', tr, re.I), tr
        assert 'uydur' not in tr.lower(), tr
        assert not TR_HARF.search(re.sub('Flügge|Lamé|ÖH D37', '', en)), en


@pytest.mark.skipif(shutil.which('node') is None, reason='node yok')
def test_ekran_butun_sablonlari_turkceye_cevirir():
    """Her şablon değer doldurulmuş hâliyle ekranda Türkçe okunur."""
    tablo = {en: tr for en, tr in rs.sunucu_metinleri('tr').items()
             if en != tr}
    dolu, beklenen = [], []
    for en, tr in tablo.items():
        dolu.append(re.sub(r'\{\w+\}', '12.5', en))
        beklenen.append(re.sub(r'\{\w+\}', '12,5', tr))
    cikan = _node_cevir(dolu)
    ayni_kalan = [d for d, c in zip(dolu, cikan) if c == d
                  and _nesir_mi(d)]
    assert not ayni_kalan, ayni_kalan[:5]
    tam = sum(c == b for c, b in zip(cikan, beklenen))
    assert tam >= 0.95 * len(dolu), [
        (c, b) for c, b in zip(cikan, beklenen) if c != b][:3]


@pytest.mark.skipif(shutil.which('node') is None, reason='node yok')
def test_ekran_birlesik_beyani_parca_parca_cevirir():
    en = ('results[\'nozzle_contour\'] is missing. The mesh converged: 256 '
          'elements; 2 axial + 0 radial doublings (direction-resolved); the '
          'sum of the direction indicators in the last round (d_axial + '
          'd_radial) 0.37 % (tolerance 1.00 %); the criterion stayed below '
          'the tolerance in 2 CONSECUTIVE rounds (one round is not enough — '
          'OH-D15-02). Unknown sentence that nobody has translated so far.')
    bilinen = en[en.index('The mesh'):en.index(' Unknown')]
    iki = _node_cevir([bilinen, en])
    assert iki[0].startswith('Mesh yakınsadı: 256 eleman; 2 eksenel + 0 '
                             'radyal katlama')
    assert '%0,37 (tolerans %1,00)' in iki[0]
    # Bir cümle bile çevrilemiyorsa yarım çeviri basılmaz.
    assert iki[1] == en
