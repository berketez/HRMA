"""V310/T3: tek katmanlı cidarda flanş, kapak ve cıvata kendi metal sıcaklığında boyutlanır.

Bulgu (H3/6): 10 kN film motorunda baş taraf 94 kg, motor 20 kg; flanşın dayanımı en sıcak cidar
noktasından (3486 K, 62 MPa) okunuyordu. Ablatifte kök düz kapaktı: astar yüzeyinin 2050 K'indeki
64,5 MPa, itici tarafındaki kapağa uygulanıyordu. Beklentiler elle hesaptan ve malzeme eğrisinden.
"""
import json
import math
from pathlib import Path

import pytest

from hrma.analysis import joint_temperature as jt

S = dict(motor_name='T', fuel_type='rp1', oxidizer_type='lox', thrust=10000, chamber_pressure=50, mixture_ratio=2.3,
         nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60, feed_pressure=75, combustion_efficiency=97,
         contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5, injector_type='impinging',
         engine_cycle='pressure_fed')
#: Film %10: %8'de, vana koçuna göre kalınlaşan flanşın kaynağı 1486 K'e uzanır ve birleşim çizilmez (D10).
#: Düz kapağın arkası manifolddur: tasarım basıncı oda (5), dolu manifold (6,1) ve 4 x besleme / 2,5 (12) MPa'nın
#: büyüğüdür.
P_KAPAK = max(5.0, 5.0 * 1.22, 4 * 7.5 / 2.5)
MOTOR = {'film': dict(S, cooling_type='film_cooling', film_cooling_percent=10, chamber_material='inconel_718'),
         'film_8': dict(S, cooling_type='film_cooling', film_cooling_percent=8, chamber_material='inconel_718'),
         'isinim': dict(S, cooling_type='radiative', chamber_material='steel_304'),
         'ablatif': dict(S, cooling_type='ablative', chamber_material='steel_304'),
         'dump': dict(S, cooling_type='dump_cooling', chamber_material='cucrzr')}
#: Akma koruma oranı (Special Metals 718 bülteni eğrisi; materials_db ile aynı noktalar elle yazıldı).
EGRI_718 = ((20, 1.0), (300, .93), (500, .88), (650, .83), (700, .78), (800, .6), (900, .35))
ADIM = {'M4': 0.7, 'M5': 0.8, 'M6': 1.0, 'M8': 1.25, 'M10': 1.5, 'M12': 1.75, 'M14': 2.0, 'M16': 2.0}


@pytest.fixture(scope='module')
def yanit():
    from hrma.app import app
    from hrma.export.assembly_full import size_full_motor
    c, depo = app.test_client(), {}

    def al(ad):
        if ad not in depo:
            y = c.post('/calculate_liquid', json=MOTOR[ad]).get_json()
            depo[ad] = (y, size_full_motor(y, 'liquid'))
        return depo[ad]
    return al


def _oran(T):
    t = T - 273.15
    for (a, p), (b, q) in zip(EGRI_718, EGRI_718[1:]):
        if t <= b:
            return p + (q - p) * max(t - a, 0.0) / (b - a)
    return EGRI_718[-1][1]


def _uyari(y):
    return {w['code']: w for w in y['input_warnings']}


def test_ortalama_ve_gecis_sicakligi_elle():
    k = {'x_mm': [0.0, 10.0, 20.0], 'temperature_k': [300.0, 500.0, 900.0]}
    # [0, 15]: 0-10 ortalaması 400; 10-15'te uç 700, ortalama 600 -> (400·10 + 600·5)/15.
    assert jt.ring_and_junction_k(k, 15.0) == pytest.approx((7000.0 / 15.0, 700.0))
    assert jt.ring_and_junction_k(k, 40.0)[1] == 900.0
    assert jt.ring_and_junction_k({'x_mm': [0.0], 'temperature_k': [1200.0]}, 25.0) == (1200.0, 1200.0)


def test_dayanim_verisinin_ustunde_boyut_yok():
    m = {'derating_curve': {20: 1.0, 600: 0.2}, 'melting_point': 1349, 'allowable_temperature': 773,
         'max_service_temp': 773, 'max_service_temperature': 1349}
    assert jt.beyond_data(m, 870.0) is None
    assert jt.beyond_data(m, 900.0) == {'kind': 'strength_data_end', 'limit_k': pytest.approx(873.15)}
    assert jt.beyond_data(m, 1349.0)['kind'] == 'melting'


def test_kayit_yoksa_taban_aynen():
    b = {'case_yield': 1.0}
    assert jt.at_station(b, None, 10.0) is b                                  # rejeneratif, hibrit, katı
    assert jt.station({'structural_analysis': {}}, 'fwd') is None


def test_film_bas_flansi_elle(yanit):
    y, p = yanit('film')
    j = p['checks']['joints']['head_end']
    T, plan = j['metal_temperature'], {q['id']: q for q in p['parts']}
    kayit = y['structural_analysis']['joint_metal_temperature']['head_end']
    t, ayak = plan['L12']['dims']['thickness_mm']['value'], plan['L12-weld']['dims']['leg_mm']['value']
    # Halka sıcaklığı: film profilinin [0, erim] ortalaması (kendi yamuk toplamım, 2000 dilim).
    x, th = kayit['x_mm'], kayit['temperature_k']

    def T_x(q):
        i = next(i for i in range(len(x) - 1) if q <= x[i + 1])
        return th[i] + (th[i + 1] - th[i]) * (q - x[i]) / (x[i + 1] - x[i])
    n = 2000
    ort = sum(T_x(T['reach_mm'] * (i + 0.5) / n) for i in range(n)) / n
    assert T['ring_mean_k'] == pytest.approx(ort, rel=1e-3)
    assert T['reach_mm'] >= t + ayak - 1e-9                                   # güvenli taraf
    assert T['yield_mpa'] == pytest.approx(1100 * _oran(ort), rel=2e-3)
    assert T['ring_mean_k'] < 0.4 * y['structural_analysis']['chamber_structure']['wall_temperature']
    # Ayırma kuvveti ve cıvata. V310/Y1: halka 573 K'in üstünde, karbon çeliği cıvata elenir; Inconel 718
    # çubuğun en düşük akması 150 ksi (AMS 5662), aynı eğriyle halkanın sıcaklığına iner.
    assert ort > 573.15 and j['designation'].endswith(' - IN718')
    assert j['bolt_temperature_k'] == T['ring_mean_k']
    akma = 150 * 6.894757 * _oran(ort)
    adet, boy = j['designation'].split(' x ')[:2]
    adet, d = int(adet), float(boy[1:])
    F = P_KAPAK * math.pi / 4 * j['seal_diameter_mm'] ** 2
    assert j['separating_force_n'] == pytest.approx(F, rel=1e-9)
    alan = math.pi / 4 * (d - 0.938194 * ADIM[boy]) ** 2
    assert adet * alan * akma / j['bolt_load_with_prying_n'] >= 2.5           # kaldıraçlı yükte bile hedef
    assert math.pi * j['bolt_circle_diameter_mm'] / adet <= 2 * d + t + 1e-9  # sızdırmazlık: adım ≤ 2d + t
    assert j['ok'] is True


def test_film_nozul_ucu_erimenin_ustunde_cizilmez(yanit):
    y, p = yanit('film')
    assert p['checks']['joints']['nozzle_end']['ok'] is False
    assert not [q for q in p['parts'] if q['id'].startswith(('L12-chamber', 'L12-nozzle', 'L15-nozzle'))]
    u = _uyari(y)['warn.liquid.nozzle_flange_too_hot']['params']
    assert u['t_k'] > u['limit_k'] == 1533                                    # Inconel 718 solidus
    assert 'warn.liquid.head_flange_too_hot' not in _uyari(y)


def test_koca_gore_kalinlasan_flans_kaynagi_cok_sicaksa_cizilmez(yanit):
    """%8 filmde birleşim 3.1.0'dan önce yalnız oda basıncıyla (5 MPa) çiziliyordu."""
    y, p = yanit('film_8')
    j = p['checks']['joints']['head_end']
    assert j['ok'] is False and 'no flange or bolt is sized' in j['reason']
    assert 'start ram (300 bar' in j['reason']
    u = _uyari(y)['warn.liquid.head_flange_too_hot']['params']
    assert u['t_k'] > u['limit_k'] == 1173


def test_isinimda_eriyen_cidara_flans_cizilmez(yanit):
    y, p = yanit('isinim')
    kayit = y['structural_analysis']['joint_metal_temperature']
    assert kayit['head_end']['temperature_k'][0] > 1673                       # 304 erime noktası
    assert not [q for q in p['parts'] if q['id'].startswith(('L12', 'L15-bolts'))]
    assert {'warn.liquid.head_flange_too_hot', 'warn.liquid.nozzle_flange_too_hot'} <= set(_uyari(y))
    c = y['component_sizing']
    assert c['head_end_drawn']['mass_kg'] < 0.5 * c['component_masses']['total_dry_mass']


def test_ablatifte_kapak_itici_tarafinda(yanit):
    y, p = yanit('ablatif')
    j, plan = p['checks']['joints']['head_end'], {q['id']: q for q in p['parts']}
    # 300 K'de 304: 20 °C'de 215 MPa, 100 °C'de x0,83 (AK Steel bülteni), aradaki değer.
    sy = 215 * (1 - 0.17 * (26.85 - 20) / 80)
    # T28: yapı bölümü de aynı dayanımı yazar (önce sıcak cidarınki, 64,5 MPa).
    assert y['structural_analysis']['end_cap_analysis']['yield_strength_used_MPa'] == pytest.approx(sy)
    S_, d = sy / 2.5, j['seal_diameter_mm']
    # UG-34 (2): t = d·sqrt(C·P/S + 1,9·W·h_g/(S·d³)), C = 0,3; W: kaldıraç payı 0,3 ile cıvata yükü.
    W, h_g = j['bolt_load_with_prying_n'], 0.5 * (j['bolt_circle_diameter_mm'] - d)
    gerek = d * math.sqrt(0.3 * P_KAPAK / S_ + 1.9 * W * h_g / (S_ * d ** 3))
    t = plan['L16']['dims']['thickness_mm']['value']
    assert gerek - 1e-6 <= t <= gerek + 1.0
    assert t < 0.65 * gerek * math.sqrt(sy / 64.5)                            # sıcak cidar dayanımıyla (64,5 MPa) değil
    c = y['component_sizing']
    astar = c['ablative_liner_drawn']
    assert astar['mass_kg'] > 1.0 and not [q for q in c['head_end_drawn']['parts'] if q['id'].startswith('L09')]
    # V310/T23: astar motor kütlesinin İÇİNDEDİR; "motor kütlesi bunu saymaz" uyarısı kalktı.
    assert astar['in_total_dry_mass'] is True and astar['mass_kg'] == c['component_masses']['ablative_liner']
    assert 'warn.liquid.ablative_liner_not_in_mass' not in _uyari(y)


def test_dump_payi_yoksa_eski_dayanim_ve_nedeni(yanit):
    y, p = yanit('dump')
    T = p['checks']['joints']['head_end']['metal_temperature']
    assert T['status'] == 'not_evaluated' and 'dump_coolant_percent' in T['reason']
    assert T['yield_mpa'] == y['structural_analysis']['chamber_structure']['yield_strength_at_wall_temp']
    assert 'warn.liquid.flange_temperature_assumed' in _uyari(y)


def test_uyarilar_iki_dilde():
    metin = (Path(__file__).resolve().parents[1] / 'hrma/static/js/i18n_common.js').read_text('utf-8')
    for kod in ('head_flange_too_hot', 'nozzle_flange_too_hot', 'flange_temperature_assumed'):
        assert metin.count(f"'warn.liquid.{kod}':") == 2, kod


def test_yanit_json(yanit):
    blok = yanit('film')[0]['structural_analysis']['joint_metal_temperature']
    assert blok
    assert json.loads(json.dumps(blok, allow_nan=False)) == blok
