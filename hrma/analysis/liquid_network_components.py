"""Sıvı ağının bileşenleri: tank, boru, vana, pompa, direnç, manifold, enjektör, oda.

``liquid_network`` bunları düğüm–bağ ağına dizer. Durum değişkenleri düğüm
basıncı p [Pa, mutlak] ve kütle debisi m [kg/s]'dir; hız V = m/(ρA).

Bağlar (yön: ``up`` → ``down``)
    Pipe             karakteristikler; Z = a/A, sürtünme R = f·L/(2·ρ·D·A²)
    Resistance       Δp = R·m|m| (filtre, dirsek, soğutma ceketi, delik)
    Valve            Δp = R·m|m|/τ(t)²; τ = 0'da m = 0
    Pump             p_çıkış - p_giriş = ρ·g·H(Q, N);
                     H = h0·N² + h1·N·Q + h2·Q² (N: devir oranı, benzeşim)
    TwoPhaseInjector m = C_d·A·G(p1, p2) (``liquid_two_phase`` tablosu)

Düğümler
    Tank             regüle ya da politropik boşalan gaz yastığı
    Junction         p bilinmeyen; hacim verilirse sığa C = V/a² [kg/Pa]
    GasPocket        hapsolmuş gaz: p·V^n sabit (gazlı sönümleyici)
    PressureBoundary basıncı verilen uç (sabit ya da zaman fonksiyonu)
    Chamber          θ·dp/dt + p = (c*/A_t)·Σ m(t - σ)

Kaynaklar: boru ve kavuşma denklemleri ``water_hammer_moc``'takilerdir
(Lee, Xing & Sela 2022, doi:10.2166/9781789062380_0215, Eş. 9.4–9.17).
Oda dengesi ve ölü zamanlar NASA TN D-3080 (Wenzel & Szuch, 1965) Eş. 1–17.
Pompa benzeşim yasaları H ~ N², Q ~ N: NASA SP-8107 / genel turbomakine;
belge bu çalışmada AÇILMADI, KAYNAK DOĞRULANMADI. Bileşenler ürün
varsayılanı taşımaz: her sayı çağırandan gelir.
"""

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Union

import numpy as np

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive)
from hrma.constants import g0 as G0

__all__ = ['Chamber', 'GasPocket', 'Junction', 'Pipe', 'PressureBoundary', 'Pump',
           'Resistance', 'Tank', 'TwoPhaseInjector', 'Valve',
           'resistance_from_drop', 'resistance_from_orifice']

Schedule = Union[float, Callable[[float], float]]


def _at(value: Schedule, t: float) -> float:
    return float(value(t)) if callable(value) else float(value)


def resistance_from_drop(pressure_drop_Pa: float,
                         mass_flow_kg_s: float) -> float:
    """Anma düşümünden R = Δp/m² [Pa·s²/kg²]."""
    return (require_positive(pressure_drop_Pa, 'pressure_drop_Pa', '[Pa]')
            / require_positive(mass_flow_kg_s, 'mass_flow_kg_s',
                               '[kg/s]') ** 2)


def resistance_from_orifice(discharge_coefficient: float, area_m2: float,
                            density_kg_m3: float) -> float:
    """Orifis: m = C_d·A·sqrt(2ρΔp) → R = 1/(2ρ(C_d·A)²)."""
    cda = (require_positive(discharge_coefficient, 'discharge_coefficient',
                            '[-]')
           * require_positive(area_m2, 'area_m2', '[m^2]'))
    return 1.0 / (2.0 * require_positive(density_kg_m3, 'density_kg_m3',
                                         '[kg/m^3]') * cda * cda)


# ===========================================================================
# Düğümler
# ===========================================================================
@dataclass
class PressureBoundary:
    """Basıncı verilen uç."""
    name: str
    pressure_Pa: Schedule

    def pressure(self, t: float) -> float:
        return require_positive(_at(self.pressure_Pa, t),
                                f'{self.name}.pressure_Pa', '[Pa]')


@dataclass
class Tank:
    """İtici tankı; ``mode`` 'regulated' ya da 'blowdown'.

    Boşalmada gaz yastığı p·V^n = sabit izler. Sıvı yüksekliği basıncı
    ``head_m`` (ivme ile çarpılmış) sabittir. Sıvı biterse adıyla hata.
    """
    name: str
    pressure_Pa: Schedule
    density_kg_m3: float
    mode: str = 'regulated'
    ullage_volume_m3: Optional[float] = None
    liquid_mass_kg: Optional[float] = None
    polytropic_exponent: Optional[float] = None
    head_m: float = 0.0
    acceleration_m_s2: float = G0

    def __post_init__(self):
        require_positive(self.density_kg_m3, 'density_kg_m3', '[kg/m^3]')
        require_non_negative(self.head_m, 'head_m', '[m]')
        if self.mode not in ('regulated', 'blowdown'):
            raise ValueError("Tank.mode must be 'regulated' or 'blowdown'")
        if self.mode == 'blowdown':
            for ad in ('ullage_volume_m3', 'liquid_mass_kg',
                       'polytropic_exponent'):
                require_positive(getattr(self, ad), ad)
            if callable(self.pressure_Pa):
                raise ValueError('a blowdown tank needs a single initial '
                                 'pressure, not a schedule')
        self.reset()

    def reset(self):
        self.expelled_kg = 0.0

    def ullage_pressure(self, t: float) -> float:
        p = _at(self.pressure_Pa, t)
        if self.mode == 'regulated':
            return p
        v = (self.ullage_volume_m3
             + self.expelled_kg / self.density_kg_m3)
        return p * (self.ullage_volume_m3 / v) ** self.polytropic_exponent

    def pressure(self, t: float) -> float:
        return (require_positive(self.ullage_pressure(t),
                                 f'{self.name}.pressure_Pa', '[Pa]')
                + self.density_kg_m3 * self.acceleration_m_s2 * self.head_m)

    def advance(self, mass_out_kg: float):
        self.expelled_kg += mass_out_kg
        if (self.liquid_mass_kg is not None
                and self.expelled_kg > self.liquid_mass_kg):
            raise ValueError(f"tank '{self.name}' ran out of liquid; gas "
                             'ingestion is not modelled')


@dataclass
class Junction:
    """Kavuşma ya da manifold; hacim ve dalga hızı birlikte verilir.

    ``vapor_pressure_Pa`` düğümde buhar kovuğu açar. ``vapor_watch_Pa``
    yalnız izler: basınç bu değere inerse kaynama başladığı yazılır
    (manifoldun boşalması modellenmez).
    """
    name: str
    volume_m3: float = 0.0
    wave_speed_m_s: Optional[float] = None
    vapor_pressure_Pa: Optional[float] = None
    density_kg_m3: Optional[float] = None
    vapor_watch_Pa: Optional[float] = None

    def __post_init__(self):
        require_non_negative(self.volume_m3, 'volume_m3', '[m^3]')
        if self.volume_m3 > 0.0:
            require_positive(self.wave_speed_m_s, 'wave_speed_m_s', '[m/s]')
        if self.vapor_pressure_Pa is not None:
            require_positive(self.vapor_pressure_Pa, 'vapor_pressure_Pa',
                             '[Pa]')
            require_positive(self.density_kg_m3, 'density_kg_m3',
                             '[kg/m^3]')

    @property
    def capacitance(self) -> float:
        return (self.volume_m3 / self.wave_speed_m_s ** 2
                if self.volume_m3 > 0.0 else 0.0)


@dataclass
class GasPocket(Junction):
    """Hapsolmuş gaz cebi ya da gazlı sönümleyici (akümülatör).

    p·V^n = p_ref·V_ref^n. Düğüme giren sıvı gazı sıkıştırır; gazın
    çözünmesi ve ısı kaybı modellenmez.
    """
    reference_pressure_Pa: Optional[float] = None
    reference_gas_volume_m3: Optional[float] = None
    polytropic_exponent: Optional[float] = None

    def __post_init__(self):
        for ad in ('reference_pressure_Pa', 'reference_gas_volume_m3',
                   'polytropic_exponent', 'density_kg_m3'):
            require_positive(getattr(self, ad), ad)
        if self.volume_m3 or self.vapor_pressure_Pa is not None:
            raise ValueError('a gas pocket has no liquid volume or vapour '
                             'cavity of its own')

    def gas_volume(self, p: float) -> float:
        if p <= 0.0:
            raise ValueError(f"gas pocket '{self.name}': the pressure must "
                             'stay positive')
        return self.reference_gas_volume_m3 * (
            self.reference_pressure_Pa / p) ** (1.0
                                                / self.polytropic_exponent)


@dataclass
class Chamber:
    """Toplu yanma odası; ``delays_s`` bağ adı → ölü zaman [s]."""
    name: str
    throat_area_m2: float
    c_star_m_s: float
    residence_time_s: float
    delays_s: Dict[str, float] = field(default_factory=dict)
    ambient_pressure_Pa: float = 0.0
    other_mass_flow_kg_s: float = 0.0

    def __post_init__(self):
        for ad in ('throat_area_m2', 'c_star_m_s', 'residence_time_s'):
            require_positive(getattr(self, ad), ad)
        require_non_negative(self.ambient_pressure_Pa, 'ambient_pressure_Pa',
                             '[Pa]')
        require_non_negative(self.other_mass_flow_kg_s,
                             'other_mass_flow_kg_s', '[kg/s]')
        for k, v in self.delays_s.items():
            require_non_negative(v, f'delays_s[{k}]', '[s]')

    @property
    def pressure_per_flow(self) -> float:
        return self.c_star_m_s / self.throat_area_m2


# ===========================================================================
# Bağlar
# ===========================================================================
#: Hazır devrenin (``feed_circuit``) varsayılan ayrık gaz oranı. Sayısal tohumdur, ölçüm
#: değildir. DVCM (oran yok) varsayılan DEĞİL, çünkü Bergant deneylerinde
#: üçüncü tepeyi %28 yüksek, 1,40 m/s'de 96 dilimde ikinci tepeyi 483 m (deney
#: 204,6 m) verir: çok kovuk aynı anda kapanınca yapay tepe ağ inceldikçe
#: büyür. Bu oranla aynı üç ağda (24/48/96) bütün tepeler tolerans içindedir.
#: Duyarlılık (48-384 dilim): üçüncü tepe 1e-7'de +%13...+%23 (yüksek, güvenli
#: yönde), 1e-6'da -%8...-%12; 1e-5'te ikinci tepe -%27, yani tohum fazla büyük.
DGCM_GAS_FRACTION = 1e-7


@dataclass
class Pipe:
    """Düzgün boru; ``elevation_gain_m`` = z(down) - z(up).

    ``vapor_pressure_Pa`` verilirse kolon ayrılması izlenir; verilmezse
    DEĞERLENDİRİLMEZ (beyan edilir). ``gas_fraction`` verilirse iç düğümlerde
    ayrık GAZ kovuğu (DGCM): (p - p_v)·V_g sabit, V_g anma basıncında bu
    orandadır; 'auto' = ``DGCM_GAS_FRACTION``. ``None`` ayrık BUHAR kovuğudur
    (DVCM; tek kovuklu dalga cebiriyle birebir). Hazır devre ``feed_circuit``
    ve ``start_transient`` DGCM kullanır. Boru uçları iki yöntemde de DVCM'dir.
    ``heat_W`` boruya giren ısıdır; yalnız sıcaklık artışı raporlanır.
    """
    name: str
    up: str
    down: str
    length_m: float
    diameter_m: float
    density_kg_m3: float
    wave_speed_m_s: float
    friction_factor: float
    elevation_gain_m: float = 0.0
    vapor_pressure_Pa: Optional[float] = None
    gas_fraction: Union[float, str, None] = None
    acceleration_m_s2: float = G0
    heat_W: float = 0.0
    specific_heat_J_kgK: Optional[float] = None

    def __post_init__(self):
        for ad in ('length_m', 'diameter_m', 'density_kg_m3',
                   'wave_speed_m_s'):
            require_positive(getattr(self, ad), ad)
        require_non_negative(self.friction_factor, 'friction_factor', '[-]')
        if abs(self.elevation_gain_m) > self.length_m:
            raise ValueError('elevation_gain_m exceeds the pipe length')
        if self.gas_fraction == 'auto':
            self.gas_fraction = (None if self.vapor_pressure_Pa is None
                                 else DGCM_GAS_FRACTION)
        if self.gas_fraction is not None:
            require_positive(self.gas_fraction, 'gas_fraction', '[-]')
            if self.vapor_pressure_Pa is None or self.gas_fraction > 1e-4:
                raise ValueError('gas_fraction needs a vapour pressure and '
                                 'must not exceed 1e-4 (it is a numerical '
                                 'seed, not a two-phase inventory)')
        if self.vapor_pressure_Pa is not None:
            require_positive(self.vapor_pressure_Pa, 'vapor_pressure_Pa',
                             '[Pa]')

    @property
    def area_m2(self) -> float:
        return 0.25 * math.pi * self.diameter_m ** 2

    @property
    def resistance(self) -> float:
        return (self.friction_factor * self.length_m
                / (2.0 * self.density_kg_m3 * self.diameter_m
                   * self.area_m2 ** 2))

    @property
    def static_drop_Pa(self) -> float:
        return (self.density_kg_m3 * self.acceleration_m_s2
                * self.elevation_gain_m)


class _Lumped:
    """Boyu ihmal edilen bağ.

    ``residual(m, p_u, p_d, t)`` → (r, ∂r/∂m, ∂r/∂p_u, ∂r/∂p_d, tür); tür
    'p' ise kalıntı basınç, 'm' ise debi birimindedir (ölçekleme için).
    """
    flow_form = False

    def residual(self, m, p_u, p_d, t):           # pragma: no cover
        raise NotImplementedError


def _quadratic(bag, m, p_u, p_d, r, k=1.0):
    """k·(p_u - p_d) = r·m|m| satırı; iki eşdeğer biçimi, kökleri aynı.

    Basınç biçiminin türevi m → 0'da bozulur: kapalıyken açılan vanada
    Newton ilerleyemez. ``bag.flow_form`` (çözücü yalnız ilk biçim
    yakınsamazsa açar) sürücü düşüm baskınken debi biçimine geçer.
    """
    dp = p_u - p_d
    if bag.flow_form and k * abs(dp) > r * m * m:
        q = math.sqrt(k * abs(dp) / r)
        egim = 0.5 * q / abs(dp)
        return m - math.copysign(q, dp), 1.0, -egim, egim, 'm'
    return k * dp - r * m * abs(m), -2.0 * r * abs(m), k, -k, 'p'


@dataclass
class Resistance(_Lumped):
    """Karesel direnç: filtre, dirsek, soğutma ceketi, enjektör deliği.

    ``heat_W`` soğutma ceketinin ısısıdır; entalpi artışı raporlanır,
    yoğunluk değişimi akışa GERİ BESLENMEZ.
    """
    name: str
    up: str
    down: str
    resistance: float
    heat_W: float = 0.0
    specific_heat_J_kgK: Optional[float] = None
    role: str = 'resistance'

    def __post_init__(self):
        require_positive(self.resistance, 'resistance', '[Pa.s^2/kg^2]')

    def residual(self, m, p_u, p_d, t):
        return _quadratic(self, m, p_u, p_d, self.resistance)


@dataclass
class Valve(_Lumped):
    """Orifis yasalı vana; ``opening(t)`` 0..1 (C_d·A oranı)."""
    name: str
    up: str
    down: str
    resistance_open: float
    opening: Schedule = 1.0
    role: str = 'valve'

    def __post_init__(self):
        require_positive(self.resistance_open, 'resistance_open',
                         '[Pa.s^2/kg^2]')

    def opening_at(self, t: float) -> float:
        tau = _at(self.opening, t)
        if not -1e-12 <= tau <= 1.0 + 1e-12:
            raise ValueError(f"valve '{self.name}': opening must be within "
                             f'0..1 (got {tau})')
        return min(1.0, max(0.0, tau))

    def residual(self, m, p_u, p_d, t):
        tau = self.opening_at(t)
        if tau <= 0.0:
            return m, 1.0, 0.0, 0.0, 'm'
        # τ² ile çarpılmış biçim: τ → 0'da sayılar taşmaz.
        return _quadratic(self, m, p_u, p_d, self.resistance_open, tau * tau)


@dataclass
class Pump(_Lumped):
    """Santrifüj pompa: H = h0·N² + h1·N·Q + h2·Q² [m], Q [m³/s].

    ``speed`` anma devrine oranıdır. ``npsh_required_m`` verilirse NPSH
    payı izlenir; payın bittiği andan sonrası GEÇERSİZ sayılır (kavitasyonda
    basma düşüşü modellenmez).
    """
    name: str
    up: str
    down: str
    density_kg_m3: float
    head_coefficients: tuple
    speed: Schedule = 1.0
    npsh_required_m: Optional[float] = None
    vapor_pressure_Pa: Optional[float] = None
    inlet_diameter_m: Optional[float] = None
    role: str = 'pump'

    def __post_init__(self):
        require_positive(self.density_kg_m3, 'density_kg_m3', '[kg/m^3]')
        h0, h1, h2 = (float(x) for x in self.head_coefficients)
        if not (h0 > 0.0 and h2 < 0.0 and math.isfinite(h1)):
            raise ValueError('head_coefficients (h0, h1, h2) need h0 > 0 and '
                             'h2 < 0: the head must fall with flow')
        if self.npsh_required_m is not None:
            require_positive(self.npsh_required_m, 'npsh_required_m', '[m]')
            require_positive(self.vapor_pressure_Pa, 'vapor_pressure_Pa',
                             '[Pa]')
            require_positive(self.inlet_diameter_m, 'inlet_diameter_m',
                             '[m]')

    def head_m(self, m: float, t: float) -> float:
        h0, h1, h2 = self.head_coefficients
        n, q = _at(self.speed, t), m / self.density_kg_m3
        return h0 * n * n + h1 * n * q + h2 * q * abs(q)

    def residual(self, m, p_u, p_d, t):
        h0, h1, h2 = self.head_coefficients
        n, rho = _at(self.speed, t), self.density_kg_m3
        q = m / rho
        return (p_u - p_d + rho * G0 * self.head_m(m, t),
                G0 * (h1 * n + 2.0 * h2 * abs(q)), 1.0, -1.0, 'p')

    def npsh_available_m(self, p_inlet_Pa: float, m: float) -> float:
        rho = self.density_kg_m3
        v = m / (rho * 0.25 * math.pi * self.inlet_diameter_m ** 2)
        return ((p_inlet_Pa - self.vapor_pressure_Pa) / (rho * G0)
                + v * v / (2.0 * G0))


class TwoPhaseInjector(_Lumped):
    """İki fazlı enjektör: m = C_d·A·G(p1, p2); T1 sabit.

    G, (p1, p2/p1) ızgarasında önceden hesaplanır ve çift doğrusal okunur;
    ızgara dışı adıyla reddedilir. Ters akışta debi sıfırdır (oda gazının
    geri akışı modellenmez).
    """
    role = 'injector'

    def __init__(self, name: str, up: str, down: str, *, fluid: str,
                 temperature_K: float, discharge_coefficient: float,
                 area_m2: float, pressure_range_Pa: tuple,
                 model: str = 'nhne', grid: tuple = (13, 21)):
        from hrma.analysis import liquid_two_phase as tp
        self.name, self.up, self.down = name, up, down
        cda = (require_positive(discharge_coefficient,
                                'discharge_coefficient', '[-]')
               * require_positive(area_m2, 'area_m2', '[m^2]'))
        alt, ust = pressure_range_Pa
        self.p1 = np.linspace(require_positive(alt, 'pressure_range_Pa[0]'),
                              require_positive(ust, 'pressure_range_Pa[1]'),
                              grid[0])
        # G(p2) = 0'da kök tekilliği: s = sqrt(1 - p2/p1) değişkeni düzgün.
        self.s = np.linspace(0.0, 1.0, grid[1])
        tablo = np.zeros((grid[0], grid[1]))
        aki = {'spi': None, 'hem': tp.hem_flux, 'nhne': tp.nhne_flux}[model]
        self.choke_Pa = np.zeros(grid[0])
        for i, p1 in enumerate(self.p1):
            hal = tp.liquid_state(fluid, pressure_Pa=float(p1),
                                  temperature_K=temperature_K)
            self.choke_Pa[i] = tp.hem_critical_flux(hal)['p_choke_Pa']
            for j, s in enumerate(self.s[1:], start=1):
                p2 = max(p1 * (1.0 - s * s), 1.0)
                tablo[i, j] = cda * (
                    tp.spi_flux(hal['rho_kg_m3'], p1 - p2) if aki is None
                    else aki(hal, float(p2))['G'])
        self.table = tablo
        self.fluid, self.temperature_K, self.model = fluid, temperature_K, \
            model

    def mass_flow(self, p_u: float, p_d: float) -> float:
        if p_d >= p_u:
            return 0.0
        if not self.p1[0] <= p_u <= self.p1[-1]:
            raise ValueError(
                f"injector '{self.name}': inlet pressure {p_u / 1e5:.2f} bar "
                f'is outside the tabulated range {self.p1[0] / 1e5:.2f}-'
                f'{self.p1[-1] / 1e5:.2f} bar')
        x = (p_u - self.p1[0]) / (self.p1[1] - self.p1[0])
        y = math.sqrt(1.0 - max(p_d, 0.0) / p_u) * (len(self.s) - 1)
        i, j = min(int(x), len(self.p1) - 2), min(int(y), len(self.s) - 2)
        x, y, t = x - i, y - j, self.table
        return ((1 - x) * ((1 - y) * t[i, j] + y * t[i, j + 1])
                + x * ((1 - y) * t[i + 1, j] + y * t[i + 1, j + 1]))

    def residual(self, m, p_u, p_d, t):
        f = self.mass_flow(p_u, p_d)
        eps = 1e-5 * max(abs(p_u), 1.0)
        yon = -eps if p_u + eps > self.p1[-1] else eps
        return (m - f, 1.0,
                -(self.mass_flow(p_u + yon, p_d) - f) / yon,
                (f - self.mass_flow(p_u, p_d + eps)) / eps, 'm')
