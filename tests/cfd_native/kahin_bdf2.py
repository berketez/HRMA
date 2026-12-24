# -*- coding: utf-8 -*-
"""v3.1 CFD 3B · BDF2 + ikili zaman için BAĞIMSIZ NumPy kâhini.

Çekirdekten kod, formül biçimi ve çözüm yolu almaz:
  * katsayılar parabolün eğimi olarak 3×3 Vandermonde sisteminden çözülür
    (çekirdek kapalı biçim ve fark biçimi kullanır);
  * örtük denklem Newton–Krylov ile değil, sabit nokta yinelemesi + Anderson
    hızlandırmasıyla çözülür: ``U = [Δt·R(U) − c₁Uⁿ − c₂Uⁿ⁻¹]/c₀``;
  * uzamsal kalıntı çağırandan gelir (Euler'de ``test_e3_ortak.kahin_kalinti``).
Yakınsama son düzeltmenin bağıl boyuyla ölçülür; tutmazsa ``RuntimeError``.
Küçük ağlar içindir; hız iddiası yoktur.
"""

from __future__ import annotations

import numpy as np

__all__ = ['katsayilar', 'ilerlet', 'kesme_hatasi']


def katsayilar(dt, dt_onceki=None):
    """(c0, c1, c2): ``U'(tⁿ⁺¹) = (c0 Uⁿ⁺¹ + c1 Uⁿ + c2 Uⁿ⁻¹)/Δt``."""
    if dt_onceki is None:
        return np.array([1.0, -1.0, 0.0])
    # tⁿ⁺¹ = 0'a göre düğümler s = 0, −1, −1−1/r (Δt birimiyle): 1, s, s² için tam.
    s = np.array([0.0, -1.0, -1.0 - dt_onceki / dt])
    return np.linalg.solve(np.vander(s, 3, increasing=True).T, [0.0, 1.0, 0.0])


def _duz(U):
    return np.concatenate([np.ravel(u) for u in U])


def _bol(v, kalip):
    out, k = [], 0
    for u in kalip:
        out.append(np.ascontiguousarray(v[k:k + u.size].reshape(u.shape)))
        k += u.size
    return out


def _coz(g, x, olcek, tol, enfazla=400, derinlik=8):
    """x = g(x): Anderson(m), ölçekli normla."""
    X, F = [], []
    for k in range(enfazla):
        f = g(x) - x
        hata = float(np.max(np.abs(f) / olcek))
        if hata <= tol:
            return x + f, k + 1, hata
        X.append(x)
        F.append(f)
        X, F = X[-derinlik - 1:], F[-derinlik - 1:]
        if len(F) == 1:
            x = x + f
            continue
        dF = np.stack([(F[-1] - q) / olcek for q in F[:-1]], axis=1)
        dX = np.stack([X[-1] - q for q in X[:-1]], axis=1)
        a = np.linalg.lstsq(dF, f / olcek, rcond=None)[0]
        x = x + f - (dX + dF * olcek[:, None]) @ a
    raise RuntimeError(f'kâhinin iç çözümü yakınsamadı: {hata:.3e} > {tol:.1e}')


def ilerlet(R, U0, adimlar, tol=2e-15, sinir=None):
    """``R(U) → [dU/dt]``; ``adimlar``: Δt dizisi. İlk adım BDF1, sonrası BDF2.

    ``sinir(t)``: varsa tⁿ⁺¹'de çağrılır (zamana bağlı sınır). Dönen: her adımın alanı
    ve iç yineleme sayıları."""
    simdi, once, dt1, t = [np.array(u) for u in U0], None, None, 0.0
    iz, sayac = [], []
    for dt in adimlar:
        c0, c1, c2 = katsayilar(dt, dt1)
        t += dt
        if sinir is not None:
            sinir(t)
        n = _duz(simdi)
        sabit = -c1 * n - (c2 * _duz(once) if once is not None else 0.0)
        olcek = np.concatenate([np.full(u[0].size, max(float(np.max(np.abs(u[grup]))), 1e-300))
                                for u in simdi
                                for grup in ([0], [1, 2, 3], [1, 2, 3], [1, 2, 3], [4],
                                             *([[5]] if len(u) == 6 else []))])
        y, k, _ = _coz(lambda v, c0=c0, dt=dt, sabit=sabit:
                       (dt * _duz(R(_bol(v, simdi))) + sabit) / c0, n, olcek, tol)
        once, simdi, dt1 = simdi, _bol(y, simdi), dt
        iz.append(simdi)
        sayac.append(k)
    return iz, sayac


def kesme_hatasi(alanlar, zamanlar):
    """BDF2'nin kesme hatası: dört noktalı kübik ile üç noktalı parabolün
    son noktadaki eğim farkı (katsayısız tanım)."""
    t = np.asarray(zamanlar, float) - zamanlar[-1]
    def egim(m):
        s = t[-m:]
        w = np.linalg.solve(np.vander(s, m, increasing=True).T, np.eye(m)[1])
        return sum(q * u for q, u in zip(w, alanlar[-m:]))
    return egim(4) - egim(3)
