# -*- coding: utf-8 -*-
"""SST-2003m'in bağımsız NumPy kâhini: kaynak terimleri ve 2B taşınım.

Denklemler NASA TMR, https://tmbwg.github.io/turbmodels/sst.html, sürüm
SST-2003m'den yazıldı (23 Ara 2026'da okundu); C++ metninden DEĞİL. C++ ω
üretimini k'sız biçimde, burası γρP̃/μ_t biçiminde hesaplar. Gradyan ve yüz
gradyanı ``hrma.cfd.gradients``'tan gelir (V31'de C++ ile ayrı sınanmış Python
kâhini); taşınım, difüzyon, duvar koşulu ve hüküm normu burada ayrı yazıldı.
Ürün koduna girmez.
"""

from __future__ import annotations

import numpy as np

#: TMR sst.html: ortak sabitler ve SST-2003'ün γ'ları.
TMR = {'beta_star': 0.09, 'a1': 0.31, 'kappa': 0.41, 'sigma_k1': 0.85,
       'sigma_w1': 0.5, 'beta1': 0.075, 'gamma1': 5.0 / 9.0, 'sigma_k2': 1.0,
       'sigma_w2': 0.856, 'beta2': 0.0828, 'gamma2': 0.44,
       'production_limit': 10.0, 'cd_floor': 1e-10}


def kaynak(rho, k, w, mu, S, cross, d):
    """Nokta kaynağı ve kapanış (herhangi biçimde dizi; k > 0)."""
    c = TMR
    nu = mu / rho
    raw = 2.0 * rho * c['sigma_w2'] / w * cross
    cd = np.maximum(raw, c['cd_floor'])
    wall = np.sqrt(k) / (c['beta_star'] * w * d)
    visc = 500.0 * nu / (d ** 2 * w)
    arg1 = np.minimum(np.maximum(wall, visc),
                      4.0 * rho * c['sigma_w2'] * k / (cd * d ** 2))
    arg2 = np.maximum(2.0 * wall, visc)
    with np.errstate(over='ignore'):
        f1 = np.tanh(arg1 ** 4)
        f2 = np.tanh(arg2 ** 2)
    mu_t = rho * c['a1'] * k / np.maximum(c['a1'] * w, S * f2)

    def mix(name):
        return f1 * c[name + '1'] + (1.0 - f1) * c[name + '2']
    limited = np.minimum(mu_t * S ** 2,
                         c['production_limit'] * c['beta_star'] * rho * w * k)
    return {'f1': f1, 'f2': f2, 'mu_t': mu_t, 'sigma_k': mix('sigma_k'),
            'sigma_w': mix('sigma_w'), 'production_k': limited,
            'destruction_k': c['beta_star'] * rho * w * k,
            'production_w': mix('gamma') * rho / mu_t * limited,
            'destruction_w': mix('beta') * rho * w ** 2,
            'cross_w': (1.0 - f1) * raw, '_raw': raw}


def gerilme(guz, gur, ur, r):
    """S = √(2 S_ij S_ij); S_θθ = u_r/r."""
    szr = 0.5 * (guz[..., 1] + gur[..., 0])
    kare = (guz[..., 0] ** 2 + gur[..., 1] ** 2 + (ur / r) ** 2 + 2.0 * szr ** 2)
    return np.sqrt(2.0 * kare)


def duvar_omega(nu, d1):
    """ω_w = 10·6ν/(β1 Δd1²)."""
    return 60.0 * nu / (TMR['beta1'] * np.asarray(d1) ** 2)


def _minmod(a, b):
    return np.where(a * b > 0.0, np.sign(a) * np.minimum(abs(a), abs(b)), 0.0)


def _egim(phi, eksen, sema):
    s = np.zeros_like(phi)
    if sema == 'upwind1' or phi.shape[eksen] < 3:
        return s
    p = np.moveaxis(phi, eksen, 0)
    s = np.moveaxis(s, eksen, 0)
    s[1:-1] = _minmod(p[1:-1] - p[:-2], p[2:] - p[1:-1])
    s[0] = p[1] - p[0]
    s[-1] = np.maximum(p[-1] - p[-2], -p[-1])
    return np.moveaxis(s, 0, eksen)


def tasinim(phi, mfi, mfj, giris, eksen_yuz, duvar, sema):
    """−Σ_dışa ṁφ (hacim integrali); çıkış: dışdeğer (komşu hücre)."""
    si, sj = _egim(phi, 0, sema), _egim(phi, 1, sema)
    sol = np.concatenate([(phi[:1] if giris is None else np.asarray(giris)[None]),
                          phi + 0.5 * si])
    sag = np.concatenate([phi - 0.5 * si, phi[-1:]])
    fi = np.where(mfi >= 0.0, mfi * sol, mfi * sag)
    alt = np.concatenate([np.asarray(eksen_yuz)[:, None], phi + 0.5 * sj], axis=1)
    ust = np.concatenate([phi - 0.5 * sj, np.asarray(duvar)[:, None]], axis=1)
    fj = np.where(mfj >= 0.0, mfj * alt, mfj * ust)
    return -(fi[1:] - fi[:-1] + fj[:, 1:] - fj[:, :-1]), fi, fj


def difuzyon(g, phi, grad, bc, gam, gam_w, geom):
    """Σ Γ∇φ·S; Γ yüzde komşu ortalaması, duvarda gam_w."""
    from hrma.cfd.gradients import face_gradients
    gi, gj = face_gradients(g, phi, grad=grad, bc=bc, geom=geom)
    gfi = np.concatenate([gam[:1], 0.5 * (gam[:-1] + gam[1:]), gam[-1:]])
    gfj = np.concatenate([gam[:, :1], 0.5 * (gam[:, :-1] + gam[:, 1:]),
                          np.asarray(gam_w)[:, None]], axis=1)
    fi = gfi * np.sum(gi * g.face_i, axis=-1)
    fj = gfj * np.sum(gj * g.face_j, axis=-1)
    fj[:, 0] = 0.0
    return fi[1:] - fi[:-1] + fj[:, 1:] - fj[:, :-1], fi, fj


def kalinti(g, rho, mu, k, w, S, d, mfi, mfj, *, giris_k=None, giris_w=None,
            mu_duvar=None, omega_duvar=None, sema='upwind1'):
    """d(ρk)/dt, d(ρω)/dt ve bütün terimleri (C++ ``SstOperator.residual``)."""
    from hrma.cfd.gradients import (BoundaryFaceValues,
                                    precompute_gradient_geometry)
    from hrma.cfd.viscous import _gradient_with_neumann, _tangential_offset
    geom = precompute_gradient_geometry(g)
    t = {'j_lo': _tangential_offset(g, geom, 'j_lo')}
    mu_w = mu[:, -1] if mu_duvar is None else np.asarray(mu_duvar)
    if omega_duvar is None:
        # Duvara dik uzaklık: (yüz ortası − merkez)·n̂.
        s = g.face_j[:, -1]
        n = s / np.linalg.norm(s, axis=-1)[:, None]
        omega_duvar = duvar_omega(mu_w / rho[:, -1], np.sum(geom['b_j_hi'] * n, axis=-1))
    bk, gk, _ = _gradient_with_neumann(
        g, k, BoundaryFaceValues(i_lo=giris_k, j_hi=np.zeros(g.ni)), t, geom, None)
    bw, gw, _ = _gradient_with_neumann(
        g, w, BoundaryFaceValues(i_lo=giris_w, j_hi=np.asarray(omega_duvar)), t, geom, None)
    q = kaynak(rho, k, w, mu, S, np.sum(gk * gw, axis=-1), d)
    V = g.volume
    ck, fik, fjk = tasinim(k, mfi, mfj, giris_k, bk.j_lo, np.zeros(g.ni), sema)
    cw, fiw, fjw = tasinim(w, mfi, mfj, giris_w, bw.j_lo, omega_duvar, sema)
    dk, gik, gjk = difuzyon(g, k, gk, bk, mu + q['sigma_k'] * q['mu_t'], mu_w, geom)
    dw, giw, gjw = difuzyon(g, w, gw, bw, mu + q['sigma_w'] * q['mu_t'], mu_w, geom)
    out = {'convective_k': ck / V, 'convective_omega': cw / V, 'diffusive_k': dk / V,
           'diffusive_omega': dw / V, 'production_k': q['production_k'],
           'destruction_k': q['destruction_k'], 'production_omega': q['production_w'],
           'destruction_omega': q['destruction_w'], 'cross_omega': q['cross_w'],
           'f1': q['f1'], 'mu_t': q['mu_t']}
    out['residual_k'] = (out['convective_k'] + out['diffusive_k'] + q['production_k']
                         - q['destruction_k'])
    out['residual_omega'] = (out['convective_omega'] + out['diffusive_omega']
                             + q['production_w'] - q['destruction_w'] + q['cross_w'])
    out['_sinir'] = {
        'convective_k': -_net(fik, fjk), 'convective_omega': -_net(fiw, fjw),
        'diffusive_k': _net(gik, gjk), 'diffusive_omega': _net(giw, gjw)}
    out['_omega_duvar'] = np.asarray(omega_duvar)
    return out


def _net(fi, fj):
    """Sınır yüzlerinin dışa toplamı (iç yüzler teleskopik olarak sadeleşir)."""
    return float(fi[-1].sum() - fi[0].sum() + fj[:, -1].sum() - fj[:, 0].sum())


def norm(g, artik, yikim):
    return float(np.sqrt(np.sum(artik ** 2 * g.volume) / np.sum(yikim ** 2 * g.volume)))
