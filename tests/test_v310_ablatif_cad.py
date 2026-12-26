"""V310/T23: ablatif sıvıda metal kabuk astarın dışındadır; düz kapak kendi sıcaklığındadır.

Bulgu (T6): CAD kabuğu gaz konturunda çiziyordu (metan 800 N: 19,79-21,79 mm), astar onun içine giriyordu
(19,79-28,01 mm); motorun dayanım hesabı kabuğu astarın dışında sayıyordu. Beklentiler elle: kesişim ve boşluk
kesitlerin örneklenmesinden, kütle Pappus-Guldin'den, kapak ASME UG-34 bağıntısından.
"""
import math

import pytest

from hrma.analysis.thermal_protection import ABLATIVE_MATERIALS
from hrma.data.materials_db import get_material

A = dict(cooling_type='ablative', injector_type='unlike_impinging', engine_cycle='pressure_fed', combustion_efficiency=97,
         contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5, nozzle_type='bell_80')
S = dict(motor_name='T', fuel_type='rp1', oxidizer_type='lox', thrust=10000, chamber_pressure=50, mixture_ratio=2.3,
         nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60, feed_pressure=75, combustion_efficiency=97,
         contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5, injector_type='impinging',
         engine_cycle='pressure_fed', cooling_type='regenerative', chamber_material='cucrzr')
MOTOR = {
    'metan_800N': dict(A, fuel_type='methane', oxidizer_type='lox', thrust=800, chamber_pressure=20, mixture_ratio=2.8,
                       nozzle_expansion_ratio=4, max_burn_duration=10, feed_pressure=32, chamber_material='inconel_625'),
    'metan_2k5': dict(A, fuel_type='methane', oxidizer_type='lox', thrust=2500, chamber_pressure=35, mixture_ratio=2.8,
                      nozzle_expansion_ratio=6, max_burn_duration=20, feed_pressure=52, chamber_material='steel_304'),
    'rp1_1k5': dict(A, fuel_type='rp1', oxidizer_type='lox', thrust=1500, chamber_pressure=25, mixture_ratio=2.0,
                    nozzle_expansion_ratio=5, max_burn_duration=15, feed_pressure=38, chamber_material='steel_304'),
    'rp1_10k': dict(A, fuel_type='rp1', oxidizer_type='lox', thrust=10000, chamber_pressure=50, mixture_ratio=2.3,
                    nozzle_expansion_ratio=8, max_burn_duration=30, feed_pressure=75, chamber_material='steel_304',
                    injector_type='impinging'),
    'rejen': S, 'rejen_kademeli': dict(S, engine_cycle='staged_combustion', chamber_pressure=100),
    'film_200k': dict(S, cooling_type='film_cooling', film_cooling_percent=8, engine_cycle='gas_generator',
                      thrust=200000, chamber_pressure=100)}
ABLATIF = ('metan_800N', 'metan_2k5', 'rp1_1k5', 'rp1_10k')


@pytest.fixture(scope='module')
def motor():
    from hrma.app import app
    from hrma.export.assembly_full import size_full_motor
    from hrma.export.motor_assembly import build_plan
    c, depo = app.test_client(), {}

    def al(ad):
        if ad not in depo:
            y = c.post('/calculate_liquid', json=MOTOR[ad]).get_json()
            depo[ad] = (y, build_plan(y, 'liquid'), size_full_motor(y, 'liquid'))
        return depo[ad]
    return al


def _kesit(plan):
    return {p['id']: p['geometry']['profile_rz_mm'] for p in plan['parts']
            if p['geometry'].get('profile_rz_mm') and p['id'][:3] in ('L01', 'L05', 'L09', 'L10', 'L12', 'L16')
            and p['geometry']['kind'] in ('revolve', 'revolve_curve') and not p['id'].endswith('weld')}


def _aralik(poly, x):
    """``x`` düzleminde kesitin doldurduğu yarıçap aralıkları (düşey ışın)."""
    r = sorted(a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]) for a, b in zip(poly, poly[1:] + poly[:1])
               if (a[0] <= x < b[0]) or (b[0] <= x < a[0]))
    return list(zip(r[::2], r[1::2]))


def _istasyonlar(kesit, n=1200):
    uc = sorted({x for p in kesit.values() for x, _r in p})
    a, b = uc[0], uc[-1]
    return [a + (b - a) * (i + 0.5) / n for i in range(n)] + [0.5 * (p + q) for p, q in zip(uc, uc[1:]) if q - p > 1e-6]


def _pappus(poly):
    return 2 * math.pi * abs(sum((a[1] + b[1]) * (a[0] * b[1] - b[0] * a[1]) / 6
                                 for a, b in zip(poly, poly[1:] + poly[:1]))) * 1e-9


@pytest.mark.parametrize('ad', ABLATIF)
def test_hicbir_iki_kati_ic_ice_degil(motor, ad):
    for plan in motor(ad)[1:]:
        kesit = _kesit(plan)
        assert {'L05', 'L10', 'L09-1', 'L09-2', 'L09-3', 'L09-4'} <= set(kesit)
        for x in _istasyonlar(kesit):
            dolu = sorted((r0, r1, k) for k, p in kesit.items() for r0, r1 in _aralik(p, x))
            for (_a, b, i), (c, _d, j) in zip(dolu, dolu[1:]):
                assert c >= b - 1e-3, (ad, x, i, j, b - c)


@pytest.mark.parametrize('ad', ABLATIF)
def test_astar_ile_kabuk_arasinda_bosluk_yok(motor, ad):
    y, zarf, tam = motor(ad)
    for plan in (zarf, tam):
        kesit = _kesit(plan)
        L, astar = kesit['L05'], [p for k, p in kesit.items() if k.startswith('L09')]
        for x in _istasyonlar({'a': kesit['L09-1'], 'b': kesit['L10']}):
            dis = [r[-1][1] for r in (_aralik(p, x) for p in astar) if r]
            ic = [r[0][0] for r in (_aralik(p, x) for p in (L, kesit['L10'])) if r]
            if dis and ic:
                assert max(dis) == pytest.approx(min(ic), abs=1e-3), (ad, x)


@pytest.mark.parametrize('ad', ABLATIF)
def test_kabugun_tek_olcu_kaynagi_motor(motor, ad):
    y, zarf, tam = motor(ad)
    cs = y['structural_analysis']['chamber_structure']
    assert cs['shell_bore_diameter_mm'] > cs['chamber_diameter'] + 10
    for plan in (zarf, tam):
        orta = 0.5 * y['chamber_length']
        (r0, r1), = _aralik(_kesit(plan)['L05'], orta)
        assert 2 * r0 == pytest.approx(cs['shell_bore_diameter_mm'], abs=1e-6)
        assert r1 - r0 == pytest.approx(cs['wall_thickness'], abs=1e-6)
    assert _kesit(zarf)['L10'] == _kesit(tam)['L10']


@pytest.mark.parametrize('ad', ABLATIF)
def test_yayimlanan_kutle_cizilen_parcalardan(motor, ad):
    y, _z, tam = motor(ad)
    kg = {}
    for p in tam['parts']:
        kalem = {'L05': 'combustion_chamber', 'L10': 'nozzle_assembly'}.get(p['id']) or (
            'ablative_liner' if p['id'].startswith('L09') else None)
        if kalem:
            m = p['material']
            rho = ABLATIVE_MATERIALS.get(m.get('liner_key'), {}).get('density_kg_m3') or get_material(m['key'])['density']
            hacim = _pappus(p['geometry']['profile_rz_mm'])
            for d in p['geometry'].get('holes') or ():      # yakıt geçitleri: tam silindir (dirsekler iki kez, alt sınır)
                r0, r1 = _aralik(p['geometry']['profile_rz_mm'], d['x_mm'] + 1e-6)[0]
                kg['delik'] = kg.get('delik', 0) + rho * d['n'] * math.pi / 4 * d['d_mm'] ** 2 * 1e-9 * (
                    d.get('depth') or r1 - r0)
            kg[kalem] = kg.get(kalem, 0) + hacim * rho
    cm = y['component_sizing']['component_masses']
    for kalem in ('nozzle_assembly', 'ablative_liner'):
        assert cm[kalem] == pytest.approx(kg[kalem], rel=5e-3), kalem
    assert 0.995 * (kg['combustion_chamber'] - kg.get('delik', 0)) <= cm['combustion_chamber'] \
        <= kg['combustion_chamber'] * (1 + 1e-9)
    # Eski sayı gaz çapındaki boruydu; kabuk ondan ağırdır.
    cs = y['structural_analysis']['chamber_structure']
    r, t = cs['chamber_diameter'] / 2, cs['wall_thickness']
    eski = math.pi * ((r + t) ** 2 - r ** 2) * y['chamber_length'] * 1e-9 * get_material(cs['material_key'])['density']
    assert cm['combustion_chamber'] > 1.3 * eski
    assert cm['total_dry_mass'] == pytest.approx(sum(v for k, v in cm.items() if k != 'total_dry_mass' and v), rel=1e-9)
    assert y['component_sizing']['ablative_liner_drawn']['in_total_dry_mass'] is True


@pytest.mark.parametrize('ad', ABLATIF)
def test_astarin_eti_her_noktada_istenen_kadar(motor, ad):
    for p in motor(ad)[2]['parts']:
        if not p['id'].startswith('L09'):
            continue
        t, poly = p['dims']['thickness_mm']['value'], p['geometry']['profile_rz_mm']
        x0, x1 = min(q[0] for q in poly), max(q[0] for q in poly)
        n = 60
        dis = [(x, _aralik(poly, x)[-1][1]) for x in (x0 + (x1 - x0) * (i + .5) / (6 * n) for i in range(6 * n))]
        for i in range(n):
            x = x0 + (x1 - x0) * (i + .5) / n
            r = _aralik(poly, x)[0][0]
            assert min(math.hypot(x - a, r - b) for a, b in dis) >= t * (1 - 2e-3) - 0.02, (p['id'], x)


def test_indirilen_dosyalarin_govdesi_ayni_kabugu_cizer(motor):
    from hrma.export.step_export import build_export_plan
    y, zarf, _t = motor('metan_800N')
    # Ekranın gönderdiği gövde (govde.js): geometri bloğu + soğutma.
    govde = dict(y['motor_geometry'], motor_name='T', cooling_system=y['cooling_system'])
    assert _kesit(build_export_plan(govde, 'liquid')[0]) == _kesit(zarf)


def test_dxf_kabugu_astarin_disinda(motor, tmp_path):
    ezdxf = pytest.importorskip('ezdxf')
    from hrma.export.drawing_generator import generate_dxf
    y, _z, tam = motor('metan_800N')
    doc = ezdxf.readfile(generate_dxf(y, str(tmp_path / 'a.dxf')))
    r = {}
    for e in doc.modelspace().query('LWPOLYLINE'):
        q = [p[1] for p in e.get_points()]
        if min(q) > 0:
            r.setdefault(e.dxf.layer, []).append((min(q), max(q)))
    bore = y['structural_analysis']['chamber_structure']['shell_bore_diameter_mm'] / 2
    assert min(r['OUTLINE'])[0] == pytest.approx(bore, abs=1e-6)
    assert len(r['ABLATIVE_LINER']) == 4 and len(r['NOZZLE_WALL']) == 1


def test_astar_kesimlerinin_ekran_adi_iki_dilde():
    from pathlib import Path
    metin = (Path(__file__).resolve().parents[1] / 'hrma/static/ui/i18n/i18n_ui.js').read_text('utf-8')
    for ad in ('chamber', 'convergent', 'throat', 'divergent'):
        assert metin.count(f"'ui.mt.p.ablative_liner_{ad}':") == 2, ad


def _ug34(j, sy):
    """UG-34 (2): t = d·sqrt(C·p/S + 1,9·W·h_G/(S·d³)), C = 0,30, S = akma / 2,5."""
    d, S_, p = j['seal_diameter_mm'], sy / 2.5, j['design_pressure_bar'] / 10
    h_g = 0.5 * (j['bolt_circle_diameter_mm'] - d)
    return d * math.sqrt(0.3 * p / S_ + 1.9 * j['bolt_load_with_prying_n'] * h_g / (S_ * d ** 3))


def test_rejeneratif_kapak_ceketten_donen_yakitin_sicakliginda(motor):
    y, _z, tam = motor('rejen')
    j, kapak = tam['checks']['joints']['head_end'], tam['checks']['closure_temperature']
    L16 = next(p for p in tam['parts'] if p['id'] == 'L16')
    T = y['cooling_system']['coolant_exit_temperature']
    assert kapak['temperature_k'] == T > 300 and L16['material']['key'] == 'inconel_718'
    # Special Metals 718 bülteni: 20 °C 1100 MPa; 300 °C x0,93.
    sy = 1100 * (1 - 0.07 * (T - 273.15 - 20) / 280)
    assert kapak['yield_mpa'] == pytest.approx(sy, rel=1e-6)
    t = L16['dims']['thickness_mm']['value']
    assert _ug34(j, sy) - 1e-6 <= t <= _ug34(j, sy) + 1.0
    assert t < 0.4 * _ug34(j, 118.7)                                          # sıcak cidar akmasıyla (118,7 MPa) değil
    # D10: kapağın arkası manifolddur; 4 x besleme / 2,5 = 12 MPa oda basıncını (5) ve dolu manifoldu (6,1) aşar.
    assert j['design_pressure_bar'] == pytest.approx(max(50.0, 61.0, 4 * 75 / 2.5))


def test_flans_boyutlanamayinca_kapak_kendi_sicakliginda(motor):
    y, _z, tam = motor('film_200k')
    j = tam['checks']['joints']['head_end']
    assert j['ok'] is False
    L16 = next(p for p in tam['parts'] if p['id'] == 'L16')
    t, d = L16['dims']['thickness_mm']['value'], j['closure']['unsupported_diameter_mm']
    assert d == pytest.approx(y['chamber_diameter'], rel=1e-9)
    # Cıvata yükü yok: t = d·sqrt(0,30·p/S), S = kendi akması / 2,5. p: oda 10 MPa ile plakanın gördüğü
    # manifold yüklerinin (hedefine indirgenmiş) büyüğü (D10).
    yuk = next(p for p in tam['parts'] if p['id'] == 'L01')['safety']['load_cases']
    p_kapak = max([10.0] + [q['load_bar'] * q['target'] / 25.0 for q in yuk.values()])
    assert p_kapak > 10.0
    gerek = d * math.sqrt(0.3 * p_kapak / (j['closure']['yield_mpa'] / 2.5))
    assert j['closure']['safety_factor'] == pytest.approx(2.5 * (t / gerek) ** 2, rel=1e-9)
    assert t >= gerek and t < 0.5 * 110.5
    # Sıcak cidarın dayanımı 600 °C'de 310 x 0,2 MPa (CuCrZr eğrisi); T28: yapı bölümü kapağınkini yazar.
    assert j['closure']['yield_mpa'] > 4 * 310 * 0.2
    assert y['structural_analysis']['end_cap_analysis']['yield_strength_used_MPa'] == pytest.approx(j['closure']['yield_mpa'])


def test_basi_sicak_gazli_cevrimde_eski_dayanim_ve_nedeni(motor):
    _y, _z, tam = motor('rejen_kademeli')
    k = tam['checks']['closure_temperature']
    assert k['status'] == 'not_evaluated' and 'hot gas' in k['reason']


def test_sicakligi_bilinmeyen_kapak_degismez(motor):
    import copy

    from hrma.analysis.part_flange_joint import closure_at_own_temperature
    from hrma.analysis.part_retention import design_basis
    y, _z, tam = motor('rejen')
    y = copy.deepcopy(y)
    del y['cooling_system']['coolant_exit_temperature']
    b = design_basis(y, 'liquid', {'parts': tam['parts']})
    yeni, kayit = closure_at_own_temperature(b, y)
    assert yeni is b and kayit['status'] == 'not_evaluated' and 'coolant_exit_temperature' in kayit['reason']
