# -*- coding: utf-8 -*-
"""3.1.0 (N5) — motorun yanal yük altında dayanımı (motor_lateral_strength).

Beklenen değerler kapalı formdan, elle örnekten ya da bu dosyadaki bağımsız
çözümden gelir; motorun kendi emniyetiyle eşitlik ise motorun yanıtındaki
alandan okunur. Ürünün bugünkü yanal yük çıktısı kilitlenmez.
"""

import json
import math
from pathlib import Path

import numpy as np
import pytest

from hrma.analysis import flight_vehicle as fv
from hrma.analysis import motor_lateral_strength as mls
from hrma.constants import G_0

KOK = Path(__file__).resolve().parents[1]
ORNEK = {'hybrid': 'Example Hybrid N2O-HTPB 3kN',
         'solid': 'Example Solid KNDX BATES 75mm',
         'liquid': 'Example Liquid LOX-RP1 25kN'}
GOVDE_BOYU = 3.5


# --- 1. Silindirik cidar ------------------------------------------------------

def _alan(a, b, p, N, M, n_phi=720):
    """Aynı kesit, bağımsız yazım; yarıçapta Gauss noktaları."""
    x, w = np.polynomial.legendre.leggauss(8)
    phi = (np.arange(n_phi) + 0.5) * 2.0 * math.pi / n_phi
    R, P = np.meshgrid(0.5 * (b - a) * x + 0.5 * (a + b), phi, indexing='ij')
    dA = R * (0.5 * (b - a) * w)[:, None] * 2.0 * math.pi / n_phi
    kesit = math.pi * (b ** 2 - a ** 2)
    s_x = (N + p * math.pi * a * a) / kesit \
        + M * R * np.cos(P) / (math.pi / 4 * (b ** 4 - a ** 4))
    return R, P, dA, s_x


def test_kesit_dengesi_ve_en_buyuk_gerilme():
    a, b, p, N, M, V = 0.04, 0.046, 6e6, -9e3, 2.4e3, 7e3
    R, P, dA, s_x = _alan(a, b, p, N, M)
    assert (s_x * dA).sum() == pytest.approx(N + p * math.pi * a * a, rel=1e-9)
    assert (s_x * R * np.cos(P) * dA).sum() == pytest.approx(M, rel=1e-9)
    # Kodun gerilme bileşenleri aynı alanın uç lifidir.
    q = mls.wall_stress(a, b, p, N, M, 0.0)
    assert q['axial'][0] + q['bending'][0] == pytest.approx(
        (N + p * math.pi * a * a) / math.pi / (b * b - a * a)
        + M * b / (math.pi / 4 * (b ** 4 - a ** 4)), rel=1e-12)
    # Kesme: tarafsız eksendeki VQ/(I·2t); Q = 2(b³ − a³)/3.
    A, I, k = mls.tube_section(a, b)
    assert k * V / A == pytest.approx(
        V * 2.0 / 3.0 * (b ** 3 - a ** 3) / (I * 2.0 * (b - a)), rel=1e-12)
    en = 0.0
    B = p * a * a * b * b / (b * b - a * a)
    for r in (a, b):
        phi = np.linspace(0.0, math.pi, 7201)
        t, s = p * a * a / (b * b - a * a) + np.array([1, -1]) * B / r ** 2
        x = (N + p * math.pi * a * a) / A + M * r * np.cos(phi) / I
        tau = k * V / A * np.sin(phi)
        en = max(en, np.sqrt(x ** 2 + t ** 2 + s ** 2 - x * t - t * s - s * x
                             + 3 * tau ** 2).max())
    q = mls.wall_stress(a, b, p, N, M, V)
    assert q['von_mises'][0] == pytest.approx(en, rel=1e-4)
    assert q['bending'][0] == pytest.approx(M * b / I, rel=1e-12)


def test_ince_boru_elle():
    """r = 100 mm, t = 0,5 mm, p = 1 MPa, N = −20 kN, M = 1 kN·m: σ_θ = 200,
    σ_x = 100 − 63,66 ± 63,66 MPa; en büyük von Mises σ_x = −27,3'te."""
    r, t = 0.1, 0.0005
    q = mls.wall_stress(r, r + t, 1e6, -20e3, 1e3, 0.0)
    s_t = 200.0
    s_n, s_b = 100.0 - 20e3 / (2 * math.pi * r * t) / 1e6, \
        1e3 / (math.pi * r * r * t) / 1e6
    vm = max(math.sqrt(s_t ** 2 - s_t * s + s ** 2)
             for s in (s_n + s_b, s_n - s_b))
    assert q['von_mises'][0] / 1e6 == pytest.approx(vm, rel=0.01)


def test_burkulma_sp8007():
    """r/t = 400: φ = 1,25; γ_basma = 0,35713, γ_eğilme = 0,47842 (elle)."""
    e, nu, t = 70e9, 0.3, 0.001
    r = 0.4
    a, b = r - t / 2, r + t / 2
    s_cl = e / math.sqrt(3 * (1 - nu ** 2)) / 400.0
    q = mls.buckling_state(a, b, e, nu, 1e9, 0.0, 0.0)
    assert q['shell_axial'] / s_cl == pytest.approx(0.357135, abs=1e-5)
    assert q['shell_axial'] / s_cl == pytest.approx(
        1 - 0.901 * (1 - math.exp(-math.sqrt(400) / 16)), rel=1e-12)
    # Uzun borunun ovalleşmesi (denk. 16) 0,478·σ_kl'den küçüktür.
    assert q['shell_bending'] == pytest.approx(min(
        0.478432 * s_cl, 0.987 * e / (400 * math.pi * math.sqrt(1 - nu ** 2))),
        rel=1e-5)
    # Denk. 41: iki yarım yük toplamda sınırdadır.
    A, I, _k = mls.tube_section(a, b)
    q = mls.buckling_state(a, b, e, nu, 1e9, 0.5 * q['shell_axial'] * A,
                           0.5 * q['shell_bending'] * I / b)
    assert q['safety_factor'][0] == pytest.approx(1.0, rel=1e-12)


def test_burkulma_programin_kendi_basma_hesabiyla_ayni():
    from hrma.analysis.structural_analysis import StructuralAnalyzer
    e, nu, sy, a, t, boy = 2e11, 0.29, 4e8, 0.075, 0.0006, 1.2
    k = StructuralAnalyzer()._check_buckling(
        0.0, a + t / 2, t, boy, {'elastic_modulus': e, 'poisson_ratio': nu,
                                 'yield_strength': sy}, 5e4)
    q = mls.buckling_state(a, a + t, e, nu, sy, 5e4, 0.0, boy)
    assert q['shell_axial'] / 1e6 == pytest.approx(
        k['critical_axial_buckling_stress_MPa'], rel=1e-9)
    # i² = I/A tam, orada ince halkanın r²/2'si: fark (t/2r)² düzeyindedir.
    assert q['column'] / 1e6 == pytest.approx(
        k['column_critical_stress_MPa'], rel=1e-4)


def test_cevresel_gerilmenin_yonettigi_cidarda_ek_gerilme_siniri():
    """|2σ_x − σ_θ − σ_r|/s₀ ≤ 1,31: σ_x/σ_θ 0…1, p ≤ 0,2·|σ_θ|, iki işaret."""
    beta, p = np.meshgrid(np.linspace(0, 1, 201), np.linspace(0, 0.2, 81))
    for t in (1.0, -1.0):
        x, r = beta * t, -p
        s0 = np.sqrt(0.5 * ((t - x) ** 2 + (x - r) ** 2 + (r - t) ** 2))
        assert (np.abs(2 * x - t - r) / s0).max() \
            <= mls.HOOP_DOMINATED_COUPLING


# --- 2. Cıvata ----------------------------------------------------------------

@pytest.mark.parametrize('n', (3, 8, 20))
def test_civata_dairesi_momenti_geri_verir(n):
    M, D = 840.0, 0.17
    en = mls.bolt_circle_tension(M, n, D)
    aci = 2 * math.pi * np.arange(n) / n
    assert (en * np.cos(aci) * D / 2 * np.cos(aci)).sum() == pytest.approx(
        M, rel=1e-12)


def test_civata_elle_ornek():
    """M10 8.8: A_t 58 mm², S_p 600, S_u 830 MPa. Ön yük 0,75·34,8 = 26,1 kN
    ± %25; C = 0,2; dış yük 10 kN → ayrılma 19,575/8 = 2,4469, kanıt
    34,8/34,625 = 1,00505, kopma 4,814. 60 kN'da birleşim açılır: cıvatanın
    yükü 60 kN'dur (0,2·60 + 32,6 değil)."""
    kanit, kopma = 58 * 600.0, 58 * 830.0
    q = mls._loaded_bolt(kanit, kopma, 1e6, 0.2, 0.75 * 26100, 1.25 * 26100,
                         10e3)
    assert q['separation_at_min_preload'] == pytest.approx(2.44688, rel=1e-5)
    assert q['proof_at_max_preload'] == pytest.approx(1.005054, rel=1e-5)
    assert q['ultimate'] == pytest.approx(4.814, rel=1e-6)
    q = mls._loaded_bolt(kanit, kopma, 1e6, 0.2, 0.75 * 26100, 1.25 * 26100,
                         60e3)
    assert q['proof_at_max_preload'] == pytest.approx(34.8 / 60.0, rel=1e-12)


def test_civata_programin_kendi_cozumuyle_ayni():
    """Ön yük kanıtla sınırlıyken ``evaluate_bolts`` aynı sayıları verir."""
    from hrma.analysis import part_flange_joint as pf
    uye = [('ss_304', 215.0, 0.0)]
    a = pf.evaluate_bolts('M10', '8.8', 20, 51.0, 20 * 2000.0, uye, 2.5)
    assert a['preload_limited_by'] == 'proof'
    b = pf.evaluate_bolts('M10', '8.8', 20, 51.0, 20 * 3500.0, uye, 2.5)
    assert b['preload_n'] == a['preload_n']
    q = mls._loaded_bolt(
        a['safety_factors']['proof_at_max_preload'] * (
            1.25 * a['preload_n'] + a['joint_constant_c'] * 2000.0),
        a['safety_factors']['ultimate'] * 2000.0, a['member_crushing_load_n'],
        a['joint_constant_c'], 0.75 * a['preload_n'], 1.25 * a['preload_n'],
        3500.0)
    for k, v in b['safety_factors'].items():
        assert q[k] == pytest.approx(v, rel=1e-9), k


# --- 3. Kendi ataleti ---------------------------------------------------------

def _cubuk(m=12.0, boy=0.8):
    d = mls._Drawn.__new__(mls._Drawn)
    d.rows, d.ids = np.array([[m, 0.0, boy]]), ['S01']
    d.aft_m, d.mass_kg = boy, m
    return d


def test_duzgun_cubugun_ataleti():
    m, L, a, w = 12.0, 0.8, 49.0, 30.0
    d = _cubuk(m, L)
    V, M = d.side(0.0, True, field=(a, 0.0))
    assert (V, M) == (pytest.approx(m * a, rel=1e-9),
                      pytest.approx(m * a * L / 2, rel=1e-9))
    # a(ξ) = w·ξ: M₀ = m·w·L²/3.
    assert d.side(0.0, True, field=(0.0, w))[1] == pytest.approx(
        m * w * L * L / 3, rel=1e-9)
    s = mls._Solver('solid', {}, {'cases': [{
        'id': 'a', 'lateral_acceleration_g': a / G_0}]}, None)
    s.drawn, s.x0, s.x1 = d, 0.0, L
    q = s.held_at_both_ends(s.L.cases[0], [0.0, L / 2, L], (0.0, L))
    assert q[1, 0] == pytest.approx(m * a * L / 8, rel=1e-9)
    assert abs(q[[0, 2], 0]).max() < 1e-9 * m * a * L
    # Dönme de varken uç momentleri yine sıfır, ortası simetrik parçadan.
    s = mls._Solver('solid', {}, {'cases': [{
        'id': 'a', 'lateral_acceleration_g': a / G_0, 'x_cg_m': -0.5,
        'pitch_acceleration_rad_s2': w}]}, None)
    s.drawn, s.x0, s.x1 = d, 0.0, L
    q = s.held_at_both_ends(s.L.cases[0], [0.0, L / 2, L], (0.0, L))
    assert abs(q[[0, 2], 0]).max() < 1e-9 * m * a * L
    assert q[1, 0] == pytest.approx(m * (a + w * (0.5 + L / 2)) * L / 8)


# --- 4. Tane ------------------------------------------------------------------

@pytest.mark.parametrize('a, b, nu', ((0.016, 0.0375, 0.35),
                                      (0.02, 0.05, 0.499)))
def test_yapisik_tane_dengede(a, b, nu):
    f = 1e5
    q = mls.bonded_grain_state(a, b, 5e6, nu, f)
    assert b * (q['bond_shear_pa'] - q['bond_normal_pa']) == pytest.approx(
        f * (b * b - a * a), rel=1e-6)
    # İnce halka sınırı: yapışma yüzü bütün ağırlığı f·h ile taşır.
    h = 1e-3
    q = mls.bonded_grain_state(b - h, b, 5e6, 0.3, f)
    assert q['bond_shear_pa'] - q['bond_normal_pa'] == pytest.approx(
        2 * f * h, rel=0.02)


def _michell(a, b, nu, n):
    """n. harmonikte dış basınç 1: Airy ``(A rⁿ + B rⁿ⁺² + C r⁻ⁿ + D r²⁻ⁿ)
    cos nθ`` ile delik çevre gerilmesi ve dış yüzün radyal yer değiştirmesi
    (E = 1)."""
    us = (n, n + 2, -n, 2 - n)
    s_r = lambda r: [(p - n * n) * r ** (p - 2) for p in us]       # noqa: E731
    s_t = lambda r: [p * (p - 1) * r ** (p - 2) for p in us]       # noqa: E731
    tau = lambda r: [n * (p - 1) * r ** (p - 2) for p in us]       # noqa: E731
    k = np.linalg.solve([s_r(a), tau(a), s_r(b), tau(b)], [0, 0, -1.0, 0])
    # ε_r = (1−ν²)(σ_r − ν/(1−ν)·σ_θ), u_r = ∫ε_r dr (harmonikte sabit yok).
    e, v = 1 - nu ** 2, nu / (1 - nu)
    u = sum(c * e * ((p - n * n) - v * p * (p - 1)) * b ** (p - 1) / (p - 1)
            for c, p in zip(k, us))
    return float(np.dot(k, s_t(a))), float(u)


def test_halka_harmonikleri_airy_ile_ayni():
    a, b, nu = 0.03, 0.05, 0.4
    for n in (2, 3, 7, 15):
        q = mls._annulus(a, b, nu, n, 0.0, ('pressure', 1.0))
        hoop, u = _michell(a, b, nu, n)
        assert q['bore_hoop'] == pytest.approx(hoop, rel=1e-5), n
        assert q['outer_u'] == pytest.approx(u, rel=1e-5), n


def test_bosluksuz_tane_agirligiyla_orantili_ve_sinirli():
    a, b = 0.0399, 0.0516
    q1 = mls.snug_grain_state(a, b, 2.8e6, 0.495, 1e5)
    q2 = mls.snug_grain_state(a, b, 2.8e6, 0.495, 2e5)
    assert q2['bore_hoop_pa'] == pytest.approx(2 * q1['bore_hoop_pa'])
    ince = mls.snug_grain_state(a, b, 2.8e6, 0.495, 1e5, nodes=120)
    assert ince['bore_hoop_pa'] == pytest.approx(q1['bore_hoop_pa'], rel=0.01)
    # Geniş temas, tek çizgide oturandan hafiftir.
    assert 60.0 < q1['contact_half_angle_deg'] < 130.0
    assert q1['bore_hoop_pa'] < mls.resting_ring_stress(a, b, 1e5)


def test_dibe_oturan_halkanin_momenti():
    """İnce halka, tepeden serbest: M(θ), kapanma koşulları (∫M = 0, ∫M cosθ =
    0) sayısal çözülür; dipte 1,5·w·R²."""
    th = (np.arange(20000) + 0.5) * math.pi / 20000
    # w = R = 1; tepede M_t ve N_t bilinmez, yayılı ağırlığın momenti:
    agirlik = th * np.sin(th) + np.cos(th) - 1.0
    # Eksenel kuvvetin kolu 1 − cosθ.
    A = [[np.ones_like(th).sum(), (1 - np.cos(th)).sum()],
         [np.cos(th).sum(), ((1 - np.cos(th)) * np.cos(th)).sum()]]
    Mt, Nt = np.linalg.solve(A, [agirlik.sum(), (agirlik * np.cos(th)).sum()])
    dip = Mt + Nt * 2.0 - (math.pi * 0.0 + math.cos(math.pi) - 1.0)
    assert abs(dip) == pytest.approx(1.5, rel=1e-3)
    # İnce halkada kod: 6M/h² + küçük halka kuvveti.
    R, h, f = 1.0, 1e-3, 1.0
    assert mls.resting_ring_stress(R - h / 2, R + h / 2, f) == pytest.approx(
        6 * 1.5 * f * h * R * R / h ** 2, rel=2e-3)


# --- 5. Üç örnek motor --------------------------------------------------------

@pytest.fixture(scope='module')
def motorlar():
    from hrma.app import app
    istemci, out = app.test_client(), {}
    for tur, ad in ORNEK.items():
        doc = json.loads((KOK / 'examples' / (ad + '.hrma')).read_text(
            encoding='utf-8'))
        r = istemci.post(fv.CALCULATION_ENDPOINTS[tur],
                         json=fv.page_payload(tur, doc['inputs']['fields']))
        assert r.status_code == 200, r.get_json()
        out[tur] = r.get_json()
    return out


@pytest.fixture(scope='module')
def cizimler():
    return {}


@pytest.fixture(autouse=True)
def _tek_cizim(monkeypatch, cizimler):
    """Aynı motorun montaj planı bir kez kurulur (yalnız süre)."""
    class Tek(mls._Drawn):
        def __init__(self, engine, tur, kuru):
            k = (id(engine), tur)
            if k not in cizimler:
                super().__init__(engine, tur, kuru)
                cizimler[k] = (engine, dict(self.__dict__))
            self.__dict__.update(cizimler[k][1])
    monkeypatch.setattr(mls, '_Drawn', Tek)


def _yukler(tur, sonuc, g, itki=None, kasa_govde=False, eksenel=0.0):
    """Ortadan tek kuvvetle itilen düzgün gövde: M_orta = m·n·g·L/8."""
    v = fv.normalize(tur, sonuc)
    L = GOVDE_BOYU
    x = np.linspace(0.0, L, 141)
    m = 60.0 + v['engine_inert_mass'] + v['propellant_mass']
    w = m * g * G_0 / L
    V = np.where(x < L / 2, w * x, w * (x - L))
    M = np.where(x < L / 2, w * x ** 2 / 2, w * (L - x) ** 2 / 2)
    N = -eksenel * G_0 * m * x / L
    return {
        'cases': [{'id': 'hal', 'thrust_N': v['thrust'] if itki is None
                   else itki, 'axial_acceleration_g': eksenel,
                   'lateral_acceleration_g': g,
                   'pitch_acceleration_rad_s2': 0.0, 'x_cg_m': L / 2}],
        'x_m': x.tolist(), 'axial_N': {'hal': N.tolist()},
        'shear_N': {'hal': V.tolist()}, 'moment_Nm': {'hal': M.tolist()},
        'engine': {'x0_m': L - v['engine_length_m'], 'x1_m': L,
                   'carries_airframe_moment': kasa_govde,
                   'tanks': [{'id': t['key'], 'x0_m': 1.0, 'x1_m':
                              1.0 + t['length_m'], 'mass_kg':
                              900.0 * (t['volume_m3'] or 0.0)}
                             for t in v['propellant_tanks'] or []]}}


def _coz(tur, sonuc, *a, **k):
    q = mls.evaluate(tur, sonuc, _yukler(tur, sonuc, *a, **k), {})
    json.dumps(q, allow_nan=False)
    return q['motor']


def _parca(m, pid):
    return next(p for p in m['parts'] if p['id'] == pid)


#: Parçanın motorun yanıtında yayımlanan emniyeti (basınçta).
YAYIN = {
    ('solid', 'case'): lambda y: min(
        y['structural_analysis']['case_analysis']['safety_factor'],
        y['safety_analysis']['pressure_safety']['safety_factor']),
    ('solid', 'nozzle'): lambda y: y['nozzle_geometry'][
        'nozzle_construction']['housing']['safety_factor'],
    ('solid', 'aft_closure'): lambda y: y['structural_analysis'][
        'aft_closure_joint']['governing_safety_factor'],
    ('solid', 'grain'): lambda y: y['structural_analysis'][
        'grain_structural']['strain_safety_factor'],
    ('hybrid', 'chamber'): lambda y: y['motor']['structural_analysis'][
        'chamber_analysis']['earned_safety_factor'],
    ('hybrid', 'nozzle'): lambda y: y['motor']['nozzle_geometry'][
        'nozzle_construction']['housing']['safety_factor'],
    ('hybrid', 'tank_oxidizer'): lambda y: y['motor'][
        'oxidizer_tank_pressure_vessel']['pressure_vessel'][
            'burst_margin_vs_meop'],
    ('liquid', 'chamber'): lambda y: y['structural_analysis'][
        'chamber_structure']['wall_stack_safety_factor'],
    ('liquid', 'tank_oxidizer'): lambda y: y['propellant_tanks'][
        'oxidizer_tank']['pressure_vessel']['burst_margin_vs_meop'],
    ('liquid', 'tank_fuel'): lambda y: y['propellant_tanks']['fuel_tank'][
        'pressure_vessel']['burst_margin_vs_meop']}


@pytest.mark.parametrize('tur', sorted(ORNEK))
def test_yanal_yuk_yokken_motorun_kendi_emniyeti(motorlar, tur):
    y = motorlar[tur]
    m = _coz(tur, y, 0.0)
    assert {k for t, k in YAYIN if t == tur} <= {p['id'] for p in m['parts']}
    for p in m['parts']:
        if p['safety_factor_pressure_only'] is None:
            assert p['id'] == 'grain' and tur == 'hybrid'
            continue
        if (tur, p['id']) in YAYIN:
            assert p['safety_factor_pressure_only'] == pytest.approx(
                YAYIN[tur, p['id']](y), rel=1e-9), p['id']
        if (tur, p['id']) == ('liquid', 'nozzle'):
            # Tek fark: boğazdan geçen itki basması motorun sayısında yoktur.
            assert p['safety_factor_combined'] < p[
                'safety_factor_pressure_only']
            assert p['stress_MPa']['axial'] < 0.0
            continue
        assert p['safety_factor_combined'] == pytest.approx(
            p['safety_factor_pressure_only'], rel=1e-9), p['id']
        assert p['status'] == 'ok', p['id']
    assert m['status'] == 'ok'


@pytest.mark.parametrize('tur, kasa_govde', (
    ('solid', False), ('solid', True), ('hybrid', False), ('hybrid', True),
    ('liquid', False)))
def test_yuk_artarken_emniyet_hic_yukselmez(motorlar, tur, kasa_govde):
    onceki, ilk = {}, {}
    for g in np.linspace(0.0, 100.0, 21):
        m = _coz(tur, motorlar[tur], float(g), kasa_govde=kasa_govde,
                 eksenel=5.0)
        for p in m['parts']:
            if p['safety_factor_combined'] is None:      # yüksüz tane
                assert g == 0.0 and p['id'] == 'grain'
                continue
            # Ölçüt hedefe göre okunur: hedefi başka bir ölçüt öne geçebilir.
            oran = p['safety_factor_combined'] / p['target']
            if p['id'] in onceki:
                assert oran <= onceki[p['id']] * (1 + 1e-9), (p['id'], g)
            else:
                ilk[p['id']] = oran
            onceki[p['id']] = oran
            taban = p['safety_factor_pressure_only']
            assert taban is None or oran <= max(ilk[p['id']], 0.0) * (1 + 1e-9)
    # 100 g'de yük taşıyan parçaların hepsi gerçekten düşmüştür.
    dusen = {k for k in ilk if onceki[k] < 0.9 * ilk[k]}
    assert {'solid': {'case'},
            'hybrid': {'chamber', 'forward_closure', 'grain'},
            'liquid': {'chamber', 'nozzle', 'forward_closure',
                       'engine_mount'}}[tur] <= dusen


def test_kasa_govdeyse_gerilme_aracin_momentindendir(motorlar):
    y = motorlar['solid']
    c = y['structural_analysis']['case_analysis']
    a = y['case_bore']['case_inner_diameter_mm'] / 2e3
    b = a + c['wall_thickness_mm'] / 1e3
    yuk = _yukler('solid', y, 20.0, kasa_govde=True, eksenel=0.0)
    p = _parca(mls.evaluate('solid', y, yuk, {})['motor'], 'case')
    x = p['lateral']['x_m']
    M = np.interp(x, yuk['x_m'], np.abs(yuk['moment_Nm']['hal']))
    I = math.pi / 4 * (b ** 4 - a ** 4)
    assert p['stress_MPa']['bending'] == pytest.approx(M * b / I / 1e6,
                                                       rel=1e-9)
    # Von Mises elle: çekme lifinde Lamé + eksenel + eğilme (kesme orada 0).
    pc = y['safety_analysis']['pressure_safety'][
        'max_operating_pressure_bar'] * 1e5
    A = math.pi * (b * b - a * a)
    s_t, s_r = pc * (b * b + a * a) / (b * b - a * a), -pc
    s = [pc * math.pi * a * a / A + k * M * a / I for k in (1, -1)]
    vm = max(math.sqrt(0.5 * ((s_t - q) ** 2 + (q - s_r) ** 2
                              + (s_r - s_t) ** 2)) for q in s)
    assert p['stress_MPa']['von_mises'] == pytest.approx(vm / 1e6, rel=2e-3)


def test_kasa_govdeyken_birlesim_momenti_araci_asmaz(motorlar):
    """Motorun ataleti kesit yüklerinin içindedir: ön kapakta konsol momenti
    yok, momenti aracın o kesitteki momentidir."""
    y = motorlar['hybrid']
    yuk = _yukler('hybrid', y, 20.0, kasa_govde=True)
    m = mls.evaluate('hybrid', y, yuk, {})['motor']
    M = _parca(m, 'forward_closure')['joint']['moment_Nm']
    from hrma.export.assembly_envelope import computed_stations
    kic = computed_stations(y['motor'], 'hybrid')['aft_end_mm'] / 1e3
    assert M == pytest.approx(np.interp(
        GOVDE_BOYU - kic, yuk['x_m'], np.abs(yuk['moment_Nm']['hal'])),
        rel=1e-9)
    assert M <= max(np.abs(yuk['moment_Nm']['hal']))


def test_itki_yokken_basinc_sayilmaz(motorlar):
    p = _parca(_coz('solid', motorlar['solid'], 60.0, itki=0.0,
                    kasa_govde=True), 'case')
    assert p['lateral']['pressurized'] is False
    assert p['stress_MPa']['hoop'] == 0.0


def test_iki_ucundan_tutulan_motor_daha_az_egilir(motorlar):
    m = _coz('hybrid', motorlar['hybrid'], 12.0)
    for pid in ('chamber', 'forward_closure'):
        p = _parca(m, pid)
        assert p['held_at_both_ends']['safety_factor_combined'] \
            > p['safety_factor_combined'], pid
    # Kafadan sarkan motor birleşimi zorlar; iki uçtan tutulanda zorlamaz.
    assert p['status'] == 'below_target'
    assert p['held_at_both_ends']['status'] == 'ok'
    assert p['note_code'] == 'motor_lateral_ok_if_held_at_both_ends'
    # Kasa gövdenin kendisiyken tutma sorusu yoktur.
    p = _parca(_coz('hybrid', motorlar['hybrid'], 12.0, kasa_govde=True),
               'chamber')
    assert 'held_at_both_ends' not in p


def test_hedefe_tam_boyutlanan_cidar_uygundur():
    """2,49997 / 2,5 yuvarlamadır; 2,49 / 2,5 değildir."""
    assert mls._status(mls._candidate(2.49997, 2.5, 'yield')) == 'ok'
    assert mls._status(mls._candidate(2.49, 2.5, 'yield')) == 'below_target'
    assert mls._status(mls._candidate(0.99, 2.5, 'yield')) == 'fails'
    # Ön yük zaten sınıra dayanarak seçilir: 0,9999 hükme girmez, 0,98 girer.
    sf = {'washer_bearing_yield': 0.9999, 'flange_ring': 2.6}
    assert mls._pick(sf, 2.5, 'a')['criterion'] == 'flange_ring'
    q = mls._pick(dict(sf, washer_bearing_yield=0.98), 2.5, 'a')
    assert (q['criterion'], mls._status(q)) == ('washer_bearing_yield',
                                                'below_target')
    # Kendi sınırına göre yazılan ölçüt aşılınca parça kopmaz.
    assert mls._status(mls._candidate(0.95, 1.0, 'yield')) == 'below_target'
    assert mls._status(mls._candidate(0.95, 1.0, 'strain')) == 'fails'


def test_birlesim_elle(motorlar):
    """Hibritin baş flanşı: 4M/(n·D) ve 16M/(πG³)·G/D_boru; kaynak ve boru
    dibi emniyeti kayıttakinin (p + p_eş)/p_kayıt katına bölünür."""
    y = motorlar['hybrid']
    yuk = _yukler('hybrid', y, 15.0, kasa_govde=True, eksenel=0.0)
    p = _parca(mls.evaluate('hybrid', y, yuk, {})['motor'], 'forward_closure')
    j = p['joint']
    from hrma.export.assembly_full import size_full_motor
    k = size_full_motor(y['motor'], 'hybrid')['checks']['joints'][
        'forward_closure']
    n = int(k['designation'].split(' x ')[0])
    M = j['moment_Nm']
    assert j['bolt_tension_from_moment_N'] == pytest.approx(
        4 * M / (n * k['bolt_circle_diameter_mm'] / 1e3))
    c = y['motor']['structural_analysis']['chamber_analysis']
    D = c['diameter'] / 1e3 + c['wall_thickness_used_mm'] / 1e3
    G = k['seal_diameter_mm'] / 1e3
    p_eq = 16 * M / (math.pi * G ** 2 * D) / 1e5
    assert j['equivalent_pressure_bar'] == pytest.approx(p_eq, rel=1e-3)
    oran = (j['pressure_bar'] + p_eq) / k['design_pressure_bar']
    assert j['all_factors']['weld_throat'] == pytest.approx(
        k['structural_safety_factors']['weld_throat'] / oran, rel=1e-3)
    # Boru dibi: sınır 1,5·σ_akma/2,5 → 1,5·σ_akma'ya karşı emniyet 2,5 katı.
    assert j['all_factors']['case_wall_hub'] == pytest.approx(
        2.5 * k['structural_safety_factors']['case_wall_hub_on_limit'] / oran,
        rel=1e-3)
    # Toplam gerilme (sınır 3·S_m; 304: S_m = min(505/3, 215/1,5) MPa):
    # basınçtaki değer + momentin zar ve dönme payı (sınır 1,5·215/2,5).
    S = k['structural_safety_factors']
    s_m = 3 * min(505 / 3, 215 / 1.5)
    toplam = s_m / S['case_wall_total_on_limit'] + (
        1.5 * 215 / 2.5 / S['case_wall_hub_on_limit']
        * p_eq / k['design_pressure_bar'])
    assert j['all_factors']['case_wall_total_on_limit'] == pytest.approx(
        s_m / toplam, rel=1e-3)
    assert j['pressure_bar'] == pytest.approx(y['motor'][
        'structural_analysis']['end_cap_analysis']['head_pressure_bar'])


# --- 6. Hesaplanamayan sayı vermez --------------------------------------------

def test_eksik_ve_bozuk_girdi_nedenini_soyler(motorlar):
    y = motorlar['solid']
    for tur, sonuc, yuk, neden in (
            ('solid', None, {}, 'motor_result_missing'),
            ('roket', y, {}, 'motor_result_missing'),
            ('solid', y, None, 'load_cases_missing'),
            ('solid', y, {'cases': [{'id': 'a'}]}, 'load_cases_missing'),
            ('solid', y, {'cases': [{'id': 'a', 'lateral_acceleration_g': 1}],
                          'engine': {'carries_airframe_moment': True}},
             'engine_station_missing')):
        m = mls.evaluate(tur, sonuc, yuk, None)['motor']
        assert (m['status'], m['reason']) == ('not_evaluated', neden)
        assert m['parts'] == [] and m['minimum_safety_factor'] is None
    # Kesit tabloları yoksa kasa susar, ataletle yargılanan parçalar kalır.
    yuk = _yukler('solid', y, 5.0, kasa_govde=True)
    yuk['moment_Nm'] = {'hal': [float('nan')] * 141}
    m = mls.evaluate('solid', y, yuk, None)['motor']
    assert ('case', 'load_tables_missing') in {
        (q['part'], q['reason']) for q in m['not_evaluated']}
    assert 'case' not in {p['id'] for p in m['parts']}


def test_dayanimi_bilinmeyen_yakit_ve_yapisma(motorlar):
    y = json.loads(json.dumps(motorlar['hybrid']))
    y['motor']['fuel_type'] = 'pmma'
    m = _coz('hybrid', y, 5.0)
    nedenler = {q['part']: q for q in m['not_evaluated']}
    assert nedenler['grain']['reason'] == 'fuel_strength_not_known'
    b = nedenler['grain_bond']
    assert b['reason'] == 'bond_strength_not_known'
    # İstenen kayma dayanımı elle: ρ·a·(b² − a²)/b.
    g = y['motor']['grain_design']
    ic, dis = g['port_diameter_initial_mm'] / 2e3, \
        g['grain_outer_diameter_mm'] / 2e3
    rho = y['motor']['fuel_mass_loaded'] / (
        math.pi * (dis ** 2 - ic ** 2) * g['grain_length_mm'] / 1e3)
    assert b['params']['bond_shear_MPa'] == pytest.approx(
        rho * 5 * G_0 * (dis ** 2 - ic ** 2) / dis / 1e6, rel=1e-9)
    assert all(q['text'] for q in m['not_evaluated'])


def test_girilen_yapisma_dayanimi_yargilanir(motorlar):
    y = motorlar['hybrid']
    yuk = _yukler('hybrid', y, 50.0)
    m = mls.evaluate('hybrid', y, yuk, {'motor': {
        'bond_shear_strength_MPa': 0.05}})['motor']
    p = [q for q in m['parts'] if q['governing'] == 'bond'][0]
    assert p['safety_factor_combined'] == pytest.approx(
        0.05 / p['bond_demand']['bond_shear_MPa'], rel=1e-9)


def test_cok_portlu_hibritte_web_tane_sayfasinin_hesabidir(
        motorlar, monkeypatch):
    """Web yanal yüksüz de tutmuyorsa hüküm verilmez, iki sayı da yazılır;
    tutuyorsa yanal ivme sayıyı düşürür."""
    from hrma import api_hibrit_tane as tane
    y = json.loads(json.dumps(motorlar['hybrid']))
    y['motor']['port_count'] = 7
    istenen = []
    for taban, neden in ((0.45, 'web_not_shown_without_side_load'),
                         (2.0, None)):
        def coz(own, req, law, c_star, load, flow, taban=taban):
            istenen.append((load.lateral_acceleration_g,
                            load.axial_acceleration_g))
            return {'web_safety_factor': taban / (
                1.0 + load.lateral_acceleration_g / 100.0)}
        monkeypatch.setattr(tane, '_own_in_same_model', coz)
        m = _coz('hybrid', y, 10.0, eksenel=5.0)
        bos = {q['part']: q for q in m['not_evaluated']}
        if neden:
            q = bos['grain']
            assert q['reason'] == neden
            assert q['params']['safety_factor_with_side_load'] \
                == pytest.approx(0.45 / 1.1)
        else:
            assert _parca(m, 'grain')['safety_factor_combined'] \
                == pytest.approx(2.0 / 1.1)
    assert istenen[:2] == [(0.0, None), (pytest.approx(10.0), 5.0)]


def test_kesme_surtunmeyle_tasinir(motorlar):
    """Kayma emniyeti elle: 0,1·(n·F_i,en az − (1−C)·P_eksenel)/V."""
    from hrma.export.assembly_full import size_full_motor
    y = motorlar['liquid']
    j = _parca(_coz('liquid', y, 40.0), 'forward_closure')['joint']
    k = size_full_motor(y, 'liquid')['checks']['joints']['head_end']
    n = int(k['designation'].split(' x ')[0])
    P = k['bolt_load_with_prying_n']
    en_az = k['bolt_safety_factors']['separation_at_min_preload'] * (
        1 - j['joint_constant_C']) * P
    kalan = en_az - (1 - j['joint_constant_C']) * P * (
        j['net_pressure_bar'] / k['design_pressure_bar'])
    assert j['clamping_force_N'] == pytest.approx(kalan, rel=1e-9)
    assert j['all_factors']['faying_face_slip'] == pytest.approx(
        0.1 * kalan / j['shear_N'], rel=1e-9)
    # Net eksenel kuvvet elle: p·A − F + m·a_x (burada a_x = 0).
    A = math.pi / 4 * (k['seal_diameter_mm'] / 1e3) ** 2
    assert j['net_pressure_bar'] * 1e5 * A == pytest.approx(
        k['design_pressure_bar'] * 1e5 * A - fv.normalize(
            'liquid', y)['thrust'], rel=1e-9)
    assert n == 20


def test_ana_parca_okunamazsa_uygun_denmez(motorlar):
    y = json.loads(json.dumps(motorlar['liquid']))
    y['structural_analysis']['chamber_structure']['verdict_withheld'] = True
    m = _coz('liquid', y, 0.0)
    assert m['status'] == 'not_evaluated'
    assert m['reason'] == 'wall_strength_withheld'
    assert {'chamber', 'nozzle'} <= {q['part'] for q in m['not_evaluated']}


def test_kalin_cidarda_lame_von_mises_soylenir(motorlar):
    """t/r = 0,2: çevresel emniyet σ_y/(p·r/t) = 2,5 iken Lamé von Mises'i
    daha küçüktür; sayı ona iner ve nedeni yazılır."""
    y = json.loads(json.dumps(motorlar['solid']))
    a, t, sy = y['case_bore']['case_inner_diameter_mm'] / 2, 8.5, 250.0
    p = sy / 2.5 * t / a * 10.0
    y['chamber_pressure'] = p
    y['structural_analysis']['case_analysis'].update(
        wall_thickness_mm=t, safety_factor=2.5)
    y['safety_analysis']['pressure_safety'].update(
        max_operating_pressure_bar=p, safety_factor=2.5)
    q = _parca(_coz('solid', y, 0.0, itki=1.0), 'case')
    b = a + t
    pc = p / 10.0
    # Kapalı uçlu kalın boru, iç yüz: σ_vM = √3·p·b²/(b² − a²).
    beklenen = sy / (math.sqrt(3) * pc * b * b / (b * b - a * a))
    assert q['pressure_only_von_mises_safety_factor'] == pytest.approx(
        beklenen, rel=1e-9)
    assert q['safety_factor_pressure_only'] == 2.5
    assert q['safety_factor_combined'] == pytest.approx(beklenen, rel=1e-3)
    assert q['note_code'] == 'motor_lateral_published_factor_is_hoop_only'


def test_metni_olmayan_kod_yok():
    import re
    kaynak = (KOK / 'hrma/analysis/motor_lateral_strength.py').read_text(
        encoding='utf-8')
    kodlar = set(re.findall(r"skip\([^()]*?'([a-z_]+_[a-z_]+)'", kaynak))
    assert kodlar and kodlar - {'engine_mount', 'forward_closure',
                                'aft_closure', 'grain_bond'} <= set(mls.TEXTS)
