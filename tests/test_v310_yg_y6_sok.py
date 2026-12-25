"""Geri basınçla nozul içine giren şok (``hrma/cfd_shock.py``, kulvar Y6).

Ölçüt: şok yeri 1B dik şokla ıraksak boyun %5'i içinde; debi geri basınçsız
çözümünkiyle aynı; kalıntı C++ çekirdeğin KENDİ kalıntı işleviyle 1e-8 altında;
çözülemeyen girdide sayı yok, neden var. 1B şok yeri burada ayrıca yazıldı
(ürünün 1B çözücüsü çağrılmaz).
"""
import math

import numpy as np
import pytest

from hrma import cfd_shock as cs
from hrma import cfd_validity as cv
from hrma.cfd import euler_core as ec
from hrma.cfd.grid_axisym import build_grid_from_wall
from tests.cfd_native.test_ortuk_ortak import SIVI_GAZ, SIVI_KONTUR

GAZ = {k: SIVI_GAZ[k] for k in ('P0', 'T0', 'gamma', 'R')}


@pytest.fixture(scope='module')
def ag():
    k = np.asarray(SIVI_KONTUR, dtype=float)
    i = int(np.argmin(k[:, 1]))
    n = int(round(60 * (k[i, 0] - k[0, 0]) / (k[-1, 0] - k[0, 0])))
    z = np.concatenate([np.linspace(k[0, 0], k[i, 0], n + 1),
                        np.linspace(k[i, 0], k[-1, 0], 61 - n)[1:]])
    return build_grid_from_wall(z, np.interp(z, k[:, 0], k[:, 1]), 12)


@pytest.fixture(scope='module')
def cekirdek():
    from hrma.cfd_native import NotAvailable, load
    try:
        return load('cfd')
    except NotAvailable as exc:
        pytest.skip(f'derlenmiş çekirdek yok: {exc.code}')


@pytest.fixture(scope='module')
def soklu(ag, cekirdek):
    return cs.solve_shocked(ag, Pb=0.4 * GAZ['P0'], **GAZ)


def bir_boyut_sok(ag, oran):
    """NACA Report 1135, Denk. 44, 80, 99: çıkış basıncı oran·P₀ olan dik şok."""
    g = GAZ['gamma']
    z, r = np.asarray(ag.Z)[:, -1], np.asarray(ag.R)[:, -1]
    b = int(np.argmin(r))

    def alan(m):
        return (2 / (g + 1) * (1 + (g - 1) / 2 * m * m)) ** (
            (g + 1) / (2 * (g - 1))) / m

    def ikiye(f, a, c):
        for _ in range(200):
            o = 0.5 * (a + c)
            a, c = (o, c) if f(a) * f(o) > 0 else (a, o)
        return 0.5 * (a + c)

    def cikis(m1):
        p02 = ((g + 1) * m1 ** 2 / ((g - 1) * m1 ** 2 + 2)) ** (g / (g - 1)) \
            * ((g + 1) / (2 * g * m1 ** 2 - (g - 1))) ** (1 / (g - 1))
        m = ikiye(lambda q: alan(q) - (r[-1] / r[b]) ** 2 * p02, 1e-4, 1.0)
        return p02 / (1 + (g - 1) / 2 * m * m) ** (g / (g - 1))
    m1 = ikiye(lambda q: cikis(q) - oran, 1.0 + 1e-9, 6.0)
    return float(np.interp(alan(m1), (r[b:] / r[b]) ** 2, z[b:])), z[-1] - z[b]


@pytest.mark.parametrize('mertebe', [1, 2])
def test_sema_cekirdekle_ve_python_kalintisiyla_ayni(ag, cekirdek, mertebe):
    """Rastgele bozulmuş şoklu alanda: HLL yüzleri dahil C++ kalıntısı; HLL
    yüzleri çıkarılınca ``residual_axisym``."""
    Pb = 0.4 * GAZ['P0']
    one, icte = cs.shock_in_nozzle(ag, Pb=Pb, **GAZ)
    assert icte
    U = cs.one_dimensional_field(ag, one, GAZ['gamma'], GAZ['R'])
    U = U * (1 + 0.02 * np.random.default_rng(3).standard_normal(U.shape))
    s = cs.FrozenShockScheme(ag, Pb=Pb, boundary_order=mertebe, **GAZ)
    R = s.freeze(U).residual(U)[0]
    assert int((s.phi <= 0).sum()) > 0
    C = cekirdek.solver.AxisymSolver(
        ag, Pb=Pb, boundary_order=mertebe, shock_band_flux='hll',
        **GAZ).residual(np.ascontiguousarray(U))[0]
    bos = (np.array([], dtype=int),) * 2
    s._band = bos, bos
    P = ec.residual_axisym(U, ag, GAZ['gamma'], GAZ['R'], GAZ['P0'],
                           GAZ['T0'], Pb=Pb, boundary_order=mertebe)[0]
    Q = s.residual(U)[0]
    for k in range(4):
        assert np.abs(R - C)[..., k].max() < 1e-12 * np.abs(C[..., k]).max()
        assert np.abs(Q - P)[..., k].max() < 1e-12 * np.abs(P[..., k]).max()
    assert np.abs(R - Q).max() > 0.0


def test_sok_yeri_bir_boyutla_ve_debi_bogulmus(ag, cekirdek, soklu):
    from hrma.cfd.steady import solve_steady_axisym
    from hrma.cfd_section_mach import converged_start
    y = soklu
    assert y['converged'] is True and y['convergence_status'] == 'converged'
    z1, boy = bir_boyut_sok(ag, 0.4)
    s = y['internal_shock']
    assert s['z_1d_m'] == pytest.approx(z1, abs=1e-3 * boy)
    assert abs(s['z_m'] - z1) <= 0.05 * boy
    assert s['backflow_cells'] == 0
    # Boğulmuş nozulda geri basınç debiyi değiştirmez: aynı ağın geri
    # basınçsız çözümü ayrı yoldan (yürüyüş) gelir.
    dolu = solve_steady_axisym(
        ag, initial_state=converged_start(ag, **GAZ), **GAZ)
    assert dolu['converged'] is True
    assert y['mass_flow_in_kg_s'] == pytest.approx(
        dolu['mass_flow_in_kg_s'], rel=1e-4)
    assert y['mass_balance_rel'] < 1e-6
    # Çıkış ses altı ve geri basınçta.
    assert y['section_average']['pressure_Pa'][-1] == pytest.approx(
        0.4 * GAZ['P0'], rel=0.02)
    assert y['section_average']['mach'][-1] < 1.0


def test_yayimlanan_alan_cekirdegin_de_kokudur(ag, cekirdek, soklu):
    f, g = soklu['fields'], GAZ['gamma']
    U = ec.prim_to_cons_axisym(f['rho_kg_m3'], f['u_z_m_s'], f['u_r_m_s'],
                               f['pressure_Pa'], g)
    R = cekirdek.solver.AxisymSolver(
        ag, Pb=0.4 * GAZ['P0'], boundary_order=2, shock_band_flux='hll',
        **GAZ).residual(np.ascontiguousarray(U))[0]
    olcek = GAZ['P0'] / (GAZ['R'] * GAZ['T0']) * math.sqrt(
        g * GAZ['R'] * GAZ['T0']) / float(ag.Z[-1, 0] - ag.Z[0, 0])
    kalinti = math.sqrt(float(np.sum(R[..., 0] ** 2 * ag.volume)
                              / np.sum(ag.volume))) / olcek
    assert kalinti < 1.0e-8


def test_geri_akisli_girdide_sayi_yok_neden_var(ag, cekirdek):
    y = cs.solve_shocked(ag, Pb=0.6 * GAZ['P0'], **GAZ)
    assert y['converged'] is False
    assert y['convergence_status'] == 'shock_with_backflow'
    s = y['internal_shock']
    assert s['backflow_cells'] > 0 and s['z_m'] is None
    assert s['z_1d_m'] == pytest.approx(
        bir_boyut_sok(ag, 0.6)[0], abs=2e-3)
    k = cv.assess_run(y, grid=ag, ambient_pressure_pa=1.0e5,
                      back_pressure_pa=0.6 * GAZ['P0'])
    assert k['verdict'] == cv.DIAGNOSTIC_ONLY
    assert 'cfd.inviscid_backflow' in [r['code'] for r in k['reasons']]


def test_nozul_icinde_sok_yoksa_bu_yol_kullanilmaz(ag):
    """Çıkıştaki dik şokun basıncının altında ve boğulmamış akışta ``None``."""
    for oran in (0.02, 0.9999):
        assert cs.solve_shocked(ag, Pb=oran * GAZ['P0'], **GAZ) is None


# --- uç ---------------------------------------------------------------------
@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def _govde(**ek):
    return dict({'nozzle_contour': {'points': [list(map(float, p))
                                               for p in SIVI_KONTUR]},
                 'P0_Pa': GAZ['P0'], 'T0_K': GAZ['T0'],
                 'gamma': GAZ['gamma'], 'R_J_per_kgK': GAZ['R'],
                 'P_ambient_Pa': 1.0e4, 'resolution': 'coarse'}, **ek)


def test_oda_basincinin_ustunde_geri_basinc_reddedilir(istemci):
    r = istemci.post('/api/cfd/nozzle', json=_govde(Pb_Pa=1.2 * GAZ['P0']))
    assert r.status_code == 400 and r.get_json()['field'] == 'Pb_Pa'


def test_ayrilma_hukmu_geri_basinci_okur(istemci, cekirdek):
    """Nozulun dışındaki basınç geri basınçtır: 10 bar'da dolu akış
    (tasarım çıkış basıncının çok üstünde) 'ayrılmıyor' diye yayımlanamaz.
    Eşik Summerfield: k·max(ortam, geri basınç)."""
    y = istemci.post('/api/cfd/nozzle', json=_govde(
        Pb_Pa=0.4 * GAZ['P0'])).get_json()['cfd']
    s = y['separation']
    assert y['internal_shock']['z_m'] is not None and y['converged'] is True
    assert s['threshold_Pa'] == pytest.approx(
        s['separation_factor'] * 0.4 * GAZ['P0'])
    assert s['separated'] is True
    # Gerçek akış, sürtünmesiz şoktan önce ayrılır.
    assert s['separation_z_m'] < y['internal_shock']['z_m']
    k = y['result_validity']
    assert [q['code'] for q in k['reasons']] == ['cfd.separation_not_solved']
    # Geri basınç yoksa ortam basıncı okunur (bugünkü davranış).
    y = istemci.post('/api/cfd/nozzle', json=_govde()).get_json()['cfd']
    assert y['separation']['threshold_Pa'] == pytest.approx(
        y['separation']['separation_factor'] * 1.0e4)
    assert y['internal_shock'] is None
    assert y['result_validity']['verdict'] == cv.USABLE


def test_bozulan_yuruyus_butceyi_harcamaz(istemci, monkeypatch):
    """Kök yoksa deneme yürüyüşü koşar; alan bozulduysa ikinci koşu yok ve
    yanıt sayıyı reddeder."""
    from hrma import app as uygulama
    from hrma import cfd_section_mach as sm
    from hrma.cfd import steady
    asil, butce = steady.solve_steady_axisym, []

    def bozuk(grid, *a, **k):
        butce.append(k['max_iters'])
        y = asil(grid, *a, **dict(k, max_iters=2))
        y['fields'] = dict(y['fields'],
                           pressure_Pa=1.0e9 * y['fields']['pressure_Pa'])
        y['mass_flow_in_kg_s'] = -3.8e12
        return y
    monkeypatch.setattr(cs, 'solve_shocked', lambda *a, **k: None)
    monkeypatch.setattr(sm, 'converged_start', lambda *a, **k: None)
    monkeypatch.setattr(steady, 'solve_steady_axisym', bozuk)
    r = istemci.post('/api/cfd/nozzle', json=_govde(Pb_Pa=0.4 * GAZ['P0']))
    assert r.status_code == 200, r.get_data(as_text=True)[:400]
    assert butce == [uygulama.CFD_WALK_PROBE_ITERS]
    k = r.get_json()['cfd']['result_validity']
    assert k['verdict'] == cv.DIAGNOSTIC_ONLY
    assert 'cfd.field_unphysical' in [q['code'] for q in k['reasons']]
