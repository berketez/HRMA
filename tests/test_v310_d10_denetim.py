"""3.1.0 bağımsız denetiminin (D10) kapattığı kusurlar; beklentiler elle."""
import contextlib
import functools
import io
import json
import math
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
S = dict(motor_name='D10', fuel_type='rp1', oxidizer_type='lox', thrust=10000, chamber_pressure=50, mixture_ratio=2.3,
         nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60, feed_pressure=75, combustion_efficiency=97,
         contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5, injector_type='impinging',
         cooling_type='regenerative', chamber_material='cucrzr')
MOTOR = {'h2': dict(S, fuel_type='lh2', mixture_ratio=5.5, engine_cycle='expander', thrust=60000),
         'kademeli': dict(S, engine_cycle='staged_combustion', thrust=200000, chamber_pressure=100)}


@functools.lru_cache(maxsize=None)
def _yanit(ad):
    from hrma.app import app
    govde = MOTOR.get(ad) or json.loads((KOK / 'hrma/olcum/govdeler.json').read_text('utf-8'))[ad]
    c = app.test_client()
    with contextlib.redirect_stdout(io.StringIO()):
        r = (c.post('/calculate', json=govde) if ad == 'hybrid' else
             c.post('/calculate_solid', json=govde) if ad == 'solid' else c.post('/calculate_liquid', json=govde))
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_data(as_text=True)


def _plan(ad):
    from hrma.export.assembly_full import size_full_motor
    y = json.loads(_yanit(ad))
    if ad == 'hybrid':
        return y, size_full_motor(y['motor'], 'hybrid', injector=y['injector'])
    return y, size_full_motor(y, 'liquid')


def test_hibrit_plaka_ince_cidarda_flans_halkasinin_yuvasinda():
    """Örnek hibrit: yuva 2,5 mm ister, boru cidarı 2,16 mm. Plakayı öne tutan parça yoktu."""
    _y, p = _plan('hybrid')
    q = {x['id']: x for x in p['parts']}
    d, boru, halka = p['checks']['H03_retention'], q['H01']['bbox_mm'], q['H01-fwd']['bbox_mm']
    r_ic, r_dis = boru['r_mm']
    assert r_dis - r_ic < 2.5 and d['ok'] is True and d['seat'] == 'flange_ring'
    w = q['H03']['bbox_mm']['r_mm'][1] - r_ic
    assert w == pytest.approx(d['rim_width_mm']) and w - (r_dis - r_ic) >= 1.0 - 1e-9          # halkada gerçek omuz
    t = q['H03']['bbox_mm']['x_mm'][1]
    kesim = {c['parent']: c['profile_rz_mm'] for c in q['H03']['cuts'] if c['parent'] in ('H01', 'H01-fwd')}
    assert kesim['H01'] == [[0.0, r_ic], [t, r_ic], [t, r_dis], [0.0, r_dis]]                  # boru plakanın arkasına kısalır
    assert kesim['H01-fwd'] == [[0.0, r_dis], [t, r_dis], [t, pytest.approx(r_ic + w)], [0.0, pytest.approx(r_ic + w)]]
    assert halka['x_mm'][1] >= t + w and halka['r_mm'][1] > r_ic + w
    # Ezilme: F = p pi R², alan 2 pi R w (plakanın gördüğü en ağır yük, kendi hedefiyle).
    yuk = p['checks']['H03_strength']['load_cases'][d['load_case']]
    gerilme = yuk['load_bar'] / 10 * math.pi * r_ic ** 2 / (2 * math.pi * r_ic * w)
    assert d['bearing_stress_MPa'] == pytest.approx(gerilme, rel=1e-9)
    assert d['bearing_safety_factor'] >= yuk['target']


def test_hibrit_montajinda_tutulmayan_parca_yok():
    pytest.importorskip('build123d')
    from hrma.export.assembly_full import build_full_assembly
    y = json.loads(_yanit('hybrid'))
    a = build_full_assembly(y['motor'], 'hybrid', y['injector'])

    def ara(o):
        if isinstance(o, dict):
            if 'unheld' in o:
                yield o
            for v in o.values():
                yield from ara(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                yield from ara(v)
    tut = next(ara(a if isinstance(a, (dict, list, tuple)) else vars(a)))
    assert tut['ok'] is True and tut['unheld'] == []


def test_katinin_eng_dosyasi_bos_kutleyi_tasir():
    y = json.loads(_yanit('solid'))
    m = y['design_summary']['masses']
    satir = next(s for s in y['openrocket']['eng_file'].splitlines() if s and not s.startswith(';')).split()
    yakit, dolu = float(satir[4]), float(satir[5])
    assert dolu - yakit == pytest.approx(m['dry_mass_kg'], abs=2e-3) and m['dry_mass_kg'] > 1.0
    assert 'could NOT be' not in y['openrocket']['eng_file']


@pytest.mark.parametrize('ad, cozuldu', [('h2', True), ('kademeli', False)])
def test_yapi_blogu_cizilen_kapagi_anlatir(ad, cozuldu):
    """Genleşmelide baş tarafa ceketten dönen yakıt girer; kademelide sıcak gaz (sıcaklığı çözülmez)."""
    y, p = _plan(ad)
    blok, T = y['structural_analysis']['end_cap_analysis'], p['checks']['closure_temperature']
    kapak = next(x for x in p['parts'] if x['id'] in ('L02', 'L16'))
    assert blok['material_key'] == kapak['material']['key'] == 'inconel_718'
    assert (T['status'] == 'solved') is cozuldu
    if cozuldu:
        assert T['temperature_k'] == pytest.approx(max(y['cooling_system']['coolant_exit_temperature'], 300.0))
        assert p['checks']['joints']['head_end']['bolt_temperature_k'] == T['temperature_k']
        assert 'hot gas' not in json.dumps(T) + str(blok['closure_temperature_basis'])
    else:
        assert 'hot gas' in T['reason']


def test_ceketli_motorda_film_ceket_cikisindan_baslar():
    """Film delikleri plakanın galerisinden beslenir. Dıştan sabit nokta: film girişi bir önceki koşunun
    ceket çıkışına eşitlenerek yinelenir; ürünün tek marşı aynı yere iner."""
    from hrma.analysis.regen_cooling import station_march_from_inputs
    from hrma.app import app
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate_liquid', json=dict(
            S, cooling_type='regenerative', engine_cycle='pressure_fed', film_cooling_percent=8))
    g = r.get_json()['thermal_protection']['station_march']['march_inputs']
    assert g['motor_data']['film_coolant']['after_jacket'] is True
    urun = station_march_from_inputs(g)
    cikis = max(urun['T_coolant_K'])
    assert urun['film']['film_inlet_temperature_K'] == pytest.approx(cikis, abs=1e-3) and cikis > 380.0
    d = json.loads(json.dumps(g))
    del d['motor_data']['film_coolant']['after_jacket']
    soguk = station_march_from_inputs(d)
    for _ in range(6):
        d['motor_data']['film_coolant']['inlet_temperature_k'] = max(station_march_from_inputs(d)['T_coolant_K'])
    dis = station_march_from_inputs(d)
    assert max(dis['T_coolant_K']) == pytest.approx(cikis, abs=1e-3)
    assert dis['T_wall_hot_K'] == pytest.approx(urun['T_wall_hot_K'], abs=1e-3)
    # Soğuk giriş varsayımı cidarı olduğundan soğuk gösteriyordu.
    assert max(urun['T_wall_hot_K']) > max(soguk['T_wall_hot_K'])


def _enjektorlu(tip):
    from hrma.app import app
    g = json.loads((KOK / 'hrma/olcum/govdeler.json').read_text('utf-8'))['hybrid']
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate', json=dict(g, injector_type=tip, injector_material='steel_304'))
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_json()


def test_pintle_plakasi_ekranda_ve_cizimde_ayni():
    """Ekran kelepçeli kenarla 10,1 mm, montaj 25 mm diyordu. Beklenen: Roark Tablo 11.2 durum 2a (dış kenar
    dönebilir, iç kenar serbest, halkada düzgün yük); gerilme deliğin kenarında."""
    from hrma.data.materials_db import get_material
    from hrma.export.assembly_full import size_full_motor
    y = _enjektorlu('pintle')
    b = y['injector']['plate_structural']
    x = {p['id']: p for p in size_full_motor(y['motor'], 'hybrid', injector=y['injector'])['parts']}['H03']['bbox_mm']
    assert x['x_mm'][1] - x['x_mm'][0] == pytest.approx(b['plate_thickness_mm'], abs=1e-9)
    assert 2 * x['r_mm'][0] == pytest.approx(b['hole_diameter_mm'], abs=1e-9)
    nu = get_material('steel_304')['poisson_ratio']
    a, r = b['plate_diameter_mm'] / 2, b['hole_diameter_mm'] / 2
    m = (a ** 4 * (3 + nu) + r ** 4 * (1 - nu) - 4 * a * a * r * r
         - 4 * (1 + nu) * a * a * r * r * math.log(a / r)) / (8 * (a * a - r * r))
    for c in list(b['load_cases'].values()) + [b['start_ram_case']]:
        t = math.sqrt(6 * m * c['delta_P_bar'] / 10 * c['target_safety_factor'] / c['yield_strength_MPa'])
        assert c['required_thickness_mm'] == pytest.approx(t, abs=2e-3) and b['plate_thickness_mm'] >= t


def test_girdapli_plakanin_denetimi_donebilen_kenarla():
    """Deliği çizilemeyen tipte de kenar kelepçeli sayılmaz: 10a / 10b = (3 (3 + nu)/8) / 0,75."""
    from hrma.data.materials_db import get_material
    b = _enjektorlu('swirl')['injector']['plate_structural']
    assert 'case 10a' in b['model']
    nu, a = get_material('steel_304')['poisson_ratio'], b['plate_diameter_mm'] / 2
    for c in b['load_cases'].values():
        t = math.sqrt(3 * (3 + nu) / 8 * c['delta_P_bar'] / 10 * a * a * b['required_safety_factor']
                      / (b['yield_strength_MPa'] * b['ligament_efficiency']))
        assert c['required_thickness_mm'] == pytest.approx(t, rel=2e-3)
