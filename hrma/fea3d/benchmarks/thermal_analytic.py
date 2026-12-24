"""Isı iletimi ve ısıl gerilme doğrulamasının bağımsız analitik sonuçları
(V35; OLCUT.md §T, §S). FE kodunu KULLANMAZ. Birimler SI, sıcaklık [K] ya da
fark [K] (docstring'de yazılı).

Kaynaklar (sayfalar doğrulanmadı):
* H. S. Carslaw, J. C. Jaeger, *Conduction of Heat in Solids*, 2. bs. (1959):
  Kirchhoff dönüşümü, silindir iletimi, levha serileri (taşınımlı yüz),
  zamana bağlı yüzey sıcaklığı (Duhamel).
* S. P. Timoshenko, J. N. Goodier, *Theory of Elasticity*, 3. bs. (1970),
  ısıl gerilme bölümü: uzun kalın silindir.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.optimize import brentq

__all__ = ['kirchhoff_wall', 'cylinder_flux_film', 'cylinder_two_temperatures',
           'nafems_t4_series', 'nafems_t3_series', 'wall_convective_cooling',
           'cylinder_thermal_stress']


def kirchhoff_wall(s, dT, beta, k0, L):
    """Duvar, k = k₀(1 + β(T − T_sol)); s = x/L. Dönüş (T − T_sol, q_x)."""
    s = np.asarray(s, dtype=float)
    top = dT + 0.5 * beta * dT * dT
    if beta == 0.0:
        return dT * s, -k0 * dT / L
    return (np.sqrt(1.0 + 2.0 * beta * top * s) - 1.0) / beta, -k0 * top / L


def cylinder_flux_film(r, a, b, q_in, h, k):
    """İç yüzde akı q_in [W/m²], dış yüzde taşınım: T − T_∞."""
    r = np.asarray(r, dtype=float)
    return q_in * a / (h * b) + q_in * a / k * np.log(b / r)


def cylinder_two_temperatures(r, a, b, Ti, To):
    return To + (Ti - To) * np.log(b / np.asarray(r, float)) / math.log(b / a)


def nafems_t4_series(x, y, a=0.6, b=1.0, k=52.0, h=750.0, T1=100.0, n=400):
    """NAFEMS T4: x = 0 yalıtımlı, y = 0'da T₁, x = a ve y = b'de taşınım
    (0'a); λ tan(λ a) = h/k ayrık değişken serisi."""
    m = h / k
    top = 0.0
    for i in range(n):
        lam = brentq(lambda u: u * math.sin(u) - m * a * math.cos(u),
                     i * math.pi + 1e-12, (i + 0.5) * math.pi) / a
        A = T1 * (math.sin(lam * a) / lam) / (
            a / 2 + math.sin(2 * lam * a) / (4 * lam))
        # cosh/sinh oranı üstel biçimde (taşmasız)
        e1, e2 = math.exp(-lam * y), math.exp(-lam * (2 * b - y))
        pay = (lam + m) * e1 + (lam - m) * e2
        payda = (lam + m) + (lam - m) * math.exp(-2 * lam * b)
        top += A * math.cos(lam * x) * pay / payda
    return top


def nafems_t3_series(x, t, L=0.1, k=35.0, rho=7200.0, cp=440.5, G=100.0,
                     period_s=80.0, n=4000):
    """NAFEMS T3: T(0) = 0, T(L) = G sin(2πt/80) = G sin(πt/40), T₀ = 0."""
    alfa = k / (rho * cp)
    w = 2 * math.pi / period_s
    i = np.arange(1, n + 1)
    kap = alfa * (i * math.pi / L) ** 2
    c = 2.0 * (-1.0) ** (i + 1) / (i * math.pi)
    b = -c * G * w * (kap * math.cos(w * t) + w * math.sin(w * t)
                      - kap * np.exp(-kap * t)) / (kap ** 2 + w ** 2)
    return G * math.sin(w * t) * x / L + float(
        np.sum(b * np.sin(i * math.pi * x / L)))


def wall_convective_cooling(s, Fo, Bi, n=60):
    """(T − T_∞)/(T₀ − T_∞); s = x/L, x = 0 yalıtımlı, x = L taşınımlı."""
    s = np.asarray(s, dtype=float)
    top = np.zeros_like(s)
    for i in range(n):
        z = brentq(lambda u: u * math.sin(u) - Bi * math.cos(u),
                   i * math.pi + 1e-12, (i + 0.5) * math.pi)
        C = 4 * math.sin(z) / (2 * z + math.sin(2 * z))
        top = top + C * math.exp(-z * z * Fo) * np.cos(z * s)
    return top


def cylinder_thermal_stress(r, a, b, dT, E, nu, alpha, end='plane_strain',
                            T_outer_minus_ref=0.0):
    """Uzun kalın silindir, logaritmik T: (σ_r, σ_θ, σ_z) [Pa].

    θ(r) = T − T_ref = θ_o + ΔT ln(b/r)/ln(b/a), ΔT = T_i − T_o.
    ``end``: 'plane_strain' (ε_z = 0) ya da 'free' (net eksenel kuvvet 0;
    genelleştirilmiş düzlem şekil değiştirme). Türetme: σ_r = K[r²−a²)/(b²−a²)
    I(b) − I(r)]/r², σ_θ = K[(r²+a²)/(b²−a²) I(b) + I(r)]/r² − K θ, K =
    Eα/(1−ν), I(r) = ∫_a^r θ r dr (kapalı biçim); σ_z = ν(σ_r+σ_θ) − Eαθ
    + sabit.
    """
    r = np.asarray(r, dtype=float)
    ln = math.log(b / a)
    th_o = T_outer_minus_ref

    def theta(x):
        return th_o + dT * np.log(b / x) / ln

    def integral(x):
        # ∫ r ln(b/r) dr = r²/2 ln(b/r) + r²/4
        def F(y):
            return 0.5 * y * y * np.log(b / y) + 0.25 * y * y
        return 0.5 * th_o * (x * x - a * a) + dT / ln * (F(x) - F(a))
    K = E * alpha / (1 - nu)
    Ib = integral(b)
    s_r = K / r ** 2 * ((r * r - a * a) / (b * b - a * a) * Ib - integral(r))
    s_t = K / r ** 2 * ((r * r + a * a) / (b * b - a * a) * Ib + integral(r)
                        - theta(r) * r * r)
    s_z = nu * (s_r + s_t) - E * alpha * theta(r)
    if end == 'free':
        # net kuvvet: ∫σ_z 2πr dr = 0 → sabit = 2Eα I(b)/(b²−a²) − ν·2K·…
        # σ_r + σ_θ = 2K I(b)/(b²−a²) − Kθ
        ort_top = 2 * K * Ib / (b * b - a * a) - K * 2 * Ib / (b * b - a * a)
        ort = nu * ort_top - E * alpha * 2 * Ib / (b * b - a * a)
        s_z = s_z - ort
    elif end != 'plane_strain':
        raise ValueError(end)
    return s_r, s_t, s_z
