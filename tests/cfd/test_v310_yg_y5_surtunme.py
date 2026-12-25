# -*- coding: utf-8 -*-
"""Cidar sürtünmesi (Y5): ∮ τ_w dA, hükmü ve iki bağımsız kestirimle kıyası.

Sürtünme kuvvetleri örnek motorların üç ağlı koşusundan gelir (``veri_y5_surtunme.json``;
koşu dakikalar sürer, burada yinelenmez). Kestirimler burada YENİDEN hesaplanır:

* düz levha: c_f* = 0,0592 Re_x*^(−1/5) (Schlichting, Boundary-Layer Theory; sayfa
  doğrulanmadı), Eckert referans sıcaklığı T* = ½(T_w+T_e) + 0,22(T_aw−T_e), x = cidar boyu;
* integral sınır tabaka: ``hrma.flow.boundary_layer`` (Head, Ludwieg–Tillmann).

İkisi de 1B izantropik kenar durumundan başlar; CFD alanını okumaz.
"""
import json
import math
from pathlib import Path

import numpy as np
import pytest

from hrma.cfd import wall_heat as wh
from hrma.cfd import wall_heat_gate as gate

BURASI = Path(__file__).resolve().parent
KOK = BURASI.parents[1]
ISTEK = KOK / 'native/cfd/tools/duvar_isisi/istek'
VERI = json.loads((BURASI / 'veri_y5_surtunme.json').read_text(encoding='utf-8'))
#: Üç ağda yakınsayan örnekler. Katı örneğin en ince ağı 600 s'lik süre sınırında oturmadı
#: (25 Ara 2026, yüklü makine): onda sayı verilmez, nedeni yazar.
MOTOR = ('sivi', 'hibrit')
#: Kestirimle kıyaslanan koşular: ayrıca sıvı örnek, 800 K'lik soğuk cidarla.
KOSULAR = (*MOTOR, 'sivi_800K')
#: Koşudan ÖNCE yazılan ölçütler (25 Ara 2026).
KESTIRIM_BANDI = 0.30
SON_AG_DEGISIMI = 5.0


def _kenar(ad):
    """1B izantropik kenar durumu, duvar sıcaklığı ve taşınım, ince eksende."""
    from hrma.cfd.gas_transport import resolve_gas_transport
    from hrma.cfd.steady import mach_from_area_ratio
    from hrma.constants import R_UNIVERSAL
    istek = json.loads((ISTEK / f"{VERI[ad].get('istek', ad)}.json").read_text(encoding='utf-8'))
    if 'wall_temperature_K' in VERI[ad]:
        istek['wall_temperature_K'] = VERI[ad]['wall_temperature_K']
    c = wh.read_request(istek)
    g, R = c['gamma'], c['R']
    t = resolve_gas_transport(gamma=g, T_ref=c['T0'], molecular_weight=R_UNIVERSAL / R)
    z = np.linspace(c['contour'][0, 0], c['contour'][-1, 0], 801)
    r = np.interp(z, c['contour'][:, 0], c['contour'][:, 1])
    i_t, r_t = int(np.argmin(r)), float(np.min(c['contour'][:, 1]))
    M = np.array([mach_from_area_ratio(max((q / r_t) ** 2, 1.0), g, supersonic=i > i_t)
                  for i, q in enumerate(r)])
    T = c['T0'] / (1.0 + 0.5 * (g - 1.0) * M ** 2)
    p = c['P0'] * (T / c['T0']) ** (g / (g - 1.0))
    return c, t, z, r, M, p, T, wh.wall_temperature_at(c, z)


def _duz_levha(ad):
    c, t, z, r, M, p, T, T_w = _kenar(ad)
    g, R = c['gamma'], c['R']
    u = M * np.sqrt(g * R * T)
    T_aw = T * (1.0 + t.prandtl ** (1.0 / 3.0) * 0.5 * (g - 1.0) * M ** 2)
    T_s = 0.5 * (T_w + T) + 0.22 * (T_aw - T)
    rho_s, mu_s = p / (R * T_s), np.asarray(t.viscosity(T_s))
    x = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(z), np.diff(r)))])
    m = slice(1, None)                       # x = 0'da bağıntı tekil
    tau = 0.5 * rho_s * u ** 2 * 0.0592 * (
        rho_s * u * np.maximum(x, 1e-12) / mu_s) ** -0.2
    f, z = (tau * 2.0 * math.pi * r)[m], z[m]
    return float(np.sum(0.5 * (f[1:] + f[:-1]) * np.diff(z)))


def _integral_tabaka(ad):
    from hrma.flow.boundary_layer import solve_boundary_layer
    c, t, z, r, M, p, T, T_w = _kenar(ad)
    return solve_boundary_layer(
        z, r, M, p, T, gamma=c['gamma'], gas_constant_J_kgK=c['R'], prandtl=t.prandtl,
        viscosity_fn=lambda q: float(t.viscosity(q)), wall_temperature_K=T_w)['friction_drag_N']


@pytest.fixture(scope='module')
def fark():
    """{kestirim: {motor: hesap/kestirim − 1}}"""
    return {k: {m: VERI[m]['grids'][-1]['friction_force_n'] / f(m) - 1.0 for m in KOSULAR}
            for k, f in (('flat_plate', _duz_levha), ('integral_layer', _integral_tabaka))}


@pytest.mark.parametrize('ad', MOTOR)
def test_yakinsayan_ornek_kosu_oncesi_olcutleri_tutar(ad):
    g = VERI[ad]['grids']
    assert _gercek(g)['status'] == 'ok'
    assert len(g) == 3
    for q in g:
        assert max(q['residual'], q['turbulence_residual']) <= 1.0e-6
    assert g[-1]['y_plus_wall_max'] <= 2.0
    assert abs(g[-2]['friction_force_n'] / g[-1]['friction_force_n'] - 1) * 100 <= SON_AG_DEGISIMI
    pay = g[-1]['friction_force_n'] / g[-1]['thrust_vacuum_n']
    assert 0.005 <= pay <= 0.02              # Sutton ve Biblarz, 9. baskı, Böl. 3.5


@pytest.mark.parametrize('ad', KOSULAR)
def test_kestirimle_fark_kosu_oncesi_bantta(ad, fark):
    for kestirim in fark.values():
        assert abs(kestirim[ad]) <= KESTIRIM_BANDI


def _gercek(g):
    return gate.friction_verdict(dict(g[-1], separated=False), g[-2], planned_grids=3,
                                 solved_grids=len(g), turbulence_model='sa_neg',
                                 boundary_order=2)


def test_oturmayan_kati_ornekte_sayi_verilmez():
    y = _gercek(VERI['kati']['grids'])
    assert y['status'] == 'withheld'
    assert y['reasons'] == ['not_converged', 'turbulence_not_converged']


def test_ekrandaki_sapma_araligi_ayni_hesaptan(fark):
    for ad, (alt, ust) in gate.FRICTION_ESTIMATE_DEVIATION_PERCENT.items():
        d = [100.0 * v for v in fark[ad].values()]
        assert alt == math.floor(min(d)) and ust == math.ceil(max(d)), (ad, d)


# --- kuvvet ve itki integralleri --------------------------------------------
class _Ag:
    def __init__(self, z, r0, k):
        self.Z = np.repeat(z[:, None], 2, axis=1)
        self.R = np.stack([np.zeros_like(z), r0 + k * z], axis=1)


def test_surtunme_kuvveti_konide_kapali_bicimle_ayni():
    z = np.array([0.0, 0.01, 0.035, 0.05])
    F = wh.friction_force(_Ag(z, 0.02, 0.3), np.full(3, 1000.0))
    assert F == pytest.approx(1000.0 * 2 * math.pi * (0.02 * 0.05 + 0.3 * 0.05 ** 2 / 2),
                              rel=1e-12)
    # ayrılmış bölgede (τ_w < 0) katkı ters işaretlidir, kırpılmaz
    assert wh.friction_force(_Ag(z, 0.02, 0.3), np.array([1e3, 1e3, -1e3])) < F


def test_cikis_itkisi_duzgun_akista_kapali_bicimle_ayni():
    g, R, rho, u, p, A = 1.2, 350.0, 0.5, 2500.0, 6.0e4, 3.0e-3

    class Ag:
        face_i = np.array([[[0.4 * A, 0.0], [0.6 * A, 0.0]]])
    U = np.broadcast_to([rho, rho * u, 0.0, p / (g - 1.0) + 0.5 * rho * u * u], (2, 2, 4))
    F, momentum = wh.exit_thrust({'gamma': g, 'R': R}, Ag, U.copy())
    assert momentum == pytest.approx(rho * u * u * A, rel=1e-12)
    assert F == pytest.approx(rho * u * u * A + p * A, rel=1e-12)


# --- hüküm -------------------------------------------------------------------
IYI = {'residual': 5e-7, 'turbulence_residual': 4e-7, 'y_plus_wall_max': 1.6,
       'friction_force_n': 100.0, 'thrust_vacuum_n': 9000.0, 'momentum_thrust_n': 8000.0,
       'separated': False}


def _hukum(son=None, onceki=None, **k):
    a = dict(planned_grids=3, solved_grids=3, turbulence_model='sa_neg', boundary_order=2)
    return gate.friction_verdict(dict(IYI, **(son or {})),
                                 dict(IYI, friction_force_n=101.0, **(onceki or {})),
                                 **dict(a, **k))


def test_hukum_saglam_kosuda_verilir_ve_isi_kapisindan_bagimsizdir():
    assert gate.PUBLISH_WALL_HEAT_FLUX is False
    assert _hukum() == {'status': 'ok', 'reasons': [], 'validity': _hukum()['validity']}


@pytest.mark.parametrize('son, neden', (
    ({'residual': 2e-6}, 'not_converged'), ({'residual': None}, 'not_converged'),
    ({'turbulence_residual': 2e-6}, 'turbulence_not_converged'),
    ({'y_plus_wall_max': 2.1}, 'wall_not_resolved'),
    ({'y_plus_wall_max': float('nan')}, 'wall_not_resolved'),
    ({'friction_force_n': 95.0}, 'grid_dependent'),
    ({'friction_force_n': None}, 'grid_dependent'),
    ({'friction_force_n': -3.0}, 'not_converged'),
    ({'thrust_vacuum_n': None}, 'not_converged'),
    ({'separated': True}, 'flow_separated'), ({'separated': None}, 'flow_separated')))
def test_hukum_tutmayan_olcude_verilmez(son, neden):
    y = _hukum(son)
    assert y['status'] == 'withheld' and neden in y['reasons']


def test_hukum_eksik_agda_ve_baska_modelde_verilmez():
    assert 'grid_sequence_incomplete' in _hukum(solved_grids=2)['reasons']
    assert 'model_not_validated' in _hukum(turbulence_model='sst')['reasons']


@pytest.mark.parametrize('kuvvet, bant', ((100.0, True), (30.0, False), (300.0, False)))
def test_blok_kuvveti_payi_ve_bandi_yazar(kuvvet, bant):
    son = dict(IYI, friction_force_n=kuvvet)
    tau, keep = np.array([1.0, 2.0, 3.0]), np.array([False, True, True])
    f = wh.friction_block([son, son, son], {'tau': tau}, keep, 3)
    assert f['status'] == 'ok' and f['force_n'] == kuvvet
    assert f['share_of_vacuum_thrust'] == pytest.approx(kuvvet / 9000.0)
    assert f['within_sutton_band'] is bant and f['wall_shear_pa'] == [2.0, 3.0]


@pytest.mark.parametrize('kalinti, var', ((4.0e-7, True), (3.0e-3, False)))
def test_kosunun_yaniti_hukme_uyar(monkeypatch, kalinti, var):
    """``run`` uçtan uca, çözücü yerine verilmiş duvar dizileriyle: hüküm tutmazsa
    sürtünme hiçbir alanda (ağ özetleri dahil) yoktur."""
    z = np.linspace(0.0, 0.2, 41)
    r = 0.02 + 0.6 * (z - 0.08) ** 2 / (0.05 + np.abs(z - 0.08))

    def seviye(native, case, transport, mesh, previous=None, **_):
        k = 0 if previous is None else previous['k'] + 1
        ozet = dict(IYI, residual=kalinti if k == 2 else 1e-7, friction_force_n=101.0 - k,
                    y_plus_throat_max=1.5, peak_heat_flux_W_m2=1e7, reynolds_throat=2e6,
                    wall_to_total_temperature=0.4, wall_to_total_temperature_max=0.4,
                    acceleration_max=1e-6, mass_flow_kg_s=3.0)
        return {'k': k, 'z': z, 'r': r, 'q': 1e6 + z, 'tau': 1e3 + z, 'summary': ozet}
    monkeypatch.setattr(wh, 'solve_level', seviye)
    y = wh.run(dict(nozzle_contour={'points': np.stack([z, r], 1).tolist()}, P0_Pa=4e6,
                    T0_K=3000.0, gamma=1.2, R_J_per_kgK=350.0, wall_temperature_K=1200.0),
               native=object())
    f = json.loads(json.dumps(y))['friction']
    assert y['wall_heat_flux_status'] == 'withheld' and y['heat_flux_W_m2'] is None
    if var:
        assert f['status'] == 'ok' and f['force_n'] == 99.0
        assert len(f['wall_shear_pa']) == len(y['z_m'])
        assert [g['friction_force_n'] for g in y['grids']] == [101.0, 100.0, 99.0]
        return
    assert f['status'] == 'withheld' and f['reasons'] == ['not_converged']
    assert f['force_n'] is None and f['wall_shear_pa'] is None
    assert f['share_of_vacuum_thrust'] is None and f['within_sutton_band'] is None
    assert all('friction_force_n' not in g for g in y['grids'])
