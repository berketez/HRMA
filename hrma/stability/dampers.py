# hrma/stability/dampers.py — akustik oyuk, delikli astar, bölme
"""Sönüm aygıtları: empedans, sönüm katkısı, boyutlandırma.

Kaynaklar
    SP-194  Harrje & Reardon (ed.), NASA SP-194 (1972), §8.3 (s. 399-423)
    SP-8113 NASA SP-8113 (1974), §2.1.2 (bölme), §2.2.4 ve Ek A (soğurucu)

Empedans Z = p'/u' [Pa·s/m], u' delik içi hız, dışa (oyuğa) pozitif.
    direnç   R = √(8μρω)(1 + l/d) + Γ·ρ·(û + 3,5·U)      SP-194 8.3.1-3,
             Γ = 0,37/C_f²                                SP-8113 A-8…A-10
    atalet   ω·ρ·l_eff ,  l_eff = l + 0,85 d(1 − 0,7√σ)   SP-194 8.3.2-1
             yüksek genlik/akış: l + 0,375·δ              SP-194 8.3.2-2
    oyuk     −ρ_c a_c (A_o/A_c)·cot(ωL_c/a_c)             SP-8113 A-6
             (kısa oyukta −ρ_c a_c² A_o/(ωV): Helmholtz)

Delik içi hız genliği û = p̂/|Z| direnci belirlediğinden Z yinelemeyle bulunur;
bu yüzden SÖNÜM GENLİĞE BAĞLIDIR ve ``pressure_amplitude_pa`` zorunlu girdidir.

Büyüme hızına katkı (yüzey pertürbasyonu, y = ρa/Z oda gazıyla):

    α = −½·a·Re(y)·∫p² dS_delik / ∫p² dV      [1/s], negatif = sönüm

Tam boy, düzgün astarda karmaşık Bessel özdeğeri de çözülür (SP-8113 s. 60):

    k_r R·J_m'(k_r R) = −i(ωR/a)·y·J_m(k_r R) ,  ω² = a²(k_r² + (jπ/L)²)

Bölme (baffle) için hesaplanabilir, kabul görmüş bir sönüm bağıntısı yoktur
(SP-194 s. 279: çözümlemesi yapılmamıştır); yalnız yerleşim ölçütleri verilir,
sönüm alanı None'dır.

SP-194'te basılı hata: 8.3.1-22'de Y_R = Z_R/(Z_R² − Z_I²) yazar; doğrusu
Z_R/(Z_R² + Z_I²)'dir (1/Z'nin gerçel kısmı). Burada doğrusu kullanılır.
"""

import cmath
import math

from scipy.special import jv, jvp

from hrma.stability.chamber import _positive

__all__ = [
    'effective_aperture_length', 'helmholtz_frequency_hz',
    'quarter_wave_frequency_hz', 'Resonator', 'absorption_coefficient',
    'aperture_growth_1_s', 'liner_eigenvalue_growth', 'size_quarter_wave',
    'size_helmholtz_cavity', 'required_open_area', 'baffle_layout',
    'DAMPERS_NOT_MODELLED', 'RESISTANCE_COEFFICIENT',
]

#: Γ = 0,37/C_f² (Garrison ölçümleri; SP-194 8.3.1-10, SP-8113 A-9).
RESISTANCE_COEFFICIENT = 0.37
#: Oyuk içinden sürekli akışın dirence ağırlığı (SP-8113 A-10).
THROUGH_FLOW_WEIGHT = 3.5
#: Çeyrek dalga oyuğunda ölçülmüş Γ aralığı (SP-8113 Ek A, s. 94).
QUARTER_WAVE_GAMMA_RANGE = (0.3, 0.6)

DAMPERS_NOT_MODELLED = {
    'cavity_temperature': (
        'The gas temperature inside the cavity is an INPUT. It controls the '
        'tuning (f ~ sqrt(T)) and is not predicted here.'),
    'grazing_flow': (
        'The effect of chamber cross flow on resistance (SP-8113 eq. A-11) '
        'is not applied; negative-resistance regions off resonance reported '
        'in SP-194 p. 405 are NOT predicted.'),
    'mode_shift': (
        'The perturbation formula keeps the undamped mode shape; strong '
        'absorbers split and shift the mode (SP-8113 Figs. 27-28). Use '
        'liner_eigenvalue_growth for full-length liners.'),
    'baffle_damping': (
        'Baffle damping is NOT quantified: no accepted analytical method '
        'exists in NASA SP-194 (p. 279).'),
}


def effective_aperture_length(length_m, diameter_m, open_area_ratio=0.0,
                              high_amplitude=False):
    """Deliğin atalet boyu l_eff [m] (SP-194 Denk. 8.3.2-1 / 8.3.2-2)."""
    l_o = float(length_m)
    if not (math.isfinite(l_o) and l_o >= 0.0):
        raise ValueError('length_m must be >= 0.')
    d_o = _positive('diameter_m', diameter_m)
    if not 0.0 <= open_area_ratio < 1.0:
        raise ValueError('open_area_ratio must lie in [0, 1).')
    delta = 0.85 * d_o * (1.0 - 0.7 * math.sqrt(open_area_ratio))
    return l_o + (0.375 * delta if high_amplitude else delta)


def helmholtz_frequency_hz(sound_speed_m_s, aperture_area_m2,
                           effective_length_m, cavity_volume_m3):
    """f = (a/2π)·√(A_o/(l_eff V)) (SP-194 Denk. 8.3.1-2)."""
    return (_positive('sound_speed_m_s', sound_speed_m_s) / (2.0 * math.pi)
            * math.sqrt(_positive('aperture_area_m2', aperture_area_m2)
                        / (_positive('effective_length_m', effective_length_m)
                           * _positive('cavity_volume_m3',
                                       cavity_volume_m3))))


def quarter_wave_frequency_hz(sound_speed_m_s, depth_m, end_correction_m=0.0):
    """f = a/(4(L + δ)); tam açık oyuk (A_o = A_c)."""
    return (_positive('sound_speed_m_s', sound_speed_m_s)
            / (4.0 * (_positive('depth_m', depth_m)
                      + float(end_correction_m))))


class Resonator:
    """Tek soğurucu eleman (Helmholtz ya da çeyrek dalga).

    Args:
        aperture_area_m2, cavity_area_m2, cavity_depth_m: delik ve oyuk.
            Çeyrek dalgada iki alan eşittir.
        effective_length_m: deliğin atalet boyu (çeyrek dalgada uç
            düzeltmesi; 0 olabilir).
        aperture_length_to_diameter: l/d (viskoz direnç terimi).
        gas_density_kg_m3, gas_sound_speed_m_s, gas_viscosity_pa_s: OYUK gazı.
        resistance_gamma: Γ. Helmholtz'ta 0,37/C_f²; çeyrek dalgada
            SP-8113'ün ölçülmüş 0,3–0,6 aralığından çağıran seçer.
        through_flow_m_s: delikten sürekli akış (soğutma/temizleme).
    """

    def __init__(self, aperture_area_m2, cavity_area_m2, cavity_depth_m,
                 effective_length_m, gas_density_kg_m3, gas_sound_speed_m_s,
                 resistance_gamma, gas_viscosity_pa_s=0.0,
                 aperture_length_to_diameter=0.0, through_flow_m_s=0.0):
        self.a_o = _positive('aperture_area_m2', aperture_area_m2)
        self.a_c = _positive('cavity_area_m2', cavity_area_m2)
        self.depth = _positive('cavity_depth_m', cavity_depth_m)
        self.l_eff = float(effective_length_m)
        self.rho = _positive('gas_density_kg_m3', gas_density_kg_m3)
        self.sound = _positive('gas_sound_speed_m_s', gas_sound_speed_m_s)
        self.gamma_r = _positive('resistance_gamma', resistance_gamma)
        self.mu = float(gas_viscosity_pa_s)
        self.l_d = float(aperture_length_to_diameter)
        self.u_through = float(through_flow_m_s)
        if min(self.l_eff, self.mu, self.l_d, self.u_through) < 0.0:
            raise ValueError('lengths, viscosity and through flow must be '
                             '>= 0.')

    def reactance(self, frequency_hz):
        """X(ω) [Pa·s/m]."""
        w = 2.0 * math.pi * _positive('frequency_hz', frequency_hz)
        arg = w * self.depth / self.sound
        return (w * self.rho * self.l_eff
                - self.rho * self.sound * (self.a_o / self.a_c)
                / math.tan(arg))

    def resonance_frequency_hz(self):
        """X(ω) = 0'ın ilk kökü [Hz]; kısa oyukta Helmholtz formülüne iner.

        X, ωL_c/a = (0, π) aralığında −∞'dan +∞'a tekdüze artar.
        """
        top = self.sound / (2.0 * self.depth)           # ωL_c/a = π
        lo, hi = 1e-9 * top, (1.0 - 1e-12) * top
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if self.reactance(mid) > 0.0:
                hi = mid
            else:
                lo = mid
        return 0.5 * (lo + hi)

    def impedance(self, frequency_hz, pressure_amplitude_pa):
        """Z = R + iX, delik hızı genliği û yinelemesiyle.

        |Z|·û = p̂ koşulu û'de tekdüze artar; ikiye bölmeyle çözülür.
        """
        w = 2.0 * math.pi * _positive('frequency_hz', frequency_hz)
        amp = _positive('pressure_amplitude_pa', pressure_amplitude_pa)
        x = self.reactance(frequency_hz)
        r_visc = math.sqrt(8.0 * self.mu * self.rho * w) * (1.0 + self.l_d)
        r_flow = (self.gamma_r * self.rho * THROUGH_FLOW_WEIGHT
                  * self.u_through)

        def residual(u):
            r = r_visc + r_flow + self.gamma_r * self.rho * u
            return u * math.hypot(r, x) - amp
        lo, hi = 0.0, math.sqrt(amp / (self.gamma_r * self.rho))
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if residual(mid) > 0.0:
                hi = mid
            else:
                lo = mid
        u = 0.5 * (lo + hi)
        r = r_visc + r_flow + self.gamma_r * self.rho * u
        return {'impedance': complex(r, x), 'resistance_pa_s_m': r,
                'reactance_pa_s_m': x, 'aperture_velocity_m_s': u,
                'aperture_mach': u / self.sound,
                'warnings': ([{
                    'code': 'aperture_velocity_near_sonic',
                    'severity': 'warning',
                    'params': {'aperture_mach': u / self.sound},
                    'fallback': 'Aperture velocity amplitude exceeds Mach '
                                '0.3; the incompressible orifice model is '
                                'outside its range.'}]
                    if u / self.sound > 0.3 else [])}

    def specific_admittance(self, frequency_hz, pressure_amplitude_pa,
                            chamber_impedance_pa_s_m):
        """y = ρa/Z (oda gazının ρa'sıyla), delik alanı başına."""
        z = self.impedance(frequency_hz, pressure_amplitude_pa)['impedance']
        return _positive('chamber_impedance_pa_s_m',
                         chamber_impedance_pa_s_m) / z


def absorption_coefficient(theta, chi=0.0):
    """Dik geliş soğurma katsayısı 4θ/((θ+1)² + χ²) (SP-194 8.3.1-27)."""
    t = _positive('theta', theta)
    return 4.0 * t / ((t + 1.0) ** 2 + float(chi) ** 2)


def _transverse_fraction(m, s):
    """⟨p²⟩_kesit / p²_cidar oranı: 1 − m²/s² (s = 0 ise 1)."""
    return 1.0 if s == 0.0 else 1.0 - (m / s) ** 2


def aperture_growth_1_s(chamber_radius_m, chamber_length_m, sound_speed_m_s,
                        azimuthal_m, s_transverse, axial_j,
                        specific_admittance_real, open_area_m2,
                        axial_position_m=0.0):
    """Cidarda çevreye düzgün dizilmiş deliklerin katkısı [1/s] (negatif).

    Silindirde kapalı form:
        α = −½ a y_R A_o cos²(jπx/L) / [πR² L_e (1 − m²/s²)] ,
        L_e = L (j = 0) ya da L/2.
    Gerçek konturda ``chamber_acoustics_fem.surface_growth_1_s`` kullanılır.
    """
    radius = _positive('chamber_radius_m', chamber_radius_m)
    length = _positive('chamber_length_m', chamber_length_m)
    a = _positive('sound_speed_m_s', sound_speed_m_s)
    area = _positive('open_area_m2', open_area_m2)
    axial = length if axial_j == 0 else 0.5 * length
    cos2 = math.cos(axial_j * math.pi * float(axial_position_m) / length) ** 2
    volume = (math.pi * radius ** 2 * axial
              * _transverse_fraction(azimuthal_m, float(s_transverse)))
    return -0.5 * a * float(specific_admittance_real) * area * cos2 / volume


def liner_eigenvalue_growth(chamber_radius_m, chamber_length_m,
                            sound_speed_m_s, azimuthal_m, s_transverse,
                            axial_j, admittance):
    """Tam boy düzgün astar: karmaşık özdeğerden büyüme hızı ve frekans.

    Args:
        admittance: cidar alanı başına y (σ·ρa/Z); sayı ya da y(f_hz).
            İşlevse ω'nin gerçel kısmında değerlendirilir.
    """
    radius = _positive('chamber_radius_m', chamber_radius_m)
    length = _positive('chamber_length_m', chamber_length_m)
    a = _positive('sound_speed_m_s', sound_speed_m_s)
    m, s0 = int(azimuthal_m), _positive('s_transverse', s_transverse)
    axial = (axial_j * math.pi * radius / length) ** 2

    def func(q, factor):
        w = cmath.sqrt(q * q + axial)                  # ωR/a
        if callable(admittance):
            y = admittance(w.real * a / (2.0 * math.pi * radius))
        else:
            y = complex(admittance)
        return q * jvp(m, q) + 1j * w * factor * y * jv(m, q)

    # süreklilik: geçirgenlik 0'dan tam değere adım adım (dal kaybolmasın)
    q, ok = complex(s0), True
    for step in range(1, 21):
        factor = step / 20.0
        q0, q1 = q, q * (1.0 + 1e-6) + 1e-7j
        f0, f1 = func(q0, factor), func(q1, factor)
        ok = False
        for _ in range(60):
            if f1 == f0:
                ok = abs(f1) < 1e-10
                break
            dq = -f1 * (q1 - q0) / (f1 - f0)
            q0, f0, q1 = q1, f1, q1 + dq
            f1 = func(q1, factor)
            if abs(dq) < 1e-12 * s0:
                ok = True
                break
        if not ok:
            break
        q = q1
    if not ok:
        return {'status': 'not_converged', 'growth_rate_1_s': None,
                'frequency_hz': None,
                'basis': 'Liner eigenvalue iteration did not converge.'}
    w = cmath.sqrt(q * q + axial) * a / radius
    return {'status': 'ok', 'growth_rate_1_s': -w.imag,
            'frequency_hz': w.real / (2.0 * math.pi),
            'basis': 'Complex Bessel eigenvalue of a cylinder with a uniform '
                     'full-length liner (NASA SP-8113 p. 60).'}


# ---------------------------------------------------------------------------
# Boyutlandırma
# ---------------------------------------------------------------------------
def size_quarter_wave(target_frequency_hz, cavity_sound_speed_m_s,
                      end_correction_m=0.0):
    """Çeyrek dalga oyuğunun derinliği [m]."""
    depth = (_positive('cavity_sound_speed_m_s', cavity_sound_speed_m_s)
             / (4.0 * _positive('target_frequency_hz', target_frequency_hz))
             - float(end_correction_m))
    if depth <= 0.0:
        raise ValueError('end correction exceeds the quarter wavelength.')
    return depth


def size_helmholtz_cavity(target_frequency_hz, cavity_sound_speed_m_s,
                          aperture_area_m2, effective_length_m):
    """Helmholtz oyuğunun hacmi [m³] (oyuk derinliği ≪ dalga boyu).

    Derinlik ωL_c/a ≳ 0,3 ise gerçek rezonans bu formülden AŞAĞIDA kalır;
    ``Resonator.resonance_frequency_hz`` ile denetlenir.
    """
    w = 2.0 * math.pi * _positive('target_frequency_hz', target_frequency_hz)
    return (_positive('aperture_area_m2', aperture_area_m2)
            / _positive('effective_length_m', effective_length_m)
            * (_positive('cavity_sound_speed_m_s', cavity_sound_speed_m_s)
               / w) ** 2)


def required_open_area(growth_to_cancel_1_s, growth_per_area_1_s_m2):
    """İstenen sönüm için toplam açık alan [m²]; katkı alanla doğrusaldır.

    ``growth_per_area_1_s_m2``: ``aperture_growth_1_s(..., open_area_m2=1)``
    (negatif). Büyüme zaten ≤ 0 ise alan 0'dır.
    """
    g = float(growth_to_cancel_1_s)
    k = float(growth_per_area_1_s_m2)
    if not k < 0.0:
        raise ValueError('growth_per_area must be negative (a damper).')
    return max(0.0, g / -k)


def baffle_layout(chamber_diameter_m, mode_frequency_hz, sound_speed_m_s,
                  radial_blades=None):
    """Bölme yerleşim ölçütleri (SP-8113 §2.1.2, s. 11-17).

    Sönüm hesaplanmaz. ``radial_blades`` verilmezse iki ölçütü (0,4λ ve D/(N−2) ≤ 5 in)
    sağlayan en küçük TEK sayı önerilir (tek sayı ve göbekli yerleşim: SP-8113 s. 75).
    """
    dc = _positive('chamber_diameter_m', chamber_diameter_m)
    lam = (_positive('sound_speed_m_s', sound_speed_m_s)
           / _positive('mode_frequency_hz', mode_frequency_hz))
    w_lo, w_hi = 0.2 * lam, 0.4 * lam

    def chord(n):
        return dc * math.sin(math.pi / n)

    def diameter_rule(n):
        return dc / 0.0254 / (n - 2)                      # SP-8113 s. 13
    suggested = None
    if radial_blades is None:
        for n in range(3, 60, 2):
            if chord(n) < w_hi and diameter_rule(n) <= 5.0:
                suggested = n
                break
        blades = suggested
    else:
        blades = int(radial_blades)
        if blades < 3:
            raise ValueError('radial_blades must be >= 3.')
    out = {
        'status': 'ok' if blades else 'not_evaluated',
        'wavelength_m': lam,
        'compartment_width_band_m': (w_lo, w_hi),
        'radial_blades': blades, 'radial_blades_suggested': suggested,
        'compartment_width_m': chord(blades) if blades else None,
        'baffle_length_band_m': (0.2 * dc, 0.3 * dc),
        'damping_1_s': None,
        'damping_status': 'not_evaluated',
        'damping_basis': DAMPERS_NOT_MODELLED['baffle_damping'],
        'basis': (
            'Experience criteria, not physics: 0.2 lambda < w_max < 0.4 '
            'lambda (SP-8113 eq. 2, McBride), baffle length (0.2-0.3) D_c '
            '(SP-8113 eq. 8). Mostly LOX/LH2 and storable data.'),
        'source': 'NASA SP-8113 (1974) pp. 11-17',
    }
    if blades:
        out['diameter_over_blades_minus_2_in'] = diameter_rule(blades)
        out['diameter_rule_satisfied'] = diameter_rule(blades) <= 5.0
        out['wavelength_rule_satisfied'] = chord(blades) < w_hi
    return out
