"""V310 HİBRİT-TANE: şekle göre boyutlandırma (``hybrid_grain_sizing``).

Ölçütler: ``docs/scofield/raw/OH/V310/hibrit-tane/kabul_olcutleri.md`` B1-B7,
G8. Gerileme burada sabit adımlı RK4 ile BAĞIMSIZ yürütülür.
"""

import math

import numpy as np
import pytest

from hrma.analysis import hybrid_grain_sizing as hgs
from hrma.analysis import hybrid_port_geometry as hpg

PI = math.pi
TABAN = dict(oxidizer_flow_kg_s=1.25, of_ratio=6.0, burn_time_s=10.0,
             initial_flux_kg_m2_s=250.0, flux_limit_kg_m2_s=600.0,
             fuel_density_kg_m3=920.0, l_over_d_max=10.0, thrust_n=3000.0,
             residual_web_m=0.0)  # C11: çok portta web'siz bitiş açıkça yazılır
SEKILLER = {
    'tek': ('single_circular', {}),
    'halka4': ('circular_ring', dict(count=4, center_port_ratio=0)),
    'halka6m': ('circular_ring', dict(count=6, center_port_ratio=1.0)),
    'halka6b': ('circular_ring', dict(count=6, center_port_ratio=1.3)),
    'vagon6': ('wagon_wheel', dict(count=6, fillet_radius_m=3e-3,
                                   center_port_ratio=0)),
    'vagon6m': ('wagon_wheel', dict(count=6, fillet_radius_m=3e-3,
                                    center_port_ratio=1.0)),
    'yildiz': ('star', dict(points=6, valley_ratio=0.5, fillet_ratio=0.06)),
    'ciftd': ('double_d', dict(fillet_radius_m=3e-3)),
    'helis': ('helical', dict(starts=1, helix_radius_ratio=0.3,
                              pitch_ratio=3.0)),
}
GAZ = hgs.PortGas(viscosity_pa_s=8e-5, density_kg_m3=3.0)
#: 3.1.0 öncesinin HTPB çifti. İki testin KURULUMU bu yavaş yasaya dayanır:
#: uzun tane (L/D > 10) ve ince web'li helis. Yeni katalog çiftiyle (karar K1)
#: aynı istekte L/D 6,6 çıkıyor (bandın içi) ve helis bağıntının yayımlanmış
#: aralığının (d/D 0,003-0,15) hemen dışına düşüyor (0,151, adıyla ret).
YAVAS_YASA = hgs.law_from_mm_s_g_cm2_s(0.132, 0.555, 'HTPB 0.132 G^0.555',
                                       'retired pair, test set-up only')


@pytest.fixture(scope='module')
def cozumler():
    req = hgs.GrainRequirement(**TABAN)
    return {(ad, i): hgs.size_grain(s, p, req, yasa, gas=GAZ)
            for ad, (s, p) in SEKILLER.items()
            for i, yasa in enumerate(hgs.HTPB_LAWS)}


ANAHTAR = [(ad, i) for ad in sorted(SEKILLER) for i in (0, 1)]


def rk4(ps, yasa, mdot, tb, n=400):
    """Bağımsız yürütme: eşit basınç düşümü burada yeniden yazılır."""
    adlar = [p.name for p in ps.ports]

    def hiz(w):
        A = [p.count * p.free_area_m2(x) for p, x in zip(ps.ports, w)]
        D = [p.free_hydraulic_diameter_m(x) ** (5.0 / 7.0)
             for p, x in zip(ps.ports, w)]
        K = mdot / sum(a * d for a, d in zip(A, D))
        return np.array([yasa.a_si * (K * d) ** yasa.n for d in D])
    w = np.zeros(len(adlar))
    h = tb / n
    yakit = 0.0
    for _ in range(n):
        k1 = hiz(w)
        k2 = hiz(w + h / 2 * k1)
        k3 = hiz(w + h / 2 * k2)
        k4 = hiz(w + h * k3)
        y = w + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        orta = (w + y) / 2
        # Simpson: birim boy yakıt hacmi.
        yakit += h / 6 * sum(
            p.count * (p.free_perimeter_m(a) * ka
                       + 4 * p.free_perimeter_m(b) * kb
                       + p.free_perimeter_m(c) * kc)
            for p, a, b, c, ka, kb, kc in zip(
                ps.ports, w, orta, y, k1, hiz(orta), hiz(y)))
        w = y
    return dict(zip(adlar, w)), yakit


# --------------------------------------------------------- B1, B3, B5
@pytest.mark.parametrize('ad, i', ANAHTAR)
def test_web_ends_with_the_burn(cozumler, ad, i):
    s = cozumler[ad, i]
    w, yakit = rk4(s.port_set, hgs.HTPB_LAWS[i], 1.25, 10.0)
    for p in s.port_set.ports:
        assert p.web_max_m == pytest.approx(w[p.name], rel=1e-6)
    m = 920.0 * yakit * s.length_m
    assert s.block['fuel_mass_consumed_kg'] == pytest.approx(m, rel=1e-6)
    assert 1.25 * 10.0 / m == pytest.approx(6.0, rel=1e-6)
    b = s.block
    assert b['fuel_mass_loaded_kg'] - b['fuel_mass_residual_kg'] >= \
        b['fuel_mass_consumed_kg'] * (1 - 1e-6)


@pytest.mark.parametrize('ad', ['tek', 'halka4', 'halka6m', 'halka6b',
                                'vagon6m', 'ciftd', 'helis'])
def test_every_web_is_used_up(cozumler, ad):
    """En ince yakıt yanma sonunda sıfır; hiçbir web erken delinmez."""
    for i in (0, 1):
        s = cozumler[ad, i]
        assert abs(s.port_set.web_margin_m(s.webs_m)) <= 1e-8
        g = {(a, b): v for a, b, v in s.port_set.gaps}
        for (a, b), v in g.items():
            if a == 'wall':
                assert v == pytest.approx(s.webs_m[b], rel=1e-6)


def test_consumed_fuel_equals_true_section(cozumler):
    """Yanma sonunda birleşik kesit = portların ayrı ayrı toplamı."""
    for ad in ('halka6b', 'vagon6m', 'yildiz', 'ciftd'):
        s = cozumler[ad, 0]
        ps = s.port_set
        fark = ps.initial_fuel_area_m2() - ps.residual_area_m2()
        assert s.block['fuel_mass_consumed_kg'] == pytest.approx(
            920.0 * s.length_m * fark, rel=1e-6)


def test_unequal_ports_regress_differently(cozumler):
    b = cozumler['halka6b', 0].block
    web = {p['name']: p for p in b['ports']}
    assert web['center']['web_mm'] > web['outer']['web_mm'] * 1.05
    # Eşit basınç düşümü: G oranı hidrolik çap oranının 5/7. kuvveti.
    oran = web['center']['oxidizer_flux_initial_kg_m2_s'] / \
        web['outer']['oxidizer_flux_initial_kg_m2_s']
    assert oran == pytest.approx(1.3 ** (5.0 / 7.0), rel=1e-9)


# --------------------------------------------------------- B2 akı sınırı
def test_flux_limit_is_enforced(cozumler):
    for s in cozumler.values():
        toplam = 0.0
        for p in s.port_set.ports:
            G = s.history['oxidizer_flux_kg_m2_s'][p.name]
            assert G.max() <= 600.0
            toplam += p.count * p.free_area_m2(0.0) * G[0]
        assert toplam == pytest.approx(1.25, rel=1e-9)
    with pytest.raises(hgs.GrainSizingError) as e:
        hgs.GrainRequirement(**dict(TABAN, initial_flux_kg_m2_s=601.0))
    assert e.value.code == 'initial_flux_exceeds_limit'
    # Ortalama akı sınırda, merkez port üstünde: adlı ret.
    req = hgs.GrainRequirement(**dict(TABAN, initial_flux_kg_m2_s=595.0))
    with pytest.raises(hgs.GrainSizingError) as e:
        hgs.size_grain(*SEKILLER['halka6b'], req, hgs.HTPB_LAWS[0])
    assert e.value.code == 'initial_flux_exceeds_limit'


# --------------------------------------------------------- kapalı biçim
def test_single_port_closed_form():
    """``R^(2n+1)`` kapalı çözümü (Sutton & Biblarz 9. baskı Denk. 16-13)."""
    req = hgs.GrainRequirement(**TABAN)
    for yasa in hgs.HTPB_LAWS:
        s = hgs.size_grain('single_circular', {}, req, yasa)
        n = yasa.n
        R0 = math.sqrt(1.25 / 250.0 / PI)
        Rf = (R0 ** (2 * n + 1) + (2 * n + 1) * yasa.a_si
              * (1.25 / PI) ** n * 10.0) ** (1 / (2 * n + 1))
        assert s.port_set.outer_radius_m == pytest.approx(Rf, rel=1e-9)
        L = 1.25 * 10.0 / 6.0 / (920.0 * PI * (Rf ** 2 - R0 ** 2))
        assert s.length_m == pytest.approx(L, rel=1e-9)
        of = s.history['of_ratio']
        # O/F ∝ D^(2n-1).
        assert of[-1] / of[0] == pytest.approx((Rf / R0) ** (2 * n - 1),
                                               rel=1e-9)


def test_regression_units():
    y = hgs.law_from_mm_s_g_cm2_s(0.417, 0.347, 'x', 'x')
    assert y.rate_m_s(100.0) == pytest.approx(0.417e-3 * 10 ** 0.347,
                                              rel=1e-12)
    # İlk yasa yürürlükteki merkez tablodur, ikincisi emekliye ayrılan çift.
    assert hgs.HTPB_LAWS[0].rate_m_s(10.0) == pytest.approx(0.417e-3,
                                                            rel=1e-3)
    assert hgs.HTPB_LAWS[1].rate_m_s(10.0) == pytest.approx(0.132e-3,
                                                            rel=1e-3)
    assert '0.417' in hgs.HTPB_LAWS[0].name


# --------------------------------------------------------- G8 Sutton
def test_sutton_quadrilateral_ports():
    """Sutton & Biblarz 9. baskı s. 609-610, Tablo 16-3: 8 dörtgen + merkez
    port, 150 in tane, 120 s; kuramsal kalan yakıt "about 4%"."""
    inc, lb = 0.0254, 0.45359237
    yasa = hgs.RegressionLaw(0.104 * inc * (inc ** 2 / lb) ** 0.681, 0.681,
                             'Sutton Eq. 16-6', 'Sutton & Biblarz 9th ed.')
    req = hgs.GrainRequirement(
        oxidizer_flow_kg_s=7531.2 * lb, of_ratio=2.0, burn_time_s=120.0,
        initial_flux_kg_m2_s=1.67 * lb / inc ** 2,
        flux_limit_kg_m2_s=2.5 * lb / inc ** 2,
        fuel_density_kg_m3=0.033 * lb / inc ** 3, l_over_d_max=10.0,
        of_basis='initial', residual_web_m=0.0)
    _G0, s = hgs.solve_initial_flux(
        'wagon_wheel', dict(count=8, fillet_radius_m=0.0,
                            center_port_ratio=1.0), req, yasa,
        'outer_diameter_mm', 3810.0, 0.5 * lb / inc ** 2)
    assert s.block['outer_diameter_mm'] == pytest.approx(3810.0, rel=1e-6)
    assert 0.02 <= s.block['residual_fuel_fraction'] <= 0.06


# --------------------------------------------------------- B6, B7 beyanlar
def test_web_strength_is_declared_not_evaluated(cozumler):
    for s in cozumler.values():
        w = s.block['web_structural']
        assert w['status'] == 'not_evaluated'
        assert w['stress_mpa'] is None and w['safety_factor'] is None
        assert 'not' in w['reason']


def test_helical_gain_only_inside_published_band(cozumler):
    # Örnek motor ölçeğinde Re > 1e5: sayı yok, neden var.
    h = cozumler['helis', 0].block['helical']
    assert h['initial']['status'] == 'not_evaluated'
    assert h['initial']['friction_ratio'] is None
    assert 'Re' in h['initial']['reason']
    kod = [u['code'] for u in cozumler['helis', 0].block['warnings']]
    assert 'helical_regression_gain_not_applied' in kod
    # Band içinde: elle hesap.
    p = hpg.HelicalPort('h', 5e-3, 30e-3, 100e-3, 1)
    f = hgs.helical_friction(p, 0.0, 200.0, GAZ)
    Re = 200.0 * 0.01 / 8e-5
    Rc = 0.03 * (1 + (0.1 / (2 * PI * 0.03)) ** 2)
    fs = 0.079 / Re ** 0.25
    assert f['status'] == 'ok'
    assert f['friction_ratio'] == pytest.approx(
        1 + 0.0075 * math.sqrt(0.005 / Rc) / fs, rel=1e-12)
    # Band dışı istenirse adlı ret, düz yasaya sessiz dönüş yok.
    req = hgs.GrainRequirement(**TABAN)
    with pytest.raises(hgs.GrainSizingError) as e:
        hgs.size_grain(*SEKILLER['helis'], req, hgs.HTPB_LAWS[0],
                       helical_regression='skin_friction', gas=GAZ)
    assert e.value.code == 'helical_gain_outside_range'


def test_helical_gain_shortens_the_grain():
    req = hgs.GrainRequirement(**dict(TABAN, oxidizer_flow_kg_s=0.02,
                                      thrust_n=None, burn_time_s=3.0))
    sekil = ('helical', dict(starts=1, helix_radius_ratio=10.0,
                             pitch_ratio=8.0))
    duz = hgs.size_grain(*sekil, req, YAVAS_YASA, gas=GAZ)
    var = hgs.size_grain(*sekil, req, YAVAS_YASA, gas=GAZ,
                         helical_regression='skin_friction')
    assert duz.block['helical']['initial']['status'] == 'ok'
    assert var.webs_m['helix'] > duz.webs_m['helix'] * 1.05
    assert var.length_m < duz.length_m
    assert var.block['helical']['initial']['friction_pressure_drop_pa'] > 0


def test_thrust_uses_supplied_c_star():
    req = hgs.GrainRequirement(**TABAN)
    s = hgs.size_grain('single_circular', {}, req, hgs.HTPB_LAWS[1],
                       cstar_of=lambda of: 1500.0 + 20.0 * (of - 6.0))
    of = s.history['of_ratio']
    f = (1.25 * (1 + 1 / of)) * (1500 + 20 * (of - 6)) / (
        1.25 * 7 / 6 * 1500) * 3000
    assert s.block['thrust_initial_n'] == pytest.approx(f[0], rel=1e-12)
    assert s.block['thrust_final_n'] == pytest.approx(f[-1], rel=1e-12)
    assert 'c* taken constant' not in s.block['thrust_basis']


def test_residual_web_is_left_everywhere():
    req = hgs.GrainRequirement(**dict(TABAN, residual_web_m=2e-3))
    for ad in ('halka6b', 'vagon6m', 'ciftd', 'yildiz', 'tek'):
        s = hgs.size_grain(*SEKILLER[ad], req, hgs.HTPB_LAWS[1])
        assert s.port_set.web_margin_m(s.webs_m) == pytest.approx(
            2e-3, rel=1e-5), ad
        assert s.block['unsupported_fuel_at_burnout_kg'] == 0.0


def test_l_over_d_band_and_target():
    req = hgs.GrainRequirement(**TABAN)
    s = hgs.size_grain('single_circular', {}, req, YAVAS_YASA)
    assert s.block['l_over_d'] > 10.0
    assert s.block['l_over_d_status'] == 'above_band'
    G0, s = hgs.solve_initial_flux('single_circular', {}, req,
                                   YAVAS_YASA, 'l_over_d', 8.0, 60.0)
    assert s.block['l_over_d'] == pytest.approx(8.0, rel=1e-6)
    assert G0 < 250.0
    with pytest.raises(hgs.GrainSizingError) as e:
        hgs.solve_initial_flux('single_circular', {}, req, YAVAS_YASA,
                               'l_over_d', 500.0, 60.0)
    assert e.value.code == 'target_not_reachable'


@pytest.mark.parametrize('degis, kod', [
    (dict(of_ratio=0.0), 'input_not_positive'),
    (dict(burn_time_s=float('nan')), 'input_not_positive'),
    (dict(of_basis='x'), 'of_basis_unknown'),
    (dict(residual_web_m=-1e-3), 'input_not_positive'),
])
def test_bad_requirement_is_named(degis, kod):
    with pytest.raises(hgs.GrainSizingError) as e:
        hgs.GrainRequirement(**dict(TABAN, **degis))
    assert e.value.code == kod


@pytest.mark.parametrize('sekil, param, kod', [
    ('kare', {}, 'shape_unknown'),
    ('star', {}, 'shape_parameter_missing'),
    ('helical', dict(starts=1, helix_radius_ratio=1.0, pitch_ratio=1.2),
     'web_breaks_through_early'),
    ('wagon_wheel', dict(count=30, fillet_radius_m=8e-3,
                         center_port_ratio=0), 'flow_area_too_small'),
])
def test_impossible_shape_is_named(sekil, param, kod):
    with pytest.raises((hgs.GrainSizingError, hpg.PortGeometryError)) as e:
        hgs.size_grain(sekil, param, hgs.GrainRequirement(**TABAN),
                       hgs.HTPB_LAWS[0])
    assert e.value.code == kod


def test_block_is_strict_json(cozumler):
    import json
    for s in cozumler.values():
        b = json.loads(json.dumps(s.block, allow_nan=False))
        assert b['status'] == 'ok'
        assert {'basis', 'warnings', 'source'} <= set(b)
        for u in b['warnings']:
            assert set(u) == {'code', 'severity', 'params', 'fallback'}


# --------------------------------------------------------- B4 ürün motoru
def test_matches_engine_single_port():
    """Bugünkü hibrit çözücü ile aynı varsayımlar: aynı son çap ve boy."""
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    m = HybridRocketEngine(thrust=1000.0, burn_time=8.0, of_ratio=6.0,
                           chamber_pressure=20.0, fuel_type='htpb')
    m.calculate()
    req = hgs.GrainRequirement(**dict(
        TABAN, oxidizer_flow_kg_s=m.mdot_ox, burn_time_s=8.0,
        initial_flux_kg_m2_s=m.G_ox_design, of_basis='initial',
        thrust_n=1000.0))
    s = hgs.size_grain('single_circular', {}, req, hgs.HTPB_LAWS[0])
    assert s.port_set.outer_diameter_m == pytest.approx(m.D_port_final,
                                                        rel=1e-3)
    assert s.length_m == pytest.approx(m.L_grain, rel=1e-3)
