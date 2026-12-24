"""Modal doğrulamanın bağımsız analitik sonuçları (V35; OLCUT.md §M).

Bu modül FE kodunu KULLANMAZ. İçerik:

* ``rayleigh_lamb_antisymmetric``: serbest yüzeyli, h kalınlıklı elastik
  levhada k dalga sayılı en alçak antisimetrik (eğilme) Lamb modunun ω'sı.
  Sert basit mesnetli (kenarda u_z ve teğetsel yer değiştirme 0) dikdörtgen
  plakada Navier biçimi 3B elastisiteyi KESİN sağlar; k = π√((m/a)² +
  (n/b)²) alınınca bu ω plakanın kesin 3B frekansıdır (S. Srinivas, C. V.
  Joga Rao, A. K. Rao, *J. Sound Vib.* 12 (1970) 187–199 aynı sınıfı çözer).
  Denklem (H. Lamb, *Proc. R. Soc. Lond. A* 93 (1917) 114–128; J. D.
  Achenbach, *Wave Propagation in Elastic Solids* (1973)):
      tan(q h/2)/tan(p h/2) = −(q² − k²)²/(4 k² p q),
      p² = ω²/c_p² − k², q² = ω²/c_s² − k².
  Alçak dalda p², q² < 0 → α = √−p², β = √−q²:
      (β² + k²)² tanh(β h/2) − 4 k² α β tanh(α h/2) = 0 (sinh/cosh biçimi
      aşağıda; işaret küçük k'de Kirchhoff limitiyle denetlenir).
* ``sh0``: kalınlıkça düzgün kayma modu ω = c_s k.
* ``timoshenko_beam``: ankastre–serbest ve serbest–serbest Timoshenko kirişi
  (T. C. Huang, *J. Appl. Mech.* 28 (1961) 579–584 denklem ailesi; burada
  4×4 sınır koşulu determinantı doğrudan kurulur). κ: G. R. Cowper, *J.
  Appl. Mech.* 33 (1966) 335–340, dikdörtgen: 10(1 + ν)/(12 + 11ν).
* ``euler_cantilever_mass_ratio``: EB ankastre kiriş etkin kütle oranı.
Sayfalar doğrulanmadı; doğruluk sınır durum bekçileriyle ölçülür
(``tests/fea3d/test_modal3d.py``: Kirchhoff ve Euler–Bernoulli limitleri).
"""

from __future__ import annotations

import math

import numpy as np
from scipy.optimize import brentq

__all__ = ['wave_speeds', 'rayleigh_lamb_antisymmetric', 'sh0',
           'hard_ss_plate_spectrum', 'timoshenko_beam', 'cowper_rectangle',
           'euler_cantilever_mass_ratio', 'euler_beta_l', 'p_wave_column']


def wave_speeds(E, nu, rho):
    """(c_p, c_s) sınırsız ortam dalga hızları [m/s]."""
    lam = E * nu / ((1 + nu) * (1 - 2 * nu))
    mu = E / (2 * (1 + nu))
    return math.sqrt((lam + 2 * mu) / rho), math.sqrt(mu / rho)


def p_wave_column(E, nu, rho, L, n):
    """Yan yüzleri kayar mesnetli, bir ucu tutulu kolon: (f_n [Hz], etkin
    kütle oranı)."""
    cp, _ = wave_speeds(E, nu, rho)
    m = 2 * n - 1
    return m * cp / (4 * L), 8.0 / (m * math.pi) ** 2


def rayleigh_lamb_antisymmetric(k, h, E, nu, rho):
    """En alçak antisimetrik Lamb modu ω [rad/s] (0 < ω < c_s k)."""
    cp, cs = wave_speeds(E, nu, rho)

    def f(w):
        a = math.sqrt(k * k - (w / cp) ** 2)
        b = math.sqrt(k * k - (w / cs) ** 2)
        return ((b * b + k * k) ** 2 * math.tanh(a * h / 2)
                - 4 * k * k * a * b * math.tanh(b * h / 2))
    ust = cs * k * (1 - 1e-12)
    # ω → 0'da aşikâr kök (α = β = k); ince levhada ω ~ k² h c
    ince = k * k * h * math.sqrt(E / (12 * rho * (1 - nu ** 2)))
    alt = 0.2 * min(ince, cs * k)
    return brentq(f, alt, ust, xtol=1e-12 * ust, rtol=1e-14)


def sh0(k, E, nu, rho):
    return wave_speeds(E, nu, rho)[1] * k


def hard_ss_plate_spectrum(a, h, E, nu, rho, n_max=4, n_out=12):
    """Kare plaka, sert basit mesnet: (f [Hz], aile, (m, n)) artan liste.

    Aile 'A0' (m, n ≥ 1) ve 'SH0' (m + n ≥ 1; m = 0 ya da n = 0 izinli).
    S0 ve yüksek dallar f(1,1)'in çok üstündedir (burada listelenmez)."""
    out = []
    for m in range(n_max + 1):
        for n in range(n_max + 1):
            if m == n == 0:
                continue
            k = math.pi * math.hypot(m, n) / a
            out.append((sh0(k, E, nu, rho) / (2 * math.pi), 'SH0', (m, n)))
            if m and n:
                w = rayleigh_lamb_antisymmetric(k, h, E, nu, rho)
                out.append((w / (2 * math.pi), 'A0', (m, n)))
    return sorted(out)[:n_out]


def cowper_rectangle(nu):
    return 10 * (1 + nu) / (12 + 11 * nu)


def euler_beta_l(kind, n):
    """βL: ankastre–serbest cosβ coshβ = −1; serbest–serbest = +1."""
    if kind == 'cantilever':
        def f(x):
            return math.cos(x) + 1 / math.cosh(x)
        merkez = (n - 0.5) * math.pi
    elif kind == 'free':
        def f(x):
            return math.cos(x) - 1 / math.cosh(x)
        merkez = (n + 0.5) * math.pi
    else:
        raise ValueError(kind)
    return brentq(f, merkez - 0.35, merkez + 0.35, xtol=1e-14)


def euler_cantilever_mass_ratio(n):
    """EB ankastre kiriş, enine yönde etkin kütle / toplam kütle: 4σ²/(βL)²,
    σ = (sinh βL − sin βL)/(cosh βL + cos βL)."""
    b = euler_beta_l('cantilever', n)
    s = (math.sinh(b) - math.sin(b)) / (math.cosh(b) + math.cos(b))
    return 4 * s * s / (b * b)


def timoshenko_beam(kind, n, L, A, I, E, nu, rho, kappa):
    """Timoshenko kirişinin n. eğilme frekansı [Hz].

    w'' ve ψ denklemleri: κGA(w' − ψ)' = ρA ẅ; EIψ'' + κGA(w' − ψ) = ρI ψ̈.
    w = W e^{λx}: EI κG λ⁴ + ω²(ρ I κG + E I ρ) λ² + ω²(ρ² I ω² − ρ A κG)=0.
    """
    G = E / (2 * (1 + nu))
    kg = kappa * G
    b0 = euler_beta_l(kind, n)
    w_eb = (b0 / L) ** 2 * math.sqrt(E * I / (rho * A))

    def det(w):
        a4 = E * I * kg
        a2 = w * w * rho * I * (kg + E)
        a0 = w * w * (rho * rho * I * w * w - rho * A * kg)
        d = math.sqrt(a2 * a2 - 4 * a4 * a0)
        l1 = math.sqrt((-a2 + d) / (2 * a4))              # üstel kök
        l2 = math.sqrt((a2 + d) / (2 * a4))               # salınım kökü
        # ψ = (λ + ρω²/(κG λ)) W
        r1 = l1 + rho * w * w / (kg * l1)
        r2 = l2 - rho * w * w / (kg * l2)
        # w = a ch(l1x) + b sh(l1x) + c cos(l2x) + d sin(l2x)
        # ψ = r1 (a sh + b ch) + r2 (−c sin + d cos)

        def satir(x):
            c1, s1 = math.cosh(l1 * x), math.sinh(l1 * x)
            c2, s2 = math.cos(l2 * x), math.sin(l2 * x)
            W = [c1, s1, c2, s2]
            P = [r1 * s1, r1 * c1, -r2 * s2, r2 * c2]
            dP = [r1 * l1 * c1, r1 * l1 * s1, -r2 * l2 * c2, -r2 * l2 * s2]
            dW = [l1 * s1, l1 * c1, -l2 * s2, l2 * c2]
            Q = [p - q for p, q in zip(dW, P)]
            return W, P, dP, Q
        W0, P0, M0, Q0 = satir(0.0)
        _, _, ML, QL = satir(L)
        B = np.array([W0, P0, ML, QL] if kind == 'cantilever'
                     else [M0, Q0, ML, QL])
        B = B / np.max(np.abs(B), axis=1)[:, None]
        B = B / np.max(np.abs(B), axis=0)[None, :]
        return float(np.linalg.det(B))
    # kök EB değerinin altında; aşağı doğru tarayıp ilk işaret değişimi
    ust = 1.001 * w_eb
    fu = det(ust)
    adim = w_eb * 2e-3
    alt = ust
    for _ in range(450):
        alt -= adim
        fa = det(alt)
        if fa * fu < 0:
            return brentq(det, alt, alt + adim, xtol=1e-12 * w_eb) / \
                (2 * math.pi)
        fu = fa
    raise ValueError('Timoshenko kökü bulunamadı')
