# tests/cfd_native — GERÇEK KİMYALI YANMA: karışım uzunluğu (P2), hibrit port (P1, P3)
"""Ölçütler: ``native/cfd/tools/yanma/YANMA_GERCEK_KABUL.md``.

P2 sınama gazıyladır (tepkimesiz boru). Uzun port koşusu (P1, P3) burada
YAPILMAZ: ``gercek_port.py`` elle koşulur, sonucu ``cikti/gercek_port_*.json``'dadır
(22 Ara'da tam yakınsamadı). Burada kurulum ve üfleme sözleşmesi sınanır.
"""

from __future__ import annotations

import sys

import numpy as np
import pytest
from scipy.optimize import brentq

from tests.cfd_native import KOK
from tests.cfd_native.test_rx_ortak import cozucu, durum, eksenel_ag, gaz

YANMA = KOK / 'native' / 'cfd' / 'tools' / 'yanma'
sys.path.insert(0, str(YANMA))


# --- P2: tam gelişmiş boru ----------------------------------------------------

def prandtl_karman(Re):
    """Darcy sürtünme katsayısı, pürüzsüz boru: 1/√f = 2 log₁₀(Re √f) − 0,8."""
    return brentq(lambda f: 1 / np.sqrt(f) - 2 * np.log10(Re * np.sqrt(f)) + 0.8, 1e-3, 0.1)


def gelismis_profil(Re, r):
    """Aynı modelin 1B çözümü (bağımsız tümleme): τ = τ_w r/R; döner u(r)/U, f."""
    R, rho, U, mu = 0.5, 1.0, 1.0, 1.0 / Re
    y = np.concatenate([[0.0], np.geomspace(1e-7, R, 6000)])

    def coz(tw):
        s = 1 - y / R
        tau = np.maximum(tw * s, 0.0)
        l = R * (0.14 - 0.08 * s ** 2 - 0.06 * s ** 4)
        D = -np.expm1(-y * np.sqrt(rho * tau) / mu / 26.0)
        du = 2 * tau / (mu + np.sqrt(mu ** 2 + 4 * rho * (l * D) ** 2 * tau))
        u = np.concatenate([[0.0], np.cumsum(0.5 * (du[1:] + du[:-1]) * np.diff(y))])
        return u, 2 * np.sum(0.5 * (u[1:] * s[1:] + u[:-1] * s[:-1]) * np.diff(y)) / R   # ortalama hız
    tw = brentq(lambda t: coz(t)[1] - U, 1e-5, 1e-1)
    return np.interp(R - r, y, coz(tw)[0]), 8 * tw / (rho * U ** 2)


def test_p2_model_kendisi_prandtl_karman():
    for Re in (3e4, 1e5, 1e6):
        assert abs(gelismis_profil(Re, np.array([0.1]))[1] / prandtl_karman(Re) - 1) <= 0.05


def boru_kosusu(Re=1e5, nz=10, nj=40, cap=6.0, mach=0.05, adim=20000):
    R, U, rho = 0.5, 1.0, 1.0
    g = gaz([28.0], [1.4], mu0=rho * U * 2 * R / Re, Pr=0.7, T_min=1e-6)
    Rg = g['R'][0]
    T = (U / mach) ** 2 / (1.4 * Rg)
    p = rho * Rg * T
    f = prandtl_karman(Re)
    ilk = 1.0 * g['mu0'] / (rho * np.sqrt(f / 8) * U)     # ilk hücre boyu y⁺ = 1
    q = brentq(lambda q: ilk * (q ** nj - 1) / (q - 1) - R, 1 + 1e-9, 3)
    y = np.concatenate([[0], np.cumsum(ilk * q ** np.arange(nj))])
    y[-1] = R
    r = R - y[::-1]
    r[0] = 0.0
    ag = eksenel_ag(np.linspace(0, cap * 2 * R, nz + 1), r)
    u, f_model = gelismis_profil(Re, ag.rc[0])
    u *= U / (np.sum(u * ag.face_i[0, :, 0]) / ag.face_i[0, :, 0].sum())
    c = cozucu(ag, gas=g, viscous=True, flux_form='ausm_up', u_ref=U, limiter='van_albada', shock_sensor=False,
               turbulence='mixing_length',
               inlet=dict(kind='mass_flux', G=rho * u, T=np.full(nj, T), Y=np.ones((nj, 1))),
               outlet=dict(kind='pressure', pb=p), wall=dict(kind='noslip'))
    V, Y = durum(c, ag, p, T, u[None, :], 0.0, [1.0])
    d = c.steady(V, Y, adim, cfl=0.8, cfl_start=0.1, ramp_steps=300, precondition=True, chemistry=False, tol=1e-6,
                 rho_scale=rho * U / R, energy_scale=rho * U * 3.5 * Rg * T / R)
    return dict(f=8 * d['wall']['tau_Pa'] / (rho * U ** 2), f_model=f_model, f_pk=f, adim=d['steps'],
                yakinsadi=d['converged'], kalinti=float(d['rho_residual'][-1]))


def test_p2_boru_surtunmesi():
    s = boru_kosusu()
    son = s['f'][4:-1]                                     # girişten ≥ 2,4 çap, çıkış hücresi hariç
    assert np.abs(son / s['f_pk'] - 1).max() <= 0.05, s


# --- P1 kurulumu: kısa koşu ve üfleme sözleşmesi -----------------------------------

def test_p1_port_kurulumu_ve_ufleme():
    import gercek_port as gp
    ag, c, mdot = gp.kur(12, 24)
    U, RY = gp.baslangic(ag, c, mdot)
    ayar = dict(cfl=0.02, precondition=True, rho_scale=gp.G_OX / gp.BOY, energy_scale=gp.G_OX / gp.BOY * 3.0e6)
    alan = 2 * np.pi * gp.YARICAP * np.diff(ag.Z[:, 0])
    f = gp.akislar()
    for m in (mdot, 0.5 * mdot):
        c.set_blowing(m)
        d = c.steady(U, RY, 20, **ayar)
        # Duvardan giren kütle ve C₂H₄ akısı verilenin kendisidir.
        assert abs(d['flux_wall'][0] / -np.sum(m * alan) - 1) <= 1e-12
        assert np.allclose(d['flux_wall'][4:], -np.sum(m * alan) * f['Yf'], rtol=1e-12, atol=0)
        w = c.primitives(d['U'], d['rhoY'])
        assert 3000.0 < w['T'].max() < 4000.0 and (d['wall']['q_W_m2'] > 0).all()
        assert d['mu_t'].max() > 10 * f['mu']                  # türbülans çalışıyor
        assert d['limited_cells'] == 0
    for bozuk in (mdot[:-1], -mdot, np.full_like(mdot, np.nan)):
        with pytest.raises(ValueError, match='üfleme'):
            c.set_blowing(bozuk)
