"""CV-H9b2 / B3 — enjektör plakasının eti gerçek delik deseninden (V310, A2).

Yayımlanan plaka çizilen plakadır: ``part_injector_plate`` hem parça kaydını
(H03, L01) hem yanıtın plaka bloğunu üretir. Ölçütler (P satırları):
``docs/scofield/raw/OH/V310/hibrit-plaka/OLCUT.md``. Beklenen değerler ürün
işlevinden değil burada yazılan bağımsız hesaptan gelir.
"""
from __future__ import annotations

import contextlib
import copy
import io
import math

import numpy as np
import pytest

from hrma.analysis import part_injector_plate as pp

ORNEK = dict(thrust=3000.0, burn_time=10.0, of_ratio=6.0,
             chamber_pressure=30.0, fuel_type='htpb', oxidizer_type='n2o',
             regression_a=6.399e-05, regression_n=0.554, initial_gox=250.0,
             chamber_material='steel_304', tank_temperature=293.15)
#: 1-20 kN: itki [N], süre [s], başlangıç akısı [kg/m2 s], O/F.
BES_HIBRIT = [(1000, 8, 150, 6.5), (3000, 10, 250, 6.5), (5000, 12, 350, 7.0),
              (10000, 10, 450, 6.5), (20000, 15, 350, 7.0)]


def _kos(donanim=None, **ek):
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    with contextlib.redirect_stdout(io.StringIO()):
        m = HybridRocketEngine(**dict(ORNEK, **ek))
        m.set_hardware_inputs(**(donanim or {}))
        return m.calculate()


def _uc(tip, **ek):
    from hrma.app import app
    from tests.support.form_defaults import form_yuku
    from tests.test_example_projects import HEADERS, load_example_doc
    g = form_yuku(tip, load_example_doc(tip)['inputs']['fields'])
    g.update(ek)
    yol = {'hybrid': '/calculate', 'liquid': '/calculate_liquid'}[tip]
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post(yol, json=g, headers=HEADERS)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_json()


@pytest.fixture(scope='module')
def hibrit():
    return _uc('hybrid')


@pytest.fixture(scope='module')
def beyanli():
    return _uc('hybrid', plate_thickness=3.0, plate_thickness_source='user')


# ---------------------------------------------------------------------------
# P7 — tapalı halka plaka: bağımsız sonlu fark çözümü
# ---------------------------------------------------------------------------
def _sonlu_fark_profil(beta, nu, tapali, kenar='clamped', n=4000):
    """``phi'' + phi'/r - phi/r² = Q``; ``phi' + nu phi/r = 0`` iç kenarda.
    Dış kenar: ankastre ``phi(1) = 0``, dönebilen ``phi' + nu phi = 0``
    (hayalet düğümle). Q: tapalıda ``r/2``, açık delikte ``(r² - b²)/(2r)``.
    ``(r/a, k(r))`` döner."""
    r = np.linspace(beta, 1.0, n + 1)
    h = r[1] - r[0]
    A = np.zeros((3, n + 1))
    b = r / 2.0 if tapali else (r ** 2 - beta ** 2) / (2.0 * r)
    b = b.copy()
    A[0, 2:] = 1 / h ** 2 + 1 / (2 * h * r[1:-1])
    A[1, 1:-1] = -2 / h ** 2 - 1 / r[1:-1] ** 2
    A[2, :-2] = 1 / h ** 2 - 1 / (2 * h * r[1:-1])
    # İç kenar: hayalet düğüm merkezî farkla yok edilir (ikinci mertebe).
    c = -2.0 * h * nu / beta           # phi[-1] = phi[1] - 2h phi'
    A[1, 0] = -2 / h ** 2 - 1 / beta ** 2 - c * (
        1 / h ** 2 - 1 / (2 * h * beta))
    A[0, 1] = 2 / h ** 2
    if kenar == 'clamped':
        A[1, -1], b[-1] = 1.0, 0.0
    else:
        A[2, -2] = 2 / h ** 2
        A[1, -1] = -2 / h ** 2 - 1 - 2 * h * nu * (1 / h ** 2 + 1 / (2 * h))
    from scipy.linalg import solve_banded
    phi = solve_banded((1, 1), A, b)
    dphi = np.gradient(phi, h, edge_order=2)
    M = np.maximum(np.abs(dphi + nu * phi / r), np.abs(phi / r + nu * dphi))
    return r, 6.0 * M


def _sonlu_fark_k(beta, nu, tapali, kenar='clamped'):
    return float(_sonlu_fark_profil(beta, nu, tapali, kenar)[1].max())


@pytest.mark.parametrize('kenar', ['clamped', 'simply_supported'])
@pytest.mark.parametrize('tapali', [True, False])
@pytest.mark.parametrize('beta', [0.1, 0.32, 0.6])
def test_p7_halka_plaka_katsayisi_sonlu_farkla_ayni(beta, tapali, kenar):
    k = pp.annular_plate_coefficient(beta, 0.29, plug=tapali, edge=kenar)
    assert k == pytest.approx(_sonlu_fark_k(beta, 0.29, tapali, kenar),
                              rel=1e-3)


def test_p7_delik_yokken_roark_ve_tapa_yuku_daha_agir():
    assert pp.annular_plate_coefficient(0.0, 0.3, plug=True) == 0.75
    for b in (0.1, 0.3, 0.5):
        assert pp.annular_plate_coefficient(b, 0.3, plug=True) > \
            pp.annular_plate_coefficient(b, 0.3)


# ---------------------------------------------------------------------------
# P1 — hibrit plaka gerçek desenden boyutlanır
# ---------------------------------------------------------------------------
def _kapanis(p):
    from hrma.engines.liquid_rocket_engine import STANDARD_WALL_THICKNESS_MM
    assert p['status'] == 'analyzed' and p['meets_target'] is True
    assert p['plate_thickness_source'] == pp.PLATE_SOURCE_SIZED
    assert p['plate_thickness_mm'] in STANDARD_WALL_THICKNESS_MM
    assert set(p['load_cases']) >= {'operating', 'startup_shutdown'}
    # Manifold basıncı yayımlandığı için koç denetimi de vardır (akma, SF 1).
    for c in list(p['load_cases'].values()) + [p['start_ram_case']]:
        assert c['safety_factor'] >= c['target_safety_factor'] * (1 - 1e-9), \
            c['load_definition']
    assert p['warnings'] == []


def test_p1_ornek_hibrit(hibrit):
    p = hibrit['motor']['injector_design']['plate_structural']
    _kapanis(p)
    # Bir alt standart levha yetmez: kalınlık gerçekten gereksinimden gelir.
    from hrma.engines.liquid_rocket_engine import STANDARD_WALL_THICKNESS_MM
    alt = max(t for t in STANDARD_WALL_THICKNESS_MM
              if t < p['plate_thickness_mm'])
    assert alt < p['required_thickness_mm'] <= p['plate_thickness_mm']


@pytest.mark.parametrize('F,t,G,of', BES_HIBRIT)
def test_p1_bes_temsili_hibrit(F, t, G, of):
    r = _kos(thrust=float(F), burn_time=float(t), initial_gox=float(G),
             of_ratio=of, regression_a=None, regression_n=None)
    p = r['injector_design']['plate_structural']
    _kapanis(p)
    # Ateşleyici ortada; orifisler tapanın başının dışında.
    h = p['igniter_hole']
    ic = min(q['ring_r_mm'] - q['d_mm'] / 2.0
             for q in p['hole_pattern']['rings'])
    assert ic > h['keep_out_diameter_mm'] / 2.0
    assert p['centre_opening_mm'] == h['diameter_mm'] > 0.0


def test_p1_gereken_et_bagimsiz_formulle(hibrit):
    """t = a sqrt(K q SF / sigma_y); kenarı dönebilen plaka (3.1.0). Bağ verimi
    eta en yakın iki delikten; yalnız deliklerin kuşağında böler."""
    p = hibrit['motor']['injector_design']['plate_structural']
    q = [h for h in p['hole_pattern']['rings']]
    nokta = [(h['ring_r_mm'] * math.cos(2 * math.pi * i / h['n'] + math.radians(
        h['phase_deg'])), h['ring_r_mm'] * math.sin(
        2 * math.pi * i / h['n'] + math.radians(h['phase_deg'])))
        for h in q for i in range(h['n'])]
    adim = min(math.dist(a, b) for i, a in enumerate(nokta)
               for b in nokta[:i])
    d = 1.5 * q[0]['d_mm']                 # havşa çapı
    eta = (adim - d) / adim
    assert p['ligament_efficiency'] == pytest.approx(eta, rel=1e-9)
    from hrma.data.materials_db import get_material
    kayit = get_material(p['material_key'])
    a = p['plate_diameter_mm'] / 2.0
    assert p['edge_condition'] == 'simply_supported'
    x, k = _sonlu_fark_profil(p['centre_opening_mm'] / p['plate_diameter_mm'],
                              kayit['poisson_ratio'], True, 'simply_supported')
    kusak = [h['ring_r_mm'] + yon * (0.75 * h['d_mm']
                                     + math.pi * h['ring_r_mm'] / h['n'])
             for h in q for yon in (-1, 1)]
    assert all(not h['incline_deg'] for h in q)
    k = float(np.where((x * a >= min(kusak)) & (x * a <= max(kusak)),
                       k / eta, k).max())
    c = p['load_cases']['startup_shutdown']
    assert c['delta_P_bar'] == pytest.approx(
        hibrit['motor']['chamber_pressure']
        + p['injector_pressure_drop_bar'], rel=1e-9)
    t = a * math.sqrt(k * c['delta_P_bar'] * 0.1 * c['target_safety_factor']
                      / (kayit['yield_strength'] / 1e6))
    assert c['required_thickness_mm'] == pytest.approx(t, rel=1e-3)


# ---------------------------------------------------------------------------
# P2, P3 — kullanıcı beyanı ve beyansız istek
# ---------------------------------------------------------------------------
def test_p2_beyan_edilen_kalinlik_dogrulanir_degistirilmez(beyanli):
    p = beyanli['motor']['injector_design']['plate_structural']
    assert p['plate_thickness_mm'] == 3.0
    assert p['plate_thickness_source'] == 'user' and not p['meets_target']
    assert p['safety_factor'] < 0.2 and p['required_thickness_mm'] > 10.0
    assert any('mm required, 3.00 mm given' in u for u in p['warnings'])
    assert any('mm required, 3.00 mm given' in u
               for u in beyanli['injector']['warnings'])


def test_p3_beyansiz_kalinlik_orifis_boyudur_ve_soylenir(hibrit):
    p = hibrit['motor']['injector_design']['plate_structural']
    assert p['request_plate_thickness_mm'] == 3.0
    assert "plate_thickness_source = 'user'" in \
        p['request_plate_thickness_basis']
    assert p['hole_pattern']['orifice_length_mm'] == pytest.approx(3.0)
    assert p['hole_pattern']['counterbored'] is True
    assert hibrit['injector']['orifice_length_mm'] == 3.0
    # Devre çözümü değişmedi: L/D hâlâ istekteki boydan.
    c = hibrit['motor']['injector_design_detail']['ox_circuit']
    assert c['l_over_d'] == pytest.approx(3.0 / c['orifice_d_mm'])


def test_p3_kalinlik_verilmeyince_orifis_dort_cap():
    r = _kos()
    p = r['injector_design']['plate_structural']
    d = p['hole_pattern']['rings'][0]['d_mm']
    assert p['hole_pattern']['orifice_length_mm'] == pytest.approx(4.0 * d)
    assert 'request_plate_thickness_mm' not in p


# ---------------------------------------------------------------------------
# P4 — tek kalınlık her yüzeyde (P5, sıvı: ``test_cv_h9.py``)
# ---------------------------------------------------------------------------
def _h03(y):
    r = pp.size_parts(y, 'hybrid')
    return next(p for p in r['parts'] if p['id'] == 'H03')


@pytest.mark.parametrize('ad', ['hibrit', 'beyanli'])
def test_p4_tek_kalinlik(ad, request):
    from hrma.export.cad_visualization import _injector_plate_design
    y = request.getfixturevalue(ad)
    t = y['motor']['injector_design']['plate_thickness_mm']
    assert y['injector']['plate_structural']['plate_thickness_mm'] == t
    assert y['injector']['plate_thickness'] == t
    cad = _injector_plate_design(dict(y['motor'],
                                      injector_results=y['injector']))
    assert cad['thickness_m'] * 1e3 == pytest.approx(t, abs=1e-9)
    assert cad['mass_kg'] == y['injector']['plate_structural'][
        'plate_mass_kg']
    k = _h03(y)
    assert k['dims']['thickness_mm']['value'] == pytest.approx(t, abs=1e-9)
    halka = y['motor']['injector_design']['plate_structural'][
        'hole_pattern']['rings']
    assert [(h['n'], h['ring_r_mm']) for h in k['geometry']['holes']] == [
        (h['n'], h['ring_r_mm']) for h in halka]


def test_p4_secilen_malzeme_motora_gecer():
    y = _uc('hybrid', injector_material='ss_316')
    p = y['motor']['injector_design']['plate_structural']
    assert p['material_key'] == 'ss_316'
    assert p['material_source'] == 'injector_material'
    assert y['injector']['plate_structural']['material_requested'] == 'ss_316'
    m = _h03(y)
    assert m['material']['key'] == 'ss_316'


def test_p4_ekrandaki_enjektor_baska_planlaysa_o_denetlenir():
    y = _uc('hybrid', pressure_drop=8.0, pressure_drop_source='user')
    p = y['injector']['plate_structural']
    assert p['injector_pressure_drop_bar'] == pytest.approx(8.0)
    assert p['n_holes'] == y['injector']['n_holes']
    assert p['hole_plan_agrees_with_circuit'] is False
    assert y['motor']['injector_design']['plate_thickness_mm'] == \
        p['plate_thickness_mm']


# ---------------------------------------------------------------------------
# P6, P8 — kütle, hacim, L*
# ---------------------------------------------------------------------------
def test_p6_hibrit_kutle_bagimsiz_hacimle(hibrit):
    from hrma.data.materials_db import get_material
    p = hibrit['motor']['injector_design']['plate_structural']
    t, R = p['plate_thickness_mm'], p['plate_diameter_mm'] / 2.0
    L = p['hole_pattern']['orifice_length_mm']
    V = math.pi * (R ** 2 - (p['centre_opening_mm'] / 2.0) ** 2) * t
    for h in p['hole_pattern']['rings']:
        r = h['d_mm'] / 2.0
        V -= h['n'] * math.pi * (r ** 2 * L + (1.5 * r) ** 2 * (t - L))
    rho = get_material(p['material_key'])['density']
    assert p['plate_mass_kg'] == pytest.approx(V * 1e-9 * rho, rel=1e-6)
    # 3.1.0 (B29): kütle dökümü çizilen plakayı tartar; plaka kasanın ağzındaki
    # yuvaya oturduğu için oda çapından geniştir. Aynı elle hesap, çizilen çapla.
    from hrma.export.assembly_full import size_full_motor
    cizilen = next(q for q in size_full_motor(hibrit['motor'], 'hybrid')[
        'parts'] if q['id'] == 'H03')['geometry']['profile_rz_mm']
    R_c = max(q[1] for q in cizilen)
    assert R < R_c < R + 5.0
    w = hibrit['motor']['structural_analysis']['weight_analysis']
    assert w['injector_weight'] == pytest.approx(
        (V + math.pi * (R_c ** 2 - R ** 2) * t) * 1e-9 * rho, rel=1e-6)


def test_p6_egik_orifisin_havsasi_eksene_paralel():
    """OCC kıyasının yakaladığı hata: havşa eğik sayılınca sıvı plakanın
    kütlesi binde 6 eksik çıkıyordu."""
    h = {'circuit': 'oxidizer', 'n': 10, 'd_mm': 2.0, 'incline_deg': 30.0}
    c = math.cos(math.radians(30.0))
    assert pp._hole_volume_mm3(h, 20.0, 6.0, 0.0) == pytest.approx(
        10 * math.pi * (6.0 / c + 2.25 * 14.0), rel=1e-12)
    # Yakıt havşası galeri katmanında (4 mm) biter.
    assert pp._hole_volume_mm3(dict(h, circuit='fuel'), 20.0, 6.0, 4.0) == \
        pytest.approx(10 * math.pi * (6.0 / c + 2.25 * 10.0), rel=1e-12)


def test_p8_kamara_boyundaki_plakanin_l_star_kaybi(hibrit):
    m = hibrit['motor']
    p = m['injector_design']['plate_structural']
    e = p['chamber_volume_effect']
    R = p['plate_diameter_mm'] / 2.0
    d_t = m['throat_diameter'] * 1e3
    V = p['plate_thickness_mm'] * math.pi * R ** 2
    assert e['occupied_volume_l'] == pytest.approx(V / 1e6, rel=1e-9)
    assert e['l_star_loss_m'] == pytest.approx(
        V / (math.pi / 4.0 * d_t ** 2) / 1e3, rel=1e-9)
    assert e['l_star_with_plate_m'] == pytest.approx(
        e['l_star_published_m'] - e['l_star_loss_m'], rel=1e-12)


# ---------------------------------------------------------------------------
# Fail-closed
# ---------------------------------------------------------------------------
def test_sigmayan_desende_sayi_yazilmaz(hibrit):
    y = pp.with_plan(hibrit['motor'], n_orifices=3000)
    p = pp.published_plate(y, 'hybrid')
    assert p['status'] == 'not_analyzed' and p['reason']
    assert 'plate_thickness_mm' not in p and 'safety_factor' not in p
    # Girdi değişmedi.
    assert hibrit['motor']['injector_design_detail']['ox_circuit'][
        'n_orifices'] != 3000


def test_gecersiz_hedef_sf_adiyla_reddedilir():
    from hrma.app import app
    from tests.support.form_defaults import form_yuku
    from tests.test_example_projects import HEADERS, load_example_doc
    g = form_yuku('hybrid', load_example_doc('hybrid')['inputs']['fields'])
    g.update(include_plots=False, injector_material='ss_316',
             safety_factor=-1)
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate', json=g, headers=HEADERS)
    assert r.status_code == 422


@pytest.mark.parametrize('tip', ['swirl', 'pintle', 'coaxial'])
def test_plani_cizilmeyen_tipte_motor_blogu_yok(tip):
    r = _kos(injector_type=tip)
    assert 'plate_structural' not in r['injector_design']
