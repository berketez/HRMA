# -*- coding: utf-8 -*-
"""Taylor–Maccoll konik akışı ⟷ C++ 2B Euler (kabul: KABUL_2B.md D6).

Referans kendi ODE çözümümüzdür (kalorik mükemmel gaz, sıfır hücum açısı):
eğik şok bağıntısından başlanıp koni yüzeyine (v_θ = 0) kadar
    dv_r/dθ = v_θ
    dv_θ/dθ = [v_θ² v_r − A (2 v_r + v_θ cot θ)] / (A − v_θ²),  A = (γ−1)/2 (1 − v_r² − v_θ²)
tümlenir (hızlar V_maks ile boyutsuz). Denklem: Taylor & Maccoll, Proc. R. Soc. A
139 (1933) 278 — makale bu oturumda açılmadı: kaynak doğrulanmadı; doğruluğu iki
bağımsız denetimle sınanır (``ic_denetim``: yüzeyde kütle akısı dengesi; küresel yüzeyde
kütle dengesi; ikincisi yayımlanmış hesaplar (``NPARC``).
"""
import argparse

import numpy as np

from ortak import native, yaz

GAM = 1.4

#: NPARC Alliance Validation Archive, cone10 sayfası, Tablo 4 (22 Ara 2026'da okundu):
#: https://www.grc.nasa.gov/www/wind/valid/cone10/cone10.html
#: Beş hesap (WIND, NPARC, Wind-US; eksenel simetrik ve 3B) p/p1 = 1,3740–1,3741 ve M = 2,1467–2,1469
#: verir. Sayfanın "Theory" satırı (p/p1 = 1,4234, şok 27,1843°) kendi M'siyle ve beş hesapla çelişir
#: (%3,46 fark); aynı M ve p buradaki ODE'den de çıkar. Kuram satırı KULLANILMAZ, çelişki yazılır.
NPARC = dict(M_yuzey=2.1469, p_yuzey_hesaplar=(1.3740, 1.3741), p_yuzey_kuram_satiri=1.4234,
             sok_deg_kuram_satiri=27.1843)


def egik_sok(M, b, g=GAM):
    """Şok açısı b [rad] → (sapma, M2, p2/p1, rho2/rho1)."""
    mn = M * np.sin(b)
    p = 1 + 2 * g / (g + 1) * (mn ** 2 - 1)
    r = (g + 1) * mn ** 2 / ((g - 1) * mn ** 2 + 2)
    d = b - np.arctan(np.tan(b) / r)
    mn2 = np.sqrt((1 + (g - 1) / 2 * mn ** 2) / (g * mn ** 2 - (g - 1) / 2))
    return d, mn2 / np.sin(b - d), p, r


def alan(M, b, g=GAM):
    """Şoktan koni yüzeyine: (theta_c, solve_ivp sonucu, V2, p2, r2)."""
    from scipy.integrate import solve_ivp
    d, M2, p2, r2 = egik_sok(M, b, g)
    V = (2 / ((g - 1) * M2 ** 2) + 1) ** -0.5

    def f(t, y):
        vr, vt = y
        A = (g - 1) / 2 * (1 - vr ** 2 - vt ** 2)
        return [vt, (vt ** 2 * vr - A * (2 * vr + vt / np.tan(t))) / (A - vt ** 2)]
    dur = lambda t, y: y[1]
    dur.terminal = True
    s = solve_ivp(f, (b, 1e-4), [V * np.cos(b - d), -V * np.sin(b - d)], events=dur,
                  rtol=1e-11, atol=1e-13, dense_output=True)
    return s.t[-1], s, M2, p2, r2


def taylor_maccoll(M, koni_deg, g=GAM):
    """{sok_deg, p_yuzey/p1, M_yuzey, Cp}; şok açısı ikiye bölmeyle."""
    hedef = np.radians(koni_deg)
    a, b = np.arcsin(1 / M) + 1e-6, np.radians(60.0)
    for _ in range(80):
        c = 0.5 * (a + b)
        a, b = (c, b) if alan(M, c, g)[0] < hedef else (a, c)
    tc, s, M2, p2, r2 = alan(M, a, g)
    vr = s.y[0, -1]
    Mc = np.sqrt(2 / (g - 1) * vr ** 2 / (1 - vr ** 2))
    iz = lambda m: (1 + (g - 1) / 2 * m ** 2) ** (-g / (g - 1))
    pc = p2 * iz(Mc) / iz(M2)
    # iç denetim: r yarıçaplı koni kesitinde kütle — şok arkası giriş = kesitten çıkış
    th = np.linspace(tc, a, 4001)
    v = s.sol(th)
    q2 = (v ** 2).sum(0)
    V22 = 1 / (1 + 2 / ((g - 1) * M2 ** 2))
    rho = r2 * ((1 - q2) / (1 - V22)) ** (1 / (g - 1))          # ρ/ρ1, izantropik
    # küresel yüzey R = 1: ∫ρ v_r 2π sinθ dθ = ρ1 V1 π sin²β (kütle korunumu)
    V1 = 1 / np.sqrt(1 + 2 / ((g - 1) * M ** 2))
    y = rho * v[0] * 2 * np.pi * np.sin(th)
    cik = float(np.sum((y[1:] + y[:-1]) * np.diff(th)) / 2)
    gir = V1 * np.pi * np.sin(a) ** 2
    return dict(M=M, koni_deg=koni_deg, sok_deg=float(np.degrees(a)), p_yuzey=float(pc),
                M_yuzey=float(Mc), Cp=float((pc - 1) / (g * M ** 2 / 2)),
                kutle_ic_denetim=float(cik / gir - 1))


def cfd(M, koni_deg, n, t_gecis=6.0):
    """Tek blok: önde eksen, arkada koni duvarı. n: koni boyunca hücre."""
    mod = native('fast')
    mb, sv = mod.multiblock, mod.solver
    t = np.tan(np.radians(koni_deg))
    n0, nj = n // 6, int(n * 0.6)
    z = np.concatenate([np.linspace(-1 / 6, 0, n0 + 1), np.linspace(0, 1, n + 1)[1:]])
    alt = np.where(z > 0, z * t, 0.0)
    e = np.linspace(0, 1, nj + 1)
    Z = np.ascontiguousarray(np.repeat(z[:, None], nj + 1, 1))
    R = np.ascontiguousarray(alt[:, None] + (0.75 - alt)[:, None] * e[None, :])
    ni = n0 + n
    dom = mb.Domain([('koni', Z, R)], [], [
        (0, 'imin', 0, nj, 'external'), (0, 'imax', 0, nj, 'pressure_outlet'),
        (0, 'jmin', 0, n0, 'axis'), (0, 'jmin', n0, ni, 'slip_wall'),
        (0, 'jmax', 0, ni, 'far_field')])
    u = M * np.sqrt(GAM)                                     # ρ = p = 1
    amb = mb.Ambient(1.0, 1.0, 1.0, coflow=u)
    s = sv.JetSolver(dom, gamma=GAM, ambient=amb, inlet=dict(state=(1.0, u, 0.0, 1.0)),
                     outlet_backflow='far_field')
    U = np.empty((ni, nj, 4))
    U[...] = [1.0, u, 0.0, 1 / (GAM - 1) + 0.5 * u * u]
    s.set_state([np.ascontiguousarray(U)])
    r = s.advance(t_end=t_gecis * (7 / 6) / u, max_steps=200000, cfl=0.6, cfl_start=0.2, ramp_steps=200,
                  first_order_steps=50, time_budget_s=100.0)
    U = s.state()[0]
    p = (GAM - 1) * (U[..., 3] - 0.5 * (U[..., 1] ** 2 + U[..., 2] ** 2) / U[..., 0])
    zc = 0.5 * (z[1:] + z[:-1])
    pw = 1.5 * p[n0:, 0] - 0.5 * p[n0:, 1]
    zk = zc[n0:]
    sec = (zk > 0.5) & (zk < 0.95)
    # Şok yeri: sütunda basınç sıçramasının yarısı (serbest akım ↔ şok ardı), z ∈ (0,5; 0,95)
    aci = []
    for i in np.nonzero((zc > 0.5) & (zc < 0.95))[0]:
        rc = 0.5 * (R[i, 1:] + R[i, :-1] + R[i + 1, 1:] + R[i + 1, :-1]) / 2
        aci.append((zc[i], rc, p[i]))
    return dict(n=n, ni=ni, nj=nj, neden=r['reason'], adim=r['steps'], sure_s=r['runtime_s'],
                p_yuzey=float(np.mean(pw[sec])), p_yuzey_hucre=float(np.mean(p[n0:, 0][sec])),
                p_yayilim=float(np.ptp(pw[sec]) / np.mean(pw[sec])), _sutun=aci)


def sok_acisi(sutun, p2):
    """Basıncın (1 + p2)/2'yi geçtiği yarıçapların z'ye doğrusal uyumu; tepe z = 0."""
    a = []
    for z, r, p in sutun:
        e = 0.5 * (1 + p2)
        k = np.nonzero(p > e)[0]
        if k.size == 0 or k[-1] + 1 >= p.size:
            continue
        k = k[-1]
        a.append((z, r[k] + (p[k] - e) / (p[k] - p[k + 1]) * (r[k + 1] - r[k])))
    a = np.array(a)
    return float(np.degrees(np.arctan(np.sum(a[:, 0] * a[:, 1]) / np.sum(a[:, 0] ** 2))))


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('--M', type=float, default=2.35)
    a.add_argument('--koni', type=float, default=10.0)
    a.add_argument('--n', default='50,100,200')
    o = a.parse_args()
    tm = taylor_maccoll(o.M, o.koni)
    print(tm)
    p2 = egik_sok(o.M, np.radians(tm['sok_deg']))[2]
    k = []
    for n in map(int, o.n.split(',')):
        r = cfd(o.M, o.koni, n)
        r['sok_deg'] = sok_acisi(r.pop('_sutun'), p2)
        r['p_fark'] = r['p_yuzey'] / tm['p_yuzey'] - 1
        r['Cp_fark'] = (r['p_yuzey'] - tm['p_yuzey']) / (tm['p_yuzey'] - 1)
        r['sok_fark_deg'] = r['sok_deg'] - tm['sok_deg']
        k.append(r)
        print({q: (round(v, 5) if isinstance(v, float) else v) for q, v in r.items()}, flush=True)
    yaz('koni.json', dict(referans=tm, sok_ardi_p=float(p2), cfd=k))
