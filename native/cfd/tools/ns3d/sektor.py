# -*- coding: utf-8 -*-
"""HRMA sıvı örneği: 1/N periyodik sektörde türbülanslı (SA) duvar ısısı.

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/ns3d/sektor.py \
        N n_core ilk_hücre_µm T_duvar [çıktı.json] [bütçe s]

Ağ: ``hrma.cfd3d.nozzle_mesh`` (O-H, dönük periyodik; duvara dik istasyonlar).
Kontur, oda koşulu ve gaz ``liquid.json`` yanıtından okunur; taşınım HRMA'nın
``resolve_gas_transport`` zinciri. Başlangıç alanı 1B izantropik + üstel duvar
tabakasıdır (yalnız başlangıç).
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import time

import numpy as np

KOK = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(KOK))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

YANIT = pathlib.Path('/Users/apple/HRMA-calisma/2026-12-22/veri/liquid.json')
R_EVRENSEL = 8314.462618  # J/(kmol·K), CODATA 2018 (test_ortuk_ortak ile aynı)


def motor(yanit):
    g = yanit['gamma']
    return dict(gamma=g, R=R_EVRENSEL / yanit['molecular_weight'],
                P0=yanit['chamber_pressure'] * 1e5, T0=yanit['chamber_temperature'])


def sektor_agi(yanit, N, n_core, ilk_um, T_w, p_cikis, **k):
    from hrma.cfd3d import nozzle_mesh as nm
    c = nm.contour_from_response(yanit)
    m = nm.nozzle_mesh(c, n_core=n_core, first_cell=ilk_um * 1e-6, sector=N,
                       wall=('wall', 'noslip_isothermal'),
                       # Duvar çözülmüş RANS ağında akış yönü/duvara dik oranı 1e3–1e4
                       # olağandır; üretecin 1000 eşiği `limits` ile bu iş için açılır.
                       limits=dict(aspect_clustered=2.0e4), **k)
    g = motor(yanit)
    for p in m['patches']:
        p['params'] = {'inlet_total': dict(p0=g['P0'], T0=g['T0']),
                       'outlet_pressure': dict(p=p_cikis, T=g['T0']),
                       'noslip_isothermal': dict(T_wall=T_w)}[p['kind']]
    return m, c, g


def cikis_basinci(g, eps):
    """Alan oranından ses üstü izantropik çıkış basıncı [Pa] (ikiye bölme)."""
    k = g['gamma']

    def alan(M):
        return (2 / (k + 1) * (1 + 0.5 * (k - 1) * M * M)) ** (0.5 * (k + 1) / (k - 1)) / M
    lo, hi = 1.0, 20.0
    for _ in range(100):
        M = 0.5 * (lo + hi)
        lo, hi = (M, hi) if alan(M) < eps else (lo, M)
    return g['P0'] / (1 + 0.5 * (k - 1) * M * M) ** (k / (k - 1))


def baslangic(m, g, tr, T_w, ilk_um, x, rw):
    """Kesit alanından 1B izantropik Mach + üstel duvar tabakası."""
    from tests.cfd_native import test_e3_ortak as o
    k = g['gamma']
    i = int(np.argmin(rw))
    M = np.linspace(0.005, 6.0, 8000)
    A = (2 / (k + 1) * (1 + 0.5 * (k - 1) * M ** 2)) ** (0.5 * (k + 1) / (k - 1)) / M
    a = (rw / rw[i]) ** 2
    mach = np.where(np.arange(len(x)) < i, np.interp(-a, -A[M <= 1], M[M <= 1]),
                    np.interp(a, A[M >= 1], M[M >= 1]))
    egim = np.gradient(rw, x)
    U = []
    for b in m['blocks']:
        c = o.merkez(b['nodes'])
        r = np.hypot(c[..., 1], c[..., 2])
        R = np.interp(c[..., 0], x, rw)
        ma, e = np.interp(c[..., 0], x, mach), np.interp(c[..., 0], x, egim) * r / R
        t = 1 + 0.5 * (k - 1) * ma ** 2
        f = 1.0 - np.exp(-np.maximum(R - r, 0.0) / (10.0 * ilk_um * 1e-6))
        p, T = g['P0'] / t ** (k / (k - 1)), g['T0'] / t
        V = ma * np.sqrt(k * g['R'] * T) / np.sqrt(1 + e ** 2) * f
        T = T_w + (T - T_w) * f
        W = np.stack([p / (g['R'] * T), V, V * e * c[..., 1] / np.maximum(r, 1e-12),
                      V * e * c[..., 2] / np.maximum(r, 1e-12), p])
        rnt = 3.0 * tr.mu_ref * (T / tr.T_ref) ** tr.viscosity_exponent
        U.append(np.ascontiguousarray(np.concatenate([o.cons(W, k), rnt[None]])))
    return U


def kos(N, n_core, ilk_um, T_w, butce=280.0, p_cikis=None, tol=1e-6, secenek=None, **ag):
    import hrma_cfd_native as mod

    from hrma.cfd.gas_transport import resolve_gas_transport
    from nozul import SECENEK
    yanit = json.loads(YANIT.read_text())
    t0 = time.time()
    if p_cikis is None:            # uyarlanmış nozul: 1B izantropik çıkış basıncı
        from hrma.cfd3d import nozzle_mesh as nm
        c = np.asarray(nm.contour_from_response(yanit))
        p_cikis = cikis_basinci(motor(yanit), (c[-1, 1] / c[:, 1].min()) ** 2)
    m, c, g = sektor_agi(yanit, N, n_core, ilk_um, T_w, p_cikis, **ag)
    tr = resolve_gas_transport(gamma=g['gamma'], T_ref=g['T0'],
                               molecular_weight=yanit['molecular_weight'])
    x = m['blocks'][-1]['nodes']
    duvar = [q for q, p in enumerate(m['patches']) if p['kind'] == 'noslip_isothermal']
    kap = np.asarray(c)
    s = mod.ns3.NavierStokes3D(m, gamma=g['gamma'], R=g['R'], viscous=dict(
        law='power', mu_ref=tr.mu_ref, T_ref=tr.T_ref, exponent=tr.viscosity_exponent,
        prandtl=tr.prandtl, prandtl_turbulent=tr.prandtl_turbulent, turbulent=True))
    t1 = time.time()
    U = baslangic(m, g, tr, T_w, ilk_um, kap[:, 0], kap[:, 1])
    o = dict(tol_residual=tol, settle_tol=1e-5, max_steps=3000, max_residual_calls=100000,
             **SECENEK['sa'])
    o.update(secenek or {})
    v = s.solve_steady(U, options=o, time_budget_s=butce)
    f = s.patch_fluxes()
    X, Q, YP, A, TAU = [], [], [], [], []
    for q in duvar:
        p = m['patches'][q]
        x = m['blocks'][p['block']]['nodes'][:, -1]
        xm = 0.25 * (x[1:, 1:] + x[1:, :-1] + x[:-1, 1:] + x[:-1, :-1])
        d1, d2 = x[1:, 1:] - x[:-1, :-1], x[:-1, 1:] - x[1:, :-1]
        w = s.wall(q)
        X.append(xm[..., 0]); Q.append(w['q']); YP.append(w['y_plus'])
        TAU.append(np.linalg.norm(w['shear'], axis=0))
        A.append(0.5 * np.linalg.norm(np.cross(d1, d2), axis=-1))
    X, Q, YP, A, TAU = (np.concatenate(q, 1) for q in (X, Q, YP, A, TAU))
    debi = {k: sum(z['mass'] for q, z in f.items() if q.startswith(k)) * N
            for k in ('inlet', 'outlet')}
    return dict(
        N=N, p_cikis=p_cikis, n_core=n_core, ilk_hucre_um=ilk_um, T_duvar=T_w, bloklar=len(m['blocks']),
        hucre=int(sum(np.prod(u.shape[1:]) for u in U)), ag_s=t1 - t0, neden=v['reason'],
        cagri=v['residual_calls'], saniye=v['seconds'], kalinti=v['residual'],
        kalinti_sa=v['residual_turbulence'], ilk_kalinti=v['steps'][0][2],
        kalinti_s=v['residual_seconds'], onkosul_s=v['precond_seconds'], red=v['last_rejection'],
        mu_t_mu=v['mu_t_over_mu_max'], y_plus=[float(YP.min()), float(YP.max())],
        debi=debi, q_tepe=float(Q.mean(1).max()), x_tepe=float(X.mean(1)[np.argmax(Q.mean(1))]),
        isi_W=float(np.sum(Q * A) * N), teta_yayilimi=float(np.max(np.ptp(Q, axis=1) / Q.mean(1))),
        yuk=(os.getloadavg()[0] if hasattr(os, 'getloadavg') else None),
        egri=dict(x_m=X.mean(1).tolist(), q=Q.mean(1).tolist(), tau=TAU.mean(1).tolist()))


if __name__ == '__main__':
    N, nc = int(sys.argv[1]), int(sys.argv[2])
    um, T_w = float(sys.argv[3]), float(sys.argv[4])
    s = kos(N, nc, um, T_w, butce=float(sys.argv[6]) if len(sys.argv) > 6 else 280.0)
    if len(sys.argv) > 5 and sys.argv[5] != '-':
        pathlib.Path(sys.argv[5]).write_text(json.dumps(s, ensure_ascii=False, indent=1))
    s.pop('egri')
    print(json.dumps(s, ensure_ascii=False))
