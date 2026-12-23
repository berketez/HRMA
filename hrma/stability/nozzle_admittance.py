# hrma/stability/nozzle_admittance.py — yakınsak nozulun akustik geçirgenliği
"""Nozul akustik geçirgenliği: kısa nozul sınırı ve sayısal çözüm.

Tanım (SP-194 Denk. 3.6.2-1 ile aynı işaret):

    u'/a_e = α · p'/(γ p_e)          (nozul girişinde, akış yönü pozitif)

``α_R`` > 0 ise nozul titreşimden enerji alır (sönüm), < 0 ise besler. Boyuna
kiplerde pozitif, saf enine kiplerde (ω ≈ s_νη) küçük ve NEGATİFtir (SP-194
§3.6.2, s. 163); boyuna sönüm formülü enine kipe taşınamaz.

Kısa nozul sınırı (yarı-kararlı, giriş Mach sayısı sabit kalır):

    α = M_e·(γ − 1)/2                 (Crocco & Cheng 1956; Culick & Yang 1990)

Sayısal çözüm. Yarı-tek boyutlu, izentropik, dönmesiz ortalama akış üstünde
hız potansiyeli Φ(x)·Ψ_νη(r)·e^{iωt}:

    (ā² − ū²)Φ'' − [ā² ū'/ū + 2iωū + ū ā² (ū/ā²)']Φ'
        + [ω² − iω ū ā² (1/ā²)' − (s_νη/r_w)² ā²]Φ = 0
    p' = −ρ̄ (iωΦ + ūΦ') ,   u' = Φ'

Türetme: (1/ρ̄)∇·(ρ̄∇Φ) = D/Dt[(1/ā²) DΦ/Dt]. φ koordinatında yazılınca SP-194
Denk. 3.6.1-1'in sağ yansız hâlidir. FARK: SP-194'ün basılı 3.6.1-1'inde
(1/ā²)dū²/dφ teriminin önünde (γ+1)/2 çarpanı YOK; aynı kitabın 3.6.1-9'undaki
ĝ tanımında VAR. Türetme çarpanı doğruluyor, burada o kullanılır.

Boğazda ā = ū tekildir; düzenli çözüm seçilir (süpersonik taraftan bilgi
gelmez). Boğazdan yukarı doğru ζ = Φ'/Φ Riccati değişkeniyle ya da ikinci
mertebe denklemle doğrudan integre edilir; iki yol birbirini sınar.

Kapsam: entropi ve girdap dalgalarının geçirgenliği (SP-194'ün B ve C
katsayıları) HESAPLANMAZ; düşük Mach'ta birleşik katsayı E ≈ −α
(SP-194 s. 162). Enine dağılım J_ν(s_νη r/r_w) sayılır (yakınsak yarı açısının
kosinüsü ≈ 1). SP-194 s. 165: doğrusal kuramın deneyle uyumu yalnız boyuna
kipte gösterilmiştir.
"""

import cmath
import math

import numpy as np
from scipy.integrate import solve_ivp
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq

from hrma.stability.chamber import _positive, _validate_gamma

__all__ = [
    'short_nozzle_admittance', 'ConvergentNozzle', 'SampledNozzle',
    'nozzle_admittance', 'admittance_of_chamber_frequency',
    'mach_from_area_ratio', 'NOZZLE_ADMITTANCE_NOT_MODELLED',
]

NOZZLE_ADMITTANCE_NOT_MODELLED = {
    'entropy_and_vorticity_admittance': (
        'Admittance to entropy and vorticity waves (coefficients B and C of '
        'NASA SP-194 eq. 3.6.1-4/5) is NOT computed; the irrotational '
        'coefficient alpha is used in their place (E = -alpha at low Mach, '
        'SP-194 p. 162).'),
    'transverse_validation': (
        'Linearised nozzle theory has been verified experimentally only for '
        'longitudinal oscillations (NASA SP-194 p. 165).'),
    'viscous_losses': 'Viscous and heat losses in the nozzle are NOT modelled.',
}

#: Boğazdan yukarı integrasyonun başladığı uzaklık / boğaz yarıçapı. Sayısal
#: karar: tekil homojen çözüm yukarı doğru söndüğü için sonuç buna duyarsızdır
#: (sınama: test_nozul_bogaz_adimi_duyarsiz).
_THROAT_OFFSET = 1.0e-4


def short_nozzle_admittance(gamma, entrance_mach):
    """Yarı-kararlı kısa nozul: α = M(γ − 1)/2 (gerçel)."""
    g = _validate_gamma(gamma)
    mach = _positive('entrance_mach', entrance_mach, upper=1.0)
    return 0.5 * (g - 1.0) * mach


def _area_ratio(mach, g):
    return ((2.0 / (g + 1.0)) * (1.0 + 0.5 * (g - 1.0) * mach * mach)
            ) ** ((g + 1.0) / (2.0 * (g - 1.0))) / mach


def mach_from_area_ratio(area_ratio, gamma):
    """Sesaltı Mach sayısı (izentropik, A/A* ≥ 1)."""
    g = _validate_gamma(gamma)
    if not area_ratio >= 1.0:
        raise ValueError('area_ratio must be >= 1 (subsonic branch).')
    if area_ratio - 1.0 < 1e-14:
        return 1.0
    return brentq(lambda m: _area_ratio(m, g) - area_ratio, 1e-6, 1.0,
                  xtol=1e-15, rtol=1e-14)


class ConvergentNozzle:
    """Koni + boğaz yayı biçimli yakınsak; ölçü birimi boğaz yarıçapı.

    x = 0 boğaz, x < 0 yukarı akım. SP-194'ün standart ailesiyle aynıdır
    (s. 162: boğazda R yarıçaplı yay, teğet koni θ₁; standart R = 2, θ₁ = 30°).
    Silindire geçiş keskindir.
    """

    def __init__(self, contraction_ratio, half_angle_deg,
                 throat_curvature_ratio, gamma):
        self.gamma = _validate_gamma(gamma)
        self.contraction_ratio = _positive('contraction_ratio',
                                           contraction_ratio)
        if self.contraction_ratio <= 1.0:
            raise ValueError('contraction_ratio must exceed 1.')
        self.theta = math.radians(_positive('half_angle_deg', half_angle_deg,
                                            upper=90.0))
        self.curv = _positive('throat_curvature_ratio',
                              throat_curvature_ratio)
        self.r_entrance = math.sqrt(self.contraction_ratio)
        self.x_tangent = -self.curv * math.sin(self.theta)
        self.r_tangent = 1.0 + self.curv * (1.0 - math.cos(self.theta))
        if self.r_entrance > self.r_tangent:
            self.x_entrance = self.x_tangent - (
                (self.r_entrance - self.r_tangent) / math.tan(self.theta))
        else:
            self.x_entrance = -math.sqrt(
                self.curv ** 2 - (self.curv + 1.0 - self.r_entrance) ** 2)
        # Boğazda dM/dx: A''/A = 2/(r_t R_c) ⇒ (dM/dx)² = (γ+1)/(2 R_c/r_t)
        self.dmach_throat = math.sqrt((self.gamma + 1.0) / (2.0 * self.curv))
        # χ = d(ū/a*)/dx boğazda (SP-194'ün normalleştirmesi)
        self.chi = self.dmach_throat * 2.0 / (self.gamma + 1.0)
        self.entrance_mach = mach_from_area_ratio(self.contraction_ratio,
                                                  self.gamma)

    @property
    def length(self):
        """Yakınsak boyu / boğaz yarıçapı."""
        return -self.x_entrance

    def radius(self, x):
        """(r, dr/dx), boğaz yarıçapı cinsinden."""
        if x >= self.x_tangent:
            root = math.sqrt(self.curv ** 2 - x * x)
            return 1.0 + self.curv - root, x / root
        return (self.r_tangent + (self.x_tangent - x) * math.tan(self.theta),
                -math.tan(self.theta))

    def mean_flow(self, x):
        """(ū, ū', ā², r) — boğaz ses hızı a* birimiyle."""
        g = self.gamma
        r, dr = self.radius(x)
        if x > -1e-9:
            return 1.0, self.chi, 1.0, 1.0
        mach = mach_from_area_ratio(r * r, g)
        t = 1.0 + 0.5 * (g - 1.0) * mach * mach
        a_sq = 0.5 * (g + 1.0) / t
        u = mach * math.sqrt(a_sq)
        du = u / (mach * mach - 1.0) * (2.0 * dr / r)
        return u, du, a_sq, r


class SampledNozzle(ConvergentNozzle):
    """Örneklenmiş yakınsak hattı (ör. ``nozzle_contour.points``).

    Args:
        x_m, r_m: girişten boğaza (en küçük yarıçapa) noktalar [m]. Boğazdan
            sonrası atılır; boğazda eğim 0 dayatılarak kübik eğri geçirilir.
        gamma: oda gazı.
        entrance_radius_m: verilirse hat, yarıçapın bu değere indiği kesitten
            başlatılır (oda boşluğu nozul ağzından darsa: katı, hibrit).
    """

    def __init__(self, x_m, r_m, gamma, entrance_radius_m=None):
        self.gamma = _validate_gamma(gamma)
        x, r = np.asarray(x_m, dtype=float), np.asarray(r_m, dtype=float)
        if x.shape != r.shape or x.ndim != 1 or np.any(np.diff(x) <= 0):
            raise ValueError('sampled contour needs increasing x and '
                             'matching r.')
        k = int(np.argmin(r))
        if k < 4:
            raise ValueError('sampled convergent needs at least 5 points up '
                             'to the throat.')
        x, r = x[:k + 1], r[:k + 1]
        self.throat_radius_m = float(r[-1])
        xs = (x - x[-1]) / self.throat_radius_m
        rs = r / self.throat_radius_m
        self._spline = CubicSpline(xs, rs, bc_type=('not-a-knot',
                                                    (1, 0.0)))
        second = float(self._spline(0.0, 2))
        if second <= 0.0:
            raise ValueError('sampled contour has no convex throat.')
        self.curv = 1.0 / second
        self.x_entrance = float(xs[0])
        if entrance_radius_m is not None:
            target = entrance_radius_m / self.throat_radius_m
            if not 1.0 < target:
                raise ValueError('entrance_radius_m must exceed the throat.')
            if target < rs[0]:
                self.x_entrance = brentq(
                    lambda v: float(self._spline(v)) - target, xs[0], -1e-9)
        self.r_entrance = float(self._spline(self.x_entrance))
        self.contraction_ratio = self.r_entrance ** 2
        self.dmach_throat = math.sqrt((self.gamma + 1.0) / (2.0 * self.curv))
        self.chi = self.dmach_throat * 2.0 / (self.gamma + 1.0)
        self.entrance_mach = mach_from_area_ratio(self.contraction_ratio,
                                                  self.gamma)

    def radius(self, x):
        return float(self._spline(x)), float(self._spline(x, 1))


def admittance_of_chamber_frequency(nozzle, s_transverse, rtol=1e-7):
    """α(ω̂) işlevi, ω̂ = ωR_c/a_oda (``n_tau.NTauMode`` için).

    ω r_t/a* = ω̂·(r_t/R_c)·(a_oda/a*); R_c nozul girişinin yarıçapıdır.
    Oda ses hızı girişteki durgun değer sayılır (O(M²) fark).
    """
    ratio = math.sqrt(0.5 * (nozzle.gamma + 1.0)) / nozzle.r_entrance

    def alpha(omega_chamber):
        out = nozzle_admittance(nozzle, omega_chamber * ratio, s_transverse,
                                rtol=rtol)
        if out['status'] != 'ok':
            raise RuntimeError(out['basis'])
        return out['alpha']
    return alpha


def _coefficients(nozzle, x, omega, s_transverse):
    """D, B, C: D·Φ'' = B·Φ' − C·Φ."""
    g = nozzle.gamma
    u, du, a2, r = nozzle.mean_flow(x)
    da2 = -(g - 1.0) * u * du
    d_inv = -da2 / (a2 * a2)                       # (1/ā²)'
    b = (a2 * du / u + 2j * omega * u
         + u * a2 * (du / a2 + u * d_inv))
    c = (omega * omega - 1j * omega * u * a2 * d_inv
         - (s_transverse / r) ** 2 * a2)
    return a2 - u * u, b, c, u, a2


def nozzle_admittance(nozzle, omega_a_star_r_t, s_transverse=0.0,
                      method='riccati', rtol=1e-9, x_end=None,
                      return_profile=False):
    """Nozul girişindeki α (karmaşık) — sayısal çözüm.

    Args:
        nozzle: ``ConvergentNozzle``.
        omega_a_star_r_t: ω·r_t/a* (boğaz birimleriyle; SP-194 ile aynı).
            Karmaşık verilebilir.
        s_transverse: enine kip kökü s_νη (boyuna için 0).
        method: 'riccati' ya da 'potential' (ikinci mertebe doğrudan).
        x_end: girişten başka bir kesitte değer istenirse (boğaz birimi, < 0).
        return_profile: True ise ``x`` ve SP-194'ün ζ° dizisi de döner.

    Returns:
        dict: ``alpha`` (karmaşık), ``alpha_real``, ``alpha_imag``,
        ``short_nozzle_alpha``, ``status``, ``basis``.
    """
    omega = complex(omega_a_star_r_t)
    if not (cmath.isfinite(omega) and omega.real > 0.0):
        raise ValueError('omega must be finite with a positive real part.')
    s = float(s_transverse)
    x0 = -_THROAT_OFFSET
    x1 = nozzle.x_entrance if x_end is None else float(x_end)
    _, b0, c0, _, _ = _coefficients(nozzle, 0.0, omega, s)
    zeta0 = c0 / b0                                # düzenlilik koşulu

    if method == 'riccati':
        def rhs(x, y):
            d, b, c, _, _ = _coefficients(nozzle, x, omega, s)
            return [(b * y[0] - c) / d - y[0] * y[0]]
        start = [zeta0]
    elif method == 'potential':
        def rhs(x, y):
            d, b, c, _, _ = _coefficients(nozzle, x, omega, s)
            return [y[1], (b * y[1] - c * y[0]) / d]
        start = [1.0 + 0j, zeta0]
    else:
        raise ValueError("method must be 'riccati' or 'potential'.")

    sol = solve_ivp(rhs, (x0, x1), np.array(start, dtype=complex),
                    method='DOP853', rtol=rtol, atol=rtol * 1e-3,
                    dense_output=return_profile)
    basis = ('Isentropic irrotational perturbation of the quasi-one-'
             'dimensional convergent flow (NASA SP-194 eq. 3.6.1-1, '
             'homogeneous), regular solution at the throat; '
             'u/a = alpha*p/(gamma*P).')
    if not sol.success:
        return {'status': 'not_converged', 'alpha': None, 'alpha_real': None,
                'alpha_imag': None, 'basis': f'{basis} Integrator: '
                f'{sol.message}', 'source': 'hrma.stability.nozzle_admittance',
                'not_modelled': dict(NOZZLE_ADMITTANCE_NOT_MODELLED)}
    end = sol.y[:, -1]
    zeta = end[0] if method == 'riccati' else end[1] / end[0]
    u, _, a2, _ = nozzle.mean_flow(x1)
    # u'/ā = α p'/(γP), γP = ρ̄ā² ⇒ α = −ζ ā/(iω + ūζ)
    alpha = -zeta * math.sqrt(a2) / (1j * omega + u * zeta)
    out = {
        'status': 'ok', 'alpha': complex(alpha),
        'alpha_real': float(alpha.real), 'alpha_imag': float(alpha.imag),
        'entrance_mach': nozzle.entrance_mach,
        'short_nozzle_alpha': short_nozzle_admittance(
            nozzle.gamma, nozzle.entrance_mach),
        'basis': basis, 'source': 'hrma.stability.nozzle_admittance',
        'not_modelled': dict(NOZZLE_ADMITTANCE_NOT_MODELLED),
    }
    if return_profile:
        xs = np.linspace(x0, x1, 400)
        z = sol.sol(xs)
        z = z[0] if method == 'riccati' else z[1] / z[0]
        us = np.array([nozzle.mean_flow(v)[0] for v in xs])
        # SP-194: ζ° = dlnΦ/dφ°, φ° = 2χφ, dφ = ū dx
        out['x'], out['zeta0'] = xs, z / us / (2.0 * nozzle.chi)
    return out
