# -*- coding: utf-8 -*-
"""3.1.0 Y4 — güvenlik mesafesi (DESR 6055.09) ve tehlike bölümü.

Kusur: beş mesafe de yalnız K·W^(1/3) ile bulunuyordu; parça ve moloz mesafesi
hiç sayılmıyordu (12 kg APCP: yerleşik bina 30 m). Tehlike bölümü TNT kütlesinden
okunuyordu (1 kg APCP: "HD 1.4, minor hazard").

Beklenen değerler iki bağımsız yoldan gelir: DESR 6055.09 Ed. 1 Chg. 1'in
yayımladığı TABLO satırları (elle aktarıldı) ve aynı belgenin AYAK/POUND
denklemleri. Program metrik denklemleri kullanır.
"""
import io
import math
import re
import shutil
from pathlib import Path

import pytest

from hrma.analysis import quantity_distance as qd
from hrma.analysis.safety_analysis import SafetyAnalyzer

ROOT = Path(__file__).resolve().parents[1]
FT, LB = 0.3048, 0.45359237

#: Tablo V3.E3.T2, "Open" sütunu: (lb, ft, m).
TABLE_T2_OPEN = [
    (0.5, 236, 71.9), (0.7, 263, 80.2), (1, 291, 88.8), (2, 346, 105.5),
    (3, 378, 115.3), (5, 419, 127.7), (7, 445, 135.6), (10, 474, 144.4),
    (15, 506, 154.2), (20, 529, 161.1), (30, 561, 170.9), (31, 563, 171.7),
    (50, 601, 183.2), (70, 628, 191.3), (100, 658, 200.4), (150, 815, 248.5),
    (200, 927, 282.6), (300, 1085, 330.6),
    # Son satır metrik sütunla 204,1 kg'dır (450 lb tam 204,117 kg eder; o 17 gramda
    # program bir üst satırı, 381 m'yi verir: uzun yanda).
    (204.1 / LB, 1243, 378.7),
]
#: Tablo V3.E3.T1, "Other PES": (lb, yerleşik bina m, kamu yolu m).
TABLE_T1_OTHER = [
    (500, 381.0, 228.6), (1000, 381.0, 228.6), (10000, 381.0, 228.6),
    (30000, 381.0, 228.6), (45000, 433.7, 260.3), (50000, 448.9, 269.4),
    (70000, 502.2, 301.3), (100000, 565.6, 339.4), (150000, 715.2, 429.1),
    (200000, 844.4, 506.6), (250000, 960.4, 576.2), (300000, 1020.5, 612.3),
    (500000, 1209.9, 725.9),
]
#: Tablo V3.E3.T4 (K18, sipersiz) ve V3.E3.T8 (K11): (lb, m, m).
TABLE_T4_T8 = [(1000, 54.9, 33.5), (5000, 93.8, 57.3), (10000, 118.2, 72.2),
               (100000, 254.6, 155.5), (500000, 435.4, 265.9)]


def _imperial_ibd_m(kg):
    """Yerleşik bina [m], belgenin AYAK/POUND denklemleriyle (ikinci yol)."""
    w = kg / LB
    if w <= 0.5:
        frag = 236.0
    elif w < 100:
        frag = max(236.0, 291.3 + 79.2 * math.log(w))      # EQN V3.E3.T2-1
    elif w <= 450:
        frag = -1133.9 + 389.0 * math.log(w)               # EQN V3.E3.T2-2
    else:
        frag = 1250.0
    if w <= 100000:
        blast = 40.0 * w ** (1 / 3)                        # EQN V3.E3.T1-29
    elif w <= 250000:
        blast = 2.42 * w ** 0.577                          # EQN V3.E3.T1-30
    else:
        blast = 50.0 * w ** (1 / 3)                        # EQN V3.E3.T1-31
    return max(frag, blast) * FT


@pytest.mark.parametrize('lb, ft, m', TABLE_T2_OPEN)
def test_tablo_t2_acik_sutunu(lb, ft, m):
    s = qd.quantity_distances(lb * LB)
    ibd = s['inhabited_building']
    assert ibd['distance_m'] == pytest.approx(m, rel=5e-3, abs=0.6)
    assert ibd['distance_m'] == pytest.approx(ft * FT, rel=5e-3, abs=0.6)
    assert ibd['governed_by'] == 'fragment'
    assert s['public_traffic_route']['distance_m'] == pytest.approx(0.6 * ibd['distance_m'], rel=1e-12)


@pytest.mark.parametrize('lb, ibd, ptr', TABLE_T1_OTHER)
def test_tablo_t1_diger_sutunu(lb, ibd, ptr):
    s = qd.quantity_distances(lb * LB)
    assert s['inhabited_building']['distance_m'] == pytest.approx(ibd, rel=5e-3)
    assert s['public_traffic_route']['distance_m'] == pytest.approx(ptr, rel=5e-3)
    assert s['inhabited_building']['governed_by'] == ('blast' if ibd > 381.0 else 'fragment')


@pytest.mark.parametrize('lb, k18, k11', TABLE_T4_T8)
def test_tablo_t4_ve_t8(lb, k18, k11):
    s = qd.quantity_distances(lb * LB)
    assert s['explosives_facility']['distance_m'] == pytest.approx(k18, rel=5e-3)
    assert s['ammunition_storage']['distance_m'] == pytest.approx(k11, rel=5e-3)


def test_metrik_ve_ayak_pound_denklemleri_ayni_sonucu_verir():
    q = 0.05
    while q < 220000:
        a, b = qd.quantity_distances(q)['inhabited_building']['distance_m'], _imperial_ibd_m(q)
        if not (0.2268 <= q <= 0.2301 or 45.35 <= q <= 45.41):     # yuvarlanmış sınırlar arası
            assert a == pytest.approx(b, rel=3e-3), q
        q *= 1.013
    metrik = FT / LB ** (1 / 3)
    for k_ft, k_m in ((40, qd.IBD_BLAST_K40), (50, qd.IBD_BLAST_K50), (24, qd.K24_REMOTE_PERSONNEL),
                      (18, qd.K18_INTRALINE), (11, qd.K11_MAGAZINE)):
        assert k_ft * metrik == pytest.approx(k_m, rel=1.5e-3)
    assert -1133.9 * FT - 389 * FT * math.log(LB) == pytest.approx(qd.HFD_HIGH_INTERCEPT_M, abs=0.02)
    assert 291.3 * FT - 79.2 * FT * math.log(LB) == pytest.approx(qd.HFD_LOW_INTERCEPT_M, abs=0.02)


SITES = ('inhabited_building', 'public_traffic_route', 'personnel_facility',
         'explosives_facility', 'ammunition_storage')


@pytest.mark.parametrize('q, beklenen', [
    (5.04, (146.9, 88.1, 30.0, 30.0, 30.0)),
    (12.0, (167.9, 100.7, 30.0, 30.0, 30.0)),
    (1000.0, (381.0, 228.6, 95.2, 71.4, 43.6)),
])
def test_bilinen_degerler(q, beklenen):
    s = SafetyAnalyzer()._calculate_qd_requirements(q)
    assert [s[y]['distance_m'] for y in SITES] == pytest.approx(list(beklenen), abs=0.051)


@pytest.mark.parametrize('q, m', [(0.0, 71.9), (0.01, 71.9), (0.23, 71.9), (204.1, 378.7),
                                  (204.2, 381.0), (13607.0, 381.0)])
def test_en_kucuk_ve_381_m_siniri(q, m):
    assert qd.quantity_distances(q)['inhabited_building']['distance_m'] == pytest.approx(m, abs=0.05)


def test_bolge_sinirlarinda_sicrama_yok_ve_mesafe_hic_kisalmaz():
    for sinir, izin in ((0.23, 0.6), (45.4, 0.6), (204.1, 2.4), (45359.0, 0.6), (113398.0, 0.6)):
        a, b = (qd.quantity_distances(sinir * (1 + e))['inhabited_building']['distance_m']
                for e in (-1e-9, 1e-9))
        # 204,1 kg'da belge 378,7 -> 381 m basamağını kendisi yazar (Tablo V3.E3.T2).
        assert 0.0 <= b - a <= izin, sinir
    onceki, q = dict.fromkeys(SITES, 0.0), 0.01
    while q < 400000:
        s = qd.quantity_distances(q)
        for y in SITES:
            assert s[y]['distance_m'] >= onceki[y] - 1e-9, (y, q)
            onceki[y] = s[y]['distance_m']
        q *= 1.004


def test_hicbir_mesafe_patlama_ve_parca_mesafesinden_kisa_degil():
    for q in (0.1, 3, 46, 203, 210, 13700, 14000, 5e4, 2e5):
        for liquid in (False, True):
            for y, o in qd.quantity_distances(q, liquid=liquid).items():
                assert o['distance_m'] >= o['blast_distance_m'] - 1e-9
                assert o['distance_m'] >= o.get('fragment_distance_m', 30.0) - 1e-9
                en_buyuk = {'fragment': o.get('fragment_distance_m'), 'blast': o['blast_distance_m'],
                            'minimum': 30.0}[o['governed_by']]
                assert o['distance_m'] == pytest.approx(en_buyuk), (q, y)
                assert o['k_factor'] * q ** (1 / 3) == pytest.approx(o['blast_distance_m'])


@pytest.mark.parametrize('q', [float('nan'), float('inf'), -1.0, None, 'x'])
def test_sayi_olmayan_agirlikta_mesafe_bos_ve_nedenli(q):
    for o in qd.quantity_distances(q).values():
        assert o['distance_m'] is None and o['basis'] == qd.NO_WEIGHT_REASON


def _analiz(kg, **ek):
    g = dict(chamber_pressure=50, propellant_mass=kg, chamber_diameter=0.15, chamber_length=0.6,
             wall_thickness=0.004, thrust=2000, burn_time=3, chamber_temperature=3000,
             propellant_type='composite', motor_type='solid', facility_type='test_stand')
    g.update(ek)
    return g


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def _uc(istemci, kg, **ek):
    r = istemci.post('/analyze_safety', json=_analiz(kg, chamber_material='steel_4130', **ek),
                     headers={'Origin': 'http://localhost'})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


@pytest.mark.parametrize('kg, ibd', [(1, 107.9), (12, 167.9), (71, 253.5), (240, 381.0)])
def test_katida_tabloya_itici_kutlesinin_tamami_girer(istemci, kg, ibd):
    """DESR V1.E7.2.2.1: "For HD 1.1, NEWQD equals the NEW". HRMA'nın 0,42 TNT
    katsayısı onaylı eşdeğer değildir; mesafeyi kısaltamaz."""
    e = _uc(istemci, kg)['safety_analysis']['explosive_hazards']
    assert e['tnt_equivalent_kg'] == pytest.approx(0.42 * kg)
    assert e['qd_explosive_weight_kg'] == pytest.approx(kg)
    assert e['qd_explosive_weight_basis'] == qd.SOLID_WEIGHT_BASIS
    b = e['qd_requirements']['inhabited_building']
    assert b['distance_m'] == pytest.approx(ibd, abs=0.051) and b['governed_by'] == 'fragment'


@pytest.mark.parametrize('kg, yetkili', [(100, True), (5000, False)])
def test_sivida_tnt_esdegeri_ve_yetkili_notu(istemci, kg, yetkili):
    e = _uc(istemci, kg, motor_type='liquid', propellant_type='liquid_biprop',
            oxidizer_type='lox', fuel_type='rp1')['safety_analysis']['explosive_hazards']
    assert e['qd_explosive_weight_kg'] == pytest.approx(e['tnt_equivalent_kg'])
    assert (qd.LIQUID_AUTHORITY_NOTE in e['qd_explosive_weight_basis']) is yetkili
    # Tablo V5.E4.T5 dipnot e: sıvıda K18'den kısa mesafe yok.
    q = e['qd_requirements']
    assert q['ammunition_storage']['distance_m'] == q['explosives_facility']['distance_m']
    assert e['explosive_classification'] == qd.LIQUID_CLASSIFICATION
    assert 'Class 1' not in ' '.join(e['transport_requirements'])


def test_tehlike_bolumu_ve_sinif_1_maddeleri_miktara_bakmaz(istemci):
    e = [_uc(istemci, kg)['safety_analysis']['explosive_hazards'] for kg in (0.5, 1, 12, 500)]
    assert {x['explosive_classification'] for x in e} == {qd.SOLID_CLASSIFICATION}
    for x in e:
        assert 'Dedicated magazine with quantity-distance siting' in x['storage_requirements']
        assert 'Class 1 explosives routing and escort requirements apply' in x['transport_requirements']
    kaynak = (ROOT / 'hrma/analysis/safety_analysis.py').read_text('utf-8')
    assert 'HD 1.4 equivalent' not in kaynak and 'minor hazard' not in kaynak.split('def _classify')[0]


# --- ekran ve belge aynı sayıyı, aynı kuralı yazar ---------------------------
KURAL = {'en': ('fragments and debris', "HRMA's own minimum"),
         'tr': ('parça ve moloz', "HRMA'nın kendi en küçük değeri")}


def _panel(veri, dil, tmp_path, ad):
    from tests.test_d36_dil2_a2 import panel_ciz
    c = panel_ciz(ROOT, veri, dil, tmp_path, ad)
    assert not c.get('error'), c.get('error')
    return c


@pytest.mark.skipif(shutil.which('node') is None, reason='node kurulu değil')
@pytest.mark.parametrize('dil', ['en', 'tr'])
def test_panel_mesafeyi_kurali_ve_kaynagi_yazar(istemci, tmp_path, dil):
    c = _panel(_uc(istemci, 12), dil, tmp_path, 'qd_' + dil)
    m = c['text'].replace('&#39;', "'")
    assert ('167.9 m' if dil == 'en' else '167,9 m') in m
    assert ('100.7 m' if dil == 'en' else '100,7 m') in m
    assert all(k in m for k in KURAL[dil]) and 'DESR 6055.09' in m
    assert c['html'].count('data-safety-qd-rule="fragment"') == 2
    assert c['html'].count('data-safety-qd-rule="minimum"') == 3
    for y in SITES:
        assert 'data-safety-field="qd_requirements.%s"' % y in c['html']
    if dil == 'tr':
        for ingilizce in ('Inhabited building', 'hazard division', 'propellant counts', 'blast alone'):
            assert ingilizce not in m, ingilizce


@pytest.mark.skipif(shutil.which('node') is None, reason='node kurulu değil')
@pytest.mark.parametrize('dil, cumle', [('en', 'No safety distance is given'), ('tr', 'Güvenlik mesafesi verilmedi')])
@pytest.mark.parametrize('motor', ['hybrid', 'solid'])
def test_modellenmeyen_motorda_nedeni_ekranda(istemci, tmp_path, motor, dil, cumle):
    veri = _uc(istemci, 12, motor_type=motor, propellant_type='not_modelled')
    assert 'qd_requirements' not in veri['safety_analysis']['explosive_hazards']
    c = _panel(veri, dil, tmp_path, 'yok_%s_%s' % (motor, dil))
    assert cumle in c['text'] and 'data-safety-qd="withheld"' in c['html']
    assert 'data-safety-not-modelled=' in c['html']


@pytest.mark.parametrize('dil', ['en', 'tr'])
def test_pdf_paneldeki_sayiyi_ve_kurali_yazar(istemci, dil):
    pypdf = pytest.importorskip('pypdf')
    motor = {'motor_name': 'Y4', 'motor_type': 'solid', 'propellant_type': 'composite', 'chamber_pressure': 50.0,
             'propellant_mass': 12, 'chamber_temperature': 3000.0, 'chamber_diameter': 150.0, 'chamber_length': 600.0,
             'chamber_wall_policy': {'wall_thickness_m': 0.004}, 'thrust': 2000.0, 'burn_time': 3.0}
    r = istemci.post('/api/export-pdf/summary', json={'motor_data': motor, 'analysis_results': {}, 'lang': dil})
    assert r.status_code == 200
    m = ' '.join(' '.join((s.extract_text() or '').split()) for s in pypdf.PdfReader(io.BytesIO(r.data)).pages)
    m = m.replace('\u2019', "'")
    uzaklik = SafetyAnalyzer()._calculate_qd_requirements(12.0)['inhabited_building']['distance_m']
    sayi = ('%.6g' % uzaklik).replace('.', ',' if dil == 'tr' else '.')
    ad, kural, kaynak = {'en': ('Inhabited building: ', 'Set by: fragments and debris', 'Table V3.E3.T4'),
                         'tr': ('Yerleşik bina: ', 'Belirleyen: parça ve moloz', 'Tablo V3.E3.T4')}[dil]
    k = m.index(ad)
    satir = m[k:k + 260]
    assert sayi in satir and kural in satir, satir
    assert all(x in m for x in KURAL[dil]) and kaynak in m
    if dil == 'tr':
        for ingilizce in ('Inhabited building', 'Remote operator', 'hazard division', 'Dedicated magazine'):
            assert ingilizce not in m, ingilizce


def test_sozlukte_her_cumlenin_turkcesi_var():
    js = (ROOT / 'hrma/static/js/i18n_charts.js').read_text('utf-8').replace("\\'", "'")
    cumleler = list(qd.QD_BASIS.values()) + [
        qd.LIQUID_MAGAZINE_BASIS, qd.SOLID_WEIGHT_BASIS, qd.LIQUID_WEIGHT_BASIS,
        qd.LIQUID_WEIGHT_BASIS + qd.LIQUID_AUTHORITY_NOTE, qd.SOLID_CLASSIFICATION,
        qd.LIQUID_CLASSIFICATION, qd.NO_WEIGHT_REASON]
    for c in cumleler:
        deger = re.findall(r"^ *'" + re.escape(c) + r"': '(.+)',$", js, re.M)
        assert len(deger) == 2 and deger[0] == c and deger[1] != c, c
