"""V310/Y1: sıcak birleşimde cıvata kendi sıcaklığındaki dayanımla boyutlanır.

Bulgu (T3-B03, T3-B05): 963 K'deki birleşim "28 x M4 - 8.8, uygun" çıkıyordu; halkanın akması
sıcaklıkla düşürülmüş, cıvatanınki oda sıcaklığında kalmıştı. Beklentiler elle: ISO 898-1:1999
Tablo A.1 satırları, AMS 5662/5663 en düşük değerleri ve iki yay bağıntısı.
"""
import math

import pytest

from hrma.analysis import bolted_joint as bj
from hrma.analysis import joint_temperature as jt
from hrma.analysis import part_flange_joint as pf

C = 273.15
#: ISO 898-1:1999 Tablo A.1 (IS 1367-3:2002 s. 26): 20, 100, 200, 250, 300 °C [MPa].
TABLO = {'8.8': (640, 590, 540, 510, 480), '10.9': (940, 875, 790, 745, 705),
         '12.9': (1100, 1020, 925, 875, 825)}
KSI = 6.894757
ISINIM = dict(motor_name='T', fuel_type='lh2', oxidizer_type='lox', thrust=1000, chamber_pressure=10,
              mixture_ratio=1.0, nozzle_expansion_ratio=2.5, burn_time=10, max_burn_duration=60, feed_pressure=20,
              combustion_efficiency=97, contraction_ratio=4, characteristic_length=1.0, safety_factor=2.5,
              injector_type='impinging', engine_cycle='pressure_fed', cooling_type='radiative',
              chamber_material='inconel_718')


@pytest.mark.parametrize('sinif', sorted(TABLO))
def test_karbon_celigi_tablo_satirlari(sinif):
    y = TABLO[sinif]
    for t, v in zip((100, 200, 250, 300), y[1:]):
        f = bj.bolt_strength_factors(sinif, t + C)
        assert f['proof'] == f['yield'] == f['ultimate'] == pytest.approx(v / y[0], rel=1e-12)
    # Ara değer doğrusal: 150 °C iki satırın ortası.
    assert bj.bolt_strength_factors(sinif, 150 + C)['yield'] == pytest.approx((y[1] + y[2]) / 2 / y[0])


def test_oda_bandinda_ve_sicaklik_yokken_tam_bir():
    for sinif in ('8.8', '10.9', '12.9', 'A2-70', 'IN718'):
        for T in (None, 90.0, 293.15, 300.0, 308.0):
            f = bj.bolt_strength_factors(sinif, T)
            assert (f['proof'], f['yield'], f['ultimate']) == (1.0, 1.0, 1.0)
        assert bj._bolt_class_props(sinif, 8.0, 300.0)['S_p'] == bj._bolt_class_props(sinif, 8.0)['S_p']


def test_karbon_celigi_300_derecenin_ustunde_reddedilir():
    for sinif in TABLO:
        assert bj.bolt_temperature_limit_k(sinif) == pytest.approx(573.15)
        with pytest.raises(bj.BoltTemperatureError, match='no strength data above 573 K'):
            bj.BoltedJointAnalyzer(property_class=sinif, member_material='steel', temperature_k=584.0)
    assert bj.bolt_temperature_limit_k('IN718') == 977.0
    with pytest.raises(bj.BoltTemperatureError):
        bj.bolt_strength_factors('IN718', 978.0)
    for kotu in (0.0, -5.0, float('nan'), float('inf')):
        with pytest.raises(ValueError):
            bj.bolt_strength_factors('8.8', kotu)


def test_inconel_718_sinifi_ams_degerleri():
    p = bj._bolt_class_props('IN718', 8.0)
    assert p['S_y'] / 1e6 == pytest.approx(150 * KSI) and p['S_u'] / 1e6 == pytest.approx(180 * KSI)
    assert p['S_p'] == pytest.approx(0.88 * p['S_y'])
    # 1200 °F: AMS 5662/5663 en düşük akma 125 ksi, kopma 140 ksi.
    s = bj._bolt_class_props('IN718', 8.0, (1200 - 32) / 1.8 + C)
    assert s['S_y'] / 1e6 == pytest.approx(125 * KSI, rel=0.005)
    assert s['S_u'] / 1e6 == pytest.approx(140 * KSI, rel=1e-6)
    # 690 °C: 0,83 - 0,05·40/50; dayanım sıcaklıkla yalnız düşer.
    assert bj.bolt_strength_factors('in-718', 690 + C)['proof'] == pytest.approx(0.79)
    for ad in ('proof', 'ultimate'):
        dizi = [bj.bolt_strength_factors('IN718', T)[ad] for T in range(300, 978, 7)]
        assert all(a >= b for a, b in zip(dizi, dizi[1:])) and dizi[-1] > 0.5


def test_sinif_merdiveni():
    assert pf.bolt_ladder(None) == pf.bolt_ladder(300.0) == ('8.8', '10.9', '12.9')
    assert pf.bolt_ladder(500.0) == ('8.8', '10.9', '12.9', 'IN718')
    assert pf.bolt_ladder(600.0) == ('IN718',)
    assert pf.bolt_ladder(1000.0) == ()


def test_civata_grubu_elle_sicak_ve_soguk():
    uye = [('inconel_718', 1000.0, 0.0)]
    soguk = pf.evaluate_bolts('M8', '8.8', 16, 25.0, 60000.0, uye, 2.5)
    assert soguk == pf.evaluate_bolts('M8', '8.8', 16, 25.0, 60000.0, uye, 2.5, None)
    s = pf.evaluate_bolts('M8', '8.8', 16, 25.0, 60000.0, uye, 2.5, 250 + C)
    # Elle: A_s 36,6 mm², S_p 580 MPa, çarpan 510/640; k_b = A E/l, k_m = E d A e^(B d/l) (Wileman).
    carp, l, d = 510 / 640, 25.0, 8.0
    F_p = 36.6 * 580 * carp
    kb, km = 36.6 * 200e3 / l, 200e3 * d * 0.78715 * math.exp(0.62873 * d / l)
    c, P = kb / (kb + km), 60000.0 / 16
    # Genleşme: Inconel 718 13,0e-6, karbon çeliği 12,0e-6 (materials_db); ΔT = 230 K.
    dF = 1e-6 * 230 * l / (1 / kb + 1 / km)
    assert s['thermal_preload_change_n'] == pytest.approx([dF, dF])
    F_i = min(0.75 * F_p, (F_p - c * P - dF) / 1.25)
    assert s['preload_n'] == pytest.approx(F_i)
    assert s['safety_factors']['proof_at_max_preload'] == pytest.approx(F_p / (1.25 * F_i + c * P + dF))
    # Ayrılma: soğuk hâl ile E(T) düşmüş sıcak hâlin küçüğü; E oranı 482 °F'ta 27,5..27,1 / 29,3.
    e = (27.5 + (27.1 - 27.5) * 82 / 100) / 29.3
    en_az = min(0.75 * F_i, e * (0.75 * F_i + dF))
    assert s['safety_factors']['separation_at_min_preload'] == pytest.approx(en_az / (P * (1 - c)))
    assert s['safety_factors']['ultimate'] == pytest.approx(36.6 * 800 * carp / P)
    for ad in ('separation_at_min_preload', 'ultimate'):
        assert s['safety_factors'][ad] < soguk['safety_factors'][ad]


def test_farkli_genlesme_on_yuku_iki_yonde_degistirir():
    # 304 flanş (17,2e-6) Inconel cıvatadan (13,0e-6) çok genleşir: ön yük artar, sıkma küçülür.
    a = bj.BoltedJointAnalyzer('M8', 'IN718', 16, 30.0, 'ss_304', temperature_k=700.0)
    s, dT = a.stiffness(), 700.0 - C - 20.0
    elle = 4.2e-6 * dT * 0.030 / (1 / s['k_bolt_N_per_m'] + 1 / s['k_member_N_per_m'])
    assert a.thermal_preload()['change_N'] == pytest.approx(elle) and elle > 5000.0
    g = pf.evaluate_bolts('M8', 'IN718', 16, 30.0, 30000.0, [('ss_304', 150.0, 0.0)], 2.5, 700.0)
    assert g['preload_n'] < 0.75 * 36.6 * a.props['S_p'] / 1e6
    # Niyobyum flanş az genleşir: ön yük düşer, ayrılma payı soğuk hâlden küçük çıkar.
    b = bj.BoltedJointAnalyzer('M8', 'IN718', 16, 30.0, 'niobium_c103', temperature_k=700.0)
    assert b.thermal_preload()['change_N'] < 0.0
    h = pf.evaluate_bolts('M8', 'IN718', 16, 30.0, 30000.0, [('niobium_c103', 200.0, 0.0)], 2.5, 700.0)
    soguk = 0.75 * h['preload_n'] / (30000.0 / 16) / (1 - h['joint_constant_c'])
    assert h['safety_factors']['separation_at_min_preload'] < 0.8 * soguk


def test_oda_bandinda_grup_bit_ayni():
    uye = [('steel_304', 200.0, 0.0), ('aluminum_6061', 240.0, 2.0)]
    a = pf.evaluate_bolts('M10', '10.9', 12, 40.0, 50000.0, uye, 2.5)
    b = pf.evaluate_bolts('M10', '10.9', 12, 40.0, 50000.0, uye, 2.5, 300.0)
    assert {k: b[k] for k in a} == a


@pytest.fixture(scope='module')
def isinim():
    from hrma.app import app
    from hrma.export.assembly_full import size_full_motor
    c, depo = app.test_client(), {}

    def al(**ek):
        ad = tuple(sorted(ek.items()))
        if ad not in depo:
            y = c.post('/calculate_liquid', json=dict(ISINIM, **ek)).get_json()
            depo[ad] = (y, size_full_motor(y, 'liquid'))
        return depo[ad]
    return al


def test_isinimda_karbon_celigi_civata_yok(isinim):
    y, p = isinim()
    plan = {q['id']: q for q in p['parts']}
    for ad, kimlik in (('head_end', 'L15-bolts'), ('nozzle_end', 'L15-nozzle')):
        j = p['checks']['joints'][ad]
        T = j['metal_temperature']['ring_mean_k']
        assert 900.0 < T < 977.0 and j['bolt_temperature_k'] == T
        assert j['ok'] is True and j['designation'].endswith(' - IN718')
        t = T - C                                                        # eğri: 650 °C 0,83; 700 °C 0,78
        assert j['bolt_strength_factor'] == pytest.approx(0.83 - 0.05 * (t - 650) / 50, rel=1e-6)
        # Aynı alaşım: farklı genleşme yok.
        assert j['bolt_temperature']['thermal_preload_change_n'] == [0.0, 0.0]
        # Sıkma ön yükü sıcak kanıt yükünün %75'ini geçmez.
        boy = j['designation'].split(' x ')[1]
        S_p = 0.88 * 150 * KSI * j['bolt_strength_factor']
        assert j['preload_n'] <= 0.75 * bj.THREAD_STRESS_AREA_MM2[boy] * S_p * (1 + 1e-9)
        for k, v in j['bolt_safety_factors'].items():
            assert v >= j['bolt_limits'][k]
        r = plan[kimlik]
        assert r['material']['key'] == 'inconel_718' and 'Inconel 718' in r['declared'][0]
        assert plan[kimlik.replace('-bolts', '') + '-nuts']['material']['key'] == 'inconel_718'


def test_kullanici_88_isterse_adli_nedenle_uygunsuz(isinim):
    y, p = isinim(closure_bolt_count=24, closure_bolt_size='M5', closure_bolt_class='8.8')
    j = p['checks']['joints']['head_end']
    assert j['ok'] is False and 'property class 8.8 has no strength data above 573 K' in j['reason']
    assert 'IN718' in j['reason'] and j['bolt_temperature_k'] > 573.15 and j['bolt_strength_factor'] is None
    assert j['bolt_temperature']['status'] == 'beyond_bolt_strength'
    assert (j['bolt_temperature']['property_class'], j['bolt_temperature']['hot_class']) == ('8.8', 'IN718')
    assert not [q for q in p['parts'] if q['id'].startswith('L15-bolts')]
    n = next(n for n in p['not_modelled'] if n['id'] == 'L12')
    assert '573 K' in n['reason'] and n['reason_code'] == 'calc_status_not_sized'


def test_kullanici_sicak_sinifi_secebilir(isinim):
    y, p = isinim(closure_bolt_count=24, closure_bolt_size='M5', closure_bolt_class='IN718')
    j = p['checks']['joints']['head_end']
    assert j['ok'] is True and j['designation'].startswith('24 x M5 x ') and j['designation'].endswith('IN718')


def test_hicbir_sinif_tutmuyorsa_adli_ret():
    b = {'bolt_temperature_k': 1128.0}
    for sinif in (None, '8.8', 'IN718'):
        d = pf.design_joint(b, 'fwd', 'head', {'selection': 'lightest', 'property_class': sinif})
        assert d['feasible'] is False
        assert d['beyond_bolt_strength']['limit_k'] == pytest.approx(573.15 if sinif == '8.8' else 977.0)
        assert '1128 K' in d['reason'] and '573 K' in d['reason'] and '977 K' in d['reason']


def test_sicaklik_yoksa_kayit_nedeni_yazar():
    t = {'property_class': '8.8', 'bolts': {}}
    k = pf._bolt_temperature_fields({}, t)
    assert k['bolt_temperature_k'] is None and k['bolt_strength_factor'] is None
    assert 'no metal temperature' in k['bolt_temperature']['reason']
    # Rejeneratif: kapağın sıcaklığı biliniyor; 8.8'in 407 K'de koruduğu oran yazılır, sayı değişmez.
    k = pf._bolt_temperature_fields({'closure_temperature_k': 100 + C}, t)['bolt_temperature']
    assert k['strength_factor_at_closure'] == pytest.approx(590 / 640) and '0.92' in k['reason']


def test_taban_halkanin_sicakligini_tasir():
    from hrma.analysis.part_retention import _material_data
    b = {'case_props': _material_data('inconel_718'), 'sf': 2.5, 'fields': {}, 'case_yield': 1.0,
         'case_material': {'key': 'inconel_718'}}
    kayit = {'status': 'solved', 'x_mm': [0.0, 20.0], 'temperature_k': [600.0, 800.0], 'source': 'x'}
    assert jt.at_station(b, kayit, 20.0)['bolt_temperature_k'] == pytest.approx(700.0)
    assert 'bolt_temperature_k' not in jt.at_station(b, None, 20.0)
    assert 'bolt_temperature_k' not in jt.at_station(b, {'status': 'not_evaluated', 'reason': 'r'}, 20.0)


def test_kaynak_istasyonu_verinin_ustundeyse_birlesim_yok():
    """%20 filmli CuCrZr'da halka 787 K iken arkasındaki kaynak 1205 K'deydi: veri 873 K'de bitiyor,
    birleşim eğrinin son değeriyle (62 MPa) "uygun" çıkıyordu."""
    from hrma.analysis.part_retention import _material_data
    b = {'case_props': _material_data('cucrzr'), 'sf': 2.5, 'fields': {}, 'case_yield': 1.0,
         'case_material': {'key': 'cucrzr'}}
    kayit = {'status': 'solved', 'x_mm': [0.0, 50.0], 'temperature_k': [300.0, 1300.0], 'source': 'x'}
    # 50 mm: ortalama 800 K, uç 1300 K; 20 mm: 500 ve 700 K (CuCrZr eğrisi 600 °C'de biter).
    sicak, ilik = jt.at_station(b, kayit, 50.0), jt.at_station(b, kayit, 20.0)
    T = sicak['metal_temperature']
    assert T['status'] == 'junction_beyond_strength_data'
    assert T['limit'] == T['junction_beyond_data'] == {'kind': 'strength_data_end', 'limit_k': pytest.approx(873.15)}
    assert '1300 K' in sicak['not_sized'] and '873 K' in sicak['not_sized'] and '800 K' in sicak['not_sized']
    assert 'bolt_temperature_k' not in sicak
    assert ilik['metal_temperature']['status'] == 'solved' and 'not_sized' not in ilik
    assert ilik['bolt_temperature_k'] == pytest.approx(500.0)


def test_filmli_motorda_eriyecek_kaynakla_flans_cizilmez(isinim):
    y, p = isinim(fuel_type='rp1', thrust=10000, chamber_pressure=50, mixture_ratio=2.3, nozzle_expansion_ratio=8,
                  feed_pressure=75, characteristic_length=1.1, cooling_type='film_cooling', film_cooling_percent=20,
                  chamber_material='cucrzr')
    j = p['checks']['joints']['head_end']
    T = j['metal_temperature']
    assert T['ring_mean_k'] < 873.15 < T['junction_k']
    assert j['ok'] is False and f"{T['junction_k']:.0f} K" in j['reason'] and 'CuCrZr' in j['reason']
    assert not [q for q in p['parts'] if q['id'] == 'L12' or q['id'].startswith('L15-bolts')]


# ---------------------------------------------------------------------------
# 2. kalem: uzun sıkma boyu
# ---------------------------------------------------------------------------
def test_uzun_boy_dizisi_iso_888():
    # M24, sıkma 225: 225 + 21,5 + 6 = 252,5 -> 260; b = 2·24 + 25 = 73, gövde 187 < 225.
    b = pf.select_long_bolt('M24', 225.0, 252.5)
    assert (b['standard'], b['length_mm'], b['thread_length_mm']) == ('ISO 4014', 260.0, 73.0)
    assert 'special order' in b['length_note']
    # M12, sıkma 125: 125 + 10,8 + 3,5 = 139,3 -> 140; b = 2·12 + 12 = 36.
    assert pf.select_long_bolt('M12', 125.0, 139.3)['length_mm'] == 140.0
    assert pf.select_long_bolt('M10', 125.0, 137.0) is None                 # küçük çapta uzun boy yok
    assert pf.select_long_bolt('M24', 480.0, 507.5) is None                 # dizi 500 mm'de biter
    from hrma.data import fastener_tables as ft
    for boy in ('M12', 'M16', 'M20', 'M24'):
        for sikma in range(130, 470, 7):
            q = pf.select_long_bolt(boy, sikma, sikma + ft.HEX_NUT[boy]['m'] + 2 * ft.THREAD_PITCH_MM[boy])
            assert q['length_mm'] - q['thread_length_mm'] <= sikma < q['length_mm']


def test_yaygin_boy_yeterken_uzun_boy_aranmaz(monkeypatch):
    cagri = []

    def sahte(basis, end, mate, options=None):
        cagri.append((options or {}).get('long_bolts'))
        return sonuc[len(cagri) - 1]
    monkeypatch.setattr(pf, '_design_joint_selected', sahte)
    sonuc = [{'feasible': True, 'tried': [{'rejected': pf.NO_STANDARD_LENGTH}]}]
    assert pf.design_joint({}, 'fwd', 'head') is sonuc[0] and cagri == [None]
    cagri.clear()
    sonuc = [{'feasible': False, 'tried': [{'rejected': 'no flange thickness'}]}]
    assert pf.design_joint({}, 'fwd', 'head') is sonuc[0] and cagri == [None]
    cagri.clear()
    uzun = {'feasible': False, 'tried': [{'rejected': pf.NO_STANDARD_LENGTH + ' for a 276.5 mm grip'}]}
    sonuc = [uzun, {'feasible': True}]
    assert pf.design_joint({}, 'fwd', 'head', {'size': 'M24'}) is sonuc[1] and cagri == [None, True]
    # Kullanıcı ölçü verdiyse M27-M36'ya çıkılmaz; vermediyse üçüncü arama onlarladır.
    for ek, n in (({'size': 'M24'}, 2), ({}, 3)):
        cagri.clear()
        sonuc = [uzun, {'feasible': False, 'tried': [{'rejected': pf.TOO_MANY_BOLTS + ' the 40 bolts'}]}, {'feasible': True}]
        assert pf.design_joint({}, 'fwd', 'head', ek) is sonuc[n - 1] and len(cagri) == n


def test_uzun_civatada_rijitlik_uyumunun_payi_kucuk():
    """d/l < 0,1'de Wileman uyumu aralık dışıdır; kesik koniyle (Shigley 8-22) kıyas: ayrılma payı değişmez
    sayılır, akma payındaki fark yüzde birin altında."""
    for boy, l in (('M24', 280.0), ('M20', 280.0), ('M12', 200.0)):
        a = bj.BoltedJointAnalyzer(boy, '8.8', 1, l, 'steel')
        c = a.stiffness()['joint_constant_C']
        esn = bj.frustum_flexibility(0.0, l / 1e3, l / 1e3, bj.BOLT_BEARING_FACE_DIAMETER_MM[boy] / 1e3,
                                     bj.BOLT_CLEARANCE_HOLE_DIAMETER_MM[boy] / 1e3, [(l / 1e3, 200e9)])
        kb = a.stiffness()['k_bolt_N_per_m']
        koni = kb / (kb + 1.0 / esn)
        # Ayrılma koşulu yükü sınırlar: P/F_p <= 0,5625/(2,5 (1 - C)).
        yuk = 0.5625 / (2.5 * (1.0 - koni))
        assert abs(koni - c) * yuk / 0.9375 < 0.01
        assert 0.9375 + koni * yuk < 1.0


def test_buyuk_boylar_tablosu_kendi_icinde_tutarli():
    from hrma.data import fastener_tables as ft
    from hrma.data import large_fasteners as lf
    assert lf.BOLT_SIZES == ft.BOLT_SIZES and set(lf.LARGE_SIZES).isdisjoint(ft.BOLT_SIZES)
    assert set(bj.THREAD_STRESS_AREA_MM2).isdisjoint(lf.THREAD_STRESS_AREA_MM2)
    for boy in lf.LARGE_SIZES:
        d, P = lf.nominal_diameter_mm(boy), lf.THREAD_PITCH_MM[boy]
        assert lf.THREAD_STRESS_AREA_MM2[boy] == pytest.approx(math.pi / 4 * (d - 0.9382 * P) ** 2, rel=0.005)
        w, delik, d_w = lf.PLAIN_WASHER[boy], pf.BOLT_CLEARANCE_HOLE_DIAMETER_MM[boy], pf.BOLT_BEARING_FACE_DIAMETER_MM[boy]
        assert d < w['d1'] < delik < d_w < lf.HEX_BOLT[boy]['s'] == lf.HEX_NUT[boy]['s'] < w['d2']
        # ISO 898-1 Tablo 7: 8.8 kanıt yükü 275, 337, 490 kN (S_p 600 MPa).
        kN = {'M27': 275, 'M30': 337, 'M36': 490}[boy]
        assert pf.proof_load_n(boy, '8.8') / 1e3 == pytest.approx(kN, rel=0.003)
    for boy in ft.BOLT_SIZES:                                                # küçükler aynı kayıttan
        assert lf.HEX_BOLT[boy] is ft.HEX_BOLT[boy] and lf.select_bolt_length(boy, 40.0, 60.0) == \
            ft.select_bolt_length(boy, 40.0, 60.0)
        assert lf.thread_length_mm(boy, 130) == ft.thread_length_mm(boy, 130)


def test_azalan_modul_sicak_on_yuku_dusurur():
    # SMC-045 Tablo 4: E(1200 °F)/E(70 °F) = 23,7/29,0; ASME B31.1 karbon çeliği 300 °F'ta 28,1/29,3.
    T = (1200 - 32) / 1.8 + C
    assert bj.bolt_modulus_ratio('inconel_718', T) == pytest.approx(23.7 / 29.0)
    assert bj.bolt_modulus_ratio('steel', (300 - 32) / 1.8 + C) == pytest.approx(28.1 / 29.3)
    assert bj.bolt_modulus_ratio('steel', 300.0) == bj.bolt_modulus_ratio('steel', None) == 1.0
    # Aynı alaşım: ön yük değişmez, ayrılma payı yalnız modül oranı kadar düşer.
    g = pf.evaluate_bolts('M8', 'IN718', 16, 30.0, 30000.0, [('inconel_718', 900.0, 0.0)], 2.5, T)
    soguk = 0.75 * g['preload_n'] / (30000.0 / 16) / (1 - g['joint_constant_c'])
    assert g['thermal_preload_change_n'] == [0.0, 0.0]
    assert g['safety_factors']['separation_at_min_preload'] == pytest.approx(soguk * 23.7 / 29.0)
