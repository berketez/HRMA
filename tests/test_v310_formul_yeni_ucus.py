"""Formüller sayfası: uçuşta gövde borusu ve kanat (8.4), üst kademe yakışı (9.6), gövde boyunca yük (9.7)."""
import math
import time

import numpy as np
import pytest

from hrma.analysis import airframe_strength as G
from hrma.analysis import orbit_insertion as O
from hrma.analysis import vehicle_loads as Y
from tests.support.formul_latex import Islev, esit, kosu, q, sina, sinama

SP8007 = 'NASA/SP-8007-2020/REV 2 '
#: (dış çap, cidar) [m]
BORU = ((0.150, 0.0015), (0.080, 0.002))
E, NU = 68.9e9, 0.33


def _boru(d, t):
    s = G.tube_section(d, t)
    # halka kesit, elle
    assert s['area'] == pytest.approx(math.pi * t * (d - t), rel=1e-12)
    assert s['inertia'] == pytest.approx(math.pi / 64 * (d ** 4 - (d - 2 * t) ** 4), rel=1e-12)
    return s


# --- 8.4 -------------------------------------------------------------------
@sinama('s8_4', 1, BORU, sinif='yeni', program='airframe_strength.tube_section, max_von_mises', kaynak='kiriş kuramı')
def _(k, n):
    s, N, M = _boru(*n), 8000.0, 450.0
    ortam = {'N': q(N, 'N'), 'A': q(s['area'], 'm^2'), 'M': q(M, 'N*m'), 'r_o': q(s['ro'], 'm'), 'I': q(s['inertia'], 'm^4')}
    esit(k, ortam, q(float(G.max_von_mises(N / s['area'], M * s['ro'] / s['inertia'], 0.0)), 'Pa'))


@sinama('s8_4', 2, BORU, sinif='yeni', program="airframe_strength.tube_section 'shear_per_force'", kaynak='kiriş kuramı: τ = V·Q/(I·2t)')
def _(k, n):
    s, V = _boru(*n), 300.0
    ortam = {'V': q(V, 'N'), 'r_o': q(s['ro'], 'm'), 'r_i': q(s['ri'], 'm'), 'I': q(s['inertia'], 'm^4'), 't': q(n[1], 'm')}
    esit(k, ortam, q(V * s['shear_per_force'], 'Pa'))


@sinama('s8_4', 3, BORU, sinif='yeni', program="airframe_strength.shell_critical_stresses 'axial'", kaynak=SP8007 + 'Denk. 7')
def _(k, n):
    s = _boru(*n)
    c = G.shell_critical_stresses(n[0], n[1], E, NU, 1e15, 1.0)      # akma sınırı devrede değil
    esit(k, {r'\gamma_{k}': q(c['gamma_axial']), 'E': q(E, 'Pa'), r'\nu': q(NU), 't': q(n[1], 'm'), 'r': q(s['r_mid'], 'm')},
         q(c['axial'], 'Pa'))


@sinama('s8_4', 4, BORU, sinif='yeni', program='airframe_strength.knockdown_axial, knockdown_bending', kaynak=SP8007 + 'Denk. 9–10, 14–15')
def _(k, n):
    s = _boru(*n)
    ortam = {'r': q(s['r_mid'], 'm'), 't': q(n[1], 'm')}
    esit(k, ortam, q(G.knockdown_axial(s['r_mid'] / n[1])))
    esit(k, ortam, q(G.knockdown_bending(s['r_mid'] / n[1])), denklem=1)


@sinama('s8_4', 5, BORU, sinif='yeni', program="airframe_strength._check_tube 'interaction'", kaynak=SP8007 + 'Denk. 41')
def _(k, n):
    s, N, M = _boru(*n), 8000.0, 450.0
    kayit = dict(elastic_modulus=E, poisson_ratio=NU, yield_strength=276e6, ultimate_strength=310e6)
    r = G._check_tube(n[0], n[1], kayit, np.array([[-N]]), np.array([[0.0]]), np.array([[M]]), [None], 1.0)
    c = r['critical']
    esit(k, {r'\sigma_c': q(N / s['area'], 'Pa'), r'\sigma_{cr,c}': q(c['axial'], 'Pa'),
             r'\sigma_b': q(M * s['ro'] / s['inertia'], 'Pa'), r'\sigma_{cr,b}': q(c['bending'], 'Pa')},
         q(float(r['interaction'][0, 0])))


@sinama('s8_4', 6, ((0.811, 0.48, 0.0320, 101325.0), (1.6, 0.0, 0.05, 26436.0)), sinif='yeni', program='airframe_strength.flutter_mach',
        kaynak='Martin, NACA TN 4197 (1958), Denk. 18')
def _(k, n):
    a, uc, tc, p = n
    ortam = {'G': q(26e9, 'Pa'), r'\varepsilon': q(0.25), r'\gamma': q(1.4), 'p': q(p, 'Pa'), 'A_f': q(a),
             't': q(tc * 0.25, 'm'), 'c': q(0.25, 'm'), r'\lambda': q(uc)}
    esit(k, ortam, q(float(G.flutter_mach(26e9, a, uc, tc, p))))


# --- 9.6 -------------------------------------------------------------------
YOR = ((200e3, 7900.0, 2.0), (350e3, 7300.0, -4.0))      # irtifa m, hız m/s, uçuş yolu açısı derece


def _yorunge(n):
    r, g = O.R_EARTH_EQUATORIAL + n[0], math.radians(n[2])
    el = O.elements(r, 0.0, n[1] * math.sin(g), n[1] * math.cos(g))
    ortam = {'r': q(r, 'm'), 'v': q(n[1], 'm/s'), r'\mu': q(O.MU_EARTH, 'm^3/s^2'), r'\gamma': q(g, 'rad'),
             'a_{orb}': q(el['a'], 'm'), 'e': q(el['e']), 'R_E': q(O.R_EARTH_EQUATORIAL, 'm')}
    return el, ortam


@sinama('s9_6', 1, YOR, sinif='yeni', program="orbit_insertion.elements 'a'", kaynak='enerji bağıntısı (vis-viva)')
def _(k, n):
    el, ortam = _yorunge(n)
    esit(k, ortam, q(el['a'], 'm'))


@sinama('s9_6', 2, YOR, sinif='yeni', program="orbit_insertion.elements 'e'", kaynak='açısal momentum: h² = μ·a·(1 − e²)')
def _(k, n):
    el, ortam = _yorunge(n)
    esit(k, ortam, q(el['e']), rel=1e-7)


@sinama('s9_6', 3, YOR, sinif='yeni', program="orbit_insertion.elements 'rp', 'ra'", kaynak='elips geometrisi')
def _(k, n):
    el, ortam = _yorunge(n)
    esit(k, ortam, q(el['rp'] - O.R_EARTH_EQUATORIAL, 'm'), rel=1e-6)
    esit(k, ortam, q(el['ra'] - O.R_EARTH_EQUATORIAL, 'm'), denklem=1, rel=1e-6)


def _polar(F, tb, mp, m0, h, v, gamma_deg, aci_deg, surukleme):
    """Bağımsız: hızla sabit açı yapan itki ve sabit sürükleme ivmesi, kutupsal
    denklemler; her kayıp kendi integraliyle."""
    from scipy.integrate import solve_ivp
    ca, sa = math.cos(math.radians(aci_deg)), math.sin(math.radians(aci_deg))

    def f(t, y):
        r, u, w = y[:3]
        hiz, a = math.hypot(u, w), F / (m0 - mp / tb * t)
        g, boyuna, dik = O.MU_EARTH / r ** 2, a * ca - surukleme, a * sa
        return [u, w * w / r - g + (boyuna * u + dik * w) / hiz, -u * w / r + (boyuna * w - dik * u) / hiz,
                a, g * u / hiz, a * (1.0 - ca), surukleme]
    g0 = math.radians(gamma_deg)
    s = solve_ivp(f, (0, tb), [O.R_EARTH_EQUATORIAL + h, v * math.sin(g0), v * math.cos(g0), 0.0, 0.0, 0.0, 0.0],
                  rtol=1e-11, atol=1e-9)
    y = s.y[:, -1]
    return y[3], math.hypot(y[1], y[2]) - v, y[4], y[5], y[6]


@sinama('s9_6', 4, ((20e3, 200.0, 1300.0, 2000.0, 180e3, 6500.0, 5.0, 12.0, 0.2), (3e3, 90.0, 95.0, 160.0, 150e3, 5000.0, 12.0, 20.0, 0.5)),
        sinif='yeni', program='orbit_insertion: Δv bütçesi (delta_v)', kaynak='hareket denkleminin hız yönündeki integrali')
def _(k, n):
    ideal, *parca = _polar(*n)
    assert min(parca) > 1.0
    esit(k, {r'\Delta v_{%s}' % ad: q(v, 'm/s') for ad, v in zip(('gained', 'gravity', 'steering', 'drag'), parca)}, q(ideal, 'm/s'), rel=1e-7)


# --- 9.7 -------------------------------------------------------------------
KIRIS = ((30.0, 1.1, 900.0, 1.4), (12.0, 1.35, 250.0, 1.0))      # kütle, ağırlık merkezi, yük, basınç merkezi (boy 2,4 m)


def _kiris(n):
    m, xcg, N, xcp = n
    kutle, yuk = Y.spread(0.0, 2.4, m, xcg), Y.spread(0.0, 2.4, N, xcp)
    b = Y.Beam(2.4, kutle, [])
    c = b.lateral(yuk)
    assert b.x_cg == pytest.approx(xcg) and c['x_force'] == pytest.approx(xcp)

    def cizgi(p):
        (_a, _b, w0, _wm, w1), = p
        return lambda s: w0 + (w1 - w0) * s / 2.4
    return b, c, cizgi(kutle), cizgi(yuk)


def _ortam(n):
    b, c, ml, f = _kiris(n)
    ortam = {'N_a': q(n[2], 'N'), 'x_{cp}': q(n[3], 'm'), 'x_{cg}': q(n[1], 'm'), 'I_y': q(b.inertia, 'kg*m^2'), 'm': q(n[0], 'kg'),
             r'\dot{\omega}': q(c['alpha_ddot'], '1/s^2'), 'f': Islev(lambda s: q(f(s.v), 'N/m')), 'm_l': Islev(lambda s: q(ml(s.v), 'kg/m')),
             'a': Islev(lambda s: q(c['a_cg'] + c['alpha_ddot'] * (s.v - n[1]), 'm/s^2'))}
    return b, c, ortam


@sinama('s9_7', 1, KIRIS, sinif='yeni', program="vehicle_loads.Beam.lateral 'alpha_ddot'", kaynak='NASA CR-151905; serbest cismin moment dengesi')
def _(k, n):
    b, c, ortam = _ortam(n)
    esit(k, ortam, q(c['alpha_ddot'], '1/s^2'))


@sinama('s9_7', 2, KIRIS, sinif='yeni', program="vehicle_loads.Beam.lateral 'a_cg', 'alpha_ddot'", kaynak='rijit cismin ivme alanı')
def _(k, n):
    b, c, ortam = _ortam(n)
    for x in (0.2, 2.0):
        esit(k, dict(ortam, x=q(x, 'm')), q(c['a_cg'] + c['alpha_ddot'] * (x - n[1]), 'm/s^2'))


@sinama('s9_7', 3, KIRIS, sinif='yeni', program="vehicle_loads.Beam.lateral 'V'", kaynak='NASA CR-151905; kiriş kuramı')
def _(k, n):
    b, c, ortam = _ortam(n)
    for i in (b.x.size // 3, 2 * b.x.size // 3):
        esit(k, dict(ortam, x=q(float(b.x[i]), 'm')), q(float(c['V'][i]), 'N'), rel=1e-6)


@sinama('s9_7', 4, KIRIS, sinif='yeni', program="vehicle_loads.Beam.lateral 'M'", kaynak='kiriş kuramı')
def _(k, n):
    b, c, ortam = _ortam(n)
    # kesme burada üçüncü derece çokterimlidir: düğümlerden tam kurulur
    V = np.poly1d(np.polyfit(b.x, c['V'], 3))
    for i in (b.x.size // 3, 2 * b.x.size // 3):
        esit(k, {'x': q(float(b.x[i]), 'm'), 'V': Islev(lambda s: q(float(V(s.v)), 'N'))}, q(float(c['M'][i]), 'N*m'), rel=1e-5)


@pytest.mark.parametrize('b, i, nokta', kosu(__name__))
def test_kutu(b, i, nokta):
    sina(b, i, nokta)
