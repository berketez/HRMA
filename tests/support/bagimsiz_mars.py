"""Soğutma marşının BAĞIMSIZ hesabı — ``RegenCooling``in hiçbir hesap işlevi
çağrılmaz (SAYI/B27).

Burada yeniden yazılanlar: çizilen kontur (kosinüs yakınsak, 0,382·r_t boğaz
yayı, 30°/8° teğetli kuadratik çan), alan–Mach kökü, Bartz (Sutton Eş. 8-22 σ;
boğaz eğriliği 1,5·r_t, ürünün beyanlı kabulü), Dittus-Boelter + Sieder-Tate
(RP-1) ya da Jackson 1979 (metan/hidrojen, CoolProp), kaburga kanadı
(Incropera Eş. 3.86), Haaland sürtünmesi, ivmelenme düşümü.
Üründen yalnız VERİ okunur: marş girdileri, RP-1 özellik tablosu, SP-125 Şekil
4-25 birikim noktaları, astarın ısı iletkenliği.
"""

import functools
import math

import numpy as np
from scipy.optimize import brentq

RU = 8314.462618
UZUNLUK_KESRI = {'bell_80': 0.80, 'bell_60': 0.60}
AKISKAN = {'methane': 'Methane', 'hydrogen': 'ParaHydrogen'}


def can(rc, rt, re, tip):
    """Çizilen kontur (z, r, z_boğaz) [m]; z = 0 hazne çıkışı."""
    lc = (rc - rt) / math.tan(math.radians(30.0))
    s = np.linspace(0.0, 1.0, 27)
    z = list(lc * s)
    r = list(rt + (rc - rt) * (0.5 + 0.5 * np.cos(np.pi * s)))
    th = math.radians(15.0 if tip == 'conical' else 30.0)
    a = th * np.arange(1, 15) / 14
    z += list(lc + 0.382 * rt * np.sin(a))
    r += list(rt + 0.382 * rt * (1.0 - np.cos(a)))
    z0, r0 = z[-1], r[-1]
    if tip == 'conical':
        z.append(z0 + (re - r0) / math.tan(th))
        r.append(re)
        return np.array(z), np.array(r), lc
    z2 = lc + UZUNLUK_KESRI[tip] * (re - rt) / math.tan(math.radians(15.0))
    t0, t1 = math.tan(th), math.tan(math.radians(8.0))
    zc = (re - r0 + t0 * z0 - t1 * z2) / (t0 - t1)
    u = np.arange(1, 27) / 26
    v = 1.0 - u
    z += list(v * v * z0 + 2 * v * u * zc + u * u * z2)
    r += list(v * v * r0 + 2 * v * u * (r0 + t0 * (zc - z0)) + u * u * re)
    return np.array(z), np.array(r), lc


def mach(eps, g, sesustu):
    if eps <= 1.0 + 1e-12:
        return 1.0

    def f(m):
        return ((1.0 / m) * ((2.0 / (g + 1.0)) * (1.0 + (g - 1.0) / 2.0 * m
                                                  * m))
                ** ((g + 1.0) / (2.0 * (g - 1.0))) - eps)
    return (brentq(f, 1.0, 50.0, xtol=1e-13) if sesustu
            else brentq(f, 1e-7, 1.0, xtol=1e-14))


def sozde_kritik(akiskan, p):
    """İzobarın c_p tepesi [K]; ürün gibi 0,5 bar kovanın ortasında."""
    return _sozde_kritik(akiskan, round(p / 5e4) * 5e4)


@functools.lru_cache(maxsize=None)
def _sozde_kritik(akiskan, p):
    from CoolProp.CoolProp import PropsSI
    tc = PropsSI('Tcrit', akiskan)
    t = np.linspace(tc, 2.0 * tc, 4000)
    return float(t[int(np.argmax(PropsSI('Cpmass', 'T', t, 'P', p,
                                         akiskan)))])


def mars(mi, x, tip, nozul_cikis_yaricapi=None):
    """Marş, ``x`` [m] istasyonlarında (z = 0 hazne çıkışı).

    ``mi``: ürünün yayımladığı ``march_inputs`` (SI). ``nozul_cikis_yaricapi``
    verilirse çan o nozulundur; ceket ``x``'in son noktasında biter.
    """
    from hrma.analysis import regen_cooling as veri
    from hrma.data.materials_db import get_material
    md = mi['motor_data']
    rt = mi['throat_diameter'] / 2.0
    g, tc0, pc0 = mi['gamma'], mi['chamber_temperature'], mi['chamber_pressure']
    re = nozul_cikis_yaricapi or (
        mi['exit_diameter'] / 2.0 if 'exit_diameter' in mi
        else rt * math.sqrt(mi['expansion_ratio']))
    zk, rk, zt = can(md['chamber_diameter'] / 2.0, rt, re, tip)
    r = np.where(x < 0, md['chamber_diameter'] / 2.0, np.interp(x, zk, rk))
    n = len(x)
    rg = RU / mi['molecular_weight']
    cp = md.get('gas_cp') or g / (g - 1.0) * rg
    pr = md.get('prandtl') or 4.0 * g / (9.0 * g - 5.0)
    mu = md.get('gas_viscosity') or (
        1.184e-7 * mi['molecular_weight'] ** 0.5 * tc0 ** 0.6)
    # Bartz'ın kütle akısı P_c/c*: motor kendi c*'ını yayımlıyorsa girdi odur
    # (3.1.0; γ, c_p, μ ve Pr gibi). Yoksa ideal bağıntı.
    cs = md.get('c_star') or math.sqrt(g * rg * tc0) / (
        g * math.sqrt((2.0 / (g + 1.0)) ** ((g + 1.0) / (g - 1.0))))
    eps = np.maximum((r / rt) ** 2, 1.0)
    ust = x > zt + 1e-12
    m2 = 1.0 + (g - 1.0) / 2.0 * np.array(
        [mach(e, g, u) for e, u in zip(eps, ust)]) ** 2
    taw = tc0 * (1.0 + pr ** (1.0 / 3.0) * (m2 - 1.0)) / m2
    h0 = ((1.0 / 0.75) ** 0.1 * 0.026 / (2.0 * rt) ** 0.2 * mu ** 0.2 * cp
          / pr ** 0.6 * (pc0 / cs) ** 0.8 * eps ** -0.9)

    def sigma(tw, i):
        return 1.0 / ((0.5 * tw / tc0 * m2[i] + 0.5) ** 0.68 * m2[i] ** 0.12)

    k = get_material(mi['wall_material'])['thermal_conductivity']
    t_w, w, h = mi['wall_thickness'], mi['channel_width'], mi['channel_height']
    nk = mi['n_channels']
    rp1 = mi['coolant'] == 'rp1'
    rd = np.zeros(n)
    if rp1 and (md.get('carbon_deposit_context') or {}).get(
            'oxidizer') == 'lox':
        dar = np.array(veri.CARBON_DEPOSIT_RD_CONTRACTION_US).T
        gen = np.array(veri.CARBON_DEPOSIT_RD_EXPANSION_US).T
        rd = np.where(ust, np.where(eps > gen[0][-1], 0.0,
                                    np.interp(eps, *gen)),
                      np.interp(eps, *dar)) * veri.CARBON_DEPOSIT_RD_US_TO_SI
    dh = 2.0 * w * h / (w + h)
    gf = mi['coolant_mdot'] / nk / (w * h)
    if rp1:
        tab = veri._RP1_TABLE

        def oz(t):
            return [np.interp(t, tab[:, 0], tab[:, j]) for j in (1, 2, 3, 4)]
    else:
        from CoolProp.CoolProp import PropsSI
        fl = AKISKAN[mi['coolant']]

        def ps(o, *a):
            return PropsSI(o, *a, fl)
        t_ust = ps('Tmax')

    def denge(i, tb, pb, o, birikim):
        rho, cb, kc, muc = o[:4]
        rey, prc = gf * dh / muc, cb * muc / kc
        r_ = rd[i] if birikim else 0.0
        if not rp1:
            hb, tpc = ps('Hmass', 'T', tb, 'P', pb), o[4]

        def coz(twc):
            if rp1:
                hc = (0.023 * rey ** 0.8 * prc ** 0.4
                      * (muc / oz(twc)[3]) ** 0.14 * kc / dh)
            else:
                te = min(twc, t_ust)
                rw = ps('D', 'T', te, 'P', pb)
                cort = (ps('Hmass', 'T', te, 'P', pb) - hb) / (te - tb)
                a, b = te / tpc, tb / tpc
                us = 0.4
                if a > 1.0 and b < 1.2:
                    us += 0.2 * (a - 1.0) * (
                        1.0 if b <= 1.0 else 1.0 - 5.0 * (b - 1.0))
                hc = (0.0183 * rey ** 0.82 * prc ** 0.5 * (rw / rho) ** 0.3
                      * (cort / cb) ** us * kc / dh)
            adim = 2.0 * math.pi * (r[i] + t_w) / nk
            ml = math.sqrt(2.0 * hc / (k * max(adim - w, 1e-5))) * h
            he = hc * (w + 2.0 * math.tanh(ml) / ml * h) / adim
            if r_ > 0.0:
                hg = h0[i] * sigma(0.8 * tc0, i)
                q = (taw[i] - tb) / (1.0 / hg + r_ + t_w / k + 1.0 / he)
                return q, taw[i] - q * (1.0 / hg + r_), tb + q / he

            def f(t):
                hg = h0[i] * sigma(t, i)
                return taw[i] - (taw[i] - tb) / (
                    1.0 / hg + t_w / k + 1.0 / he) / hg - t
            th = brentq(f, tb, taw[i], xtol=1e-9)
            q = h0[i] * sigma(th, i) * (taw[i] - th)
            return q, th, tb + q / he
        return coz(brentq(lambda t: coz(t)[2] - t, tb + 1e-6, taw[i],
                          xtol=1e-9))

    ds = np.hypot(np.diff(x), np.diff(r))
    da = math.pi * (r[1:] + r[:-1]) * ds
    q, onceki = None, 0.0
    for _ in range(60):
        tb, pb = mi['coolant_inlet_temp'], mi['coolant_inlet_pressure']
        yeni, sicak = np.empty(n), np.empty(n)
        dokulen = np.full(n, np.nan)
        isi = dp = 0.0
        hb = None if rp1 else ps('Hmass', 'T', tb, 'P', pb)
        for i in range(n - 1, -1, -1):          # karşı akış: çıkıştan hazneye
            if rp1:
                o = oz(tb)
            else:
                o = [ps(a, 'T', tb, 'P', pb) for a in (
                    'D', 'Cpmass', 'conductivity', 'viscosity')]
                o.append(sozde_kritik(fl, pb))
            yeni[i], sicak[i], _ = denge(i, tb, pb, o, True)
            if rd[i] > 0.0:
                dokulen[i] = denge(i, tb, pb, o, False)[1]
            if i == 0:
                break
            qs = yeni[i] if q is None else 0.5 * (yeni[i] + q[i - 1])
            dq = qs * da[i - 1]
            isi += dq
            f = (-1.8 * math.log10(6.9 * o[3] / (gf * dh) + (
                mi['wall_roughness'] / dh / 3.7) ** 1.11)) ** -2
            d = f * ds[i - 1] / dh * 0.5 * gf * gf / o[0]
            if rp1:
                tb += dq / mi['coolant_mdot'] / o[1]
                pb -= d
            else:
                hb += dq / mi['coolant_mdot']
                d += gf * gf * (1.0 / ps('D', 'P', pb - d, 'Hmass', hb)
                                - 1.0 / o[0])
                pb -= d
                tb = ps('T', 'P', pb, 'Hmass', hb)
            dp += d
        q = yeni
        if abs(isi - onceki) < 1e-10 * isi:
            break
        onceki = isi
    return {'heat_kW': isi / 1e3, 'hot_wall_K': float(sicak.max()),
            'spalled_wall_K': (float(np.nanmax(dokulen))
                               if np.isfinite(dokulen).any() else None),
            'coolant_exit_K': float(tb), 'dp_bar': float(dp / 1e5),
            'area_m2': float(da.sum()), 'x_end_mm': float(x[-1] * 1e3),
            'r_end_mm': float(r[-1] * 1e3)}


def urun(mi):
    """Ürünün aynı girdiyle çözümü, aynı adlarla (``mars`` ile kıyas)."""
    from hrma.analysis.regen_cooling import RegenCooling
    u = RegenCooling(**mi).solve()
    s = u['summary']
    bant = (u['carbon_deposit'].get('band') or {}).get('conservative') or {}
    return u, {'heat_kW': s['total_heat_W'] / 1e3,
               'hot_wall_K': s['max_wall_hot_K'],
               'spalled_wall_K': bant.get('peak_wall_hot_K'),
               'coolant_exit_K': s['coolant_exit_temp_K'],
               'dp_bar': s['total_pressure_drop_bar'],
               'x_end_mm': u['x_mm'][-1], 'r_end_mm': u['r_mm'][-1]}
