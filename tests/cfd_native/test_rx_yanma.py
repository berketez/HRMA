# tests/cfd_native — YANMALI AKIŞ: kimya bağlaşımı, dalga, alev, korunum (R7–R10, R13)
"""Tepkimeli sınamalar. Ölçüt numaraları: native/cfd/tools/yanma/YANMA_KABUL.md.

Tepkime sınama tepkimesidir (tek adım); öğe karşılığı kütle gruplarıdır:
F = A, O = B, P = A + s B (1 kg F + s kg O → (1 + s) kg P).
"""

from __future__ import annotations

import re
import subprocess
import sys

import numpy as np
import pytest
from scipy.integrate import solve_ivp
from scipy.optimize import brentq, minimize_scalar
from scipy.special import j0, j1, jn_zeros

from tests.cfd_native import KOK, METIN, calistir_ortami, derle
from tests.cfd_native.test_euler_ortak import (
    EKLENTI_DEGISKENI, YAPI_DEGISKENI, cekirdek, eklenti_yolu,
)
from tests.cfd_native.test_rx_ortak import KAPALI, T_REF, cozucu, durum, eksenel_ag, gaz, tup

BICIMLER = ('double_flux', 'conservative')


# ---------------------------------------------------------------------------
# Kimya tümleyicisi: bağımsız çözüm (scipy Radau) ve sert sınır
# ---------------------------------------------------------------------------

def _gaz3(q=2.0e6, **ek):
    """F, O, P. q: F kütlesi başına ısı (J/kg)."""
    s = 3.0
    d = gaz([16.0, 32.0, 24.0], [1.30, 1.40, 1.25], hf=[0.0, 0.0, -q / (1 + s)], T_max=1e5, **ek)
    return d, s


@pytest.mark.parametrize('dt', (1e-7, 1e-5, 1e-3))
def test_kimya_tumleyicisi_radau_ile_ayni(dt):
    g, s = _gaz3(q=1.0e7)
    A, Ta = 5e7, 8000.0
    rho, T0, Y0 = 2.0, 1500.0, np.array([0.1, 0.5, 0.4])
    tepkime = dict(nu=[-1.0, -s, 1 + s], order=[1, 1, 0], A=A, Ta=Ta, rtol=1e-8)
    T, Y, adim = cekirdek().rx_test_reaction_advance(g, tepkime, rho, T0, list(Y0), dt)
    nu = np.array([-1.0, -s, 1 + s])
    h0 = np.array(g['hf']) - np.array(g['cp']) * T_REF
    e0 = Y0 @ (h0 + np.array(g['cp']) * T0) - Y0 @ g['R'] * T0

    def sicaklik(y):
        return (e0 - y @ h0) / (y @ (np.array(g['cp']) - g['R']))

    def f(_, xi):
        y = Y0 + nu * xi[0]
        return [A * rho * max(y[0], 0) * max(y[1], 0) * np.exp(-Ta / sicaklik(y))]

    xi = solve_ivp(f, (0, dt), [0.0], method='Radau', rtol=1e-11, atol=1e-14).y[0, -1]
    assert abs((Y0[0] - Y[0]) - xi) <= 2e-6 * 0.1, (adim, Y0[0] - Y[0], xi)
    assert abs(T / sicaklik(np.array(Y)) - 1) <= 1e-12
    assert abs(sum(Y) - 1) <= 1e-15 and min(Y) >= 0.0


@pytest.mark.parametrize('bicim', BICIMLER)
def test_strang_duzgun_durumda_tam_kimya_adimi(bicim):
    """Düzgün durgun gazda taşınım etkisizdir: bölmeli çözüm, sabit hacimli
    tepkimenin kendisi olmalı (yarım adımların toplamı Δt)."""
    g, s = _gaz3(q=1.0e7)
    tepkime = dict(nu=[-1.0, -s, 1 + s], order=[1, 1, 0], A=5e6, Ta=8000.0, rtol=1e-9)
    ag = tup(4)
    c = cozucu(ag, gas=g, reaction=tepkime, flux_form=bicim, **KAPALI)
    U, RY = durum(c, ag, 1e6, 1500.0, 0.0, 0.0, [0.1, 0.5, 0.4])
    t = 4e-5
    d = c.advance(U, RY, 10 ** 5, cfl=0.8, cfl_start=0.02, ramp_steps=50, global_dt=True, t_end=t)
    w = c.primitives(d['U'], d['rhoY'])
    T, Y, _ = cekirdek().rx_test_reaction_advance(g, tepkime, U[0, 0, 0], 1500.0, [0.1, 0.5, 0.4], t)
    assert 0.01 < Y[0] < 0.09 and d['steps'] >= 3        # tepkimenin ortasındayız
    assert np.allclose(w['T'], T, rtol=1e-6), (w['T'][0, 0], T)
    assert np.allclose(w['Y'][..., 0], Y[0], rtol=1e-5)


def test_kimya_hatasi_hucre_ve_adimla_adli():
    g, s = _gaz3(q=1.0e7)
    ag = tup(6)
    c = cozucu(ag, gas=g, reaction=dict(nu=[-1.0, -s, 1 + s], order=[1, 1, 0], A=1e12, Ta=0.0,
                                        rtol=1e-10, max_steps=3), **KAPALI)
    U, RY = durum(c, ag, 1e5, 1500.0, 0.0, 0.0, [0.2, 0.8, 0.0])
    hata = cekirdek().RxChemistryError
    assert issubclass(hata, FloatingPointError)
    with pytest.raises(hata, match=r'i=0, j=0.*adım 0'):
        c.advance(U, RY, 1)


# ---------------------------------------------------------------------------
# R7 — Chapman–Jouguet hızı
# ---------------------------------------------------------------------------

def cj(g, q_hf, T0, p0):
    """İki γ'lı kesin CJ: Hugoniot üzerinde D'nin en küçüğü. Döner D, (ρ2, p2, u2)."""
    R, cp = np.array(g['R']), np.array(g['cp'])
    h = lambda k, T: g['hf'][k] + cp[k] * (T - T_REF)
    v1 = R[0] * T0 / p0

    def hugoniot(v2):
        # h2 − h1 = ½ (p2 − p1)(v1 + v2), T2 = p2 v2 / R2
        f = lambda p2: h(1, p2 * v2 / R[1]) - h(0, T0) - 0.5 * (p2 - p0) * (v1 + v2)
        return brentq(f, p0, 1e4 * p0, xtol=1e-6)

    D = lambda v2: v1 * np.sqrt((hugoniot(v2) - p0) / (v1 - v2))
    s = minimize_scalar(D, bounds=(0.45 * v1, 0.8 * v1), method='bounded', options=dict(xatol=1e-12 * v1))
    p2 = hugoniot(s.x)
    return s.fun, 1 / s.x, p2, s.fun * (1 - s.x / v1)


def znd_yari_boy(g, D, T0, p0, Ta):
    """A = 1 için yarı tepkime uzunluğu (ρY, birinci mertebe): Δx ⟷ A ölçeği."""
    R, cp = np.array(g['R']), np.array(g['cp'])
    rho1 = p0 / (R[0] * T0)
    m = rho1 * D
    H = cp[0] * (T0 - T_REF) + g['hf'][0] + 0.5 * D * D
    P = p0 + m * D

    def durum_(lam):
        Rm = (1 - lam) * R[0] + lam * R[1]
        c = (1 - lam) * cp[0] + lam * cp[1]
        hf = (1 - lam) * (g['hf'][0] - cp[0] * T_REF) + lam * (g['hf'][1] - cp[1] * T_REF)
        # hf + c/Rm (P − m u) u/m + u²/2 = H (sessaltı kök)
        a, b, k = 0.5 - c / Rm, c / Rm * P / m, hf - H
        u = (-b + np.sqrt(max(b * b - 4 * a * k, 0.0))) / (2 * a)
        return u, (P - m * u) * u / (m * Rm)

    f = lambda x, lam: [(1 - lam[0]) * np.exp(-Ta / durum_(lam[0])[1]) / durum_(lam[0])[0]]
    olay = lambda x, lam: lam[0] - 0.5
    olay.terminal = True
    return solve_ivp(f, (0, 1e12), [0.0], events=olay, rtol=1e-9, atol=1e-12).t[-1]


def patlama_hizi(bicim, n=1200, hucre=6):
    """`hucre`: yarı tepkime boyundaki hücre sayısı; alan n/hucre yarı boydur.

    Alan boyu ÖLÇÜLEREK seçildi (22 Ara): 100 yarı boyda hız −%1,2…−%1,8 ve
    ağ incelince %1'in altına inmiyor (dalga CJ'ye henüz gevşiyor); 200 yarı boyda −%0,5…−%0,9.
    """
    T0, p0 = 300.0, 1.0e5
    g = gaz([28.0, 24.0], [1.35, 1.22], hf=[0.0, -2.2e6], T_max=1e5)
    D, rho2, p2, u2 = cj(g, None, T0, p0)
    Ta = 12.0 * T0
    dx = 1.0 / n
    A = znd_yari_boy(g, D, T0, p0, Ta) / (hucre * dx)
    ag = tup(n)
    c = cozucu(ag, gas=g, reaction=dict(nu=[-1.0, 1.0], order=[1, 0], A=A, Ta=Ta),
               flux_form=bicim, **KAPALI)
    yanik = ag.zc < 0.12
    T2 = p2 / (rho2 * g['R'][1])
    U, RY = durum(c, ag, np.where(yanik, p2, p0), np.where(yanik, T2, T0),
                  np.where(yanik, u2, 0.0), 0.0, np.where(yanik[..., None], [0.0, 1.0], [1.0, 0.0]))
    ts, xs = [], []
    t = 0.0
    while True:
        d = c.advance(U, RY, 25, cfl=0.6, global_dt=True)
        U, RY, t = d['U'], d['rhoY'], t + d['time']
        p = c.primitives(U, RY)['p'][:, 0]
        k = np.flatnonzero(p > 2 * p0)[-1]
        ts.append(t)
        xs.append(ag.zc[k, 0] + dx * (p[k] - 2 * p0) / (p[k] - p[k + 1]))
        if xs[-1] > 0.95:
            break
    ts, xs = np.array(ts), np.array(xs)
    son = xs > 0.6
    return np.polyfit(ts[son], xs[son], 1)[0] / D - 1, D, p.max() / p2


@pytest.mark.parametrize('bicim', BICIMLER)
def test_r7_chapman_jouguet_hizi(bicim):
    hata, D, _ = patlama_hizi(bicim)
    assert abs(hata) <= 0.01, (hata, D)


# ---------------------------------------------------------------------------
# R8 — Burke–Schumann alevi; R10 — açık sistem dengesi
# ---------------------------------------------------------------------------

BS = dict(c=0.5, s=2.0, Pe=50.0, L=12.0)


def burke_schumann_boyu(c, s, Pe):
    """Z(0, z) = Z_st kökü; Z = c² + 2c Σ J1(cφ)/(φ J0(φ)²) e^{−φ² z/(Pe b)} (b = 1).

    Burke & Schumann, Ind. Eng. Chem. 20 (1928) — kaynak doğrulanmadı; seri,
    ∂Z/∂z = (1/Pe)(1/r)∂(r∂Z/∂r)/∂r'nin Fourier–Bessel çözümüdür (türetildi).
    """
    fi = jn_zeros(1, 400)
    Z = lambda z: c * c + 2 * c * np.sum(j1(c * fi) / (fi * j0(fi) ** 2) * np.exp(-fi ** 2 * z / Pe))
    return brentq(lambda z: Z(z) - 1 / (1 + s), 1e-3 * Pe, 10 * Pe)


def es_eksenli_alev(nr, nz, bicim='conservative', tol=1e-7, max_adim=60000, isi=1.0e4, mach=0.3):
    """b = 1 m, ρ ≈ 1 kg/m³, eş özellikler, kayma duvarı; F: r < c b."""
    c0, s, Pe, L = BS['c'], BS['s'], BS['Pe'], BS['L']
    T0, p0 = 300.0, 1.0e5
    R0 = p0 / T0                                     # ρ = 1
    U0 = mach * np.sqrt(1.4 * R0 * T0)
    mu = U0 / Pe                                     # D = μ/ρ = U b/Pe
    g = dict(R=[R0] * 3, cp=[3.5 * R0] * 3, hf=[0.0, 0.0, -isi / (1 + s)], mu0=mu, Pr=1.0,
             Sc=[1.0] * 3)
    ag = eksenel_ag(np.linspace(0, L, nz + 1), np.linspace(0, 1, nr + 1))
    r = ag.rc[0]
    Yin = np.where((r < c0)[:, None], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0])
    c = cozucu(ag, gas=g, viscous=True, flux_form=bicim,
               reaction=dict(nu=[-1.0, -s, 1 + s], order=[1, 1, 0], A=500.0 * U0, Ta=0.0, rtol=1e-4),
               inlet=dict(kind='mass_flux', G=np.full(nr, U0), T=np.full(nr, T0), Y=Yin),
               outlet=dict(kind='characteristic', pb=p0, relax=0.2))
    U, RY = durum(c, ag, p0, T0, U0, 0.0, Yin[None, :, :])
    d = c.advance(U, RY, max_adim, cfl=0.8, tol=tol, rho_scale=U0 / L,
                  energy_scale=3.5 * p0 * U0 / L)
    w = c.primitives(d['U'], d['rhoY'])
    Z = (w['Y'][..., 0] - w['Y'][..., 1] / s + 1 / s) / (1 + 1 / s)
    eksen = (9 * Z[:, 0] - Z[:, 1]) / 8              # r = 0'a çift işlevli uzatma
    zst = 1 / (1 + s)
    k = np.flatnonzero((eksen[:-1] >= zst) & (eksen[1:] < zst))
    H = np.nan
    if k.size:
        k = k[-1]
        H = ag.zc[k, 0] + (eksen[k] - zst) / (eksen[k] - eksen[k + 1]) * (ag.zc[k + 1, 0] - ag.zc[k, 0])
    return H, d, ag, w, s


@pytest.fixture(scope='module')
def alevler():
    return {nr: es_eksenli_alev(nr, nz) for nr, nz in ((6, 12), (12, 24), (18, 36))}


def test_r8_burke_schumann_boyu(alevler):
    H = burke_schumann_boyu(BS['c'], BS['s'], BS['Pe'])
    e = {n: a[0] / H - 1 for n, a in alevler.items()}
    assert abs(e[18]) <= 0.05, (H, e)
    assert abs(e[18]) < abs(e[12]) < abs(e[6]), (H, e)


def test_r10_acik_sistem_dengesi(alevler):
    for n, (_, d, _, _, s) in alevler.items():
        assert d['converged'], (n, d['rho_change'][-1], d['energy_change'][-1])
        a, b, duvar = d['flux_in'], d['flux_out'], d['flux_wall']
        assert np.abs(duvar[[0, 3, 4, 5, 6]]).max() <= 1e-12 * abs(a[0])
        oge = lambda f: np.array([f[0], f[4] + f[6] / (1 + s), f[5] + s * f[6] / (1 + s)])
        fark = np.abs(oge(b) - oge(a)) / oge(a)
        assert fark.max() <= 1e-6, (n, fark)
        # Enerji ölçeği: duyulur entalpi akısı ṁ c_p T.
        H = a[0] * 3.5 * 1.0e5
        assert abs(b[3] - a[3]) <= 1e-6 * H, (n, (b[3] - a[3]) / H)


# ---------------------------------------------------------------------------
# R9 — kapalı kutu
# ---------------------------------------------------------------------------

def kapali_kutu(bicim, adim=1200):
    ag = eksenel_ag(np.linspace(0, 0.5, 25), np.linspace(0, 0.2, 13))
    g, s = _gaz3(q=5.0e6, mu0=5e-3, Pr=0.7, Sc=[0.6, 1.0, 0.9])
    c = cozucu(ag, gas=g, reaction=dict(nu=[-1.0, -s, 1 + s], order=[1, 1, 0], A=1e7, Ta=6000.0),
               viscous=True, flux_form=bicim, wall=dict(kind='noslip'), **KAPALI)
    sicak = np.hypot(ag.zc - 0.1, ag.rc) < 0.06
    F = 0.5 + 0.45 * np.tanh((0.25 - ag.zc) / 0.03)
    U, RY = durum(c, ag, np.where(sicak, 3e5, 1e5), np.where(sicak, 2000.0, 400.0), 0.0, 0.0,
                  np.stack([F, 1 - F, 0 * F], axis=-1))
    V = ag.volume[..., None]
    oge = lambda ry: np.array([(V * ry).sum(axis=(0, 1)) @ [1, 0, 1 / (1 + s)],
                               (V * ry).sum(axis=(0, 1)) @ [0, 1, s / (1 + s)]])
    d = c.advance(U, RY, adim, cfl=0.4, global_dt=True)
    a, b = oge(RY), oge(d['rhoY'])
    E0, E1 = (ag.volume * U[..., 3]).sum(), (ag.volume * d['U'][..., 3]).sum()
    # Enerji ölçeği: ∫ p/(γ−1) dV mertebesinde duyulur enerji (oluşum ofsetinden bağımsız).
    olcek = (ag.volume * c.primitives(U, RY)['p']).sum() * 2.5
    yanan = 1 - (ag.volume * d['rhoY'][..., 0]).sum() / (ag.volume * RY[..., 0]).sum()
    return np.abs(b / a - 1).max(), (E1 - E0) / olcek, d, yanan


@pytest.mark.parametrize('bicim', BICIMLER)
def test_r9_kapali_kutuda_oge_ve_enerji(bicim):
    oge, enerji, d, yanan = kapali_kutu(bicim)
    assert yanan > 1e-3 and d['chemistry_steps'] > 0
    assert oge <= 1e-12, oge
    if bicim == 'conservative':
        assert abs(enerji) <= 1e-12, enerji
    else:                              # ölçüt yok; ölçülen −3,7e-4 (22 Ara), bekçi 10 katı
        assert 1e-6 < abs(enerji) < 4e-3, enerji


# ---------------------------------------------------------------------------
# R13 — üflemeli duvar
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('bicim', BICIMLER)
def test_r13_uflemeli_duvar(bicim):
    ag = eksenel_ag(np.linspace(0, 0.1, 9), np.linspace(0, 0.01, 7))
    g, s = _gaz3(mu0=4e-5, Pr=0.8, Sc=[0.8] * 3)
    mdot = np.linspace(0.0, 2.0, ag.ni)
    uf = np.tile([1.0, 0.0, 0.0], (ag.ni, 1))
    duvar = dict(kind='noslip', T=np.full(ag.ni, 900.0), mdot=mdot, Y=uf)
    c = cozucu(ag, gas=g, viscous=True, flux_form=bicim, wall=duvar,
               inlet=dict(kind='mass_flux', G=np.full(ag.nj, 60.0), T=np.full(ag.nj, 600.0),
                          Y=np.tile([0.0, 1.0, 0.0], (ag.nj, 1))),
               outlet=dict(kind='characteristic', pb=5e5))
    U, RY = durum(c, ag, 5e5, 600.0, 20.0, 0.0, [0.1, 0.9, 0.0])
    r = c.residual(U, RY)
    A = ag.face_j[:, -1, 1]
    assert abs(-r['flux_wall'][0] / (mdot * A).sum() - 1) <= 1e-12
    assert np.allclose(-r['flux_wall'][4:], (mdot * A) @ uf, rtol=1e-12, atol=1e-18)
    if bicim == 'conservative':
        # Enerji: ṁ (h_F(T_w) + ½v_w²) girer, q_w çıkar.
        h = g['hf'][0] + g['cp'][0] * (900.0 - T_REF)
        giren = (mdot * A * (h + 0.5 * r['wall']['v_blow_m_s'] ** 2)).sum()
        beklenen = -giren + (r['wall']['q_W_m2'] * A).sum()
        assert r['flux_wall'][3] == pytest.approx(beklenen, rel=1e-12)
    # Kalıntının hacim toplamı = sınır akıları (kütle ve türler).
    top = (ag.volume[..., None] * np.concatenate([r['dU'][..., :1], r['drhoY']], axis=-1)).sum(axis=(0, 1))
    k = [0, 4, 5, 6]
    denge = r['flux_in'][k] - r['flux_out'][k] - r['flux_wall'][k]
    assert np.abs(top - denge).max() <= 1e-12 * r['flux_in'][0]
    # Film dengesi: ṁ Y_w − ρD (Y_c − Y_w)/δ = ṁ Y_üf (eş Sc: ρD = μ/Sc).
    Yw, Yc = r['wall']['Y'], RY[:, -1] / U[:, -1, :1]
    gf = 4e-5 / 0.8 / (0.01 - ag.rc[0, -1])
    fark = mdot[:, None] * Yw - gf * (Yc - Yw) - mdot[:, None] * uf
    assert np.abs(fark).max() <= 1e-12 * max(gf, mdot.max())
    assert np.allclose(Yw[0], Yc[0], atol=1e-15)     # üfleme yok: katalitik olmayan duvar
    assert (r['wall']['q_W_m2'] < 0).all()           # duvar gazdan sıcak: ısı gaza


def test_ufleme_sozlesmesi():
    ag = eksenel_ag(np.linspace(0, 0.1, 5), np.linspace(0, 0.01, 5))
    g, _ = _gaz3(mu0=4e-5)
    ortak = dict(gas=g, inlet=dict(kind='extrapolate'), outlet=dict(kind='extrapolate'))
    tamam = dict(kind='noslip', T=np.full(4, 900.0), mdot=np.full(4, 1.0), Y=np.tile([1.0, 0, 0], (4, 1)))
    cozucu(ag, viscous=True, wall=tamam, **ortak)
    for bozuk in (dict(mdot=np.full(4, -1.0)), dict(T=np.full(3, 900.0)), dict(kind='slip'),
                  dict(Y=np.tile([0.5, 0, 0], (4, 1)))):
        with pytest.raises(ValueError):
            cozucu(ag, viscous=True, wall={**tamam, **bozuk}, **ortak)


# ---------------------------------------------------------------------------
# debug (ASan + UBSan + kayan nokta tuzağı) ve fast yapıları
# ---------------------------------------------------------------------------

SECIM = ('test_rx_ortak.py', 'test_rx_tasinim.py', 'test_rx_yanma.py')


@pytest.mark.parametrize('yapi, ifade', [
    # debug: uzun koşular (R4, R5, R7, R8, R10, R11) dışında hepsi.
    ('debug', 'not alt_surec and not r4 and not r5 and not r7 and not r8 and not r10 and not r11'),
    ('fast', 'not alt_surec and not r8 and not r10'),
])
def test_alt_surec_yapilari(yapi, ifade):
    bilgi = derle(yapi)
    ortam = calistir_ortami(bilgi)
    ortam.update({YAPI_DEGISKENI: yapi, EKLENTI_DEGISKENI: eklenti_yolu(bilgi),
                  'HRMA_CFD_DISABLE_NUMBA': '1', 'PYTHONPATH': str(KOK)})
    r = subprocess.run(
        [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-k', ifade]
        + [str(KOK / 'tests' / 'cfd_native' / d) for d in SECIM],
        cwd=KOK, env=ortam, capture_output=True, timeout=600, **METIN)
    assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]
    assert 'skipped' not in r.stdout.splitlines()[-1], r.stdout[-2000:]
    assert int(re.search(r'(\d+) passed', r.stdout).group(1)) >= 20, r.stdout[-2000:]
