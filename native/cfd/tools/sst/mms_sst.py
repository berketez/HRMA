# -*- coding: utf-8 -*-
"""Üretilmiş çözüm: k ve ω taşınımının (2B eksenel simetrik) mertebesi (KABUL.md T4).

    python native/cfd/tools/sst/mms_sst.py --out cikti/mms_sst.json

Akış (ρ, u, μ), gerilme S ve duvar uzaklığı d DONMUŞ, düzgün alanlardır; bilinmeyen
yalnız k ve ω'dır. Kaynak, TMR'nin SST-2003m denklemlerinden sympy ile üretilir
(taşınım, değişken Γ'lı difüzyon, üretim, yıkım, F1 karışımı, çapraz difüzyon);
C++ işlevi çağrılmaz. Alanlar tek dalda kalacak biçimde seçildi (μ_t = ρk/ω, üretim
sınırsız, arg1 = 500ν/(d²ω), CD_kω tabanın üstünde): dal denetimi koşuda yapılır.
Duvar: k = 0, ω verilen tam değer. Duvar eğridir (mms2b 'genel' kanalı): yüz
gradyanının dik olmayan düzeltmesi de sınanır.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dogrulama'))
from mms2b import _bcast, ag, kaynak_ortalamasi  # noqa: E402
from ortak import mertebe, native  # noqa: E402

L, RAD, GAM, RG = 0.2, 0.1, 1.4, 287.0
MU, D, P = 0.004, 0.030, 1.0e5
C = dict(bs=0.09, a1=0.31, sk1=0.85, sw1=0.5, b1=0.075, g1=5.0 / 9.0, sk2=1.0, sw2=0.856,
         b2=0.0828, g2=0.44)


def alanlar():
    import sympy as sp
    z, r = sp.symbols('z r', positive=True)
    s = z / L
    b = s ** 2 * (sp.Rational(3, 2) - s / 2)
    Rw = RAD * (1 - sp.Rational(1, 5) * b)
    e2 = (r / Rw) ** 2
    rho = sp.Rational(6, 5) - s / 5 + e2 / 10
    uz = 10 * (1 + s / 2) * (1 - e2)
    ur = uz * (r / Rw) * sp.diff(Rw, z)
    k = 10 * (1 - e2) * (1 + s / 2)
    w = 2300 * (2 - e2) * (1 + sp.Rational(3, 10) * s) / 2 * sp.Rational(6, 5)
    # P̃ < β*ρωk (S küçük): tersinde donmuş akışta k kökü zamana göre KARARSIZDIR ve
    # sahte zaman ilerletmesi oraya gidemez (S = 500, ω = 1000 ile ölçüldü).
    S = 200 * (1 + sp.Rational(1, 2) * e2 + s / 5)
    # d² ∝ 1 − η²: duvarda k → 0 iken arg1'in üç kolunun sırası (t1 < t2 < t3) korunur.
    d = D * sp.sqrt(1 - e2)

    def dz(f):
        return sp.diff(f, z)

    def dr(f):
        return sp.diff(f, r)

    def div(fz, fr):
        return dz(fz) + dr(r * fr) / r
    capraz = dz(k) * dz(w) + dr(k) * dr(w)
    f1 = sp.tanh((500 * (MU / rho) / (d ** 2 * w)) ** 4)

    def mix(a, c):
        return f1 * a + (1 - f1) * c
    mt = rho * k / w
    Pk = mt * S ** 2
    Gk, Gw = MU + mix(C['sk1'], C['sk2']) * mt, MU + mix(C['sw1'], C['sw2']) * mt
    ham = 2 * rho * C['sw2'] / w * capraz
    Rk = (-div(rho * uz * k, rho * ur * k) + div(Gk * dz(k), Gk * dr(k)) + Pk
          - C['bs'] * rho * w * k)
    Rw_ = (-div(rho * uz * w, rho * ur * w) + div(Gw * dz(w), Gw * dr(w))
           + mix(C['g1'], C['g2']) * rho * S ** 2 - mix(C['b1'], C['b2']) * rho * w ** 2
           + (1 - f1) * ham)
    ln = lambda f: sp.lambdify((z, r), f, 'numpy', cse=True)  # noqa: E731
    return dict(Rw=ln(Rw), rho=ln(rho), uz=ln(uz), ur=ln(ur), k=ln(k), w=ln(w), Sg=ln(S), d=ln(d),
                S=[ln(-Rk), ln(-Rw_), ln(0 * z), ln(0 * z)])


def coz(m, ni, nj, sema, tol=1e-11, maks=400):
    mod = native('fast')
    g = ag(m, ni, nj)
    c = lambda f, a, b: np.ascontiguousarray(_bcast(m[f], a, b))  # noqa: E731
    rho, uz, ur = (c(q, g.z_centers, g.r_centers) for q in ('rho', 'uz', 'ur'))
    U = np.stack([rho, rho * uz, rho * ur, P / (GAM - 1) + 0.5 * rho * (uz ** 2 + ur ** 2)])

    def aki(face, zf, rf):
        return np.ascontiguousarray(_bcast(m['rho'], zf, rf) * (
            _bcast(m['uz'], zf, rf) * face[..., 0] + _bcast(m['ur'], zf, rf) * face[..., 1]))
    zi, ri = 0.5 * (g.Z[:, 1:] + g.Z[:, :-1]), 0.5 * (g.R[:, 1:] + g.R[:, :-1])
    zj, rj = 0.5 * (g.Z[1:] + g.Z[:-1]), 0.5 * (g.R[1:] + g.R[:-1])
    mfi, mfj = aki(g.face_i, zi, ri), aki(g.face_j, zj, rj)
    v = mod.ViscousOperator(*(np.ascontiguousarray(getattr(g, a)) for a in (
        'Z', 'R', 'volume', 'area_planar', 'face_i', 'face_j', 'z_centers', 'r_centers')))
    op = mod.sst.SstOperator(v)
    tr = mod.GasTransport(gamma=GAM, T_ref=300.0, mu_ref=MU, cp=GAM * RG / (GAM - 1),
                          prandtl=0.72, prandtl_turbulent=0.9, viscosity_exponent=0.0)
    kaynak = kaynak_ortalamasi(m, g)
    k_t, w_t = c('k', g.z_centers, g.r_centers), c('w', g.z_centers, g.r_centers)
    S = c('Sg', g.z_centers, g.r_centers)
    d = c('d', g.z_centers, g.r_centers)
    ek = dict(R=RG, strain=S, wall_distance=d, mass_flux_i=mfi, mass_flux_j=mfj,
              inlet_k=c('k', zi[0], ri[0]), inlet_omega=c('w', zi[0], ri[0]),
              wall_omega=c('w', zj[:, -1], rj[:, -1]), scheme=sema)
    k, w = 0.7 * k_t, 1.2 * w_t
    ol = [float(np.abs(kaynak[..., q]).max()) for q in (0, 1)]
    for it in range(maks):
        a = op.residual(U, tr, k=k, omega=w, **ek)
        r1 = np.ascontiguousarray(a['residual_k'] + kaynak[..., 0])
        r2 = np.ascontiguousarray(a['residual_omega'] + kaynak[..., 1])
        art = max(np.abs(r1).max() / ol[0], np.abs(r2).max() / ol[1])
        if art < tol:
            break
        o = dict(rho=np.ascontiguousarray(rho), dt=np.full(k.shape, 1.0e-2), mass_flux_i=mfi,
                 mass_flux_j=mfj, sweeps=3)
        dk = op.line_implicit_delta('k', diag=a['diag_k'], residual=r1, **o)
        dw = op.line_implicit_delta('omega', diag=a['diag_omega'], residual=r2, **o)
        k, w = mod.sst.positive_update(k, dk), mod.sst.positive_update(w, dw, 0.1)
    # Dal denetimi: kaynağın kurulduğu dallar çözümde de geçerli mi?
    with np.errstate(invalid='ignore', divide='ignore'):
        ham = a['cross_omega'] / np.where(a['f1'] < 1.0, 1.0 - a['f1'], np.nan)
    dal = dict(mu_t=float(np.abs(a['mu_t'] / (rho * k / w) - 1.0).max()),
               uretim=float(np.abs(a['production_k'] / (a['mu_t'] * S ** 2) - 1.0).max()),
               f1=[float(a['f1'].min()), float(a['f1'].max())],
               f1_sapma=float(np.abs(a['f1'] - np.tanh((500 * MU / rho / (d ** 2 * w)) ** 4)).max()),
               capraz_min=float(np.nanmin(ham)))
    V = g.volume
    e = {ad: float(np.sqrt(np.sum((x - t) ** 2 * V) / np.sum(t ** 2 * V)))
         for ad, x, t in (('k', k, k_t), ('omega', w, w_t))}
    enb = {ad: float(np.abs(x - t).max() / np.abs(t).max())
           for ad, x, t in (('k', k, k_t), ('omega', w, w_t))}
    return dict(ni=ni, nj=nj, sema=sema, adim=it, artik=float(art), L2=e, Linf=enb, dal=dal)


def dizi(sema, aglar=((16, 8), (32, 16), (64, 32), (128, 64))):
    m = alanlar()
    s = [coz(m, *a, sema) for a in aglar]
    h = [1.0 / x['nj'] for x in s]
    return dict(sema=sema, aglar=s, **{f'mertebe_{n}_{ad}': mertebe(h, [x[n][ad] for x in s])
                                       for n in ('L2', 'Linf') for ad in ('k', 'omega')})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out')
    a = ap.parse_args()
    doc = [dizi(s) for s in ('muscl2', 'upwind1')]
    for d in doc:
        print(json.dumps({q: v for q, v in d.items() if q != 'aglar'}))
        for x in d['aglar']:
            print('  ', json.dumps(x))
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
