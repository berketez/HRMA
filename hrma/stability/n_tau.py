# hrma/stability/n_tau.py — duyarlı gecikme (n–τ) kuramıyla akustik büyüme
"""Crocco'nun duyarlı gecikme kuramı: boyuna, enine ve karma kipler.

Kaynak: Harrje & Reardon (ed.), NASA SP-194 (1972), §4.2.2 (s. 177-187) ve
§6.3 (s. 277-286). Yanmanın basınca tepkisi

    P(s) = n·(1 − e^{−sτ})        [ (ṁ_b'/ṁ_b)/(p'/P) ]       (4.2.2-10)

n: etkileşim indisi, τ: duyarlı gecikme. Enjeksiyon yarıçapa göre yığılmışsa
P, A_νη ile çarpılır (Denk. 4.2.2-30).

Boyutsuzlaştırma: uzunluk L_ref = R_c (oda yarıçapı), hız a (oda ses hızı).
Bütün basınç, hız ve büyüme hızı bağıntıları O(ū_e) doğrudur (düşük Mach).

Karakteristik denklem. SP-194 iki yol verir: sıfırıncı mertebede kapalı oda
özdeğeri (elle tartışma, ``first_order_growth``) ve nozul koşulunu p₀ + p₁,
u₀ + u₁ toplamına uygulayan "alternatif yol" (doğru hesap için önerilen,
s. 178-179 dipnotu; ``growth`` ve ``neutral_curve``). Burada bir adım daha
ileri gidilir: O(ū) kaynak terimleri p₀'a değil alanın KENDİSİNE uygulanır.
Gerekçe (22 Ara 2026, ölçüldü): p₁/p₀ ~ ū·ω·L/a'dır, ū değil; uzun odanın
yüksek enine kiplerinde bu 1'i geçer ve p₀'a uygulanan açılım çöker (n_M → 0).
Sonuç, x boyunca iki bilinmeyenli doğrusal bir sistemdir:

    p' = −[ū κ²/s]·p − [γs + 2γ ū']·u
    u' = [κ²/(γs) + (P·A_νη − 1 + k²/(γs²))·ū']·p + [s − k²/s]·ū·u
    p(0) = 1 ,  u(0⁺) = ū(0⁺)·(P·A_νη − 1 + k²/(γs²))
    F(s) = u(L) − (α/γ)·p(L) = 0 ,   κ² = −s² − k²

(kütle + enerji: C = −s(γ−1)ūu − (ūp)' + P ū'p; eksenel momentum: F_x =
−2ū'u − ūu'; enine momentum: F_t = −(ūV)', V = −p/(γs); O(ū) terimlerinin
içinde türevler sıfırıncı mertebeden yerine konur.) Kalan hata O(ū²ωL/a)'dır.

k = s_νη/R_c. ω = ω₀'da doğrusallaştırılınca SP-194 Denk. 4.2.2-23a (boyuna)
ve 4.2.2-29 (enine, G_R = 1 + 1/γ − …) çıkar; sınama:
tests/test_v36_kararsizlik_ntau.py. α, nozul geçirgenliğidir
(``nozzle_admittance``; u'/a = α p'/(γP)), boyunada pozitif = sönüm.

Hüküm dili: bu modül KARARLI/KARARSIZ demez. n ve τ ölçülmüş bağıntıların
saçılım bandıyla gelir (±25 % olağan, ±50 % geniş; SP-194 s. 280), sonuç bir
büyüme hızı ARALIĞIDIR ve ``assessment`` alanı yalnız ön değerlendirmedir.

Katılmayanlar: damlacık sürüklemesi (sönüm), hız/yer değiştirme duyarlılığı,
doğrusal olmayan tetikleme, enjektör (LOX borusu) kuplajı.
"""

import cmath
import functools
import math

import numpy as np

from hrma.constants import PA_PER_PSI
from hrma.stability.chamber import _positive, _validate_gamma

__all__ = [
    'CombustionProfile', 'gain_threshold_longitudinal',
    'gain_threshold_transverse', 'injection_distribution_coefficient',
    'neutral_interaction_index', 'NTauMode', 'time_lag_correlation',
    'growth_band', 'stability_map', 'assess_high_frequency',
    'N_TAU_NOT_MODELLED',
    'SPREAD_TYPICAL', 'SPREAD_WIDE',
]

#: n ve τ değerlerinin bağıl saçılımı (SP-194 §6.3.3, s. 280: "may be as large
#: as ±50% of the mean value, but more often do not exceed ±25%").
SPREAD_TYPICAL = 0.25
SPREAD_WIDE = 0.50

#: Kök izlemede adım başına izin verilen kayma / komşu kip uzaklığı. Sayısal
#: karardır; yarıya indirince sonuç değişmemelidir (sınama: test_kok_izleme).
_TRACK_FRACTION = 0.15
#: Atılan ikinci mertebe terimlerin ölçüsü M²ωL/a bu değeri geçerse uyarı.
#: Fiziksel sabit değil, uyarı eşiğidir.
_EXPANSION_LIMIT = 0.3

_INCH_M = 0.0254                      # 1 in [m] (tanım)

N_TAU_NOT_MODELLED = {
    'droplet_drag': (
        'Droplet drag (coefficient k of NASA SP-194 eq. 6.3.2-1) is NOT '
        'included; it damps, so growth rates are biased HIGH (pessimistic).'),
    'velocity_sensitivity': (
        'Velocity / displacement sensitivity of combustion is NOT included; '
        'SP-194 p. 279 notes it can be of great importance for transverse '
        'modes and has no systematic data.'),
    'nonlinear_triggering': (
        'Finite-amplitude triggering and limit cycles are NOT modelled: a '
        'mode with negative linear growth can still be triggered by a bomb '
        'or a hard start.'),
    'injection_coupling': (
        'Injector acoustic coupling (e.g. LOX-post resonance) is NOT '
        'modelled; it was the driving mechanism in the DLR BKD chamber, '
        'which the n-tau correlation alone does not flag.'),
}


class CombustionProfile:
    """Eksenel hız (yanma) dağılımı ū(x)/ū_e, parçalı doğrusal.

    ``x_over_l`` 0'dan 1'e, ``u_over_ue`` 0…1 artan. x = 0'da u > 0 verilirse
    o kesir enjektör yüzünde yığılmış yanmadır (SP-194 Şek. 4.2.2e, x_c = 0).
    Dağılım bilinmiyorsa çağıran iki uç durumu ayrı ayrı hesaplar.
    """

    def __init__(self, x_over_l, u_over_ue):
        x = np.asarray(x_over_l, dtype=float)
        u = np.asarray(u_over_ue, dtype=float)
        if (x.shape != u.shape or x.ndim != 1 or len(x) < 2
                or x[0] != 0.0 or abs(x[-1] - 1.0) > 1e-12
                or np.any(np.diff(x) <= 0) or np.any(np.diff(u) < 0)
                or u[0] < 0 or abs(u[-1] - 1.0) > 1e-12):
            raise ValueError('profile needs x/L from 0 to 1 (increasing) and '
                             'u/u_e non-decreasing up to 1.')
        self.x, self.u = x, u

    @classmethod
    def concentrated(cls):
        """Bütün yanma enjektör yüzünde."""
        return cls([0.0, 1.0], [1.0, 1.0])

    @classmethod
    def linear(cls, burned_length_fraction=1.0):
        """x_c/L boyunca doğrusal yanma, sonra sabit hız."""
        xc = _positive('burned_length_fraction', burned_length_fraction,
                       upper=1.0 + 1e-12)
        if xc >= 1.0 - 1e-12:
            return cls([0.0, 1.0], [0.0, 1.0])
        return cls([0.0, xc, 1.0], [0.0, 1.0, 1.0])

    def quadrature(self, points=20):
        """(x/L, ağırlık, u/u_e, d(u/u_e)/d(x/L)) ve x = 0'daki sıçrama."""
        gp, gw = np.polynomial.legendre.leggauss(points)
        xs, ws, us, ds = [], [], [], []
        for a, b, ua, ub in zip(self.x[:-1], self.x[1:],
                                self.u[:-1], self.u[1:]):
            h = b - a
            t = 0.5 * (gp + 1.0)
            xs.append(a + h * t)
            ws.append(0.5 * h * gw)
            us.append(ua + (ub - ua) * t)
            ds.append(np.full(points, (ub - ua) / h))
        return (np.concatenate(xs), np.concatenate(ws), np.concatenate(us),
                np.concatenate(ds), float(self.u[0]))


# ---------------------------------------------------------------------------
# SP-194'ün kapalı biçimleri (kıyas ve hızlı değerlendirme)
# ---------------------------------------------------------------------------
def gain_threshold_longitudinal(profile, gamma, mode_j, alpha_real_over_mach):
    """G_R, boyuna kip (Denk. 4.2.2-23a, damlacık sürüklemesi k = 0).

    ``alpha_real_over_mach`` = α_R/ū_e; SP-194'ün A_R'si −α_R/γ'dır.
    """
    g = _validate_gamma(gamma)
    x, w, u, _, _ = profile.quadrature()
    arg = mode_j * math.pi                    # ω₀L = jπ
    integral = float(np.sum(w * u * np.sin(2.0 * arg * x))) * arg
    return ((g + alpha_real_over_mach - (2.0 - g) * integral)
            / (g * (1.0 + integral)))


def gain_threshold_transverse(gamma, alpha_real_over_mach,
                              injection_coefficient=1.0):
    """G_R, saf enine kip (Denk. 4.2.2-29/30, k = 0, E_R = −α_R)."""
    g = _validate_gamma(gamma)
    return ((1.0 + 1.0 / g + alpha_real_over_mach / g)
            / _positive('injection_coefficient', injection_coefficient))


def neutral_interaction_index(gain_threshold, tau_over_period):
    """Nötr eğri n(τ/t_w) = G_R/(1 − cos 2πτ/t_w) (Denk. 4.2.2-23)."""
    den = 1.0 - math.cos(2.0 * math.pi * tau_over_period)
    return math.inf if den == 0.0 else gain_threshold / den


def injection_distribution_coefficient(nu, s_transverse, radii_over_rc,
                                       mass_fractions):
    """A_νη (Denk. 4.2.2-30): halkalara dağılmış enjeksiyon için.

    Düzgün enjeksiyonda 1'dir. ``radii_over_rc`` halkaların r/R_c'si,
    ``mass_fractions`` debi payları (toplamı 1'e bölünür).
    """
    from scipy.special import jv
    s = _positive('s_transverse', s_transverse)
    r = np.asarray(radii_over_rc, dtype=float)
    f = np.asarray(mass_fractions, dtype=float)
    if r.shape != f.shape or np.any(r < 0) or np.any(r > 1) or np.any(f < 0):
        raise ValueError('radii must lie in [0, 1] and fractions be >= 0.')
    # ∫₀¹ J_ν² r dr = ½(1 − ν²/s²) J_ν(s)², çünkü J_ν'(s) = 0
    mean = (1.0 - (nu / s) ** 2) * jv(nu, s) ** 2
    return float(np.sum(f / np.sum(f) * jv(nu, s * r) ** 2) / mean)


# ---------------------------------------------------------------------------
# Karakteristik denklem
# ---------------------------------------------------------------------------
class NTauMode:
    """Tek akustik kipin n–τ davranışı (boyutlu arayüz, boyutsuz çekirdek).

    Args:
        chamber_radius_m, chamber_length_m: silindir ölçüleri (yakınsak
            ``alpha`` ile temsil edilir, boya eklenmez).
        sound_speed_m_s, gamma, entrance_mach: oda gazı.
        axial_j: boyuna yarım dalga sayısı; s_transverse: J_ν' kökü (0 = saf
            boyuna).
        alpha: nozul geçirgenliği; sayı ya da α(ω̂) işlevi (ω̂ = ωR_c/a).
        profile: ``CombustionProfile``.
        injection_coefficient: A_νη.
    """

    def __init__(self, chamber_radius_m, chamber_length_m, sound_speed_m_s,
                 gamma, entrance_mach, alpha, profile, axial_j=0,
                 s_transverse=0.0, injection_coefficient=1.0):
        self.radius = _positive('chamber_radius_m', chamber_radius_m)
        self.length = _positive('chamber_length_m', chamber_length_m)
        self.sound = _positive('sound_speed_m_s', sound_speed_m_s)
        self.gamma = _validate_gamma(gamma)
        self.mach = _positive('entrance_mach', entrance_mach, upper=1.0)
        self.j, self.k = int(axial_j), float(s_transverse)
        if self.j == 0 and self.k == 0.0:
            raise ValueError('mode needs axial_j >= 1 or s_transverse > 0.')
        self.ell = self.length / self.radius
        self.inj = _positive('injection_coefficient', injection_coefficient)
        self.omega0 = math.hypot(self.k, self.j * math.pi / self.ell)
        self._alpha = self._fit_alpha(alpha)
        self._quad = profile.quadrature()
        self._x, self._u = profile.x, profile.u
        self._loaded = None

    def _scan_window(self):
        """Taranan ω̂ aralığı: komşu eksenel kiplere girmeden.

        SP-194 s. 279 kısa nozulda ±10 % verir; uzun yakınsak boyuna kipin
        frekansını daha aşağı çeker (yakınsak odaya eklenir). Alt ve üst uç
        j ∓ 0,6 yarım dalgadır, üstte ayrıca %12 sınırı. Sayısal karardır.
        """
        step = math.pi / self.ell
        low = (0.90 * self.omega0 if self.j == 0 else
               math.hypot(self.k, (self.j - 0.6) * step))
        high = min(1.12 * self.omega0,
                   math.hypot(self.k, (self.j + 0.6) * step))
        return low / self.omega0, high / self.omega0

    def _track_window(self):
        """Kökün izlenebildiği ω̂/ω₀ aralığı (α'nın oturtulduğu bölge).

        Güçlü sürülen kökün frekansı tarama aralığının dışına kayabilir; kip
        kimliği sürekli izlemeyle korunur, sınır yalnız α uydurmasınındır.
        """
        lo, hi = self._scan_window()
        return min(lo, 0.80), max(hi, 1.20)

    def _fit_alpha(self, alpha):
        """α(ω̂)'yi izleme aralığında çok terimliye oturtur (karmaşık ω)."""
        if not callable(alpha):
            value = complex(alpha)
            return lambda omega: value
        lo, hi = (self.omega0 * v for v in self._track_window())
        mid, half = 0.5 * (lo + hi), 0.5 * (hi - lo)
        deg = 14
        t = np.cos(np.pi * (np.arange(deg + 1) + 0.5) / (deg + 1))
        val = np.array([complex(alpha(mid + half * v)) for v in t])
        poly = np.polynomial.Chebyshev.fit(t, val.real, deg, domain=[-1, 1])
        poli = np.polynomial.Chebyshev.fit(t, val.imag, deg, domain=[-1, 1])
        return lambda omega: (poly((omega - mid) / half)
                              + 1j * poli((omega - mid) / half))

    @property
    def acoustic_frequency_hz(self):
        """Kapalı silindirin kip frekansı."""
        return self.omega0 * self.sound / (2.0 * math.pi * self.radius)

    def _residual(self, s, response, factor=1.0):
        """F(s, P) — sistemin enjektörden nozul girişine taşınması.

        Aralıklar 4. mertebe Magnus adımıyla geçilir (ū parçalı doğrusal,
        katsayılar düzgün). ``factor`` ortalama akışı ve geçirgenliği birlikte
        ölçekler; yalnız kip izlemede (0 → 1) kullanılır.
        """
        g, k2, ell = self.gamma, self.k ** 2, self.ell
        mach = self.mach * factor
        kap2 = -s * s - k2
        src = response * self.inj - 1.0 + k2 / (g * s * s)
        p, u = 1.0 + 0j, self._u[0] * mach * src
        c12, c21, c22 = -g * s, kap2 / (g * s), s - k2 / s
        for x0, x1, ua, ub in zip(self._x[:-1] * ell, self._x[1:] * ell,
                                  self._u[:-1] * mach, self._u[1:] * mach):
            du = (ub - ua) / (x1 - x0)
            # ū sabitse tek adım kesindir; değilse hata 4. mertebe (~1e-7)
            n = 1 if du == 0.0 else 2 + int(2.0 * self.omega0 * (x1 - x0))
            h = (x1 - x0) / n
            b12, b21 = c12 - 2.0 * g * du, c21 + src * du
            for i in range(n):
                mid = ua + du * h * (i + 0.5)
                # Magnus-4: Ω = h·Ā + (√3/12)h²[A₂, A₁]; A yalnız ū ile değişir
                a11, a22 = -mid * kap2 / s, c22 * mid
                off = h * h * h * du / 12.0        # (√3/12)h²·(ū₂ − ū₁)
                d11, d22 = -kap2 / s, c22          # dA/dū (köşegen)
                o11 = h * a11
                o22 = h * a22
                o12 = h * b12 + off * (d11 - d22) * b12
                o21 = h * b21 + off * (d22 - d11) * b21
                t = 0.5 * (o11 + o22)
                e = 0.5 * (o11 - o22)
                q = cmath.sqrt(e * e + o12 * o21)
                ch = cmath.cosh(q)
                sh = cmath.sinh(q) / q if abs(q) > 1e-8 else 1.0 + q * q / 6.0
                ex = cmath.exp(t)
                p, u = (ex * ((ch + sh * e) * p + sh * o12 * u),
                        ex * (sh * o21 * p + (ch - sh * e) * u))
        return u - factor * self._alpha(-1j * s) / g * p

    def first_order_growth(self, n, tau_s):
        """Kapalı oda özdeğeri çevresinde doğrusal büyüme hızı [1/s].

        SP-194 Denk. 4.2.2-23/29'un dayandığı açılım: hızlı, ama frekans
        kayması ve nozul geçirgenliği O(ū_e) değilse kaba kalır.
        """
        g, s = self.gamma, 1j * self.omega0
        tau = _positive('tau_s', tau_s) * self.sound / self.radius
        kap = self.j * math.pi / self.ell
        k2 = self.k ** 2
        x, w, u, du, jump = self._quad
        x, w = x * self.ell, w * self.ell
        u, du = u * self.mach, du * self.mach / self.ell
        delta = jump * self.mach
        p0, sin = np.cos(kap * x), np.sin(kap * x)
        u0, dp0 = kap * sin / (g * s), -kap * sin
        du0 = kap * kap * p0 / (g * s)
        v0, dv0 = -p0 / (g * s), -dp0 / (g * s)
        cons = -s * (g - 1.0) * u * u0 - du * p0 - u * dp0
        # eksenel momentum: −s·ū p₀/γ − [2ū'u₀ + ū u₀' + ū ∇·V₀],
        # ∇·V₀ = −s p₀/γ ⇒ ilk ve son terim götürür
        f_x = -(2.0 * du * u0 + u * du0)
        f_t = -(du * v0 + u * dv0)
        gain = du * p0 * self.inj
        base = (np.sum(w * (p0 * cons - g * u0 * f_x - g * k2 * v0 * f_t))
                + delta * (-1.0 + k2 / (g * s * s)))
        drive = np.sum(w * p0 * gain) + delta * self.inj
        resp = n * (1.0 - cmath.exp(-s * tau))
        s1 = (g * (base + resp * drive) - self._alpha(self.omega0)) / self.ell
        if self.j == 0:
            s1 *= 0.5
        return float(s1.real * self.sound / self.radius)

    def _axial_gap(self):
        """Kapalı odada en yakın komşu eksenel kipe ω̂ uzaklığı."""
        step = math.pi / self.ell
        up = math.hypot(self.k, (self.j + 1) * step) - self.omega0
        if self.j == 0:
            return up
        return min(up, self.omega0 - math.hypot(self.k, (self.j - 1) * step))

    def _secant(self, func, start):
        """func(s) = 0, ``start`` yakınında; (kök, yakınsadı mı)."""
        s0, s1 = start, start * (1.0 + 1e-5) + 1e-5 * self.omega0
        f0, f1 = func(s0), func(s1)
        limit = 0.05 * self.omega0
        for _ in range(50):
            if f1 == f0:
                return s1, abs(f1) < 1e-13
            step = -f1 * (s1 - s0) / (f1 - f0)
            if abs(step) > limit:
                step *= limit / abs(step)
            s0, f0 = s1, f1
            s1 = s1 + step
            f1 = func(s1)
            if abs(step) < 1e-11 * self.omega0:
                return s1, True
        return s1, False

    def _loaded_root(self):
        """Yanma tepkisi olmadan (n = 0) nozul ve akış yüklü kipin kökü.

        Kapalı oda özdeğerinden başlanır, ortalama akış ve geçirgenlik
        20 adımda 0'dan gerçek değerine çıkarılırken kök izlenir: komşu kipe
        atlanmaz. Yakınsamazsa None.
        """
        if self._loaded is None:
            root, ok = 1j * self.omega0, True
            # factor = 0'da saf enine kipte dF/ds = 0 değildir (κ² ~ δω)
            for i in range(1, 21):
                root, ok = self._secant(
                    lambda s, f=i / 20.0: self._residual(s, 0.0, f), root)
                if not ok:
                    break
            self._loaded = (root if ok else False,)
        return self._loaded[0] or None

    def growth(self, n, tau_s):
        """Karmaşık kökten büyüme hızı [1/s] ve frekans [Hz].

        Yüklü kipten (n = 0) başlanır, n uyarlamalı adımla artırılarak kök
        izlenir (adım başına kayma, komşu kipe uzaklığın küçük bir kesri);
        yakınsamazsa ya da kök kipin frekans aralığından çıkarsa
        ``status='not_converged'``, sayılar None.
        """
        tau = _positive('tau_s', tau_s) * self.sound / self.radius
        n = float(n)
        if not (math.isfinite(n) and n >= 0.0):
            raise ValueError('n must be finite and >= 0.')
        root = self._loaded_root()
        ok = root is not None
        if ok:
            limit = _TRACK_FRACTION * self._axial_gap()
            part, step = 0.0, min(0.25, n) or 0.25
            while ok and part < n:
                step = min(step, n - part)
                trial = part + step

                def func(s, value=trial):
                    return self._residual(
                        s, value * (1.0 - cmath.exp(-s * tau)))
                new, good = self._secant(func, root)
                if good and abs(new - root) <= limit:
                    root, part = new, trial
                    step *= 1.5
                else:                       # kök sıçradı ya da kaçtı: geri al
                    step *= 0.5
                    ok = step > 1e-4
        lo, hi = self._track_window()
        if not ok or not lo < root.imag / self.omega0 < hi:
            return {'status': 'not_converged', 'growth_rate_1_s': None,
                    'frequency_hz': None,
                    'basis': 'The root of this acoustic mode could not be '
                             'followed inside its frequency window; no '
                             'number is published.'}
        scale = self.sound / self.radius
        return {'status': 'ok', 'growth_rate_1_s': float(root.real * scale),
                'frequency_hz': float(root.imag * scale / (2.0 * math.pi)),
                'basis': 'Root of the first-order sensitive-time-lag '
                         'characteristic equation (NASA SP-194 sec. 4.2.2, '
                         'nozzle condition applied to p0+p1).'}

    def _neutral_response(self, omega, guess):
        """Gerçel ω'da F(iω, P) = 0'ı sağlayan P (karmaşık) ya da None."""
        s = 1j * omega
        p0, p1 = guess, guess + 1e-3
        f0, f1 = self._residual(s, p0), self._residual(s, p1)
        for _ in range(40):
            if f1 == f0:
                break
            step = -f1 * (p1 - p0) / (f1 - f0)
            if abs(step) > 1.0:
                step /= abs(step)
            p0, f0 = p1, f1
            p1 = p1 + step
            if abs(step) < 1e-10 * (1.0 + abs(p1)):
                return p1
            f1 = self._residual(s, p1)
        return None

    def _neutral_window(self):
        """Nötr eğrinin arandığı ω̂ aralığı: yüklü kip ± min(%10, yarım ara).

        ±%10: SP-194 s. 279. Yarım ara: komşu eksenel kipe geçilmesin.
        """
        root = self._loaded_root()
        if root is None:
            return None
        centre, step = root.imag, math.pi / self.ell
        near = math.hypot(self.k, abs(self.j - 1) * step)
        half = min(0.10 * centre, 0.5 * abs(self.omega0 - near))
        lo, hi = self._scan_window()
        return (max(centre - half, lo * self.omega0),
                min(centre + half, hi * self.omega0), centre)

    def neutral_curve(self, points=81):
        """Nötr eğri n(f), τ(f) (SP-194 §6.3.2: frekans bağımsız değişken).

        Gerçel ω'da P = n(1 − e^{−iωτ}) çözülür: n = |P|²/(2 P_R),
        tan(ωτ/2) = P_R/P_I. P_R ≤ 0 olan frekanslar (hiçbir n sürmez) atılır.
        """
        window = self._neutral_window()
        empty = {k: np.array([]) for k in ('n', 'tau_s', 'frequency_hz')}
        if window is None:
            return empty
        lo, hi, centre = window
        grid = np.linspace(lo, hi, points)
        start = int(np.argmin(np.abs(grid - centre)))
        found = {}
        for order in (range(start, points), range(start - 1, -1, -1)):
            guess = found.get(start, 1.0 + 0j)
            for i in order:
                p = self._neutral_response(grid[i], guess)
                if p is None:
                    break
                found[i] = guess = p
        rows = [(abs(p) ** 2 / (2.0 * p.real),
                 2.0 * math.atan2(p.real, p.imag) / grid[i]
                 * self.radius / self.sound,
                 grid[i] * self.sound / (2.0 * math.pi * self.radius))
                for i, p in sorted(found.items()) if p.real > 0.0]
        if not rows:
            return empty
        n, tau, freq = (np.array(v) for v in zip(*rows))
        return {'n': n, 'tau_s': tau, 'frequency_hz': freq}

    @property
    def loaded_frequency_hz(self):
        """Nozul ve akış yüklü kipin frekansı (n = 0) ya da None."""
        root = self._loaded_root()
        return (None if root is None else
                root.imag * self.sound / (2.0 * math.pi * self.radius))

    def minimum_interaction_index(self, curve=None):
        """Nötr eğrinin en alt noktası (n_M, τ_M, f), parabolle inceltilmiş.

        ``curve``: daha önce çözülmüş ``neutral_curve()``; verilmezse çözülür.
        """
        c = self.neutral_curve() if curve is None else curve
        if len(c['n']) == 0:
            return {'n_min': None, 'tau_s': None, 'frequency_hz': None,
                    'at_scan_edge': None}
        i = int(np.argmin(c['n']))
        edge = i in (0, len(c['n']) - 1)
        out = {k: float(c[k][i]) for k in ('n', 'tau_s', 'frequency_hz')}
        if not edge:
            f, n = c['frequency_hz'][i - 1:i + 2], c['n'][i - 1:i + 2]
            fit = np.polyfit(f - f[1], n, 2)
            shift = -fit[1] / (2.0 * fit[0]) if fit[0] > 0 else 0.0
            out['n'] = float(np.polyval(fit, shift))
            out['frequency_hz'] = float(f[1] + shift)
            out['tau_s'] = float(np.interp(out['frequency_hz'], f,
                                           c['tau_s'][i - 1:i + 2]))
        return {'n_min': out['n'], 'tau_s': out['tau_s'],
                'frequency_hz': out['frequency_hz'], 'at_scan_edge': edge}


# ---------------------------------------------------------------------------
# n ve τ bağıntıları (SP-194 §6.3.3, Reardon'un derlemesi, Kaynak 650)
# Şekil okumaları: PDF sayfaları 305-307, 170 dpi görüntüden elle (±5 %).
# ---------------------------------------------------------------------------
_FIG_633C_NONIMPINGING = (           # d [in], τ·M^{1/3}·β_p [ms]
    (0.0265, 0.0344, 0.0436, 0.0578, 0.100, 0.163, 0.228),
    (0.200, 0.111, 0.0781, 0.0664, 0.0645, 0.0715, 0.0764))
_FIG_633D_N = (                      # d [in], n
    (0.0269, 0.0349, 0.0498, 0.076, 0.100, 0.185, 0.300),
    (2.05, 1.43, 0.977, 0.737, 0.673, 0.600, 0.573))
_FIG_633E_UNLIKE = (                 # d [in], τ·(M·p_c)^{1/3} [ms·psi^{1/3}]
    (0.0144, 0.020, 0.0277, 0.036, 0.050, 0.0692, 0.100, 0.162, 0.331, 1.0),
    (0.163, 0.271, 0.396, 0.504, 0.663, 0.822, 1.013, 1.315, 1.74, 2.66))
_FIG_633E_LIKE = ((0.0437, 0.0608, 0.0844, 0.111),
                  (0.796, 1.047, 1.30, 1.53))
_FIG_633F_N = ((0.025, 0.100, 0.280, 1.0), (0.668, 0.655, 0.61, 0.50))

_FAMILIES = ('coaxial_nonhypergolic', 'impinging_nonhypergolic',
             'nonimpinging_nonhypergolic', 'unlike_hypergolic',
             'like_on_like_hypergolic')


def _loglog(table, d_in):
    x, y = table
    return math.exp(float(np.interp(math.log(d_in), np.log(x), np.log(y))))


def time_lag_correlation(family, entrance_mach, chamber_pressure_pa,
                         orifice_diameter_m=None, critical_pressure_pa=None):
    """n ve τ'nun yayımlanmış bağıntısı; veri bandı dışında sayı YOK.

    Args:
        family: bkz. ``_FAMILIES``. 'nonimpinging' SP-194'te duş başlığı ve
            benzer-benzere çarpışan delikleri kapsar.
        orifice_diameter_m: denetleyen iticinin delik çapı (hipergolikte
            ortalama delik çapı); eşeksenelde kullanılmaz.
        critical_pressure_pa: denetleyen (az uçucu) iticinin kritik basıncı;
            hipergolikte kullanılmaz.
    """
    if family not in _FAMILIES:
        raise ValueError(f'unknown family {family!r}; one of {_FAMILIES}.')
    mach = _positive('entrance_mach', entrance_mach, upper=1.0)
    pc = _positive('chamber_pressure_pa', chamber_pressure_pa)
    psi = pc / PA_PER_PSI
    problems = []
    if not 100.0 <= psi <= 2500.0:
        problems.append(f'chamber pressure {psi:.0f} psia outside the '
                        '100-2500 psia data range')
    if not 0.01 <= mach <= 0.44:
        problems.append(f'entrance Mach {mach:.3f} outside 0.01-0.44')
    beta_p = None
    if 'hypergolic' in family and 'nonhypergolic' not in family:
        pass
    elif critical_pressure_pa is None:
        problems.append('critical pressure of the controlling propellant is '
                        'required')
    else:
        beta_p = min(1.0, pc / _positive('critical_pressure_pa',
                                         critical_pressure_pa)) ** (1.0 / 3.0)
    d_in = None
    if family != 'coaxial_nonhypergolic':
        if orifice_diameter_m is None:
            problems.append('orifice diameter is required')
        else:
            d_in = _positive('orifice_diameter_m', orifice_diameter_m) / _INCH_M
            span = {'impinging_nonhypergolic': (0.0269, 0.300),
                    'nonimpinging_nonhypergolic': (0.0269, 0.228),
                    'unlike_hypergolic': (0.0144, 1.0),
                    'like_on_like_hypergolic': (0.0437, 0.111)}[family]
            if not span[0] <= d_in <= span[1]:
                problems.append(
                    f'orifice diameter {d_in:.4f} in outside the data range '
                    f'{span[0]:g}-{span[1]:g} in')
    base = {'family': family, 'source':
            'NASA SP-194 (1972) sec. 6.3.3, eqs. 6.3.3-1..4 and Figs. '
            '6.3.3a-f, pp. 281-284 (Reardon correlation)'}
    if problems:
        return {**base, 'status': 'not_evaluated', 'n': None, 'tau_s': None,
                'basis': 'Outside the published data range: '
                         + '; '.join(problems) + '. No extrapolation.'}
    note = ''
    if family == 'coaxial_nonhypergolic':
        # β_VR = 0,9: çarpışmasız eşeksenel (Şek. 6.3.3a)
        tau_ms = 0.076 * 0.9 / (mach ** (1.0 / 7.0) * beta_p)
        n = 0.5
        note = 'Non-impinging coaxial element (beta_VR = 0.9). '
    elif family == 'impinging_nonhypergolic':
        tau_ms = 0.165 * math.sqrt(d_in) / (mach ** (1.0 / 3.0) * beta_p)
        n = _loglog(_FIG_633D_N, d_in)
        note = ('Large recirculation eddies can halve the time lag (SP-194 '
                'p. 283). ')
    elif family == 'nonimpinging_nonhypergolic':
        tau_ms = (_loglog(_FIG_633C_NONIMPINGING, d_in)
                  / (mach ** (1.0 / 3.0) * beta_p))
        n = _loglog(_FIG_633D_N, d_in)
    else:
        table = (_FIG_633E_LIKE if family == 'like_on_like_hypergolic'
                 else _FIG_633E_UNLIKE)
        tau_ms = _loglog(table, d_in) / (mach * psi) ** (1.0 / 3.0)
        n = _loglog(_FIG_633F_N, d_in)
        note = ('Curve read from Fig. 6.3.3e. The constant "about 10" quoted '
                'in the text for eq. 6.3.3-4 does not reproduce that figure '
                'and is not used. ')
    return {**base, 'status': 'ok', 'n': n, 'tau_s': tau_ms * 1e-3,
            'relative_spread_typical': SPREAD_TYPICAL,
            'relative_spread_wide': SPREAD_WIDE,
            'basis': note + 'Scatter +/-25% typical, +/-50% extreme '
                            '(SP-194 p. 280).'}


ASSESS_DRIVEN = 'driving_exceeds_losses_over_band'
ASSESS_MIXED = 'band_straddles_neutral'
ASSESS_DAMPED = 'losses_exceed_driving_over_band'


def growth_band(mode, n, tau_s, relative_spread=SPREAD_WIDE,
                extra_damping_1_s=0.0, tau_points=13):
    """n ve τ saçılım kutusunda büyüme hızı aralığı (ön değerlendirme).

    ``extra_damping_1_s``: sönüm aygıtlarının katkısı (negatif = sönüm).
    ``driven_share``: kutudaki noktaların büyüyen kesri. Kipleri sıralamak
    içindir; OLASILIK DEĞİLDİR (n ve τ'nun dağılımı bilinmiyor).
    """
    spread = _positive('relative_spread', relative_spread, upper=1.0)
    if extra_damping_1_s > 0:
        raise ValueError('extra_damping_1_s must be <= 0 (a loss).')
    box = [(nn, tt) for nn in (n * (1 - spread), n, n * (1 + spread))
           for tt in np.linspace(tau_s * (1 - spread), tau_s * (1 + spread),
                                 tau_points)]
    if hasattr(mode, 'solve'):            # sonlu Mach çözümü: hepsi birlikte
        value, _, ok = mode.solve(*zip(*box, (n, tau_s)))
        rows = box
        good = [float(v) for v, k in zip(value[:-1], ok[:-1]) if k]
        nominal = {'status': 'ok' if ok[-1] else 'not_converged',
                   'growth_rate_1_s': float(value[-1]),
                   'basis': 'Finite-Mach linearised Euler root '
                            '(hrma.stability.linear_euler).'}
    else:
        rows = [mode.growth(nn, tt) for nn, tt in box]
        good = [r['growth_rate_1_s'] for r in rows if r['status'] == 'ok']
        nominal = mode.growth(n, tau_s)
    if len(good) < len(rows) or nominal['status'] != 'ok':
        return {'status': 'not_converged', 'growth_rate_min_1_s': None,
                'growth_rate_max_1_s': None, 'growth_rate_nominal_1_s': None,
                'assessment': None,
                'basis': f'{len(rows) - len(good)} of {len(rows)} points of '
                         'the n-tau box did not converge.'}
    lo, hi = min(good) + extra_damping_1_s, max(good) + extra_damping_1_s
    label = (ASSESS_DRIVEN if lo > 0 else
             ASSESS_DAMPED if hi < 0 else ASSESS_MIXED)
    return {'status': 'ok', 'growth_rate_min_1_s': lo,
            'growth_rate_max_1_s': hi,
            'driven_share': sum(v + extra_damping_1_s > 0.0
                                for v in good) / len(good),
            'growth_rate_nominal_1_s':
                nominal['growth_rate_1_s'] + extra_damping_1_s,
            'relative_spread': spread, 'assessment': label,
            'assessment_basis': (
                'Preliminary assessment only: linear, pressure-sensitive '
                'combustion with correlated n and tau. It is NOT a stability '
                'verdict; stability is demonstrated by hot-fire bomb tests.'),
            'basis': nominal['basis'],
            'not_modelled': dict(N_TAU_NOT_MODELLED)}


def stability_map(mode, n_values, tau_values_s):
    """n × τ ızgarasında büyüme hızı [1/s]; yakınsamayan hücre NaN."""
    out = np.full((len(n_values), len(tau_values_s)), np.nan)
    for i, n in enumerate(n_values):
        for k, tau in enumerate(tau_values_s):
            r = mode.growth(n, tau)
            if r['status'] == 'ok':
                out[i, k] = r['growth_rate_1_s']
    return out


# ---------------------------------------------------------------------------
# Oda düzeyinde toplama
# ---------------------------------------------------------------------------
#: Değerlendirilen kipler: (etiket, m, radyal n, eksenel j).
_MODE_SET = (('1L', 0, 0, 1), ('2L', 0, 0, 2), ('3L', 0, 0, 3),
             ('1T', 1, 0, 0), ('1T1L', 1, 0, 1), ('2T', 2, 0, 0),
             ('3T', 3, 0, 0), ('1R', 0, 1, 0))


def _union(values):
    good = [v for v in values if v is not None]
    return (min(good), max(good)) if good else (None, None)


def assess_high_frequency(cylinder_radius_m, cylinder_length_m, nozzle,
                          sound_speed_m_s, gamma, correlation=None,
                          profiles=None, contour=None,
                          relative_spread=SPREAD_WIDE,
                          extra_damping_1_s=None, theory='first_order',
                          droplet_drag=None, keep_curves=False,
                          progress=None):
    """Yüksek frekans ön değerlendirmesi: kip tablosu + büyüme bandı.

    Args:
        cylinder_radius_m, cylinder_length_m: (eşdeğer) silindirik gaz boşluğu.
        nozzle: ``ConvergentNozzle`` ya da ``SampledNozzle``.
        correlation: ``time_lag_correlation`` çıktısı; None ya da
            ``status != 'ok'`` ise büyüme bandı BOŞ döner (uydurma n, τ yok).
        profiles: yanma dağılımları listesi. None ise iki uç birden: bütün
            yanma enjektörde ve bütün boya yayılmış; bant ikisini kapsar.
        contour: (x_m, r_m) gerçek hat; verilirse kip frekansları ayrıca
            ``chamber_acoustics_fem`` ile (boğaz rijit) yayımlanır.
        extra_damping_1_s: {kip etiketi: α ≤ 0} sönüm aygıtı katkısı.
        theory: 'first_order' (bu modül) ya da 'finite_mach'
            (``linear_euler``: entropi + girdap dalgası, tam nozul koşulu).
        droplet_drag: işlev(yanma dağılımı) → ``DropletDrag`` listesi (damla
            boyu aralığının uçları); boş liste = damla yok. Bant bütün
            uçların birleşimidir; ``droplet_damping_*`` anma n ve τ'da
            damlanın büyüme hızına katkısıdır.
        keep_curves: True ise satıra çözülen nötr eğriler (``neutral_curves``:
            n, tau_s, frequency_hz; her uç durum için bir tane) eklenir.
        progress: işlev(biten durum sayısı, kip etiketi); gerçek sayaç.

    'first_order'da enine kiplerin nozul geçirgenliği iki uçtan taranır: 0 ve
    sayısal (dönmesiz) α. 'finite_mach'ta bu belirsizlik yoktur; onun yerine
    odada doğan entropi/girdap dalgasının nozula vardığı ve hiç varmadığı
    ('coherent', 'dispersed') iki uç taranır.
    """
    if theory not in ('first_order', 'finite_mach'):
        raise ValueError("theory must be 'first_order' or 'finite_mach'.")
    finite = theory == 'finite_mach'
    from hrma.analysis.acoustic_modes import (longitudinal_frequency,
                                              transverse_frequency,
                                              transverse_root)
    from hrma.stability.nozzle_admittance import (
        admittance_of_chamber_frequency)
    if profiles is None:
        profiles = [CombustionProfile.concentrated(),
                    CombustionProfile.linear(1.0)]
    have_n_tau = bool(correlation) and correlation.get('status') == 'ok'
    extra = extra_damping_1_s or {}
    warnings = []
    if nozzle.entrance_mach > 0.3:
        warnings.append({'code': 'high_entrance_mach', 'severity': 'warning',
                         'params': {'entrance_mach': nozzle.entrance_mach},
                         'fallback': 'The theory is first order in the '
                                     'entrance Mach number; above about 0.3 '
                                     'it is qualitative.'})
    fem = {}
    if contour is not None:
        from hrma.stability.chamber_acoustics_fem import solve_chamber_modes
        for m in range(4):
            # m = 0'da boyuna kipler ilk radyal kipi (1R) geride bırakır
            sol = solve_chamber_modes(contour, sound_speed_m_s, m,
                                      24 if m == 0 else 8)
            for row in sol['modes']:
                fem.setdefault((m, row['radial_nodes'], row['axial_nodes']),
                               row['frequency_hz'])
    rows, solved = [], 0
    for label, m, nr, j in _MODE_SET:
        s = 0.0 if m == 0 and nr == 0 else transverse_root(m, nr)
        f_t = (transverse_frequency(sound_speed_m_s, 2 * cylinder_radius_m, s)
               if s else 0.0)
        f_l = (longitudinal_frequency(sound_speed_m_s, cylinder_length_m, j)
               if j else 0.0)
        # iki yanma dağılımı aynı ω düğümlerini ister: nozul bir kez çözülür
        alpha_fn = functools.lru_cache(maxsize=None)(
            admittance_of_chamber_frequency(nozzle, s))
        alphas = [alpha_fn] if j and not s else [alpha_fn, 0.0]
        if finite:
            from hrma.stability.linear_euler import (LinearEulerMode,
                                                     entrance_condition)
            condition = entrance_condition(nozzle, s)
            alphas = ['coherent', 'dispersed']
        row = {'label': label, 'azimuthal_m': m, 'radial_nodes': nr,
               'axial_j': j,
               'cylinder_frequency_hz': math.hypot(f_t, f_l),
               'contour_frequency_hz': fem.get((m, nr, j))}
        row['expansion_parameter'] = (
            nozzle.entrance_mach ** 2 * 2.0 * math.pi
            * row['cylinder_frequency_hz'] * cylinder_length_m
            / sound_speed_m_s)
        if contour is not None and row['contour_frequency_hz'] is None:
            row['contour_frequency_status'] = (
                'No mode of the contour has this node pattern among the '
                'lowest modes of its azimuthal family (the real cavity does '
                'not behave like a cylinder for this mode).')
            near = [(abs(v - row['cylinder_frequency_hz']), key, v)
                    for key, v in fem.items() if key[:2] == (m, nr)]
            if near:
                _, key, value = min(near)
                row['contour_nearest_mode'] = {
                    'azimuthal_m': key[0], 'radial_nodes': key[1],
                    'axial_nodes': key[2], 'frequency_hz': value}
        n_min, tau_min, freq, loss, bands = [], [], [], [], []
        curves = []
        drag_range = []
        kappa = j * math.pi / cylinder_length_m
        axial = kappa ** 2 / (kappa ** 2 + (s / cylinder_radius_m) ** 2)
        for prof in profiles:
            drags = list(droplet_drag(prof)) if droplet_drag else []
            # birinci mertebede sönüm pertürbasyonla eklenir; sonlu Mach'ta
            # sürükleme öz değer denkleminin içindedir (gerçek yükte ikisi
            # %5–65 ayrılır, kanıt: olcut_kosumu.txt S-2)
            damping = ([d.growth_1_s(row['cylinder_frequency_hz'], axial, j)
                        for d in drags] or [0.0]) if not finite else [0.0]
            for al, drag in [(v, d) for v in alphas
                             for d in ((drags or [None]) if finite
                                       else [None])]:
                if finite:
                    def build(with_drag):
                        return LinearEulerMode(
                            cylinder_radius_m, cylinder_length_m,
                            sound_speed_m_s, gamma, nozzle.entrance_mach,
                            prof, boundary=condition, alpha=alpha_fn,
                            axial_j=j, s_transverse=s, convected_waves=al,
                            drag=with_drag)
                    mode = build(drag)
                else:
                    mode = NTauMode(cylinder_radius_m, cylinder_length_m,
                                    sound_speed_m_s, gamma,
                                    nozzle.entrance_mach, al, prof,
                                    axial_j=j, s_transverse=s)
                curve = mode.neutral_curve()
                low = mode.minimum_interaction_index(curve)
                if keep_curves:
                    curves.append({'profile': profiles.index(prof),
                                   'waves': al if finite else None,
                                   'at_scan_edge': low['at_scan_edge'],
                                   **{q: v.tolist() for q, v in
                                      curve.items()}})
                n_min.append(low['n_min'])
                tau_min.append(low['tau_s'])
                freq.append(mode.loaded_frequency_hz)
                loss.append(mode.growth(0.0, 1e-3)['growth_rate_1_s'])
                if not finite:
                    drag_range += damping
                if have_n_tau:
                    band = growth_band(
                        mode, correlation['n'], correlation['tau_s'],
                        relative_spread, extra.get(label, 0.0))
                    if band['status'] == 'ok':
                        # sönüm aralığı: alt uca en çok, üst uca en az
                        band['nominal_range'] = [
                            band['growth_rate_nominal_1_s'] + v
                            for v in (min(damping), max(damping))]
                        band['growth_rate_min_1_s'] += min(damping)
                        band['growth_rate_max_1_s'] += max(damping)
                        if finite and drag is not None:
                            bare = build(None).growth(
                                correlation['n'], correlation['tau_s'])
                            if bare['status'] == 'ok':
                                drag_range.append(
                                    band['growth_rate_nominal_1_s']
                                    - extra.get(label, 0.0)
                                    - bare['growth_rate_1_s'])
                    bands.append(band)
                if al == alphas[0] and prof is profiles[0]:
                    value = alpha_fn(mode.omega0)
                    row['nozzle_alpha_real'] = value.real
                    row['nozzle_alpha_imag'] = value.imag
                solved += 1
                if progress is not None:
                    progress(solved, label)
        row['neutral_n_min'], row['neutral_n_max'] = _union(n_min)
        row['neutral_tau_min_s'], row['neutral_tau_max_s'] = _union(tau_min)
        row['loaded_frequency_min_hz'], row['loaded_frequency_max_hz'] = (
            _union(freq))
        row['growth_without_response_min_1_s'], \
            row['growth_without_response_max_1_s'] = _union(loss)
        if not have_n_tau:
            row.update({
                'status': 'not_evaluated', 'growth_rate_min_1_s': None,
                'growth_rate_max_1_s': None,
                'growth_rate_nominal_min_1_s': None,
                'growth_rate_nominal_max_1_s': None, 'assessment': None,
                'status_basis': (
                    (correlation or {}).get('basis') or
                    'No published interaction index and time lag exist for '
                    'this combustion type; the growth rate is left empty.')})
        elif any(b['status'] != 'ok' for b in bands):
            row.update({'status': 'not_converged',
                        'growth_rate_min_1_s': None,
                        'growth_rate_max_1_s': None,
                        'growth_rate_nominal_min_1_s': None,
                        'growth_rate_nominal_max_1_s': None,
                        'assessment': None,
                        'status_basis': '; '.join(
                            b['basis'] for b in bands
                            if b['status'] != 'ok')})
        else:
            lo = min(b['growth_rate_min_1_s'] for b in bands)
            hi = max(b['growth_rate_max_1_s'] for b in bands)
            mid = [v for b in bands for v in b['nominal_range']]
            row.update({
                'status': 'ok', 'growth_rate_min_1_s': lo,
                'growth_rate_max_1_s': hi,
                'growth_rate_nominal_min_1_s': min(mid),
                'growth_rate_nominal_max_1_s': max(mid),
                # Pertürbasyonla eklenen sönüm kutu payında yoktur: alan boş
                'driven_share': (None if droplet_drag and not finite else
                                 sum(b['driven_share'] for b in bands)
                                 / len(bands)),
                'time_lag_over_period': (correlation['tau_s']
                                         * row['cylinder_frequency_hz']),
                'assessment': (ASSESS_DRIVEN if lo > 0 else
                               ASSESS_DAMPED if hi < 0 else ASSESS_MIXED),
                'device_damping_1_s': extra.get(label)})
        row['droplet_damping_min_1_s'], row['droplet_damping_max_1_s'] = (
            (None, None) if droplet_drag is None else _union(drag_range))
        if keep_curves:
            row['neutral_curves'] = curves
            # en düşük n taramanın ucundaysa gerçek en düşük değer daha
            # aşağıda olabilir (pencere: yüklü kip ± %10 ya da yarım kip arası)
            row['neutral_at_scan_edge'] = any(c['at_scan_edge']
                                              for c in curves)
        rows.append(row)
    # Sonlu Mach çözümünde atılan ikinci mertebe terim yoktur
    coarse = [r['label'] for r in rows if not finite
              and r['expansion_parameter'] > _EXPANSION_LIMIT]
    if coarse:
        warnings.append({
            'code': 'mean_flow_expansion_coarse', 'severity': 'warning',
            'params': {'modes': coarse, 'limit': _EXPANSION_LIMIT},
            'fallback': 'Neglected second-order mean flow terms (M^2 w L/a) '
                        'are not small for these modes; the growth band is '
                        'indicative only.'})
    missing = dict(N_TAU_NOT_MODELLED)
    if droplet_drag is not None:
        from hrma.stability.droplet_drag import DROPLET_DRAG_NOT_MODELLED
        missing.pop('droplet_drag')
        missing.update(DROPLET_DRAG_NOT_MODELLED)
    return {
        'status': 'ok' if have_n_tau else 'not_evaluated', 'theory': theory,
        'basis': (
            'Preliminary assessment of acoustic modes: sensitive time lag '
            'theory (NASA SP-194 sec. 4.2 and 6.3), numerical nozzle '
            'admittance, correlated n and tau with their published scatter, '
            'two limiting combustion distributions. The band is the union of '
            'all cases; it is NOT a stability verdict.'),
        'modes': rows, 'correlation': correlation,
        'entrance_mach': nozzle.entrance_mach,
        'sound_speed_m_s': float(sound_speed_m_s),
        'warnings': warnings, 'not_modelled': missing,
        'source': 'hrma.stability.n_tau'}
