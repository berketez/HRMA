"""CFD kullanıcı kapısı (kart SK-3): ``hrma/cfd_validity.py`` ve tüketicileri.

Ölçütler: docs/scofield/raw/OH/V310/cfd-kapilari/OLCUT.md V1-V7. Alanlar küçük
bir ızgarada 1B izantropik durumdan kurulur (test altyapısı, ürün sayısı değil);
uç bir kez gerçek çözücüyle çağrılır.
"""
import copy
import json

import numpy as np
import pytest

from hrma import cfd_validity as cv
from hrma.cfd.euler_core import cons_to_prim_axisym
from hrma.cfd.grid_axisym import build_grid_from_wall
from hrma.cfd.steady import _isentropic_initial_state
from hrma.fea.bridge import extract_thermal_inputs
from hrma.utils import result_validity as rv
from tests.cfd_native.test_ortuk_ortak import SIVI_GAZ, SIVI_KONTUR
from tests.test_d20_fea_cfd_a1 import _cfd_profili, motor  # noqa: F401

GAS = dict(P0=5.0e6, T0=3000.0, gamma=1.2, R=350.0)
P_AMB = 1.0e4


@pytest.fixture()
def kosu():
    """(ızgara, çözücü sözleşmesinde sonuç): tam ses üstü çıkış, yakınsamış."""
    z = np.linspace(0.0, 0.3, 31)
    r = np.where(z < 0.1, 0.05 - 0.2 * z, 0.03 + 0.2 * (z - 0.1))
    grid = build_grid_from_wall(z, r, 8)
    U = _isentropic_initial_state(grid, GAS['P0'], GAS['T0'], GAS['gamma'],
                                  GAS['R'])[0]
    w = cons_to_prim_axisym(U, GAS['gamma'])
    run = {
        'converged': True, 'convergence_status': 'converged',
        'final_residual_of_returned_field': 5.0e-9,
        'scheme_residual_norm': 5.0e-9, 'mass_balance_rel': 1.0e-9,
        'inputs': {'P0_Pa': GAS['P0'], 'T0_K': GAS['T0'],
                   'gamma': GAS['gamma'], 'R_J_kgK': GAS['R'],
                   'tol_res': 1.0e-8, 'boundary_order': 2},
        'outlet_bc': {'subsonic_cells': 0, 'cells_total': 8},
        'viscous': None, 'shock_sensor_cells': 0,
        'fields': {'rho_kg_m3': w[..., 0], 'u_z_m_s': w[..., 1],
                   'u_r_m_s': w[..., 2], 'pressure_Pa': w[..., 3]},
        'section_average': {'z_m': grid.z_centers[:, 0],
                            'mach': np.ones(grid.ni)}}
    return grid, run


def karar(grid, run, **ek):
    arg = dict(ambient_pressure_pa=P_AMB)
    arg.update(ek)
    return cv.assess_run(run, grid=grid, **arg)


# --- V1: tek sözlük --------------------------------------------------------
@pytest.mark.parametrize('converged,durum,beklenen', [
    (True, 'converged', rv.STATE_OK),
    (None, 'not_evaluated', rv.STATE_NOT_EVALUATED),
    (False, 'plateau', rv.STATE_NOT_CONVERGED),
    (False, 'not_converged', rv.STATE_NOT_CONVERGED),
    (False, 'diverged', rv.STATE_NOT_CONVERGED),
    (False, 'wall_star_pressure_nonpositive', rv.STATE_NOT_CONVERGED),
    (True, 'bilinmeyen_durum', rv.STATE_NOT_EVALUATED),
    ('NOT_EVALUATED', 'converged', rv.STATE_NOT_EVALUATED)])
def test_v1_dort_durum_iki_karar(kosu, converged, durum, beklenen):
    grid, run = kosu
    run.update(converged=converged, convergence_status=durum)
    k = karar(grid, run)
    assert k['status'] == beklenen
    assert k['verdict'] == (cv.USABLE if beklenen == rv.STATE_OK
                            else cv.DIAGNOSTIC_ONLY)
    assert bool(k['reasons']) == (beklenen != rv.STATE_OK)


def test_v1_ikinci_sozluk_yok():
    assert {s for s, *_ in cv.REASONS.values()} <= set(rv.SEVERITY)
    # Durum kelimeleri yalnız result_validity'de sınıflanır.
    ortak = {w for w in rv.VOCABULARY if w not in ('ok',)}
    assert not ortak & {k.split('.')[-1] for k in cv.FIELD_REASONS}


def test_v1_kaydi_olmayan_sonuc_kullanilamaz(kosu):
    grid, run = kosu
    del run['converged'], run['convergence_status']
    assert karar(grid, run)['verdict'] == cv.DIAGNOSTIC_ONLY
    assert cv.verdict_of({}) == cv.DIAGNOSTIC_ONLY


# --- V2: tetikler ----------------------------------------------------------
def test_v2_saglam_kosu_usable(kosu):
    grid, run = kosu
    k = karar(grid, run)
    assert (k['verdict'], k['status'], k['reasons']) == (cv.USABLE, 'ok', [])
    assert k['outlet_backflow_cells'] == 0 and k['outlet_cells_total'] == 8
    assert k['final_residual'] == 5.0e-9 and k['mass_imbalance'] == 1.0e-9
    assert all(f['verdict'] == cv.USABLE for ad, f in k['fields'].items()
               if ad not in ('discharge_coefficient_2d', 'isp_ratio_2d_to_1d'))


def test_v2_cikista_geri_akis_sayilir(kosu):
    grid, run = kosu
    uz = run['fields']['u_z_m_s'].copy()
    ur = run['fields']['u_r_m_s'].copy()
    uz[-1, -2:], ur[-1, -2:] = -5.0, 0.0
    run['fields'].update(u_z_m_s=uz, u_r_m_s=ur)
    k = karar(grid, run)
    assert k['outlet_backflow_cells'] == 2
    assert 'cfd.outlet_backflow' in [r['code'] for r in k['reasons']]
    assert k['verdict'] == cv.DIAGNOSTIC_ONLY


@pytest.mark.parametrize('boz', ['basinc', 'giris', 'cikis'])
def test_v2_fiziksel_olmayan_alan_reddedilir(kosu, boz):
    """p > P₀ ya da ters debi: sonlu olsa da sayı değildir. %1 altındaki aşım
    ayrıklaştırma payıdır."""
    grid, run = kosu
    run.update(mass_flow_in_kg_s=4.0, mass_flow_out_kg_s=4.0)
    p = run['fields']['pressure_Pa'].copy()
    p[3, 3] = 1.005 * GAS['P0']
    run['fields']['pressure_Pa'] = p
    assert karar(grid, run)['verdict'] == cv.USABLE
    if boz == 'basinc':
        p[3, 3] = 3.37e16
    else:
        run[{'giris': 'mass_flow_in_kg_s',
             'cikis': 'mass_flow_out_kg_s'}[boz]] = -3.8e12
    k = karar(grid, run)
    assert [r['code'] for r in k['reasons']] == ['cfd.field_unphysical']
    # Bozuk sayı nedenin içinde de ekrana çıkmaz.
    assert not any(h.isdigit() for h in k['reasons'][0]['text']['tr'])
    assert (k['verdict'], k['status']) == (cv.DIAGNOSTIC_ONLY,
                                           rv.STATE_REJECTED)


def test_v2_surtunmesiz_ic_geri_akis_reddedilir(kosu):
    grid, run = kosu
    uz = run['fields']['u_z_m_s'].copy()
    uz[20, :3] = -40.0
    run['fields']['u_z_m_s'] = uz
    k = karar(grid, run)
    assert [r['code'] for r in k['reasons']] == ['cfd.inviscid_backflow']
    # Sürtünmeli koşuda kapalı bölge modelin içindedir.
    run['viscous'] = {'enabled': True}
    assert 'cfd.inviscid_backflow' not in [
        r['code'] for r in karar(grid, run)['reasons']]


def test_v2_ortam_basinci_esigin_iki_yani(kosu):
    grid, run = kosu
    esik = karar(grid, run)['normal_shock_limit_pa']
    p_cikis = float(run['fields']['pressure_Pa'][-1].mean())
    assert esik > 2.0 * p_cikis
    assert karar(grid, run, ambient_pressure_pa=0.99 * esik)[
        'verdict'] == cv.USABLE
    k = karar(grid, run, ambient_pressure_pa=1.01 * esik)
    assert [r['code'] for r in k['reasons']] == ['cfd.ambient_not_applied']
    # Geri basınç ses üstü çıkışa uygulanmaz: aynı kural.
    k = karar(grid, run, back_pressure_pa=1.01 * esik)
    assert [r['code'] for r in k['reasons']] == ['cfd.ambient_not_applied']


def test_v2_ayrilma_ongorulurse_dolu_akis_kullanilamaz(kosu):
    grid, run = kosu
    ayrik = {'applicable': True, 'separated': True, 'separation_z_m': 0.21,
             'criterion': 'summerfield'}
    k = karar(grid, run, separation=ayrik)
    assert [r['code'] for r in k['reasons']] == ['cfd.separation_not_solved']
    assert '210' in k['reasons'][0]['text']['tr']
    for s in (dict(ayrik, separated=False), dict(ayrik, applicable=False), None):
        assert karar(grid, run, separation=s)['verdict'] == cv.USABLE


def test_v2_kutle_dengesizligi_ve_capasiz_cikis(kosu):
    grid, run = kosu
    run['mass_balance_rel'] = 2.0 * cv.MASS_IMBALANCE_LIMIT
    assert [r['code'] for r in karar(grid, run)['reasons']] == [
        'cfd.mass_imbalance']
    run['mass_balance_rel'] = 0.0
    run['outlet_bc']['subsonic_cells'] = 3
    assert [r['code'] for r in karar(grid, run)['reasons']] == [
        'cfd.outlet_pressure_missing']
    assert karar(grid, run, back_pressure_pa=2.0e4)['verdict'] == cv.USABLE


@pytest.mark.parametrize('boz', ['alan_yok', 'nan', 'eksi_basinc', 'gamma_yok',
                                 'ortam_yok', 'izgara_yok', 'denge_yok'])
def test_v2_eksik_ya_da_bozuk_girdi_iyimser_okunmaz(kosu, boz):
    grid, run = kosu
    ek = {}
    if boz == 'alan_yok':
        del run['fields']['u_r_m_s']
    elif boz in ('nan', 'eksi_basinc'):
        p = run['fields']['pressure_Pa'].copy()
        p[3, 3] = np.nan if boz == 'nan' else -1.0
        run['fields']['pressure_Pa'] = p
    elif boz == 'gamma_yok':
        del run['inputs']['gamma']
    elif boz == 'ortam_yok':
        ek['ambient_pressure_pa'] = None
    elif boz == 'izgara_yok':
        grid = None
    else:
        run['mass_balance_rel'] = float('nan')
    assert karar(grid, run, **ek)['verdict'] == cv.DIAGNOSTIC_ONLY


# --- V3: dik şok bağıntısı -------------------------------------------------
def test_v3_naca_1135_tablosu():
    # M = 2, γ = 1,4: NACA Report 1135 Tablo II, p2/p1 = 4,5.
    a = np.array([[1.0, 0.0], [3.0, 0.0]])
    p, rho, g = np.full((1, 2), 1.0e5), np.full((1, 2), 1.2), 1.4
    uz = 2.0 * np.sqrt(g * p / rho)
    p2 = cv.normal_shock_exit_pressure(p, uz, 0.0 * uz, rho, a, g)
    assert p2 == pytest.approx(4.5e5, rel=1e-12)
    assert cv.normal_shock_exit_pressure(p, 0.4 * uz, 0.0 * uz, rho, a,
                                         g) is None


# --- metin -----------------------------------------------------------------
def test_metinler_iki_dilde_ve_dolu(kosu):
    grid, run = kosu
    run.update(converged=False, convergence_status='plateau')
    r = karar(grid, run)['reasons'][0]
    assert r['fallback'] == r['text']['en'] and r['severity'] == 'warning'
    assert '5,0e-09' in r['text']['tr'] and '5.0e-09' in r['text']['en']
    for _, tr, en in cv.REASONS.values():
        assert tr and en and tr != en
        assert not any(k in tr for k in ('lüle', 'Lüle'))
    json.dumps(karar(grid, run))


# --- V4: tüketiciler -------------------------------------------------------
@pytest.mark.parametrize('tuketici', sorted(rv.CONSUMERS))
def test_v4_ayni_karar_her_tuketicide(kosu, tuketici):
    grid, run = kosu
    iyi = {'converged': True, 'convergence_status': 'converged'}
    kotu = dict(iyi)          # çözücü "yakınsadı" diyor, kapı "geri akış var"
    iyi['validity'] = cv._stamp(karar(grid, run))
    run['fields']['u_z_m_s'] = -run['fields']['u_z_m_s']
    run['fields']['u_r_m_s'] = -run['fields']['u_r_m_s']
    kotu['validity'] = cv._stamp(karar(grid, run))
    assert cv.verdict_of(iyi) == cv.USABLE
    assert cv.verdict_of(kotu) == cv.DIAGNOSTIC_ONLY
    assert cv.gate(iyi, tuketici).action == rv.ALLOW
    eylem = cv.gate({'cfd': kotu}, tuketici).action
    assert eylem == (rv.MARK if tuketici == 'chart' else rv.BLOCK)


def _hukumlu(profil, verdict, alan):
    return dict(profil, result_validity={
        'verdict': verdict, 'status': 'ok' if verdict == cv.USABLE
        else 'rejected', 'reasons': [],
        'fields': {'wall_heat_flux': alan}})


def test_v4_isil_fea_koprusu_diagnostic_profili_reddeder(motor):  # noqa: F811
    p = _cfd_profili()
    ok = {'verdict': cv.USABLE, 'reasons': [], 'notes': []}
    not_ = cv._field_note('cfd.wall_heat_flux_unverified')
    kapali = {'verdict': cv.DIAGNOSTIC_ONLY, 'reasons': [not_['code']],
              'notes': [not_]}
    assert extract_thermal_inputs(
        motor, axial_profile=_hukumlu(p, cv.USABLE, ok))['status'] == 'ok'
    for bozuk in (_hukumlu(p, cv.DIAGNOSTIC_ONLY, ok),
                  _hukumlu(p, cv.USABLE, kapali),
                  _hukumlu(p, cv.USABLE, {}),
                  dict(p, solution_basis={'converged': False}),
                  dict(p, solution_basis={'converged': None}),
                  dict(p, solution_basis=None)):
        r = extract_thermal_inputs(motor, axial_profile=bozuk)
        assert r['status'] != 'ok'
        assert r['warning']['code'] == 'warn.fea.cfd_diagnostic_only'
        assert r['missing'] == ['axial_profile.result_validity']


def test_v4_bartz_profili_kapidan_etkilenmez():
    assert cv.wall_profile_refusal({'source': 'bartz'}) is None
    assert cv.wall_profile_refusal({'x_mm': [0, 1]}) is None


# --- alan hükümleri ve K15 -------------------------------------------------
def test_k15_duvar_isisi_her_zaman_kapali(kosu):
    grid, run = kosu
    run['viscous'] = {'wall_y_plus_max': 0.5}
    f = karar(grid, run)['fields']
    assert f['wall_heat_flux']['verdict'] == cv.DIAGNOSTIC_ONLY
    assert f['wall_heat_flux']['reasons'] == ['cfd.wall_heat_flux_unverified']
    assert f['wall_shear']['verdict'] == cv.USABLE
    run['viscous']['wall_y_plus_max'] = 190.0
    f = karar(grid, run)['fields']
    assert f['wall_shear']['reasons'] == ['cfd.wall_not_resolved']
    assert f['mass_flow']['verdict'] == cv.USABLE
    run['viscous'] = None
    assert 'wall_heat_flux' not in karar(grid, run)['fields']


# --- V5: uç ----------------------------------------------------------------
@pytest.fixture(scope='module')
def uc_yaniti():
    from hrma.app import app
    asil, once = cv.attach, {}

    def gozle(cfd, run, **k):
        once['anahtar'] = set(cfd)
        once['kopya'] = copy.deepcopy(cfd)
        return asil(cfd, run, **k)
    cv.attach = gozle
    try:
        r = app.test_client().post('/api/cfd/nozzle', json=dict(
            nozzle_contour={'points': [list(map(float, p))
                                       for p in SIVI_KONTUR]},
            P0_Pa=SIVI_GAZ['P0'], T0_K=SIVI_GAZ['T0'],
            gamma=SIVI_GAZ['gamma'], R_J_per_kgK=SIVI_GAZ['R'],
            P_ambient_Pa=101325.0))
    finally:
        cv.attach = asil
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_json()['cfd'], once


YENI_ALANLAR = {
    'result_validity', 'validity', 'outlet_backflow_cells',
    'resolution_statement', 'section_mach', 'nozzle_performance_2d',
    'nozzle_constants_1d'} | {
    f'{ad}{ek}' for ad in ('discharge_coefficient_2d', 'isp_ratio_2d_to_1d')
    for ek in ('', '_gci_percent', '_order_observed', '_status')}


def test_v5_uc_yalniz_yeni_alan_ekler(uc_yaniti):
    from hrma.app import sanitize_json_values
    cfd, once = uc_yaniti
    assert set(cfd) - once['anahtar'] == YENI_ALANLAR
    eski = json.loads(json.dumps(sanitize_json_values(once['kopya'])))
    assert {k: cfd[k] for k in eski} == eski


def test_v5_sivi_ornegi_usable_ve_kapi_acik(uc_yaniti):
    cfd, _ = uc_yaniti
    k = cfd['result_validity']
    assert (k['verdict'], k['reasons']) == (cv.USABLE, [])
    assert cfd['outlet_backflow_cells'] == 0
    assert cv.gate(cfd, 'step') and cfd['validity']['status'] == 'ok'
    s = cfd['section_mach']['exit']
    assert s['mach'] < s['mach_volume_weighted']
    assert cfd['nozzle_constants_1d']['discharge_coefficient_used'] == 0.98


def test_kapi_hesabi_dusunce_kosu_kaybolmaz(kosu):
    grid, run = kosu
    run['inputs']['gamma'] = None
    cfd = cv.attach({}, run, grid=grid, contour=[[0, 1], [1, 1]],
                    throat_radius_m=0.03, ambient_pressure_pa=P_AMB)
    assert cfd['result_validity']['verdict'] == cv.DIAGNOSTIC_ONLY
    assert cfd['nozzle_performance_2d']['status'] == 'not_evaluated'
    assert cfd['discharge_coefficient_2d'] is None


def test_ses_alti_cikista_itki_aileyle_kiyaslanmaz(kosu, monkeypatch):
    from hrma import cfd_section_mach as sm
    grid, run = kosu
    monkeypatch.setattr(sm, 'resolution_statement', lambda *a, **k: {
        'quantities': {n: {'value': 1.0, 'uncertainty_percent': 0.1,
                           'order_observed': 2.0, 'status': 'ok'}
                       for n in sm.STUDY_QUANTITIES}})
    arg = dict(grid=grid, contour=None, throat_radius_m=0.03,
               ambient_pressure_pa=P_AMB, back_pressure_pa=2.0e4)
    y = cv.attach({}, run, **arg)['resolution_statement']
    assert 'thrust_vacuum_n' in y['published_grid']
    run['outlet_bc']['subsonic_cells'] = 2
    y = cv.attach({}, run, **arg)['resolution_statement']
    assert set(y['published_grid']) == {'mass_flow_kg_s',
                                        'discharge_coefficient_2d'}
    assert y['published_grid_includes_friction'] is False
