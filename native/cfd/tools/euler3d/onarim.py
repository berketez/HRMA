# -*- coding: utf-8 -*-
"""3B Euler onarım vakaları (C3): izentropik girdap (R2b), iç şoklu lüle (R5), sıvı lüle.

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/euler3d/onarim.py \
        girdap | sok | koni

Ölçütler ``KABUL_ONARIM.md``, sonuçlar ``OLCUM_ONARIM.md``.
"""

from __future__ import annotations

import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))

# --- R2b: eş merkezli iki yay arasında izentropik girdap ------------------------

GAMMA = 1.4
R_IC, R_DIS, ACI, SIRKULASYON = 1.0, 1.4, np.pi / 3, 0.6   # sınama geometrisi (boyutsuz, R = 1)


def girdap_tam(x):
    """u_θ = C/r (dönmesiz), toplam entalpi ve entropi sabit: kesin Euler çözümü."""
    r = np.hypot(x[..., 0], x[..., 1])
    v = SIRKULASYON / r
    T = 1.0 - (GAMMA - 1) / (2 * GAMMA) * v ** 2
    rho = T ** (1 / (GAMMA - 1))
    return np.stack([rho, v * x[..., 1] / r, -v * x[..., 0] / r, 0 * r, rho * T])


def _yay(xi):
    t = np.pi / 2 + ACI * (0.5 - xi[..., 0])
    s = xi[..., 1]
    r = R_IC + (R_DIS - R_IC) * (s + 0.15 * s * (1 - s))   # duvara dik gerilmiş ağ
    return np.stack([r * np.cos(t), r * np.sin(t), 0.3 * xi[..., 2]], -1)


def girdap(n, **secenek):
    """2n × n × 2 hücre; duvarlar kaygan, uçlar kesin durumla 'external'."""
    import hrma_cfd_native as m

    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_n3_viskoz import agirlik_merkezi
    N = (2 * n, n, 2)
    ek = [np.arange(-2, q + 3) / q for q in N]
    W = girdap_tam(agirlik_merkezi(_yay(np.stack(np.meshgrid(*ek, indexing='ij'), -1))))
    a = o.tek_blok(np.ascontiguousarray(_yay(o.izgara_dugumleri(N))), {
        'i-': ('external', {}), 'i+': ('external', {}), 'j-': ('slip_wall', {}),
        'j+': ('slip_wall', {}), 'k-': ('symmetry', {}), 'k+': ('symmetry', {})})
    s = m.e3.Euler3D(a, gamma=GAMMA, R=1.0, **secenek,
                     reference=dict(rho=1.0, a=float(np.sqrt(GAMMA)), length=1.0))
    ic = slice(2, -2)
    for q, sec in ((0, [1, 0]), (1, [-2, -1])):
        s.set_external(q, np.ascontiguousarray(
            np.moveaxis(W[:, sec][:, :, ic, ic], 1, -1)))
    tam = W[:, ic, ic, ic]
    v = s.solve_steady([o.cons(tam, GAMMA)], options=dict(
        tol_residual=1e-10, settle_tol=1e-9, max_steps=200, max_residual_calls=6000))
    s.residual(v['U'])
    e = (o.prim(v['U'][0], GAMMA) - tam)[[0, 1, 2, 4]]
    V = s.metrics(0)['volume']
    p = {ad: float(np.sqrt(np.mean((s.wall_pressure(q)
                                    / girdap_tam(np.array([r, 0.0, 0.0]))[4] - 1) ** 2)))
         for ad, q, r in (('duvar_ic', 2, R_IC), ('duvar_dis', 3, R_DIS))}
    return dict(neden=v['reason'], cagri=v['residual_calls'],
                alan=float(np.sqrt(np.mean(np.sum(e ** 2 * V / V.sum(), axis=(1, 2, 3))))), **p)


# --- R5: iç şoklu lüle ------------------------------------------------------------

#: İç şok için sayısal seçenekler. ÖLÇÜLDÜ (OLCUM_ONARIM.md, R5): sürekli sensör, HLL
#: bandı ve `linear_stall` iki oranda da gerekir; sınırlayıcı orana göre değişir (0,4 p0'da
#: minmod 4e-7'de, 0,2 p0'da van Albada 3e-8–2e-7'de kalıyor). Tek ayar bulunamadı.
SOK_VAN_ALBADA = dict(sema=dict(limiter='van_albada', shock_sensor='continuous',
                                shock_band_flux='hll'),
                      surucu=dict(linear_stall=0.6, gmres_max_iterations=60))
SOK_MINMOD = dict(sema=dict(limiter='minmod', shock_sensor='continuous', shock_band_flux='hll'),
                  surucu=dict(linear_stall=0.6))


def bir_boyut(kontur, g, oran, n=20001):
    """1B lüle + normal şok: çıkış statik basıncı oran·p0 olan şok konumu. Alan–Mach
    bağıntısı ve Rankine–Hugoniot durma basıncı oranı (NACA 1135, Denk. 80 ve 99;
    kaynak doğrulanmadı). Şok ıraksakta değilse None."""
    P = np.asarray(kontur, dtype=float)
    z = np.linspace(P[0, 0], P[-1, 0], n)
    r = np.interp(z, P[:, 0], P[:, 1])
    b = int(np.argmin(r))
    A = (r / r[b]) ** 2

    def alan(M):
        return (2 / (g + 1) * (1 + 0.5 * (g - 1) * M * M)) ** (0.5 * (g + 1) / (g - 1)) / M
    ust, alt = np.linspace(1, 8, 20001), np.linspace(1e-3, 1, 20001)

    def durma(M):
        return (((g + 1) * M * M / ((g - 1) * M * M + 2)) ** (g / (g - 1))
                * ((g + 1) / (2 * g * M * M - (g - 1))) ** (1 / (g - 1)))

    def cikis(i):
        s = durma(np.interp(A[i], alan(ust), ust))
        M = np.interp(-A[-1] * s, -alan(alt), alt)      # A2*/A1* = p01/p02
        return s / (1 + 0.5 * (g - 1) * M ** 2) ** (g / (g - 1))
    lo, hi = b + 1, n - 1
    if not cikis(hi) < oran < cikis(lo):
        return None
    while hi - lo > 1:
        orta = (lo + hi) // 2
        lo, hi = (orta, hi) if cikis(orta) > oran else (lo, orta)
    M1 = float(np.interp(A[lo], alan(ust), ust))
    return dict(x=float(z[lo]), M1=M1, L=float(z[-1] - z[b]), p0=float(durma(M1)))


def sok_yeri(izgara, gamma, P0, c, U):
    """Kütle akısı ağırlıklı durma basıncının şok öncesi ve sonrası ortasından geçtiği x."""
    from tests.cfd_native import test_e3_ortak as o
    W = o.prim(U[0], gamma)
    M2 = np.sum(W[1:4] ** 2, 0) / (gamma * W[4] / W[0])
    p0 = W[4] * (1 + 0.5 * (gamma - 1) * M2) ** (gamma / (gamma - 1))
    S = c.metrics(0)['face_i']
    md = W[0] * np.sum(np.moveaxis(W[1:4], 0, -1) * 0.5 * (S[1:] + S[:-1]), -1)
    P = np.sum(p0 * md, (1, 2)) / np.sum(md, (1, 2))
    z = np.asarray(izgara.z_centers).reshape(W.shape[1], -1)[:, -1]
    b = int(np.argmin(np.asarray(izgara.R)[:, -1]))
    i = b + int(np.argmin(np.diff(P[b:])))
    orta = 0.5 * (P[max(i - 3, b)] + P[min(i + 4, len(P) - 1)])
    j = next(q for q in range(max(i - 3, b), len(P) - 1) if P[q] >= orta > P[q + 1])

    def basamak(p):                                     # en dik statik basınç artışı
        q = b + int(np.argmax(np.diff(p[b:])))
        return float(0.5 * (z[q] + z[q + 1]))
    return dict(x=float(z[j] + (P[j] - orta) / (P[j] - P[j + 1]) * (z[j + 1] - z[j])),
                x_duvar=basamak(W[4][:, -1].mean(-1)), x_eksen=basamak(W[4][:, 0].mean(-1)),
                p0_son=float(P[-1] / P0), dx=float(z[1] - z[0]))


def sok(oran, ni=60, nj=12, nk=6, derece=7.5, kontur=None, sema=None, surucu=None, butce=60.0):
    """İki aşama: birinci mertebeyle 1e-2'ye kadar başlangıç, sonra ``sema`` ile 1e-8."""
    import hrma_cfd_native as m

    from hrma.cfd.grid_axisym import build_grid_from_wall
    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native import test_ortuk_ortak as t
    from tests.cfd_native.test_e3_cozucu import cevir
    k = dict(t.SIVI_GAZ)
    P = np.asarray(t.SIVI_KONTUR if kontur is None else kontur, dtype=float)
    z = np.linspace(P[0, 0], P[-1, 0], ni + 1)
    g = build_grid_from_wall(z, np.interp(z, P[:, 0], P[:, 1]), nj)
    aci = np.radians(derece)
    x = np.stack([np.broadcast_to(np.asarray(g.Z)[..., None], (ni + 1, nj + 1, nk + 1)),
                  np.asarray(g.R)[..., None] * np.cos(aci * np.arange(nk + 1)),
                  np.asarray(g.R)[..., None] * np.sin(aci * np.arange(nk + 1))], -1)
    n = (ni, nj, nk)
    a = o.tek_blok(np.ascontiguousarray(x), {
        'i-': ('inlet_total', dict(p0=k['P0'], T0=k['T0'])),
        'i+': ('outlet_pressure', dict(p=oran * k['P0'], T=k['T0'])),
        'j-': ('symmetry', {}), 'j+': ('slip_wall', {})})
    a['interfaces'] = [dict(a=dict(block=0, face='k-', range=o.yuz_dilimi(n, 'k-')),
                            b=dict(block=0, face='k+', range=o.yuz_dilimi(n, 'k+')),
                            transform=[1, 2, 3], rotation_deg=float(derece * nk))]
    U = [cevir(t.baslangic(g, k, oran * k['P0']), (np.arange(nk) + 0.5) * aci)]
    gaz = dict(gamma=k['gamma'], R=k['R'])
    ayar = dict(settle_tol=1e-6, max_steps=1500, max_residual_calls=30000,
                **(SOK_MINMOD['surucu'] if surucu is None else surucu))
    on = m.e3.Euler3D(a, **gaz, limiter='first_order').solve_steady(
        U, options=dict(ayar, tol_residual=1e-2, settle_tol=1.0), time_budget_s=butce)
    c = m.e3.Euler3D(a, **gaz, **(SOK_MINMOD['sema'] if sema is None else sema))
    v = c.solve_steady(on['U'], options=dict(ayar, tol_residual=1e-8), time_budget_s=butce)
    s, b = sok_yeri(g, k['gamma'], k['P0'], c, v['U']), bir_boyut(P, k['gamma'], oran)
    return dict(oran=oran, ag=list(n), neden=v['reason'], kalinti=v['residual'],
                canli=v['residual_live'], cagri=on['residual_calls'] + v['residual_calls'],
                saniye=on['seconds'] + v['seconds'], uc_boyut=s, bir_boyut=b,
                fark_L=None if b is None else (s['x'] - b['x']) / b['L'])


def yavas_koni(r_b=0.05, genisleme=1.6, boy=8.0):
    """1B'nin geçerli olduğu lüle: kosinüs yakınsak + ``boy``·r_b uzunlukta düz koni."""
    x = np.concatenate([np.linspace(0, 0.15, 40), 0.15 + boy * r_b * np.linspace(0, 1, 60)[1:]])
    r = np.where(x < 0.15, r_b * (1 + 0.25 * (1 + np.cos(np.pi * x / 0.15))),
                 r_b * (1 + (np.sqrt(genisleme) - 1) * (x - 0.15) / (boy * r_b)))
    return np.stack([x, r], -1)


def sok_koni(oran=0.65):
    return sok(oran, nk=3, kontur=yavas_koni())


# --- sıvı lüle, kısa vaka (dondurma sınaması) --------------------------------------

def lule(ni=30, nj=6, nk=3, derece=15.0, secenek=None, **sema):
    import hrma_cfd_native as m

    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_e3_cozucu import cevir
    from tests.cfd_native.test_ortuk_ortak import baslangic, sivi_vaka
    g, k = sivi_vaka(ni, nj)
    a = o.lule_dilimi(ni, nj, nk, np.radians(derece) * nk)
    c = m.e3.Euler3D(a, gamma=k['gamma'], R=k['R'], **sema)
    v = c.solve_steady([cevir(baslangic(g, k), (np.arange(nk) + 0.5) * np.radians(derece))],
                       options=dict(dict(max_steps=400, max_residual_calls=20000),
                                    **(secenek or {})))
    r = c.residual(v['U'])[0][0][0]                       # canlı yoğunluk kalıntısı
    q, V = c.reference, c.metrics(0)['volume']
    v['yeniden'] = float(np.sqrt(np.sum(r ** 2 * V) / V.sum())
                         / (q['rho'] * q['a'] / q['length']))
    v['debi'] = sum(f['mass'] for ad, f in c.patch_fluxes().items() if ad.startswith('outlet'))
    return v


if __name__ == '__main__':
    if sys.argv[1] == 'girdap':
        for lim, bo in (('none', 1), ('none', 2), ('van_albada', 2), ('minmod', 2)):
            print(lim, bo, json.dumps([girdap(n, limiter=lim, boundary_order=bo)
                                       for n in (8, 16, 32, 64)]), flush=True)
    elif sys.argv[1] == 'sok':
        print(json.dumps(sok(0.4, **SOK_VAN_ALBADA)), flush=True)
        print(json.dumps(sok(0.2)), flush=True)
    else:
        for q in (0.75, 0.65):
            print(json.dumps(sok_koni(q)), flush=True)
