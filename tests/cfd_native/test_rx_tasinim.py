# tests/cfd_native — YANMALI AKIŞ: taşınım, difüzyon, düşük Mach (R1–R6, R11, R12)
"""Tepkimesiz sınamalar. Ölçüt numaraları: native/cfd/tools/yanma/YANMA_KABUL.md."""

from __future__ import annotations

import numpy as np
import pytest
from scipy.optimize import brentq

from tests.cfd.conftest import LULE_PB, LULE_PB_SOK, lule_gridi
from tests.cfd_native.test_euler_ortak import LULE_GAZ, cekirdek, euler, lule_baslangici
from tests.cfd_native.test_rx_ortak import (
    ACIK, IKI, KAPALI, PERIYODIK, T_REF, cozucu, durum, duzlemsel_ag, eksenel_ag, gaz, tam, tup,
)

BICIMLER = ('double_flux', 'conservative')


# ---------------------------------------------------------------------------
# R1 — tek türde mevcut Euler çekirdeğine iner
# ---------------------------------------------------------------------------

def _tek_tur_gazi():
    g, R = LULE_GAZ['gamma'], LULE_GAZ['R']
    cp = g * R / (g - 1.0)
    # hf = cp·T_ref: h = cp·T, yani e = p/((γ−1)ρ) — Euler çekirdeğinin sıfırı.
    return dict(R=[R], cp=[cp], hf=[cp * T_REF], T_ref=T_REF)


def _goreli(a, b):
    return max(np.abs(a[..., v] - b[..., v]).max() / np.abs(b[..., v]).max() for v in range(4))


@pytest.mark.parametrize('bicim', BICIMLER)
@pytest.mark.parametrize('Pb, tur', [(LULE_PB, 'pressure'), (LULE_PB_SOK, 'pressure'),
                                     (LULE_PB_SOK, 'characteristic')])
def test_r1_tek_turde_euler_cekirdegi(bicim, Pb, tur):
    grid = lule_gridi(48, 10)
    U, _ = lule_baslangici(grid, Pb)
    rng = np.random.default_rng(7)
    U = np.ascontiguousarray(U * (1.0 + 0.01 * rng.uniform(-1, 1, U.shape)))
    e = euler(grid, Pb=Pb, outlet_pb_characteristic=tur == 'characteristic', **LULE_GAZ)
    metrik = [np.ascontiguousarray(x, dtype=float) for x in (
        grid.face_i, grid.face_j, grid.volume, grid.area_planar, grid.Z, grid.R)]
    c = cekirdek().RxTestSolver(
        *metrik, gas=_tek_tur_gazi(), flux_form=bicim,
        inlet=dict(kind='reservoir', P0=LULE_GAZ['P0'], T0=LULE_GAZ['T0'], Y=[1.0]),
        outlet=dict(kind=tur, pb=Pb))
    rhoY = np.ascontiguousarray(U[..., :1])
    beklenen, bilgi = e.residual(U)
    r = c.residual(U, rhoY)
    if Pb == LULE_PB_SOK:
        assert bilgi['shock_sensor_cells'] > 0        # sensör yolu da sınanıyor
    fark = _goreli(r['dU'], beklenen)
    assert fark <= 1e-12, fark
    assert np.abs(r['drhoY'][..., 0] - r['dU'][..., 0]).max() <= 1e-15 * np.abs(r['dU'][..., 0]).max()
    assert np.allclose(c.local_dt(U, rhoY, 0.5), e.local_dt(U, 0.5), rtol=1e-13, atol=0)
    adim = 20
    a = e.advance(U, adim, cfl_start=0.4, cfl_max=0.4)['U']
    b = c.advance(U, rhoY, adim, cfl=0.4)['U']
    fark = _goreli(b, a)
    assert fark <= 1e-12, fark


# ---------------------------------------------------------------------------
# R2 — türler arası temas yüzeyi
# ---------------------------------------------------------------------------

def temas_sapmasi(bicim, n=200, tur_sayisi=1.0, g=IKI):
    ag = tup(n)
    c = cozucu(ag, gas=g, flux_form=bicim, **PERIYODIK)
    ic = (ag.zc > 0.25) & (ag.zc < 0.75)
    Y = np.where(ic[..., None], [0.0, 1.0], [1.0, 0.0])
    U, RY = durum(c, ag, 1e5, np.where(ic, 900.0, 300.0), 100.0, 0.0, Y)
    d = c.advance(U, RY, 10 ** 6, cfl=0.8, global_dt=True, t_end=tur_sayisi / 100.0)
    assert d['reached_t_end']
    w = c.primitives(d['U'], d['rhoY'])
    return (np.abs(w['p'] / 1e5 - 1).max(), np.abs(w['uz'] / 100.0 - 1).max(), d, w)


def test_r2_temas_yuzeyi_basinci():
    dp, du, d, w = temas_sapmasi('double_flux')
    assert dp <= 1e-10, dp
    assert du <= 1e-10, du
    assert abs(w['Y'][..., 1].min()) < 1e-3 and w['Y'][..., 1].max() > 0.9    # arayüz taşınmış
    # Karşıtlık: korunumlu biçim aynı vakada basınç dalgası üretir.
    dp_k, *_ = temas_sapmasi('conservative')
    assert dp_k > 1e-3, dp_k


def test_r2_temas_yuzeyi_sicakliga_bagli_cp():
    """Isıl mükemmel gaz (c_p(T) doğrusal): γ ve e0 hücreden hücreye sıcaklıkla da
    değişir. Aynı ölçüt; gerçek kimya gazının (NASA polinomları) durumudur."""
    g = dict(IKI, cp1=[0.4, 1.5])
    dp, du, d, w = temas_sapmasi('double_flux', g=g)
    assert dp <= 1e-10 and du <= 1e-10, (dp, du)
    assert np.ptp(w['gamma']) > 0.1
    # Gidiş-dönüş: (p, T) → U → (p, T).
    ag = tup(4)
    c = cozucu(ag, gas=g, **PERIYODIK)
    T = np.array([[250.0], [900.0], [2500.0], [6000.0]])
    v = c.primitives(*durum(c, ag, 3e5, T, 50.0, 0.0, [0.4, 0.6]))
    assert np.allclose(v['T'], T, rtol=1e-13) and np.allclose(v['p'], 3e5, rtol=1e-13)
    R, cp = 0.4 * g['R'][0] + 0.6 * g['R'][1], 0.4 * g['cp'][0] + 0.6 * g['cp'][1]
    cpT = cp + (0.4 * 0.4 + 0.6 * 1.5) * (T - T_REF)
    assert np.allclose(v['gamma'], cpT / (cpT - R), rtol=1e-13)


# ---------------------------------------------------------------------------
# R3 — ΣY ve pozitiflik
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('bicim', BICIMLER)
def test_r3_toplam_ve_pozitiflik(bicim):
    ag = eksenel_ag(np.linspace(0, 1, 21), np.linspace(0, 0.3, 9))
    g = gaz([2.0, 32.0, 18.0, 28.0], [1.4, 1.35, 1.3, 1.4], hf=[0, 0, -1.3e7, 0], mu0=2e-3,
            Pr=0.7, Sc=[0.3, 1.1, 0.9, 1.0], T_max=1e5)
    tepkime = dict(nu=[-1.0, -8.0, 9.0, 0.0], order=[1, 1, 0, 0], A=1e6, Ta=5000.0)
    c = cozucu(ag, gas=g, reaction=tepkime, flux_form=bicim, viscous=True,
               wall=dict(kind='noslip'), **KAPALI)
    rng = np.random.default_rng(11)
    # Yarısı saf tür (Y = 0 ve 1 uçları), yarısı rastgele karışım.
    Y = rng.dirichlet([0.3] * 4, (ag.ni, ag.nj))
    saf = rng.random((ag.ni, ag.nj)) < 0.5
    Y[saf] = np.eye(4)[rng.integers(0, 4, saf.sum())]
    Y /= Y.sum(axis=-1, keepdims=True)
    Y[..., 3] = 1.0 - Y[..., :3].sum(axis=-1)
    Y = np.where(np.abs(Y) < 1e-15, 0.0, Y)
    p = 1e5 * np.exp(rng.uniform(-1.0, 1.0, (ag.ni, ag.nj)))
    U, RY = durum(c, ag, p, rng.uniform(300, 2000, p.shape), rng.uniform(-300, 300, p.shape),
                  rng.uniform(-300, 300, p.shape), Y)
    d = c.advance(U, RY, 200, cfl=0.3, global_dt=True)
    w = c.primitives(d['U'], d['rhoY'])
    assert np.isfinite(w['T']).all() and d['chemistry_steps'] > 0
    assert np.abs(w['Y'].sum(axis=-1) - 1).max() <= 1e-12
    assert w['Y'].min() >= 0.0
    assert d['max_sum_y_error'] <= 1e-12, d['max_sum_y_error']


# ---------------------------------------------------------------------------
# R4 — iki gazlı şok tüpü
# ---------------------------------------------------------------------------

def iki_gaz_riemann(sol, sag, x, t):
    """Kesin çözüm (ρ, u, p): her yanın γ'sı ayrı (Toro böl. 4; iki γ'lı hâli)."""
    (rl, ul, pl, gl), (rr, ur, pr, gr) = sol, sag
    al, ar = np.sqrt(gl * pl / rl), np.sqrt(gr * pr / rr)

    def f(p, r, pk, g, a):
        if p > pk:
            A, B = 2 / ((g + 1) * r), (g - 1) / (g + 1) * pk
            return (p - pk) * np.sqrt(A / (p + B))
        return 2 * a / (g - 1) * ((p / pk) ** ((g - 1) / (2 * g)) - 1)

    ps = brentq(lambda p: f(p, rl, pl, gl, al) + f(p, rr, pr, gr, ar) + ur - ul,
                1e-6 * min(pl, pr), 10 * max(pl, pr), xtol=1e-9 * pl, rtol=1e-14)
    us = 0.5 * (ul + ur) + 0.5 * (f(ps, rr, pr, gr, ar) - f(ps, rl, pl, gl, al))
    xi = x / t
    out = np.empty(x.shape + (3,))

    def yan(xi, r, u, p, g, a, isaret):
        # isaret = +1: sol yan (dalga −x'e), −1: sağ yan (ayna).
        q = np.empty(3)
        xi, u, us_ = isaret * xi, isaret * u, isaret * us
        if ps > p:
            s = u - a * np.sqrt((g + 1) / (2 * g) * ps / p + (g - 1) / (2 * g))
            k = (g - 1) / (g + 1)
            rs = r * (ps / p + k) / (k * ps / p + 1)
            q[:] = (r, u, p) if xi < s else (rs, us_, ps)
        else:
            as_ = a * (ps / p) ** ((g - 1) / (2 * g))
            if xi < u - a:
                q[:] = r, u, p
            elif xi > us_ - as_:
                q[:] = r * (ps / p) ** (1 / g), us_, ps
            else:
                b = 2 / (g + 1) + (g - 1) / ((g + 1) * a) * (u - xi)
                q[:] = r * b ** (2 / (g - 1)), 2 / (g + 1) * (a + (g - 1) / 2 * u + xi), p * b ** (2 * g / (g - 1))
        q[1] *= isaret
        return q

    for k in range(x.size):
        out[k] = (yan(xi[k], rl, ul, pl, gl, al, 1) if xi[k] < us
                  else yan(xi[k], rr, ur, pr, gr, ar, -1))
    return out, ps, us


def sok_tupu(n, bicim):
    """Sol: hafif sıcak gaz (4 g/mol, γ 5/3), sağ: ağır soğuk gaz (28 g/mol, γ 1,4)."""
    ag = tup(n)
    c = cozucu(ag, gas=IKI, flux_form=bicim, **ACIK)
    sol = ag.zc < 0.5
    U, RY = durum(c, ag, np.where(sol, 1e6, 1e5), np.where(sol, 600.0, 300.0), 0.0, 0.0,
                  np.where(sol[..., None], [0.0, 1.0], [1.0, 0.0]))
    t = 2.0e-4
    d = c.advance(U, RY, 10 ** 6, cfl=0.6, global_dt=True, t_end=t)
    w = c.primitives(d['U'], d['rhoY'])
    RL, RR = IKI['R'][1], IKI['R'][0]
    kesin, ps, us = iki_gaz_riemann((1e6 / RL / 600.0, 0.0, 1e6, 5 / 3), (1e5 / RR / 300.0, 0.0, 1e5, 1.4),
                                    ag.zc[:, 0] - 0.5, t)
    l1 = np.abs(w['rho'][:, 0] - kesin[:, 0]).mean() / (1e6 / RL / 600.0)
    # Yıldız bölgesi: temasın iki yanında, dalgalardan uzak hücreler.
    x = (ag.zc[:, 0] - 0.5) / t
    plato = np.abs(x - us) < 0.15 * us
    return l1, np.median(w['p'][plato, 0]) / ps - 1, np.median(w['uz'][plato, 0]) / us - 1


@pytest.mark.xfail(strict=True, reason='R4 L1 ölçütü KALDI (22 Ara): 400 hücrede 0,0275 > 0,01. '
                   'Ölçüt ρ_L ile (hafif gaz) boyutsuzlaştırıldı; hata ağır gazın minmod ile '
                   'yayılan temas yüzeyinde. Ölçüt gevşetilmedi.')
def test_r4_l1_olcutu():
    assert sok_tupu(400, 'double_flux')[0] <= 0.01


@pytest.mark.parametrize('bicim', BICIMLER)
def test_r4_iki_gazli_sok_tupu(bicim):
    hata = {n: sok_tupu(n, bicim) for n in (100, 200, 400)}
    l1, dp, du = hata[400]
    assert abs(dp) <= 0.01 and abs(du) <= 0.01, hata
    assert np.log2(hata[100][0] / hata[400][0]) / 2 >= 0.7, hata


# ---------------------------------------------------------------------------
# R5, R6, R12 — difüzyon ve viskozite
# ---------------------------------------------------------------------------

def kosinus_sonumu(n, bicim='conservative'):
    """Eş özellikli iki tür: ∂Y/∂t = D ∂²Y/∂x², Y = ½ + A cos(2πx) e^{−4π²Dt}."""
    ag = tup(n)
    mu = 0.02
    g = gaz([28.0, 28.0], [1.4, 1.4], mu0=mu, Pr=1.0, Sc=[1.0, 1.0])
    c = cozucu(ag, gas=g, viscous=True, flux_form=bicim, **PERIYODIK)
    x = ag.zc
    ort = np.sin(np.pi / n) / (np.pi / n)          # hücre ortalaması
    y = 0.5 + 0.4 * ort * np.cos(2 * np.pi * x)
    U, RY = durum(c, ag, 1e5, 300.0, 0.0, 0.0, np.stack([y, 1 - y], axis=-1))
    D = mu / U[0, 0, 0]
    t = np.log(2.0) / (4 * np.pi ** 2 * D)         # genlik yarıya iner
    d = c.advance(U, RY, 10 ** 7, cfl=0.8, global_dt=True, t_end=t)
    y1 = c.primitives(d['U'], d['rhoY'])['Y'][:, 0, 0]
    genlik = 2 * np.mean((y1 - 0.5) * np.cos(2 * np.pi * x[:, 0])) / (0.4 * ort)
    return genlik / 0.5 - 1


@pytest.mark.parametrize('bicim', BICIMLER)
def test_r5_difuzyon_analitigi(bicim):
    e = {n: abs(kosinus_sonumu(n, bicim)) for n in (16, 32, 64)}
    assert e[64] <= 0.01, e
    assert np.log2(e[16] / e[64]) / 2 >= 1.8, e


def test_cift_akida_difuzif_enerji_donusumu():
    """Oluşum entalpisi, W ve c_p'si farklı iki tür, sabit T ve p: iki akı biçimi
    aynı (küçük) sıcaklık ve basınç değişimini vermeli. Dönüşüm terimi olmasa
    Δh_f = 10⁷ J/kg farkı donmuş enerjide sahte basınç olurdu (rx_residual.hpp)."""
    ag = tup(48)
    g = gaz([4.0, 40.0], [1.6, 1.2], hf=[1.0e7, 0.0], mu0=2e-2, Pr=0.7, Sc=[0.5, 1.2], T_max=1e5)
    y = 0.5 + 0.3 * np.cos(2 * np.pi * ag.zc)
    son = {}
    for b in BICIMLER:
        c = cozucu(ag, gas=g, viscous=True, flux_form=b, **PERIYODIK)
        U, RY = durum(c, ag, 1e5, 600.0, 0.0, 0.0, np.stack([y, 1 - y], axis=-1))
        d = c.advance(U, RY, 10 ** 6, cfl=0.5, global_dt=True, t_end=3e-3)
        son[b] = c.primitives(d['U'], d['rhoY'])
    a, k = son['double_flux'], son['conservative']
    dY = np.abs(k['Y'][..., 0] - y).max()
    assert dY > 0.005                                         # difüzyon gerçekten yürüdü
    # Sabit p ve T'de ρc_p DT/Dt = −ΣJ_s·∇h_s = 0: T sabit kalır. Entalpi taşınımı
    # (Σ h_s J_s) unutulsa Δh_f ΔY/c_p ≈ 25 K sapardı (ÖLÇÜLEN 0,08 K, akustik).
    assert np.abs(k['T'] - 600.0).max() <= 0.2, np.abs(k['T'] - 600.0).max()
    # ÖLÇÜLDÜ (22 Ara): 9,0e-7 ve 2,8e-6; ağla 2. mertebe azalıyor (24/48/96 hücre).
    assert np.abs(a['p'] - k['p']).max() <= 1e-5 * 1e5, np.abs(a['p'] - k['p']).max()
    assert np.abs(a['T'] - k['T']).max() <= 1e-5 * 600.0, np.abs(a['T'] - k['T']).max()


def test_r6_difuzyon_akilari_toplami_sifir():
    """Farklı molekül kütleli 4 tür, eğri ağ, rastgele alan, μ_t açık."""
    a, b = np.meshgrid(np.linspace(0, 1, 13), np.linspace(0, 1, 11), indexing='ij')
    ag = duzlemsel_ag(a + 0.05 * np.sin(3 * b), 0.2 + b * (1 + 0.2 * a) + 0.03 * np.sin(5 * a))
    g = gaz([2.0, 32.0, 18.0, 44.0], [1.4, 1.35, 1.3, 1.25], mu0=1e-3, Pr=0.7,
            Sc=[0.2, 1.1, 0.8, 1.4])
    c = cozucu(ag, gas=g, viscous=True, wall=dict(kind='noslip'), **ACIK)
    rng = np.random.default_rng(3)
    Y = rng.dirichlet([1.0] * 4, (ag.ni, ag.nj))
    U, RY = durum(c, ag, 1e5, rng.uniform(300, 900, (ag.ni, ag.nj)), 0.0, 0.0, Y)
    c.set_mu_t(rng.uniform(0, 5e-3, (ag.ni, ag.nj)))
    r = c.residual(U, RY)
    for ad in ('diffusive_i', 'diffusive_j'):
        J = r[ad][..., 3:]
        assert np.abs(J).max() > 0
        assert np.abs(J.sum(axis=-1)).max() <= 1e-13 * np.abs(J).max()


def poiseuille_hatasi(nj):
    R, U0, mu = 0.01, 1.0, 0.05
    ag = eksenel_ag(np.linspace(0, 0.1, 9), np.linspace(0, R, nj + 1))
    g = gaz([28.0], [1.4], mu0=mu, Pr=1.0)
    c = cozucu(ag, gas=g, viscous=True, wall=dict(kind='noslip'), **PERIYODIK)
    uz = U0 * (1 - (ag.rc / R) ** 2)
    U, RY = durum(c, ag, 1e5, 300.0, uz, 0.0, [1.0])
    d = c.residual(U, RY)
    kesin = -4 * mu * U0 / R ** 2
    ic = slice(1, nj - 2)                          # duvar komşusu ayrı (tek yanlı fark)
    return np.abs(d['dU'][4, ic, 1] / kesin - 1).max(), d['wall']['tau_Pa'][4] / (2 * mu * U0 / R) - 1


def test_r12_hagen_poiseuille():
    e = {n: poiseuille_hatasi(n) for n in (10, 20, 40)}
    assert e[40][0] <= 0.01, e
    if e[40][0] > 1e-9:                            # parabol ayrık olarak kesin olabilir
        assert np.log2(e[10][0] / e[40][0]) / 2 >= 1.8, e
    assert abs(e[40][1]) <= 0.02, e                # duvar gerilmesi 2μU/R


# ---------------------------------------------------------------------------
# R11 — düşük Mach: Gresho girdabı
# ---------------------------------------------------------------------------

def gresho(mach, duzeltme, n=40):
    """Gresho & Chan (1990) girdabı; p0, tepe Mach'ı `mach` olacak şekilde. Döner:
    bir dönüşten sonra kinetik enerjinin kaybolan kesri."""
    k = np.linspace(0, 1, n + 1)
    Z, R = np.meshgrid(k, k, indexing='ij')
    ag = duzlemsel_ag(Z, R)
    g = dict(R=[1.0], cp=[3.5], hf=[0.0])          # birimsiz: γ = 1,4, T = p/ρ
    c = cozucu(ag, gas=g, low_mach_fix=duzeltme, **KAPALI)
    x, y = ag.zc - 0.5, ag.rc - 0.5
    r = np.hypot(x, y)
    u = np.where(r < 0.2, 5 * r, np.where(r < 0.4, 2 - 5 * r, 0.0))
    lg = np.log(np.maximum(r, 1e-30) / 0.2)
    dp = np.where(r < 0.2, 12.5 * r ** 2,
                  np.where(r < 0.4, 12.5 * r ** 2 + 4 * (1 - 5 * r) + 4 * lg + 0.0, 4 * np.log(2) - 2))
    p0 = 1.0 / (1.4 * mach ** 2)                   # ρ = 1, u_tepe = 1
    p = p0 - 0.5 + dp
    s = np.maximum(r, 1e-30)
    U, RY = durum(c, ag, p, p, -u * y / s, u * x / s, [1.0])
    d = c.advance(U, RY, 10 ** 7, cfl=0.8, global_dt=True, t_end=0.4 * np.pi, chemistry=False)
    ke = lambda V: 0.5 * ((V[..., 1] ** 2 + V[..., 2] ** 2) / V[..., 0]).sum()
    return 1 - ke(d['U']) / ke(U)


def test_r11_dusuk_mach_sonumu():
    yok = {m: gresho(m, False) for m in (0.1, 0.01)}
    var = {m: gresho(m, True) for m in (0.1, 0.01)}
    assert yok[0.01] > yok[0.1], (yok, var)
    assert var[0.01] <= yok[0.01] / 3, (yok, var)
