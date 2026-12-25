# -*- coding: utf-8 -*-
"""A32 D4, D7: demet ağlarında 3B Euler çözümü (yerel çekirdek).

    PYTHONPATH=native/cfd/build/fast/site python \
        native/cfd/tools/ag3b/euler_demet.py <çıktı dizini> jet|demet3|demet5|dilim

``jet``/``demet3``/``demet5``: sıvı örnek motorun gazı (HRMA yanıtı: 50 bar,
3328,4 K, γ 1,2134, 20,799 g/mol), ISA 16 km ortamı; yerel zaman adımlı
SSP-RK2, duvar süresi sınırlı. Demette tek dilim (2π/N) ve taban levhası.
``dilim``: aynı başlangıçtan N = 2, 3, 5'te dilim ⟷ tam çevre (D4b, D4c).

Euler sınırı: taban bölgesindeki dolaşımı sayısal yayılım kurar; taban basıncı
bu ağda NİTELİK gösterir, tasarım değeri değildir.
"""
from __future__ import annotations

import json
import math
import pathlib
import resource
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

import hrma_cfd_native as native  # noqa: E402
import numpy as np  # noqa: E402

from hrma.cfd3d import mesh3d as m3  # noqa: E402
from hrma.cfd3d import plume_mesh as pm  # noqa: E402
from hrma.constants import isa_pressure, isa_temperature  # noqa: E402
from tests.cfd3d.ortak import KONTUR  # noqa: E402

G, RG = 1.2134176416309834, 8314.462618 / 20.798693407243352
P0, T0 = 50.0e5, 3328.4475602858874
PA, TA = isa_pressure(16000.0), isa_temperature(16000.0)
UA = 30.0                       # ortam akışı [m/s]: durgun köşe kalmasın
LIP = 0.008                     # [m] sınama girdisi (CAD değeri bağlamada)
KESIT = KONTUR['liquid']


def ag(ad, n_core=12, **kw):
    genel = dict(n_core=n_core, lip_thickness=LIP, jet_length=3.0, upstream=0.3,
                 check=False)
    genel.update(kw)
    if ad == 'jet':
        M = pm.plume_mesh(KESIT, far_radius=4.0, **genel)
    else:
        genel.setdefault('periodic', True)
        M = pm.cluster_mesh(KESIT, int(ad[-1]), base_plate=True, **genel)
    M['meta']['validation'] = m3.validate(M)
    for p in M['patches']:
        p['params'] = {'inlet_total': dict(p0=P0, T0=T0),
                       'outlet_pressure': dict(p=PA, T=TA),
                       'farfield': dict(p=PA, T=TA, u=[UA, 0.0, 0.0])
                       }.get(p['kind'], {})
    return M


def merkez(X):
    n = X.shape
    return sum(X[a:n[0] - 1 + a, b:n[1] - 1 + b, c:n[2] - 1 + c]
               for a in (0, 1) for b in (0, 1) for c in (0, 1)) / 8.0


def mach_1b(oran, ustu):
    """A/A* → Mach (izantropik), ikiye bölme."""
    e = (G + 1) / (2 * (G - 1))

    def f(m):
        return (2 / (G + 1) * (1 + 0.5 * (G - 1) * m * m)) ** e / m
    a, b = np.where(ustu, 1.0, 1e-3), np.where(ustu, 12.0, 1.0)
    for _ in range(60):
        c = 0.5 * (a + b)
        yukari = (f(c) > oran) == ustu
        a, b = np.where(yukari, a, c), np.where(yukari, c, b)
    return 0.5 * (a + b)


def korunumlu(rho, u, p):
    return np.ascontiguousarray(np.stack([
        rho, rho * u[..., 0], rho * u[..., 1], rho * u[..., 2],
        p / (G - 1) + 0.5 * rho * (u * u).sum(-1)]))


def baslangic(M):
    """Nozulda 1B izantropik akış, dışarıda ortam."""
    U = []
    xt, at = M['meta']['x_throat_m'], M['meta']['r_throat_m']
    for b in M['blocks']:
        c = merkez(b['nodes'])
        s = c.shape[:3]
        if b['name'].startswith('nozzle'):
            r = np.interp(c[..., 0], KESIT[:, 0], KESIT[:, 1])
            m = mach_1b((r / at) ** 2, c[..., 0] > xt)
            T = T0 / (1 + 0.5 * (G - 1) * m * m)
            p = P0 * (T / T0) ** (G / (G - 1))
            v = m * np.sqrt(G * RG * T)
        else:
            T, p, v = np.full(s, TA), np.full(s, PA), np.full(s, UA)
        u = np.zeros(s + (3,))
        u[..., 0] = v
        U.append(korunumlu(p / (RG * T), u, p))
    return U


def basinc(U):
    return (G - 1) * (U[4] - 0.5 * (U[1:4] ** 2).sum(0) / U[0])


def yama_ortalamasi(M, U, ad):
    """Yamaya komşu hücre basıncının alan ağırlıklı ortalaması [Pa]."""
    top = alan = 0.0
    for q in M['patches']:
        if q['name'] != ad:
            continue
        ax, side = m3.split_face(q['face'])
        (a0, a1), (b0, b1) = q['range']
        s = np.take(m3.face_vectors(M['blocks'][q['block']]['nodes'])[ax],
                    -1 if side > 0 else 0, axis=ax)[a0:a1, b0:b1]
        w = np.linalg.norm(s, axis=-1)
        p = np.take(basinc(U[q['block']]), -1 if side > 0 else 0, axis=ax)
        top += float((w * p[a0:a1, b0:b1]).sum())
        alan += float(w.sum())
    return top / alan if alan else math.nan


def debiler(M, U, e):
    """(giriş, çıkış) debisi [kg/s], bir nozul: şemanın kendi akıları.

    Giriş yamasının akısı çözücüden; çıkış düzlemininki korunumdan: nozul
    bloklarındaki Σ V·∂ρ/∂t (birikim) girişten çıkarılır. Hücre ortalamasıyla
    ölçmek kaba ağda ~%1 ek hata getiriyordu (ilk koşuda −%1,3)."""
    r = e.residual(U)
    r = r[0] if isinstance(r, tuple) else r
    birikim = sum(float((q[0] * m3.cell_volumes(b['nodes'])).sum())
                  for b, q in zip(M['blocks'], r) if b['name'].startswith('nozzle'))
    gir = -sum(v['mass'] for k, v in e.patch_fluxes().items()
               if k.startswith('inlet'))
    return gir, gir - birikim


def debi_ortalama(M, U, i):
    """Aynı debi, komşu iki hücrenin ortalamasından (bağımsız kaba yol)."""
    m = 0.0
    for b, q in zip(M['blocks'], U):
        if b['name'].startswith('nozzle'):
            s = m3.face_vectors(b['nodes'][:3] if i == 0 else b['nodes'][-3:])[0]
            s = s[1]
            f = 0.5 * (q[1:4, 0] + q[1:4, 1]) if i == 0 else 0.5 * (
                q[1:4, -1] + q[1:4, -2])
            m += float((np.moveaxis(f, 0, -1) * s).sum())
    return m


def coz(ad, cikti, sure=280.0, n_core=12, sinirlayici='minmod'):
    t0 = time.perf_counter()
    M = ag(ad, n_core)
    t_ag = time.perf_counter() - t0
    e = native.e3.Euler3D(M, gamma=G, R=RG, shock_band_flux='hll',
                          limiter=sinirlayici)
    U, izler, adim, neden = baslangic(M), [], 0, ''
    t0 = time.perf_counter()
    yuruyus = sure if ad == 'jet' else 0.6 * sure
    while time.perf_counter() - t0 < yuruyus:
        d = e.advance(U, 250, cfl=0.8, cfl_start=0.05, ramp_steps=500,
                      step_offset=adim, time_budget_s=max(
                          1.0, yuruyus - (time.perf_counter() - t0)))
        U, neden = d['U'], d['reason']
        adim += d['steps']
        izler.append([adim, float(np.max(d['residual'])), yama_ortalamasi(M, U, 'lip'),
                      yama_ortalamasi(M, U, 'base_plate')])
        if len(izler) % 8 == 0:
            print(ad, adim, f'{time.perf_counter() - t0:.0f} s', izler[-1][1:],
                  flush=True)
    # Taban dolaşımında yürüyüş bir ortalama çevresinde salınır (yerel zaman
    # adımı fiziksel zaman değildir). Son alandan Newton–Krylov'la sürdürülür:
    # iki ardışık koşunun taban basıncı kıyaslanır.
    newton = []
    while time.perf_counter() - t0 < 0.97 * sure and yuruyus < sure:
        d = e.solve_steady(U, options=dict(
            tol_residual=1e-7, settle_tol=1e-7, max_steps=400,
            max_residual_calls=10 ** 6, freeze_limiter_below=1e-3),
            time_budget_s=min(0.2 * sure, max(
                1.0, sure - (time.perf_counter() - t0))))
        U = d['U']
        newton.append([float(d['residual']), yama_ortalamasi(M, U, 'lip'),
                       yama_ortalamasi(M, U, 'base_plate'),
                       int(d['residual_calls']), d['reason']])
        print(ad, 'Newton', f'{time.perf_counter() - t0:.0f} s', newton[-1],
              flush=True)
        if d['converged'] or len(newton) > 6:
            break
    sn = time.perf_counter() - t0
    iz = np.array(izler)
    son = iz[iz[:, 0] >= 0.8 * iz[-1, 0]]
    at = math.pi * M['meta']['r_throat_m'] ** 2
    m1 = P0 * at / math.sqrt(T0) * math.sqrt(G / RG) * (2 / (G + 1)) ** (
        (G + 1) / (2 * (G - 1)))
    (gir, cik), cik_ort = debiler(M, U, e), debi_ortalama(M, U, -1)
    oz = dict(vaka=ad, sinirlayici=sinirlayici, n_core=n_core, hucre=m3.cell_count(M), ag_s=t_ag,
              adim=adim, sure_s=sn, neden=neden,
              tepe_bellek_MB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6,
              kalinti_ilk=float(iz[0, 1]), kalinti_son=float(iz[-1, 1]),
              debi_giris=gir, debi_cikis=cik, debi_1B=m1,
              debi_cikis_hucre_ortalamasi=cik_ort,
              giris_cikis_farki=cik / gir - 1, debi_1B_farki=cik / m1 - 1,
              p_min=min(float(basinc(q).min()) for q in U),
              rho_min=min(float(q[0].min()) for q in U),
              newton=newton,
              p_ortam=PA, p_dudak=yama_ortalamasi(M, U, 'lip'),
              p_taban=yama_ortalamasi(M, U, 'base_plate'),
              p_taban_yuruyus_ort=float(son[:, 3].mean()),
              dudak_oynama=float(np.ptp(son[:, 2]) / son[-1, 2]),
              taban_oynama=float(np.ptp(son[:, 3]) / son[-1, 3]))
    print(json.dumps(oz, ensure_ascii=False, indent=1), flush=True)
    d = pathlib.Path(cikti)
    d.mkdir(parents=True, exist_ok=True)
    (d / f'{ad}.json').write_text(json.dumps(oz, ensure_ascii=False, indent=1))
    np.savez_compressed(d / f'{ad}.npz', iz=iz, **{
        f'X{i}': b['nodes'].astype(np.float32) for i, b in enumerate(M['blocks'])},
        **{f'U{i}': q.astype(np.float32) for i, q in enumerate(U)},
        adlar=np.array([b['name'] for b in M['blocks']]))


def dilim(cikti, adim=200):
    """D4b: düzgün olmayan bakışımlı alanda kalıntı; D4c: ``adim`` adım sonra."""
    sonuc = []
    for N in (2, 3, 5):
        kw = dict(jet_length=1.0, upstream=0.4)
        A, B = ag(f'demet{N}', 12, **kw), ag(f'demet{N}', 12, periodic=False, **kw)
        n = len(A['blocks'])
        ea, eb = (native.e3.Euler3D(M, gamma=G, R=RG, shock_band_flux='hll')
                  for M in (A, B))
        Ua, Ub = baslangic(A), baslangic(B)
        # Başlangıcı bozan düzgün, N katlı bakışımlı ışınsal hız alanı
        for M, U in ((A, Ua), (B, Ub)):
            for i, b in enumerate(M['blocks']):
                c = merkez(b['nodes'])
                r = np.hypot(c[..., 1], c[..., 2])
                th = np.arctan2(c[..., 2], c[..., 1])
                w = 40.0 * np.sin(9.0 * r) * (1.0 + 0.5 * np.cos(N * th))
                q = U[i]
                u = np.moveaxis(q[1:4] / q[0], 0, -1).copy()
                u[..., 1] += w * np.cos(th)
                u[..., 2] += w * np.sin(th)
                U[i] = korunumlu(q[0], u, basinc(q))

        def fark(P, Q):
            return max(float(np.abs(a[k] - b[k]).max() / max(np.abs(b[k]).max()
                       if k in (0, 1, 4) else np.abs(b[1:4]).max(), 1e-300))
                       for a, b in zip(P, Q[:n]) for k in range(5))

        def kalinti(e, U):
            r = e.residual(U)
            return r[0] if isinstance(r, tuple) else r
        d0 = fark(kalinti(ea, Ua), kalinti(eb, Ub))
        a = ea.advance(Ua, adim, cfl=0.5, cfl_start=0.05, ramp_steps=100)
        b = eb.advance(Ub, adim, cfl=0.5, cfl_start=0.05, ramp_steps=100)
        s = dict(N=N, hucre_dilim=m3.cell_count(A), hucre_tam=m3.cell_count(B),
                 oran=m3.cell_count(B) / m3.cell_count(A), kalinti_farki=d0,
                 adim=int(a['steps']), alan_farki=fark(a['U'], b['U']),
                 ilk_alan_degisimi=fark(a['U'], Ua))
        print(json.dumps(s), flush=True)
        sonuc.append(s)
    d = pathlib.Path(cikti)
    d.mkdir(parents=True, exist_ok=True)
    (d / 'dilim.json').write_text(json.dumps(sonuc, indent=1))


if __name__ == '__main__':
    if sys.argv[2] == 'dilim':
        dilim(sys.argv[1])
    else:
        coz(sys.argv[2], sys.argv[1], *map(float, sys.argv[3:4]))
