"""Gerçek kimyalı koşuların ortak yardımcıları: mekanizma, ağ, Cantera başvurusu.

Çekirdek ``tests.cfd_native.test_euler_ortak.cekirdek`` ile yüklenir
(``HRMA_EULER_YAPI``, ``HRMA_EULER_EKLENTI``).
"""

import functools
import pathlib
import sys

import numpy as np
from scipy.optimize import brentq, minimize_scalar

KOK = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(KOK))
from hrma.chemistry import native_mechanism  # noqa: E402
from tests.cfd_native.test_euler_ortak import cekirdek  # noqa: E402

RU = 8.31446261815324          # J/(mol K), CODATA 2018 (kesin)


@functools.lru_cache(maxsize=None)
def mekanizma(ad):
    """(Chemistry, tür adları)."""
    k = cekirdek().chem.Chemistry(native_mechanism(ad))
    return k, [k.species_name(s) for s in range(k.num_species)]


def kutle_kesri(ad, **y):
    """Verilen türlerin kütle kesirleri; toplam 1'e bölünür."""
    _, adlar = mekanizma(ad)
    v = np.zeros(len(adlar))
    for tur, deger in y.items():
        v[adlar.index(tur)] = deger
    v /= v.sum()
    v[np.argmax(v)] += 1.0 - v.sum()
    return v


def cozucu(ag, ad, **ayar):
    return cekirdek().RxSolver(*ag.metrikler, chemistry=mekanizma(ad)[0], **ayar)


def durum(c, ag, p, T, uz, ur, Y):
    a = [np.ascontiguousarray(np.broadcast_to(np.asarray(x, float), (ag.ni, ag.nj)).copy())
         for x in (p, T, uz, ur)]
    y = np.broadcast_to(np.asarray(Y, float), (ag.ni, ag.nj, c.ns)).copy()
    y = np.clip(y, 0.0, None)
    y /= y.sum(axis=-1, keepdims=True)
    return c.state(*a, np.ascontiguousarray(y))


def cantera_gaz(ad):
    from tests.chemistry.cantera_bridge import cantera_solution
    return cantera_solution(ad)


def cj_denge(ad, T0, p0, Y0):
    """Cantera denge Hugoniot'unda en küçük dalga hızı (Chapman–Jouguet).

    Her v2 için h(T2, p2, denge) − h1 = ½ (p2 − p1)(v1 + v2) kökü aranır;
    D = v1 √((p2 − p1)/(v1 − v2)). Döner: D, dict(p, T, rho, u) (CJ durumu,
    laboratuvar hızı).
    """
    g = cantera_gaz(ad)
    g.TPY = T0, p0, Y0
    h1, v1 = g.enthalpy_mass, 1.0 / g.density
    son = {}

    def hugoniot(v2):
        def f(T2):
            g.TDY = T2, 1.0 / v2, Y0
            g.equilibrate('TV', rtol=1e-11)
            son.update(p=g.P, T=T2, rho=1.0 / v2)
            return g.enthalpy_mass - h1 - 0.5 * (g.P - p0) * (v1 + v2)
        brentq(f, 1500.0, 5500.0, xtol=1e-7)
        return son['p']

    D = lambda v2: v1 * np.sqrt((hugoniot(v2) - p0) / (v1 - v2))
    s = minimize_scalar(D, bounds=(0.45 * v1, 0.75 * v1), method='bounded',
                        options=dict(xatol=1e-7 * v1))
    d = float(D(s.x))
    return d, dict(son, u=d * (1 - s.x / v1))


def tutusma_boyu(ad, D, T0, p0, Y0):
    """Şok ardı donmuş durumda (Cantera) sabit hacim tutuşma boyu u₂·τ (m) ve T₂.

    Yalnız ağ boyu seçmek için; hıza girmez.
    """
    import cantera as ct
    g = cantera_gaz(ad)
    g.TPY = T0, p0, Y0
    r1, h1 = g.density, g.enthalpy_mass
    m, P, H = r1 * D, p0 + r1 * D * D, h1 + 0.5 * D * D

    def f(u):
        p = P - m * u
        g.TPY = p * u / m * g.mean_molecular_weight / (RU * 1e3), p, Y0
        return g.enthalpy_mass + 0.5 * u * u - H
    u2 = brentq(f, 0.08 * D, 0.4 * D)
    f(u2)
    T2 = g.T
    r = ct.IdealGasReactor(g)
    ag = ct.ReactorNet([r])
    t, T = [0.0], [T2]
    while ag.time < 1e-4 and len(t) < 20000:
        ag.step()
        t.append(ag.time)
        T.append(r.T)
    return float(u2 * t[int(np.argmax(np.gradient(T, t)))]), float(T2)
