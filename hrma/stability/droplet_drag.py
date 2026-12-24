# hrma/stability/droplet_drag.py — damla / parçacık sürüklemesinin akustik sönümü
"""Oda gazında asılı damlaların (ya da yoğunlaşmış parçacıkların) sönümü.

Titreşen gaz, ataletli damlayı geriden sürükler; birim hacimdeki kuvvet
D(s)·v', gazdan enerji alır (SP-194 §3.5.3.1; §4.2 Denk. 4.2.2-5):

    D(s) = Σ ρ_L·k·s/(s + k) ,     k = ¾·C_D·ρ_g·|ΔV|/(ρ_l·d)

k damla momentum eşitlenme hızıdır [1/s] (SP-194 s. 155'in k'sı; Stokes
bölgesinde 18μ/(ρ_l d²)). ρ_L [kg/m³] odadaki yanmamış sıvının hacim başına
kütlesidir: ρ_L = (yanmamış akı)/V_L, V_L enjeksiyon hızı. SP-194 k ≪ ω için
D ≈ ρ_L·k alır (Denk. 4.2.2-29'un k terimi); tam biçimde k ≫ ω'da damla gazla
birlikte salınır ve sönüm yine sıfıra iner. En büyük sönüm k = ω'dadır.

Sürükleme katsayısı (SP-194 Denk. 2.3.3-5, buharlaşan damla):
C_D = 27 Re^−0,84 (Re < 80), 0,271 Re^0,217 (80–10⁴), 2 (> 10⁴); Re < ~0,5'te
katı parçacık için Stokes 24/Re daha büyükse o alınır.

Büyüme hızına katkı (pertürbasyon; sınama: LEE öz değeri)::

    δα = −½·⟨Re D(iω)·w(x)⟩/ρ_g ,  w: kipin yerel hız karesi / ortalaması

Buharlaşan damlada boy (1 − yanan kesir)^{1/3} ile küçülür (damla sayısı
korunur). Damla boyunun kendisi büyük belirsizlik taşır: çağıran bir ARALIK
verir (``diameter_range_m``), sonuç da aralıktır.

KATILMAYANLAR: damlanın ortalama akışla sürüklenip hızlanması (ΔV enjeksiyon
hızından alınır), ısı alışverişinin sönümü, damla parçalanması.
"""

import math

import numpy as np

from hrma.stability.chamber import _positive

__all__ = ['drag_coefficient', 'momentum_relaxation_rate', 'DropletStream',
           'DropletDrag', 'suspended_particle_damping',
           'priem_heidmann_drop_diameter', 'DROPLET_DRAG_NOT_MODELLED']

DROPLET_DRAG_NOT_MODELLED = {
    'droplet_acceleration': (
        'Droplets keep the injection velocity (the assumption NASA SP-194 '
        'p. 269 makes up to 50% vaporized); late, large droplets are '
        'actually accelerated by the gas, which lowers their number density '
        'and the slip.'),
    'thermal_relaxation': (
        'Damping by heat exchange between gas and droplets is NOT included.'),
    'breakup': 'Secondary breakup of droplets is NOT modelled.',
}

_IN = 0.0254
#: SP-194 Şek. 6.2.2d'den iki uç nokta: (delik [in], damla [in]).
_FIG_622D = {
    'impinging_doublet': ((0.0113, 0.001), (1.0, 0.093)),
    'parallel_jets': ((0.01, 0.0036), (1.0, 0.062)),
    'triplet': ((0.02, 0.001), (1.0, 0.0112))}


def priem_heidmann_drop_diameter(orifice_diameter_m, element):
    """Ortalama damla boyu [m], SP-194 Şek. 6.2.2d (Priem & Heidmann).

    Eğriler yanma verimi verisinden geriye hesaplanmıştır; log-log doğru.
    """
    if element not in _FIG_622D:
        raise ValueError(f'element must be one of {tuple(_FIG_622D)}.')
    d = _positive('orifice_diameter_m', orifice_diameter_m) / _IN
    (x0, y0), (x1, y1) = _FIG_622D[element]
    if not x0 <= d <= x1:
        return None
    n = math.log(y1 / y0) / math.log(x1 / x0)
    return y0 * (d / x0) ** n * _IN


def drag_coefficient(reynolds):
    """C_D(Re), SP-194 Denk. 2.3.3-5 (küçük Re'de Stokes alt sınırı)."""
    re = np.maximum(np.asarray(reynolds, dtype=float), 1e-12)
    cd = np.where(re < 80.0, 27.0 * re ** -0.84,
                  np.where(re < 1e4, 0.271 * re ** 0.217, 2.0))
    return np.where(re < 80.0, np.maximum(cd, 24.0 / re), cd)


def momentum_relaxation_rate(diameter_m, liquid_density_kg_m3,
                             gas_density_kg_m3, gas_viscosity_pa_s,
                             slip_velocity_m_s):
    """k [1/s] = ¾·C_D·ρ_g·|ΔV|/(ρ_l·d); ΔV → 0'da Stokes sınırı."""
    d = np.asarray(diameter_m, dtype=float)
    v = np.maximum(np.abs(np.asarray(slip_velocity_m_s, dtype=float)), 1e-9)
    re = gas_density_kg_m3 * v * d / gas_viscosity_pa_s
    return (0.75 * drag_coefficient(re) * gas_density_kg_m3 * v
            / (liquid_density_kg_m3 * d))


class DropletStream:
    """Tek itici: enjekte edilen akı payı, boy, hız, yoğunluk."""

    def __init__(self, name, mass_fraction, diameter_m, velocity_m_s,
                 liquid_density_kg_m3):
        self.name = str(name)
        self.fraction = _positive('mass_fraction', mass_fraction,
                                  upper=1.0 + 1e-12)
        self.diameter = _positive('diameter_m', diameter_m)
        self.velocity = _positive('velocity_m_s', velocity_m_s)
        self.density = _positive('liquid_density_kg_m3',
                                 liquid_density_kg_m3)


class DropletDrag:
    """Oda boyunca D(x, s); ``LinearEulerMode``un ``drag`` girdisi.

    Args:
        streams: ``DropletStream`` listesi (debi paylarının toplamı ≤ 1;
            kalan gaz olarak giren iticidir).
        profile: ``n_tau.CombustionProfile`` (yanan kesir = ū/ū_e).
        gas_density_kg_m3, gas_viscosity_pa_s: oda gazı.
        gas_velocity_m_s: oda sonundaki ortalama gaz hızı ū_e.
        diameter_scale: damla boyu çarpanı (aralık taraması).
    """

    def __init__(self, streams, profile, gas_density_kg_m3,
                 gas_viscosity_pa_s, gas_velocity_m_s, diameter_scale=1.0):
        self.streams = list(streams)
        if not self.streams or sum(s.fraction for s in self.streams) > 1.001:
            raise ValueError('streams must be non-empty with mass fractions '
                             'summing to at most 1.')
        self.profile = profile
        self.rho = _positive('gas_density_kg_m3', gas_density_kg_m3)
        self.mu = _positive('gas_viscosity_pa_s', gas_viscosity_pa_s)
        self.u_e = _positive('gas_velocity_m_s', gas_velocity_m_s)
        self.scale = _positive('diameter_scale', diameter_scale)

    def states(self, x_over_l):
        """Her itici için (ρ_L [kg/m³], k [1/s])."""
        burnt = float(np.interp(x_over_l, self.profile.x, self.profile.u))
        left, gas = max(1.0 - burnt, 0.0), burnt * self.u_e
        out = []
        for q in self.streams:
            if left <= 1e-12:
                out.append((0.0, 0.0))
                continue
            loading = q.fraction * self.rho * self.u_e * left / q.velocity
            d = q.diameter * self.scale * left ** (1.0 / 3.0)
            out.append((loading, float(momentum_relaxation_rate(
                d, q.density, self.rho, self.mu, gas - q.velocity))))
        return out

    def coefficient(self, x_over_l, s):
        """D [kg/(m³·s)], karmaşık s [1/s] dizisi."""
        s = np.asarray(s, dtype=complex)
        return sum((r * k * s / (s + k) for r, k in self.states(x_over_l)),
                   0.0 * s)

    def term(self, x_over_l, s, sound_speed_m_s, length_m):
        """D·L_ref/(ρ₀a₀) — ``linear_euler`` boyutsuzlaştırması."""
        return (self.coefficient(x_over_l, s) * length_m
                / (self.rho * sound_speed_m_s))

    def mean_loading(self):
        """⟨ρ_L⟩/ρ_g, oda boyunca ortalama."""
        x, w, _, _, _ = self.profile.quadrature()
        return float(sum(b * sum(r for r, _ in self.states(a))
                         for a, b in zip(x, w))) / self.rho

    def growth_1_s(self, frequency_hz, axial_fraction=0.0, axial_j=0):
        """Pertürbasyonla δα [1/s] (≤ 0).

        ``axial_fraction``: kipin kinetik enerjisinde eksenel hızın payı
        κ²/(κ² + k²) (saf boyuna 1, saf enine 0).
        """
        s = 2j * math.pi * _positive('frequency_hz', frequency_hz)
        x, w, _, _, _ = self.profile.quadrature()
        total = 0.0
        for a, b in zip(x, w):
            ax = 2.0 * math.sin(axial_j * math.pi * a) ** 2
            tr = (2.0 * math.cos(axial_j * math.pi * a) ** 2 if axial_j
                  else 1.0)
            weight = axial_fraction * ax + (1.0 - axial_fraction) * tr
            total += b * weight * float(self.coefficient(a, s).real)
        return -0.5 * total / self.rho


def suspended_particle_damping(frequency_hz, particle_mass_fraction,
                               diameter_m, particle_density_kg_m3,
                               gas_viscosity_pa_s, gas_specific_heat=None,
                               particle_specific_heat=None, gamma=None,
                               prandtl=None):
    """Tek boylu parçacıkların akustik sönümü [1/s] (Temkin–Dobbins, seyreltik).

    α = −½·C_m·{ω²τ_v/(1+ω²τ_v²) + (γ−1)(c/c_p)·ω²τ_t/(1+ω²τ_t²)}
    τ_v = ρ_p d²/(18μ), τ_t = 1,5·Pr·(c/c_p)·τ_v; C_m = parçacık/gaz kütlesi.
    Isıl terim yalnız dört ısıl girdi birden verilirse katılır.

    Kaynak: Temkin & Dobbins (1966), J. Acoust. Soc. Am. 40; Culick'in yanma
    kararsızlığı uygulaması. Makale bu oturumda AÇILMADI ("kaynak
    doğrulanmadı"); momentum terimi ``DropletDrag`` ile aynı türetmedir ve
    onunla sınanır, ısıl terim yalnız bu biçimle verilir.
    """
    f = _positive('frequency_hz', frequency_hz)
    y = _positive('particle_mass_fraction', particle_mass_fraction,
                  upper=1.0)
    d = _positive('diameter_m', diameter_m)
    tau = (_positive('particle_density_kg_m3', particle_density_kg_m3)
           * d * d / (18.0 * _positive('gas_viscosity_pa_s',
                                       gas_viscosity_pa_s)))
    w, cm = 2.0 * math.pi * f, y / (1.0 - y)
    momentum = w * w * tau / (1.0 + (w * tau) ** 2)
    out = {'momentum_1_s': -0.5 * cm * momentum, 'thermal_1_s': None,
           'omega_tau_v': w * tau, 'mass_loading': cm}
    if None not in (gas_specific_heat, particle_specific_heat, gamma,
                    prandtl):
        c = particle_specific_heat / gas_specific_heat
        tt = 1.5 * prandtl * c * tau
        out['thermal_1_s'] = (-0.5 * cm * (gamma - 1.0) * c * w * w * tt
                              / (1.0 + (w * tt) ** 2))
    out['growth_1_s'] = out['momentum_1_s'] + (out['thermal_1_s'] or 0.0)
    return out
