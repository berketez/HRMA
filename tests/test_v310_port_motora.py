"""V310 G3: seçilen port düzeninin hibrit motora uygulanması.

Ölçütler: ``docs/scofield/raw/OH/V310/son-hibrit-port/KABUL.md`` (P1–P14).
Bağımsız yollar: boyuna yürüyüş (``hybrid_port_march``), çokgen ofseti
(shapely) ve elle kurulan kapalı bağıntılar.
"""
import contextlib
import functools
import io
import math
import warnings

import numpy as np
import pytest
from scipy.integrate import trapezoid

from hrma.analysis import hybrid_port_geometry as hpg
from hrma.analysis import hybrid_port_layout as hpl
from hrma.analysis import hybrid_port_march as hpm
from hrma.analysis import hybrid_regression_models as hrm
from hrma.engines.hybrid_rocket_engine import (GrainEnvelopeError,
                                               HybridRocketEngine)

ORNEK = dict(thrust=3000, burn_time=10, of_ratio=6, chamber_pressure=30,
             oxidizer_type='n2o', fuel_type='htpb', initial_gox=250,
             eta_c_star=0.89)
DUZENLER = {
    'halka4': dict(shape='circular_ring', count=4, center_port_ratio=0,
                   residual_web_mm=0),
    'halka6m': dict(shape='circular_ring', count=6, center_port_ratio=1.3,
                    residual_web_mm=2),
    'vagon6': dict(shape='wagon_wheel', count=6, center_port_ratio=0,
                   fillet_radius_mm=3, residual_web_mm=2),
    'vagon6m': dict(shape='wagon_wheel', count=6, center_port_ratio=1,
                    fillet_radius_mm=3, residual_web_mm=2),
    'cift_d': dict(shape='double_d', fillet_radius_mm=3, residual_web_mm=2),
}


@functools.lru_cache(maxsize=None)
def kos(duzen=None, **ek):
    layout = DUZENLER.get(duzen, None) if isinstance(duzen, str) else None
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        e = HybridRocketEngine(**{**ORNEK, **ek}, port_layout=layout)
        return e, e.calculate()


def yapraklar(o, yol=''):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from yapraklar(v, f'{yol}.{k}')
    elif isinstance(o, (list, tuple)):
        for i, v in enumerate(o):
            yield from yapraklar(v, f'{yol}[{i}]')
    else:
        yield yol, o


# --- P2: tek dairesel düzen = düzensiz motor --------------------------------
def test_single_port_layout_is_bit_identical():
    _e, a = kos()
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        b = HybridRocketEngine(**ORNEK, port_layout=dict(
            shape='single_circular')).calculate()
    x, y = dict(yapraklar(a)), dict(yapraklar(b))
    assert len(x) > 5000
    fark = [k for k, v in x.items() if isinstance(v, (int, float))
            and not isinstance(v, bool) and 'time_s' not in k
            and not (v == y.get(k) or (v != v and y.get(k) != y.get(k)))]
    assert fark == []
    assert b['grain_design']['port_layout']['shape'] == 'single_circular'


# --- P3: eş dairesel düzen ⟷ motorun eski N portlu yolu (Euler yürüyüşü) ------
def test_equal_ring_matches_the_legacy_port_count_path():
    _e, yeni = kos('halka4')
    _e, eski = kos(port_count=4)
    for ad, tol in (('port_diameter_initial', 2e-3),
                    ('port_diameter_final', 2e-3), ('grain_length', 2e-3),
                    ('chamber_diameter', 2e-3), ('fuel_mass', 2e-3),
                    ('fuel_mass_loaded', 2e-3), ('g_ox_final', 2e-3),
                    ('mdot_f', 2e-3)):
        assert yeni[ad] == pytest.approx(eski[ad], rel=tol), ad
    assert yeni['port_count'] == eski['port_count'] == 4
    # Serbest hacim bütün portları sayar (eskiden N portun biri sayılıyordu).
    assert yeni['l_star_achieved'] == pytest.approx(
        eski['l_star_achieved'], rel=2e-3)


# --- P4: boyuna yürüyüşle bağımsız koşu ----------------------------------------
@pytest.mark.parametrize('duzen', sorted(DUZENLER))
def test_axial_march_gives_the_same_web_and_fuel(duzen):
    e, r = kos(duzen)
    g = e.port_grain
    yasa = hrm.PowerLawModel(e.a, e.n, 'motor', 'motor', 'ox', None, '')
    # Yürüyüşün web sınırı biraz geniş tutulur: kalınlık orada durmasın.
    ps = g.sizing.port_set
    for p in ps.ports:
        p.web_max_m = 1.02 * g.webs_m[p.name]
    try:
        m = hpm.march_hybrid_port(
            ps, g.length_m, e.mdot_ox, e.t_b, e.rho_f, yasa, e.P_c * 1e5,
            n_cells=24, n_steps=120,
            viscosity_pa_s=e._port_split_viscosity()[0], validity_gate='warn')
    finally:
        ps.set_webs(g.webs_m)
    for p in m['ports']:
        w = 1e-3 * float(np.mean(p['web_burned_mm'][-1]))
        assert w == pytest.approx(g.webs_m[p['name']], rel=5e-3), p['name']
    assert m['fuel_burned_kg'] == pytest.approx(r['fuel_mass'], rel=5e-3)


# --- P5, P6: kütleler elle -------------------------------------------------------
@pytest.mark.parametrize('duzen', sorted(DUZENLER))
def test_fuel_masses_by_polygon_offset(duzen):
    """Alanlar çokgen ofsetinden (shapely): port nesnesinin kapalı biçimini
    kullanmayan ikinci yol."""
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    e, r = kos(duzen)
    g = e.port_grain
    tane = Point(0, 0).buffer(500 * g.outer_diameter_m, 512)
    # Tasarım sonu (sabit debili bütçe) ve teslim eğrisinin sonu: sıvı N2O
    # yakıttan önce biter, yayımlanan artık ikincisidir (3.1.0, T3).
    teslim = r['port_history']['web_mm']
    bas, son, son_t = [], [], []
    for p in g.port_set.ports:
        for core in p.cores:
            nok = hpg._discretize(core.pieces, math.pi / 720) \
                if core.pieces else None
            c = Point(1e3 * core.vertices[0].real, 1e3 * core.vertices[0].imag
                      ) if nok is None else Polygon(
                          [(1e3 * z.real, 1e3 * z.imag) for z in nok])
            bas.append(c.buffer(1e3 * p.rho, 256))
            son.append(c.buffer(1e3 * (p.rho + g.webs_m[p.name]), 256))
            son_t.append(c.buffer(1e3 * p.rho + teslim[p.name][-1], 256))
    k = e.rho_f * g.length_m * 1e-6
    yuklu = k * (tane.area - unary_union(bas).area)
    artik = k * tane.difference(unary_union(son)).area
    artik_t = k * tane.difference(unary_union(son_t)).area
    assert artik_t > artik
    assert r['fuel_mass_loaded'] == pytest.approx(yuklu, rel=1e-3)
    assert e.m_f_residual == pytest.approx(artik, rel=2e-3)
    # Teslimde kütle akının, web gerileme hızının sayısal integralidir; ikisi
    # yüklenen yakıtın binde üçü içinde aynı yakıtı bırakır (210 adım; beş
    # düzende ölçülen fark binde 1,7-2,2).
    assert r['fuel_mass_residual_kg'] == pytest.approx(artik_t,
                                                       abs=3e-3 * yuklu)
    assert r['fuel_mass'] == pytest.approx(yuklu - artik, rel=2e-3)
    assert r['fuel_mass_loaded'] == pytest.approx(
        r['fuel_mass'] + e.m_f_residual, rel=1e-9)
    assert r['fuel_mass_loaded'] == pytest.approx(
        r['fuel_mass_consumed_kg'] + r['fuel_mass_residual_kg'], rel=1e-9)


@pytest.mark.parametrize('duzen', sorted(DUZENLER))
def test_fuel_flow_integral_is_the_burned_fuel(duzen):
    e, r = kos(duzen)
    assert trapezoid(e._mdot_f_history, e._time_history) == pytest.approx(
        r['fuel_mass'], rel=1e-3)


# --- P7: tasarım noktası --------------------------------------------------------
@pytest.mark.parametrize('duzen', sorted(DUZENLER))
def test_design_point_is_kept_at_ignition(duzen):
    e, r = kos(duzen)
    assert e._of_history[0] == pytest.approx(6.0, rel=1e-6)
    assert e._thrust_history[0] == pytest.approx(3000.0, rel=1e-6)
    assert e._pc_history[0] == pytest.approx(30.0, rel=1e-6)
    assert r['g_ox_initial'] == pytest.approx(250.0, rel=1e-12)
    # Akış alanı tasarım akısından: elle.
    assert e.port_grain.flow_area_m2(0.0) == pytest.approx(
        r['mdot_ox'] / 250.0, rel=1e-9)


def test_average_of_basis_puts_the_design_ratio_on_the_consumed_mass():
    layout = dict(DUZENLER['vagon6'], of_basis='average')
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        r = HybridRocketEngine(**ORNEK, port_layout=layout).calculate()
    regule = r.get('constant_oxidizer_flow_budget') or r
    assert r['mdot_ox'] * 10.0 / r['fuel_mass'] == pytest.approx(6.0, rel=1e-6)
    assert regule is not None


# --- P8: boşalan tank aynı kesitle ------------------------------------------------
@pytest.mark.parametrize('duzen', sorted(DUZENLER))
def test_tank_blowdown_uses_the_layout_section(duzen):
    e, r = kos(duzen)
    tb = r['tank_blowdown']
    assert tb['mdot_fuel_kg_s'][0] == pytest.approx(r['mdot_f'], rel=1e-3)
    assert tb['thrust_N'][0] == pytest.approx(3000.0, rel=2e-3)
    # Yakıt debisi elle: ρ·L·Σ N·P(w)·a·(ṁ_ox/A)^n, aynı ana ait kalınlıkla.
    g, i = e.port_grain, len(tb['time_s']) // 2
    webs = {ad: 1e-3 * w[i] for ad, w in tb['port_web_mm'].items()}
    A = sum(p.count * p.free_area_m2(webs[p.name]) for p in g.port_set.ports)
    if len(g.port_set.ports) == 1:
        p = g.port_set.ports[0]
        elle = e.rho_f * g.length_m * p.count * p.free_perimeter_m(
            webs[p.name]) * e.a * (tb['mdot_ox_kg_s'][i] / A) ** e.n
        assert tb['mdot_fuel_kg_s'][i] == pytest.approx(elle, rel=2e-3)
    yanan = trapezoid(tb['mdot_fuel_kg_s'], tb['time_s'])
    geometri = e.rho_f * g.length_m * (
        sum(p.count * p.free_area_m2(1e-3 * tb['port_web_mm'][p.name][-1])
            for p in g.port_set.ports) - g.flow_area_m2(0.0))
    assert yanan == pytest.approx(geometri, rel=1e-2)
    for ad, w in tb['port_web_mm'].items():
        assert w[0] == pytest.approx(0.0, abs=1e-9)
        assert max(w) <= 1e3 * g.webs_m[ad] * (1 + 1e-9)


# --- P9: adlı retler ----------------------------------------------------------------
@pytest.mark.parametrize('govde,kod', [
    ('vagon', 'port_layout_invalid'),
    (dict(shape='yildiz'), 'port_layout_shape_unknown'),
    (dict(shape='wagon_wheel', count=6, center_port_ratio=0,
          fillet_radius_mm=3), 'residual_web_required'),
    (dict(shape='circular_ring', count=2.5, center_port_ratio=0,
          residual_web_mm=2), 'port_layout_field_invalid'),
    (dict(shape='circular_ring', count=40, center_port_ratio=0,
          residual_web_mm=2), 'port_layout_field_out_of_range'),
    (dict(shape='double_d', residual_web_mm=2), 'port_layout_field_missing'),
    (dict(shape='double_d', fillet_radius_mm=True, residual_web_mm=2),
     'port_layout_field_invalid'),
    (dict(shape='double_d', fillet_radius_mm=float('nan'), residual_web_mm=2),
     'port_layout_field_invalid'),
    (dict(shape='double_d', fillet_radius_mm=3, residual_web_mm=2, renk=1),
     'port_layout_field_unknown'),
])
def test_bad_layout_is_refused_by_name(govde, kod):
    with pytest.raises(GrainEnvelopeError) as h:
        HybridRocketEngine(**ORNEK, port_layout=govde).calculate()
    k = h.value.invalid_fields[0]
    assert k['reason'] == kod and k['field'].startswith('port_layout')


def test_section_that_cannot_be_built_is_refused_by_name():
    with pytest.raises(GrainEnvelopeError) as h, \
            contextlib.redirect_stdout(io.StringIO()):
        HybridRocketEngine(**ORNEK, port_layout=dict(
            shape='wagon_wheel', count=12, center_port_ratio=0,
            fillet_radius_mm=50, residual_web_mm=2)).calculate()
    assert h.value.invalid_fields[0]['field'] == 'port_layout'


def test_chamber_smaller_than_the_layout_is_refused_with_the_needed_size():
    e, r = kos('vagon6')
    gerek = 1e3 * r['chamber_diameter']
    ek = dict(ORNEK, port_layout=DUZENLER['vagon6'])
    with pytest.raises(GrainEnvelopeError) as h, \
            contextlib.redirect_stdout(io.StringIO()):
        HybridRocketEngine(**ek, chamber_diameter_input=gerek - 5).calculate()
    k = h.value.invalid_fields[0]
    assert k['reason'] == 'grain_envelope_too_small_for_final_ports'
    # Ret, L* döngüsünün ilk turunda düşer; o turun debisi son turunkinden
    # binde birkaç büyüktür, istenen en küçük çap güvenli yanda kalır.
    assert gerek <= k['required_min'] <= gerek + 0.5
    with contextlib.redirect_stdout(io.StringIO()):
        genis = HybridRocketEngine(**ek, chamber_diameter_input=gerek + 20)
        g = genis.calculate()
    assert g['chamber_diameter'] == pytest.approx((gerek + 20) * 1e-3)
    # Kamara büyüyünce ulaşılan L* ve kinetik kayıp biraz değişir; debi de.
    assert g['fuel_mass'] == pytest.approx(r['fuel_mass'], rel=1e-3)
    # Cidara kalan = istenen artık et + kamaranın düzene göre fazlasının yarısı.
    duzen_capi = g['grain_design']['port_layout']['required_outer_diameter_mm']
    assert duzen_capi == pytest.approx(gerek, rel=1e-3)
    assert genis.port_grain.wall_to_case_m() == pytest.approx(
        2e-3 + 0.5e-3 * (gerek + 20 - duzen_capi), abs=1e-6)


# --- P13a: duvar bitti uyarısı ---------------------------------------------------------
def _kodlar(r):
    return {w.get('code'): w for w in r['warnings'] if isinstance(w, dict)}


def test_wall_between_ports_warning():
    ad = 'warn.hybrid.wall_between_ports_gone'
    e, r = kos('halka4')
    u = _kodlar(r)[ad]
    # Ortadaki ada: dört daire birbirine değer; kare − π·r² (kapalı biçim).
    d = r['port_diameter_final']
    ada = d * d * (1 - math.pi / 4)
    assert u['params']['mass_kg'] == pytest.approx(
        e.rho_f * r['grain_length'] * ada, rel=5e-3)
    _e, eski = kos(port_count=4)
    assert _kodlar(eski)[ad]['params']['mass_kg'] == pytest.approx(
        u['params']['mass_kg'], abs=2e-3)
    for duzen in ('vagon6', 'cift_d', 'halka6m', None):
        assert ad not in _kodlar(kos(duzen)[1]), duzen
    assert ad not in _kodlar(kos(port_count=4, residual_web_thickness=3)[1])


# --- P14: porta bağlı alanlar -------------------------------------------------------------
@pytest.mark.parametrize('duzen', sorted(DUZENLER))
def test_published_port_fields_come_from_the_section(duzen):
    e, r = kos(duzen)
    ps, L = e.port_grain.port_set, r['grain_length']
    A0 = sum(p.count * p.free_area_m2(0.0) for p in ps.ports)
    P0 = sum(p.count * p.free_perimeter_m(0.0) for p in ps.ports)
    b = r['grain_design']['port_layout']
    assert b['flow_area_initial_m2'] == pytest.approx(A0, rel=1e-12)
    assert b['burning_area_initial_m2'] == pytest.approx(P0 * L, rel=1e-12)
    assert r['port_diameter_initial'] == pytest.approx(4 * A0 / P0, rel=1e-12)
    # Yüzeyden yakıt: ṁ_f = ρ·S·ṙ (yayımlanan hızla).
    assert e.rho_f * P0 * L * r['regression_rate'] == pytest.approx(
        r['mdot_f'], rel=1e-9)
    ak = r['acoustic_response_threshold'] if 'acoustic_response_threshold' \
        in r else next(v for k, v in yapraklar_dict(r)
                       if k == 'burning_surface_area_m2')
    s = ak['burning_surface_area_m2'] if isinstance(ak, dict) else ak
    assert s == pytest.approx(P0 * L, rel=1e-9)
    # L*: serbest hacim = yarı yanmış port + ön ve art oda.
    yari = {n: 0.5 * w for n, w in e.port_grain.webs_m.items()}
    V = L * sum(p.count * p.free_area_m2(yari[p.name]) for p in ps.ports) + (
        r['pre_chamber_length'] + r['post_chamber_length']
    ) * math.pi / 4 * r['chamber_diameter'] ** 2
    assert r['chamber_volume_actual_m3'] == pytest.approx(V, rel=1e-9)
    assert r['l_star_achieved'] == pytest.approx(
        V / r['throat_area'], rel=1e-9)
    assert b['request']['shape'] == DUZENLER[duzen]['shape']


def yapraklar_dict(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k, v
            yield from yapraklar_dict(v)
    elif isinstance(o, list):
        for v in o:
            yield from yapraklar_dict(v)


# --- bölüşüm: kapalı integral ⟷ yürüyüşün kendi an çözümü --------------------------------
@pytest.mark.parametrize('oran', [0.6, 1.3, 2.0])
def test_flow_split_matches_the_march_snapshot(oran):
    from hrma.analysis import hybrid_grain_sizing as hgs
    ps = hpg.circular_ring(6, 0.03, 0.055, 0.19, 0.03 * oran)
    law = hgs.HTPB_LAWS[0]
    flow = hgs.PortFlow(8e-5, 'ox', 0.3, 920.0)
    G = hgs.split_by_pressure_drop(ps, dict(outer=0.0, center=0.0), 1.2, law,
                                   flow)
    model = hrm.PowerLawModel(law.a_si, law.n, 'x', 'x', 'ox', None, '')
    n = 400
    x = (np.arange(n) + 0.5) * 0.3 / n
    snap = hpm._solve_instant(model, [hpm._PortGeometry(p) for p in ps.ports],
                              [np.zeros(n)] * 2, x, 0.3 / n, 1.2, 3e6, 920.0,
                              8e-5, None, None, None)
    for p, g in zip(ps.ports, snap.g_ox):
        assert G[p.name] == pytest.approx(float(g[0]), rel=1e-4)
    # Payların toplamı bütün debiyi verir.
    assert sum(p.count * p.free_area_m2(0.0) * G[p.name] for p in ps.ports
               ) == pytest.approx(1.2, rel=1e-12)
