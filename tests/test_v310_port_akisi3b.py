"""Portların içi 3B akış vakası (hrma/cfd3d/ports3d.py).

Ölçütler: docs/scofield/raw/OH/V310/son-hibrit-port/KABUL.md, A1-A7.
Kapalı hesap burada AYRI yazılmış korunum denklemleriyle sınanır; çözücü
koşusu yalnız yerel çekirdek varsa yapılır.
"""
import contextlib
import io
import json
import math

import pytest

from hrma import cfd_native
from hrma.cfd3d import ports3d, run3d
from hrma.engines.hybrid_rocket_engine import HybridRocketEngine

ORNEK = dict(thrust=3000, burn_time=10, of_ratio=6.0, chamber_pressure=30,
             oxidizer_type='n2o', fuel_type='htpb', initial_gox=250,
             eta_c_star=0.89)
DUZEN = {
    'vagon': {'shape': 'wagon_wheel', 'count': 6, 'center_port_ratio': 1,
              'fillet_radius_mm': 3, 'residual_web_mm': 2},
    'vagon_merkezsiz': {'shape': 'wagon_wheel', 'count': 6,
                        'center_port_ratio': 0, 'fillet_radius_mm': 3, 'residual_web_mm': 2},
    'halka': {'shape': 'circular_ring', 'count': 6,
              'center_port_ratio': 0, 'residual_web_mm': 2},
    'halka_merkezli': {'shape': 'circular_ring', 'count': 6,
                       'center_port_ratio': 1, 'residual_web_mm': 2},
    'cift_d': {'shape': 'double_d', 'fillet_radius_mm': 3,
               'residual_web_mm': 2},
}
_BELLEK = {}


def istek(ad, **ek):
    if ad not in _BELLEK:
        with contextlib.redirect_stdout(io.StringIO()):
            _BELLEK[ad] = HybridRocketEngine(
                **ORNEK, port_layout=DUZEN.get(ad)).calculate()
    m = _BELLEK[ad]
    g = m['grain_design']
    return dict({
        'nozzle_contour': m['nozzle_contour'],
        'P0_Pa': m['chamber_pressure'] * 1e5,
        'T0_K': m['chamber_temperature'], 'gamma': m['gamma'],
        'R_J_per_kgK': 8314.462618 / m['molecular_weight'],
        'case': 'ports', 'level': 'coarse', 'stage': 'start',
        'grain': {
            'port_layout': g.get('port_layout'),
            'port_count': m['port_count'],
            'post_chamber_length_mm': 1e3 * m['post_chamber_length'],
            **{k: g[k] for k in (
                'grain_outer_diameter_mm', 'port_diameter_initial_mm',
                'port_diameter_final_mm', 'grain_length_mm')}}}, **ek)


# --- kapalı hesap ----------------------------------------------------------------
@pytest.mark.parametrize('oran', [1.6, 3.0, 5.0])
def test_closed_form_satisfies_the_conservation_laws(oran):
    """Kütle, momentum (taban basıncı = port basıncı), enerji ve boğulma,
    yoğunluk ve hızla baştan yazılarak."""
    k, R, P0, T0 = 1.17, 323.0, 30e5, 3279.0
    A_t, A_c = math.pi * 0.015 ** 2, math.pi * 0.08 ** 2
    A_p = oran * A_t
    q = ports3d.one_dimensional(A_p, A_c, A_t, dict(gamma=k, R=R, P0=P0,
                                                    T0=T0))
    cp = k * R / (k - 1.0)
    p1 = P0 - q['port_pressure_drop_pa']
    T1 = T0 * (p1 / P0) ** ((k - 1.0) / k)
    u1 = math.sqrt(2.0 * cp * (T0 - T1))
    assert p1 / (R * T1) * u1 * A_p == pytest.approx(q['mass_flow_kg_s'],
                                                     rel=1e-9)
    assert u1 / math.sqrt(k * R * T1) == pytest.approx(q['port_mach'],
                                                       rel=1e-9)
    # Art oda: toplam basınçtan statik duruma, sonra momentum dengesi.
    P02 = P0 - q['mixing_loss_pa']
    akis = lambda T: (P02 * (T / T0) ** (k / (k - 1.0)) / (R * T)    # noqa: E731
                      * math.sqrt(2.0 * cp * (T0 - T)) * A_c)
    a, b = 0.95 * T0, T0 * (1 - 1e-13)
    for _ in range(200):
        c = 0.5 * (a + b)
        a, b = (c, b) if akis(c) > q['mass_flow_kg_s'] else (a, c)
    p2, u2 = P02 * (a / T0) ** (k / (k - 1.0)), math.sqrt(2 * cp * (T0 - a))
    sol = p1 * A_c + q['mass_flow_kg_s'] * u1
    assert p2 * A_c + q['mass_flow_kg_s'] * u2 == pytest.approx(sol, rel=1e-9)
    gam = math.sqrt(k) * (2 / (k + 1)) ** ((k + 1) / (2 * (k - 1)))
    assert q['mass_flow_kg_s'] == pytest.approx(
        gam * P02 * A_t / math.sqrt(R * T0), rel=1e-9)
    assert 0 < q['mixing_loss_pa'] < q['port_pressure_drop_pa']


# --- kesit: motorun kendi portları ----------------------------------------------------
@pytest.mark.parametrize('ad', ['yok', 'halka', 'vagon', 'vagon_merkezsiz'])
@pytest.mark.parametrize('an', ['start', 'half'])
def test_mesh_ports_have_the_area_of_the_motor(ad, an):
    """Ağın port girişindeki alan = motorun port alanı (kutupsal kesitin
    çokgen eksiği dışında)."""
    from hrma.cfd3d import mesh3d as m3
    v = ports3d.read_case(istek(ad, stage=an))
    g = _BELLEK[ad]['grain_design']
    toplam = sum(p['count'] * p['area_m2'] for p in v['ports'])
    if an == 'start':
        beklenen = (g['port_layout']['flow_area_initial_m2'] if ad != 'yok'
                    else math.pi / 4e6 * g['port_diameter_initial_mm'] ** 2)
        assert toplam == pytest.approx(beklenen, rel=1e-9)
    else:
        ilk = ports3d.read_case(istek(ad))
        assert toplam > 1.2 * sum(p['count'] * p['area_m2']
                                  for p in ilk['ports'])
    mesh = ports3d.build_mesh(v)
    alan = 0.0
    for p in mesh['patches']:
        if p['name'].startswith('port_inlet'):
            S = m3.face_vectors(mesh['blocks'][p['block']]['nodes'][:2])[0][0]
            alan += abs(float(S[..., 0].sum()))
    assert alan * mesh['meta']['sector'] == pytest.approx(toplam, rel=0.012)


@pytest.mark.parametrize('ad', ['halka', 'vagon', 'vagon_merkezsiz'])
@pytest.mark.parametrize('an', ['start', 'half'])
def test_medium_mesh_is_finer_than_coarse(ad, an):
    """İki düzey aynı ağı verirse kullanıcı "orta"yı boşuna bekler (vagon, yarı
    yanma: ikisi de 41 683 hücreydi)."""
    from hrma.cfd3d import mesh3d as m3
    kaba, orta = (m3.cell_count(ports3d.build_mesh(ports3d.read_case(
        istek(ad, stage=an, level=d)))) for d in ('coarse', 'medium'))
    assert orta > 1.5 * kaba


# --- karışma modeli (birden çok port) --------------------------------------------------
@pytest.mark.parametrize('ad,model', [
    ('yok', 'inviscid'), ('halka', 'turbulent_mixing'),
    ('vagon', 'turbulent_mixing'), ('vagon_merkezsiz', 'turbulent_mixing')])
def test_model_follows_the_number_of_ports(ad, model):
    assert ports3d.read_case(istek(ad))['model'] == model


def test_eddy_viscosity_carries_the_momentum_of_the_port_jet():
    """μ_t'den r½U₀ geri okunur; benzeşim profilinin momentumu SAYISAL integralle
    port jetinin ρU²A'sına eşit çıkmalı."""
    v = ports3d.read_case(istek('halka'))
    k, R, P0, T0 = (v['gas'][a] for a in ('gamma', 'R', 'P0', 'T0'))
    alan = v['ports'][0]['area_m2']
    kapali = ports3d.one_dimensional(
        6 * alan, math.pi * v['contour'][0, 1] ** 2,
        math.pi * v['contour'][:, 1].min() ** 2, v['gas'])
    p = P0 - kapali['port_pressure_drop_pa']
    T = T0 * (p / P0) ** ((k - 1) / k)
    rho = p / (R * T)
    u = kapali['mass_flow_kg_s'] / (6 * alan * rho)
    carpim = ports3d.eddy_viscosity(v, kapali) / (rho * 0.028)     # r½·U₀
    a, n, son = math.sqrt(2.0) - 1.0, 200000, 60.0
    h = son / n                                  # U(r½) = U₀/2: a'nın tanımı
    assert (1 + a) ** -2 == pytest.approx(0.5, rel=1e-12)
    integral = h * sum((i + 0.5) * h * (1 + a * ((i + 0.5) * h) ** 2) ** -4
                       for i in range(n))
    assert 2 * math.pi * carpim ** 2 * integral == pytest.approx(
        u * u * alan, rel=1e-6)


def _sahte_kosu(monkeypatch, ad, yakinsadi=True, pay_kaymasi=0.0):
    """Çözücüsüz koşu: ölçü kapalı hesaptan gelir, yanıtın KURULUŞU sınanır."""
    monkeypatch.setattr(run3d, 'load_native', lambda: None)
    monkeypatch.setattr(run3d, 'set_threads', lambda *a: 1)
    cagri = []

    def coz(tur):
        def f(native, mesh, case, closed, progress, butce):
            cagri.append((tur, butce))
            return None, dict(U=[], converged=yakinsadi, reason='x',
                              residual=1e-6, calls_total=1, cfl_caps=[],
                              history_total=[[1, 1e-6]])
        return f

    def olc(solver, mesh, U, case):
        k = ports3d.one_dimensional(
            sum(p['count'] * p['area_m2'] for p in case['ports']),
            math.pi * case['contour'][0, 1] ** 2,
            math.pi * mesh['meta']['r_throat_m'] ** 2, case['gas'])
        A = sum(p['count'] * p['area_m2'] for p in case['ports'])
        return {'mass_flow_kg_s': k['mass_flow_kg_s'], 'mass_balance_rel': 0.0,
                'mixing_loss_pa': k['mixing_loss_pa'], 'ports': {
                    p['name']: {'share': p['area_m2'] / A * (1 + pay_kaymasi),
                                'flow_kg_s': 1.0, 'pressure_drop_pa':
                                k['port_pressure_drop_pa']}
                    for p in case['ports']}}
    monkeypatch.setattr(ports3d, 'solve_mixing', coz('karisma'))
    monkeypatch.setattr(ports3d, 'solve_inviscid', coz('surtunmesiz'))
    monkeypatch.setattr(ports3d, 'measure', olc)
    return ports3d.run(istek(ad)), cagri


@pytest.mark.parametrize('ad', ['yok', 'halka', 'vagon'])
def test_answer_names_the_model_that_was_solved(monkeypatch, ad):
    r, cagri = _sahte_kosu(monkeypatch, ad)
    cok = ad != 'yok'
    assert [c[0] for c in cagri] == ['karisma' if cok else 'surtunmesiz']
    assert r['model'] == ('turbulent_mixing' if cok else 'inviscid')
    # Çözülmeyen yazılır: çok portta viskozite vardır, duvar sürtünmesi yoktur.
    assert ('wall_friction' in r['not_modelled']) is cok
    assert ('viscosity' in r['not_modelled']) is not cok
    assert (r['eddy_viscosity_pa_s'] is not None) is cok
    # Karışma kaybı girdap modeline bağlı: çok portta sayı yazılmaz.
    assert (r['mixing_loss_pa'] is None) is cok
    assert all(p['share'] is not None for p in r['ports'])


def test_unequal_ports_at_mid_burn_are_refused_before_the_run(monkeypatch):
    """Ölçülen koşu kapıdan geçmedi; kullanıcı beklemeden adlı ret alır."""
    monkeypatch.setattr(run3d, 'load_native', lambda: pytest.fail('koştu'))
    r = ports3d.run(istek('vagon', stage='half'))
    assert r['status'] == 'rejected'
    assert (r['refused']['code'], r['refused']['field']) == (
        'unequal_ports_late', 'stage')
    for ad, an in (('halka', 'half'), ('yok', 'half'), ('vagon', 'start')):
        ports3d.refuse_unverified(ports3d.read_case(istek(ad, stage=an)))


@pytest.mark.parametrize('ek', [dict(yakinsadi=False), dict(pay_kaymasi=.011)])
def test_many_port_run_outside_its_gate_gives_no_number(monkeypatch, ek):
    r, _cagri = _sahte_kosu(monkeypatch, 'vagon', **ek)
    assert r['gate']['verdict'] == ('outside_band' if 'pay_kaymasi' in ek
                                    else 'not_converged')
    assert r['mass_flow_kg_s'] is None and r['field'] is None
    assert all(p['share'] is None and p['pressure_drop_pa'] is None
               and p['flow_kg_s'] is None for p in r['ports'])


@pytest.mark.parametrize('ad', ['cift_d', 'halka_merkezli'])
def test_layout_without_a_mesh_is_refused_by_name(ad):
    r = ports3d.run(istek(ad))
    assert r['status'] == 'rejected'
    assert r['refused']['code'] == 'port_layout_not_meshed'


def test_two_equal_ports_are_refused_by_name():
    g = istek('yok')
    g['grain'] = dict(g['grain'], port_count=2)
    assert ports3d.run(g)['refused']['code'] == 'port_layout_not_meshed'


@pytest.mark.parametrize('alan,deger', [
    ('grain_length_mm', None), ('grain_length_mm', -1),
    ('post_chamber_length_mm', float('nan')), ('grain_outer_diameter_mm', 'x')])
def test_bad_grain_field_is_refused_with_its_name(alan, deger):
    g = istek('halka')
    g['grain'] = dict(g['grain'], **{alan: deger})
    r = ports3d.run(g)
    assert r['refused']['field'] == 'grain.' + alan


# --- kapı ---------------------------------------------------------------------------
def _olcu(pay=(0.146367, 0.121798), dusum=(12000.0, 12000.0), kutle=0.0,
          debi=1.0):
    vaka = {'ports': [dict(name='slice', count=6, area_m2=0.146367),
                      dict(name='center', count=1, area_m2=0.121798)]}
    kapali = {'mass_flow_kg_s': 1.0, 'port_pressure_drop_pa': 12000.0}
    bul = {'mass_flow_kg_s': debi, 'mass_balance_rel': kutle, 'ports': {
        n: dict(share=s, pressure_drop_pa=d, flow_kg_s=s)
        for n, s, d in zip(('slice', 'center'), pay, dusum)}}
    return bul, kapali, vaka


@pytest.mark.parametrize('ek,satir', [
    ({}, None), (dict(kutle=1.1e-3), 'mass_balance'),
    (dict(debi=1.031), 'mass_flow'),
    (dict(pay=(0.146367, 0.1232)), 'share'),
    (dict(dusum=(12000.0, 14500.0)), 'pressure_drop')])
def test_gate_catches_each_quantity(ek, satir):
    h = ports3d.judge(*_olcu(**ek), True)
    kotu = {r['name'] for r in h['rows'] if not r['within_band']}
    assert kotu == ({satir} if satir else set())
    assert h['verdict'] == ('outside_band' if satir else 'within_band')
    assert ports3d.judge(*_olcu(**ek), False)['verdict'] == 'not_converged'


def test_bands_are_the_written_criteria():
    assert (ports3d.MASS_BALANCE_BAND, ports3d.SHARE_BAND,
            ports3d.MASS_FLOW_BAND, ports3d.PRESSURE_DROP_BAND) == (
                1e-3, 0.01, 0.03, 0.20)


# --- uç --------------------------------------------------------------------------------
def test_job_target_picks_the_case(tmp_path, monkeypatch):
    from hrma import api_akis
    monkeypatch.setattr(run3d, 'run', lambda *a, **k: {'status': 'ok',
                                                       'kim': 'nozzle'})
    monkeypatch.setattr(ports3d, 'run', lambda *a, **k: {'status': 'ok',
                                                         'kim': 'ports'})
    for g, kim in (({}, 'nozzle'), ({'case': 'ports'}, 'ports')):
        r = api_akis.run_flow3d(g, None)
        assert (r['http_status'], r['result']['kim']) == (200, kim)
    assert r['result']['frame']['origin'] == 'grain aft face'
    r = api_akis.run_flow3d({'case': 'x'}, None)
    assert r['http_status'] == 422
    assert r['result']['refused']['field'] == 'case'


# --- çözücü ---------------------------------------------------------------------------
@pytest.mark.skipif(not cfd_native.available('cfd'),
                    reason='yerel CFD çekirdeği yok')
def test_single_port_run_passes_its_gate(tmp_path):
    yol = tmp_path / 'alan.bin'
    r = ports3d.run(istek('yok'), field_path=str(yol))
    json.dumps(r, allow_nan=False)
    assert r['status'] == 'ok', r['convergence']['reason']
    assert r['gate']['verdict'] == 'within_band', r['gate']['rows']
    p, = r['ports']
    assert p['share'] == pytest.approx(1.0, abs=1e-12)
    # Bernoulli'nin sıkıştırılabilir karşılığı, elle: Δp = P0·(1 − p/P0).
    assert p['pressure_drop_pa'] == pytest.approx(
        r['closed_form']['port_pressure_drop_pa'], rel=0.2)
    assert yol.stat().st_size == 4 * r['field']['values']
    mach = r['field']['range']['mach']
    assert mach[0] >= 0 and mach[1] > 1.0      # boğazın ardı ses üstü


@pytest.mark.skipif(not cfd_native.available('cfd'),
                    reason='yerel CFD çekirdeği yok')
def test_many_port_run_passes_its_gate(tmp_path):
    """Vagon tekeri, ateşleme: dilim ve merkez portu."""
    yol = tmp_path / 'alan.bin'
    r = ports3d.run(istek('vagon'), field_path=str(yol),
                    time_budget_s=900.0)
    json.dumps(r, allow_nan=False)
    assert r['status'] == 'ok', r['convergence']['reason']
    assert r['gate']['verdict'] == 'within_band', r['gate']['rows']
    pay = {p['name']: p for p in r['ports']}
    assert 6 * pay['slice']['share'] + pay['center']['share'] == \
        pytest.approx(1.0, abs=1e-12)
    alan = {n: p['area_mm2'] for n, p in pay.items()}
    toplam = 6 * alan['slice'] + alan['center']
    for n, p in pay.items():                    # elle: eşit hız, pay = alan payı
        assert p['share'] == pytest.approx(alan[n] / toplam, rel=0.01)
    assert r['model'] == 'turbulent_mixing' and r['eddy_viscosity_pa_s'] > 0
    assert 'wall_friction' in r['not_modelled']
    assert r['mixing_loss_pa'] is None          # girdap modeline bağlı
    assert yol.stat().st_size == 4 * r['field']['values']


@pytest.mark.skipif(not cfd_native.available('cfd'),
                    reason='yerel CFD çekirdeği yok')
def test_run_that_fails_the_gate_publishes_no_number(monkeypatch, tmp_path):
    monkeypatch.setattr(run3d, 'RESIDUAL_TOLERANCE', 1e-30)
    yol = tmp_path / 'alan.bin'
    r = ports3d.run(istek('yok'), field_path=str(yol), time_budget_s=2.0)
    assert r['status'] == 'not_converged'
    assert r['field'] is None and not yol.exists()
    assert r['mass_flow_kg_s'] is None and r['mixing_loss_pa'] is None
    for p in r['ports']:
        assert p['share'] is None and p['pressure_drop_pa'] is None
    assert all(q['value'] is None for q in r['gate']['rows'])
