"""Motorun geçici rejimi: başlatma, basınç yükselmesi, kapatma.

Sıvı, hibrit ve katı motor aynı 0B odayı kullanır. Sıvı yol
``liquid_network``ün karakteristik çözücüsüyle, oda basıncı üzerinden örtük
bağlıdır (her adımda tek Newton sistemi).

0B oda (geri Euler, Δt = ağın adımı)::

    dM_s/dt  = ṁ_s - M_s/τ_b                    yanmamış itici s
    dM_g/dt  = Σ M_s/τ_b + ṁ_ateşleyici - ṁ_n   gaz (oks. ve yakıt kökenli)
    dE/dt    = Σ ṁ·h - ṁ_n·h_g - Q              h: sıvı itici = 0 referansı
    p·V      = M_g·R·T

Yanma ürünü, oksitleyici payına göre kimyasal dengede sayılır; entalpisi
h = c_p(T - T_ad)'dir, yani beslenen O/F'de adyabatik sıcaklığa kendiliğinden
oturur. T_ad doğrudan CEA sıcaklığı değildir: motorun c*'ını veren
eşdeğer sıcaklıktır, T_ad = (c*·Γ)²/R. Böylece kararlı sınır motorun
yayımladığı p_c, A_t, ṁ üçlüsüne eşittir.

Dayanaklar
* Toplu oda dengesi: NASA SP-8051 (1971) §3.2.1.2, Eş. 39 ve varsayımları
  (1)–(5); katı motorda kendisi, sıvıda enerji ve bileşim eklenmiş biçimi.
* Hibrit yakıtın ısınması: yarı sonsuz katı, sabit akı,
  t = (π/4)·k·ρ·c·((T_s - T_0)/q)² (Carslaw & Jaeger; kitap bu çalışmada
  AÇILMADI, kapalı form testte sayısal ısı denklemiyle sınanır).
* Ayrılma: ``hrma.flow.separation`` (Schmucker, NASA TM X-64890).

Girdi olarak gelmeyen büyüklük uydurulmaz: yanma gecikmesi, boş manifold
hacmi, vana zamanı, mil ataleti, alev yayılması çağırandan istenir.
Kullanıcıya görünen metinler İngilizcedir. Ürüne bağlı değildir.
"""

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
from scipy.optimize import brentq

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive)
from hrma.analysis.liquid_network import LiquidNetwork
from hrma.analysis.liquid_network_components import (Chamber, Junction,
                                                     _Lumped, _quadratic)
from hrma.constants import P_SEA_LEVEL_PA, R_UNIVERSAL
from hrma.constants import g0 as G0
from hrma.flow.separation import schmucker_pressure_ratio

__all__ = ['ChamberCore', 'EngineChamber', 'EngineNetwork', 'GasModel',
           'Ignition', 'NOT_MODELLED', 'NozzleThrust', 'PrimedInjector',
           'Rotor', 'anchored_thrust', 'warning_record', 'constant_volume_pressure', 'hard_start_assessment',
           'heating_time', 'main_chamber_flow', 'nozzle_mass_flow', 'simulate_liquid',
           'simulate_hybrid', 'simulate_solid', 'tail_off']

#: Lüle debisinin p → p_ortam'daki sonsuz eğimi bu bağıl farkın altında
#: doğrusal alınır; yalnız sayısal düzgünleştirmedir.
_LINEAR_BAND = 1e-4
#: Vakumda odanın inebileceği en düşük basınç; sayısal taban, etkisi
#: anma basıncının milyonda birinin altındadır.
VACUUM_FLOOR_PA = 1.0
#: Manifold dolarken giriş direnci, enjektör direncinin bu katıdır. Dolumu
#: vana ve hat yönetir; değer yalnız ``p_manifold ≈ p_oda`` demektir.
FILLING_RESISTANCE_FACTOR = 1e-2

NOT_MODELLED = {
    'chamber': (
        'The chamber is one well-stirred volume: no acoustic mode, no '
        'injection-to-throat gradient, no detonation wave. The '
        'constant-volume bound is the upper limit for a uniform charge, not '
        'for a detonation.'),
    'pre_ignition_vapour': (
        'Unburned propellant waits as liquid: flash evaporation before '
        'ignition and its (small) pressure are NOT modelled.'),
    'ignition_kinetics': (
        'The ignition delay is an input. No chemical kinetics is solved.'),
    'wall_heat': (
        'Heat loss to the wall is zero unless a loss is supplied; the '
        'pressure rise is then slightly fast.'),
    'dome_filling': (
        'The empty dome fills as one slug; displaced gas leaves through the '
        'injector without resistance.'),
    'chilldown': (
        'Two-phase flow while cold propellant meets warm hardware is NOT '
        'modelled; the start assumes chilled lines.'),
}


# ===========================================================================
# Gaz
# ===========================================================================
def vandenkerckhove(gamma):
    """Γ = √γ·(2/(γ+1))^((γ+1)/(2(γ-1))); boğulmuş akış ṁ = Γ·p·A/√(RT)."""
    return np.sqrt(gamma) * (2.0 / (gamma + 1.0)) ** (
        (gamma + 1.0) / (2.0 * (gamma - 1.0)))


class GasModel:
    """Yanma ürünü: oksitleyici payı Y = OF/(1+OF) → R, c_p, T_ad.

    ``mixture_ratio``, ``c_star_m_s``, ``gamma``, ``molar_mass`` aynı
    uzunlukta dizilerdir (tek nokta = bileşimden bağımsız gaz). Tablo
    dışındaki Y uç değere kırpılır ve ``clipped`` işaretlenir.
    """

    def __init__(self, mixture_ratio: Sequence[float],
                 c_star_m_s: Sequence[float], gamma: Sequence[float],
                 molar_mass: Sequence[float], basis: str = ''):
        of, c, g, m = (np.atleast_1d(np.asarray(z, dtype=float)) for z in (
            mixture_ratio, c_star_m_s, gamma, molar_mass))
        if not len(of) == len(c) == len(g) == len(m):
            raise ValueError('gas tables must have the same length')
        if not (np.all(np.isfinite(np.r_[of, c, g, m])) and np.all(c > 0.0)
                and np.all(m > 0.0) and np.all(g > 1.0)
                and np.all(of >= 0.0)):
            raise ValueError('gas tables must be finite and positive with '
                             'gamma > 1')
        if np.any(np.diff(of) <= 0.0):
            raise ValueError('mixture_ratio must increase')
        self.y = of / (1.0 + of)
        self.r = R_UNIVERSAL / m
        self.cp = g * self.r / (g - 1.0)
        self.t_ad = (c * vandenkerckhove(g)) ** 2 / self.r
        self.basis = basis
        self.clipped = False

    @classmethod
    def constant(cls, *, c_star_m_s, gamma, molar_mass, mixture_ratio=1.0):
        return cls([mixture_ratio], [c_star_m_s], [gamma], [molar_mass],
                   'constant products at the engine design point')

    @classmethod
    def from_cea(cls, *, oxidizer: str, fuel: str, pressure_Pa: float,
                 design_mixture_ratio: float, effective_c_star_m_s: float,
                 mixture_ratios: Optional[Sequence[float]] = None
                 ) -> 'GasModel':
        """CEA eğrisi; tasarım noktasında etkin c*'a ölçeklenir."""
        from hrma.engines.cea_bridge import get_combustion_properties
        of = np.unique(np.r_[mixture_ratios if mixture_ratios is not None
                             else np.geomspace(0.1, 60.0, 31),
                             design_mixture_ratio])
        satir = []
        for x in of:
            c = get_combustion_properties(fuel, oxidizer, pressure_Pa / 1e5,
                                          float(x), chamber_cp=False)
            deger = [c.get(k) for k in ('c_star_m_s', 'gamma_chamber',
                                        'mw_g_mol')]
            # CEA'nın çözemediği uç O/F noktaları tablodan düşer
            if (None in deger or c.get('source') != 'rocketcea'
                    or not np.all(np.isfinite(deger)) or min(deger) <= 0.0
                    or deger[1] <= 1.0):
                continue
            satir.append([float(x)] + [float(z) for z in deger])
        satir = np.array(satir)
        if len(satir) < 3 or design_mixture_ratio not in satir[:, 0]:
            raise ValueError('CEA did not return the products of this '
                             'propellant pair')
        i = int(np.argmin(np.abs(satir[:, 0] - design_mixture_ratio)))
        oran = effective_c_star_m_s / satir[i, 1]
        return cls(satir[:, 0], satir[:, 1] * oran, satir[:, 2], satir[:, 3],
                   f'NASA CEA (RocketCEA) at {pressure_Pa / 1e5:.1f} bar, c* '
                   f'scaled by {oran:.4f} to the engine design point')

    def at(self, m_ox: float, m_f: float) -> Tuple[float, float, float]:
        """(R, c_p, T_ad); kütle yoksa tasarım satırı değil ilk satır."""
        if len(self.y) == 1:
            return float(self.r[0]), float(self.cp[0]), float(self.t_ad[0])
        top = m_ox + m_f
        y = m_ox / top if top > 0.0 else self.y[0]
        if not self.y[0] - 1e-12 <= y <= self.y[-1] + 1e-12:
            self.clipped = True
        return (float(np.interp(y, self.y, self.r)),
                float(np.interp(y, self.y, self.cp)),
                float(np.interp(y, self.y, self.t_ad)))

    def c_star(self, mixture_ratio: float) -> float:
        r, cp, t = self.at(mixture_ratio, 1.0)
        return math.sqrt(r * t) / float(vandenkerckhove(cp / (cp - r)))


def nozzle_mass_flow(p: float, rt: float, gamma: float, area_m2: float,
                     ambient_Pa: float) -> float:
    """İzentropik nozul debisi; ses altı kol dâhil, p ≤ p_a'da sıfır."""
    if p <= ambient_Pa:
        return 0.0
    kritik = (2.0 / (gamma + 1.0)) ** (gamma / (gamma - 1.0))
    oran = ambient_Pa / p
    if oran <= kritik:
        return float(vandenkerckhove(gamma)) * p * area_m2 / math.sqrt(rt)

    def sesalti(x):
        return p * area_m2 * math.sqrt(
            2.0 * gamma / ((gamma - 1.0) * rt)
            * (x ** (2.0 / gamma) - x ** ((gamma + 1.0) / gamma)))
    if 1.0 - oran < _LINEAR_BAND:
        return sesalti(1.0 - _LINEAR_BAND) * (1.0 - oran) / _LINEAR_BAND
    return sesalti(oran)


# ===========================================================================
# Oda
# ===========================================================================
@dataclass
class Ignition:
    """Ateşleyici ve ateşleme koşulu.

    İki itici odada birlikte ``delay_s`` süreyle bulunup ateşleyici
    açıksa (ya da ``hypergolic``) oda tutuşur. Ateşleyici gazı isteğe
    bağlıdır; kendi O/F'sinde ürün sayılır.
    """
    delay_s: float
    start_s: float = 0.0
    duration_s: float = math.inf
    hypergolic: bool = False
    gas_flow_kg_s: float = 0.0
    gas_temperature_K: Optional[float] = None
    gas_mixture_ratio: Optional[float] = None
    power_W: float = 0.0
    #: True: gecikme itici temasından değil ateşleyicinin açılışından sayılır
    #: (hibritte yakıt yüzeyinin ısınması, ``heating_time``).
    delay_from_igniter: bool = False

    def __post_init__(self):
        for ad in ('delay_s', 'start_s', 'duration_s', 'gas_flow_kg_s',
                   'power_W'):
            if ad == 'duration_s' and math.isinf(self.duration_s):
                continue
            require_non_negative(getattr(self, ad), ad)
        if self.gas_flow_kg_s > 0.0 and (self.gas_temperature_K is None or
                                         self.gas_mixture_ratio is None):
            raise ValueError('igniter gas needs its temperature and mixture '
                             'ratio')

    def active(self, t: float) -> bool:
        return self.start_s <= t <= self.start_s + self.duration_s


class ChamberCore:
    """0B oda durumu; ``trial`` sınar, ``commit`` kabul eder.

    Durum: yanmamış oks./yakıt, gaz (oks., yakıt, asal), toplam enerji.
    ``trial`` yalnız verilen yeni basınçtaki nozul debisini kullanır; dönen
    ``p`` gaz durumundan hesaplanan basınçtır, ikisinin eşitliği çözülür.
    """

    def __init__(self, *, volume_m3: float, throat_area_m2: float,
                 gas: GasModel, ambient_pressure_Pa: float,
                 initial_pressure_Pa: Optional[float] = None,
                 initial_temperature_K: float = 288.15,
                 inert_molar_mass: float = 28.0134, inert_gamma: float = 1.4,
                 burn_time_s: Union[float, Tuple[float, float]] = 0.0,
                 retention: float = 1.0, heat_loss_W: Union[
                     float, Callable[[float, float], float]] = 0.0,
                 isothermal: bool = False):
        self.v = require_positive(volume_m3, 'volume_m3', '[m^3]')
        self.at = require_non_negative(throat_area_m2, 'throat_area_m2',
                                       '[m^2]')
        self.gas = gas
        self.pa = require_non_negative(ambient_pressure_Pa,
                                       'ambient_pressure_Pa', '[Pa]')
        # Vakumda oda boşalıp 0/0'a gitmesin: nozul 1 Pa'nın altına çekmez
        self.p_geri = max(self.pa, VACUUM_FLOOR_PA)
        p0 = self.p_geri if initial_pressure_Pa is None else \
            require_positive(initial_pressure_Pa, 'initial_pressure_Pa')
        t0 = require_positive(initial_temperature_K, 'initial_temperature_K')
        self.ri = R_UNIVERSAL / require_positive(inert_molar_mass,
                                                 'inert_molar_mass')
        self.cpi = inert_gamma * self.ri / (inert_gamma - 1.0)
        tb = burn_time_s if isinstance(burn_time_s, tuple) else (
            burn_time_s, burn_time_s)
        self.tau = tuple(require_non_negative(z, 'burn_time_s') for z in tb)
        self.retention = require_non_negative(retention, 'retention')
        if self.retention > 1.0:
            raise ValueError('retention is a fraction (0..1)')
        self.heat = heat_loss_W
        #: SP-8051 Eş. 39 varsayımı: gaz hep T_ad'de (enerji denklemi yok)
        self.isothermal = isothermal
        self.lit = False
        mi = p0 * self.v / (self.ri * t0)
        self.s = dict(uo=0.0, uf=0.0, bo=0.0, bf=0.0, i=mi,
                      E=mi * (self.cpi - self.ri) * t0)
        self.p, self.t = p0, t0
        self.booked = dict(m_in=mi, m_out=0.0, m_lost=0.0, e_in=self.s['E'],
                           e_out=0.0)
        self._gaz_eski = self._mix(self.s)

    @classmethod
    def burning(cls, *, pressure_Pa: float, mixture_ratio: float,
                flows_kg_s: Tuple[float, float], **kw) -> 'ChamberCore':
        """Kararlı yanan odadan başlar (kapatma ve kısma için)."""
        c = cls(initial_pressure_Pa=pressure_Pa, **kw)
        r, cp, t = c.gas.at(mixture_ratio, 1.0)
        m = pressure_Pa * c.v / (r * t)
        uo, uf = flows_kg_s[0] * c.tau[0], flows_kg_s[1] * c.tau[1]
        c.s = dict(uo=uo, uf=uf, bo=m * mixture_ratio / (1 + mixture_ratio),
                   bf=m / (1 + mixture_ratio), i=0.0, E=-m * r * t)
        c.t, c.lit = t, True
        c.booked = dict(m_in=m + uo + uf, m_out=0.0, m_lost=0.0,
                        e_in=c.s['E'], e_out=0.0)
        c._gaz_eski = c._mix(c.s)
        return c

    # ------------------------------------------------------------------
    def _mix(self, s):
        """(M_g, R, c_p, T, h) — kütle ağırlıklı karışım."""
        mb = s['bo'] + s['bf']
        r, cp, t_ad = self.gas.at(s['bo'], s['bf'])
        m = mb + s['i']
        cv = mb * (cp - r) + s['i'] * (self.cpi - self.ri)
        t = (t_ad if self.isothermal and mb > 0.0
             else (s['E'] + mb * cp * t_ad) / cv)
        h = (mb * cp * (t - t_ad) + s['i'] * self.cpi * t) / m
        return (m, (mb * r + s['i'] * self.ri) / m,
                (mb * cp + s['i'] * self.cpi) / m, t, h)

    def trial(self, p: float, dt: float, w_ox: float = 0.0,
              w_fuel: float = 0.0, *, gas_ox: float = 0.0,
              gas_fuel: float = 0.0, gas_energy_W: float = 0.0,
              inert: float = 0.0, inert_energy_W: float = 0.0) -> Dict:
        """Δt sonraki durum. ``gas_*``: doğrudan gaz olarak giren debiler."""
        s0, (m0, r0, cp0, t0, h0) = self.s, self._gaz_eski
        n = {}
        kayip = 0.0
        w = (w_ox, w_fuel)
        yan = [0.0, 0.0]
        for k, ad in enumerate(('uo', 'uf')):
            giren = w[k]
            if not self.lit:
                kayip += (1.0 - self.retention) * giren
                giren *= self.retention
                n[ad] = s0[ad] + dt * giren
            else:
                bolen = 1.0 + (dt / self.tau[k] if self.tau[k] > 0.0
                               else math.inf)
                n[ad] = (s0[ad] + dt * giren) / bolen
                yan[k] = (s0[ad] - n[ad]) / dt + giren
        # Nozul: yeni basınç, eski bileşim ve sıcaklık (yarı örtük)
        cikan = 0.0
        if self.at > 0.0:
            cikan = nozzle_mass_flow(p, r0 * t0, cp0 / (cp0 - r0), self.at,
                                     self.p_geri)
        cikan = min(cikan, 0.5 * m0 / dt)
        pay = cikan / m0
        q = self.heat(p, t0) if callable(self.heat) else self.heat
        n['bo'] = s0['bo'] + dt * (yan[0] + gas_ox - pay * s0['bo'])
        n['bf'] = s0['bf'] + dt * (yan[1] + gas_fuel - pay * s0['bf'])
        n['i'] = s0['i'] + dt * (inert - pay * s0['i'])
        e_giren = gas_energy_W + inert_energy_W - q
        n['E'] = s0['E'] + dt * (e_giren - cikan * h0)
        g = self._mix(n)
        return {'state': n, 'gas': g, 'p': g[0] * g[1] * g[3] / self.v,
                'nozzle': cikan, 'burn': yan,
                'book': (dt * (w_ox + w_fuel + gas_ox + gas_fuel + inert),
                         dt * cikan, dt * kayip, dt * e_giren,
                         dt * cikan * h0)}

    def commit(self, d: Dict):
        self.s, self._gaz_eski = d['state'], d['gas']
        self.p, self.t = d['p'], d['gas'][3]
        for ad, x in zip(('m_in', 'm_out', 'm_lost', 'e_in', 'e_out'),
                         d['book']):
            self.booked[ad] += x

    def closure(self) -> Dict[str, float]:
        """Bağıl kapanış: kütle pV/(RT)'den, enerji c_v·T'den geri sayılır."""
        s, b = self.s, self.booked
        r, cp, t_ad = self.gas.at(s['bo'], s['bf'])
        mb = s['bo'] + s['bf']
        rm = self._gaz_eski[1]
        m = self.p * self.v / (rm * self.t) + s['uo'] + s['uf']
        e = (mb * ((cp - r) * self.t - cp * t_ad)
             + s['i'] * (self.cpi - self.ri) * self.t)
        olcek_e = abs(b['e_in']) + abs(b['e_out']) + mb * cp * t_ad
        return {'mass': abs(b['m_in'] - b['m_out'] - b['m_lost'] - m)
                / b['m_in'],
                'energy': abs(b['e_in'] - b['e_out'] - e) / olcek_e}


def constant_volume_pressure(core: ChamberCore) -> float:
    """BİRİKMİŞ iticinin sabit hacimde bir anda yanması [Pa].

    Yalnız ateşleme anında odada duran iticiyi sayar; tutuşmadan sonra giren
    debinin basıncı bunun ÜSTÜNE biner (``peak_pressure_bound``). Gecikme
    sıfırken birikim yok denecek kadardır ve bu değer tek başına tepeyi
    sınırlamaz (V310/C10: 15,8 bar'a karşı 62,6 bar tepe).
    """
    s = dict(core.s)
    s['bo'], s['bf'] = s['bo'] + s['uo'], s['bf'] + s['uf']
    m, r, _, t, _ = core._mix(s)
    return m * r * t / core.v


def peak_pressure_bound(core: ChamberCore, history: Dict, lit_at_s,
                        charge_pressure_Pa, fuel_source=None
                        ) -> Optional[Dict]:
    """Tepe basıncın üst sınırı: birikim + besleme.

    Oda denklemi V·dp/dt = (γ−1)(ṁ_yanan·h₀ − ṁ_çıkan·h) iki kaynağın
    toplamıyla sürülür: ateşleme anındaki birikim (en çok sabit hacim
    basıncı) ve sonra giren debi (tek başına en çok kendi kararlı basıncı
    ṁ·c*/A_t). Çıkış terimi basınçla arttığı için iki cevabın toplamı tepeyi
    üstten sınırlar; yakıt ve oksitleyicinin AYRI en büyükleri alınır, c* de
    tablodaki en büyük değerdir. Ateşleyici debisi ayrı sayılmaz.
    Hibritte yakıt enjektörden gelmez (``fuel_in_kg_s`` = 0): en büyük
    oksitleyici debisinin yüzeyden söktüğü yakıt eklenir. ``HybridFuel`` hızı
    hedefini aşmadığından bu üst sınırdır (V310/B18: eklenmeyince sınır 29,8,
    tepe 30,0 bar çıkıyordu).
    """
    if lit_at_s is None or charge_pressure_Pa is None or core.at <= 0.0:
        return None
    k = np.asarray(history['t_s']) >= lit_at_s - 1e-12
    ox = np.maximum(np.asarray(history['oxidizer_in_kg_s'])[k], 0.0)
    fu = np.maximum(np.asarray(history['fuel_in_kg_s'])[k], 0.0)
    y = core.gas.y[core.gas.y < 1.0]
    c = max(core.gas.c_star(z) for z in y / (1.0 - y))
    yuzey = 0.0 if fuel_source is None else fuel_source.rho_a * (
        fuel_source.a * (float(ox.max()) / fuel_source.port)
        ** fuel_source.n)
    feed = float((ox.max() + fu.max() + yuzey) * c / core.at)
    return {'charge_pa': float(charge_pressure_Pa), 'feed_pa': feed,
            'total_pa': float(charge_pressure_Pa) + feed}


# ===========================================================================
# İtki
# ===========================================================================
class NozzleThrust:
    """F(p) = ölçek·C_F(p/p_a)·p·A_t; ayrılmada alan oranı kırpılır.

    Ayrılma noktasına kadar izentropik; ondan sonrası ortam basıncında
    sayılır (itkiye katkısı sıfır). Ölçüt Schmucker'dir. ``anchor`` =
    (p, F): motorun yayımladığı nokta, ölçek ondan çıkar.
    """

    def __init__(self, *, gamma: float, area_ratio: float,
                 throat_area_m2: float, ambient_pressure_Pa: float,
                 anchor: Optional[Tuple[float, float]] = None):
        g = self.g = float(gamma)
        self.at, self.pa = throat_area_m2, ambient_pressure_Pa
        self.eps = require_positive(area_ratio, 'area_ratio')

        def alan(m):
            return (2.0 / (g + 1.0) * (1.0 + 0.5 * (g - 1.0) * m * m)) ** (
                (g + 1.0) / (2.0 * (g - 1.0))) / m

        self._m_cikis = (1.0 if self.eps <= 1.0 else
                         brentq(lambda m: alan(m) - self.eps, 1.0, 60.0))
        self._alan = alan
        self.scale = 1.0
        if anchor is not None:
            self.scale = anchor[1] / self(anchor[0])

    def _pr(self, m):
        return (1.0 + 0.5 * (self.g - 1.0) * m * m) ** (
            -self.g / (self.g - 1.0))

    def separation_mach(self, p: float) -> Optional[float]:
        """Ayrılma Mach sayısı; tam akıyorsa None."""
        if self.pa <= 0.0:
            return None

        def fark(m):
            return p * self._pr(m) - self.pa * schmucker_pressure_ratio(m)
        if fark(self._m_cikis) >= 0.0:
            return None
        return 1.0 if fark(1.0) <= 0.0 else brentq(fark, 1.0, self._m_cikis)

    def __call__(self, p: float) -> float:
        g, pa = self.g, self.pa
        if p <= pa:
            return 0.0
        kritik = (2.0 / (g + 1.0)) ** (g / (g - 1.0))
        if pa / p > kritik:
            # Boğulmamış: boğazda p_a, F = ṁ·V
            return self.scale * p * self.at * 2.0 * g / (g - 1.0) * (
                (pa / p) ** (1.0 / g) - pa / p)
        m = self.separation_mach(p) or self._m_cikis
        pr = self._pr(m)
        cf = g * math.sqrt(2.0 / (g - 1.0) * (2.0 / (g + 1.0)) ** (
            (g + 1.0) / (g - 1.0)) * (1.0 - pr ** ((g - 1.0) / g))) \
            + (pr - pa / p) * self._alan(m)
        return self.scale * cf * p * self.at


def anchored_thrust(*, gamma: float, area_ratio: float, throat_area_m2: float,
                    ambient_pressure_Pa: float, anchor_pressure_Pa: float,
                    anchor_thrust_N: float,
                    anchor_ambient_Pa: float = P_SEA_LEVEL_PA
                    ) -> NozzleThrust:
    """Motorun yayımladığı itkiye oturan nozul, istenen ortamda.

    Ölçek yayımlanan ortamda bulunur, sonra ``ambient_pressure_Pa``'da
    kullanılır (kayıp payı ortamdan bağımsız sayılır).
    """
    ortak = dict(gamma=gamma, area_ratio=area_ratio,
                 throat_area_m2=throat_area_m2)
    olcek = NozzleThrust(**ortak, ambient_pressure_Pa=anchor_ambient_Pa,
                         anchor=(anchor_pressure_Pa, anchor_thrust_N)).scale
    f = NozzleThrust(**ortak, ambient_pressure_Pa=ambient_pressure_Pa)
    f.scale = olcek
    return f


# ===========================================================================
# Ağ bağlantısı
# ===========================================================================
@dataclass
class PrimedInjector(_Lumped):
    """Boş manifoldu dolduran enjektör: dolmadan odaya debi vermez.

    Dolumda sıvı oda basıncına karşı akar; hacim dolunca delik direnci
    devreye girer (dolum darbesi buradan doğar). ``dome_volume_m3`` = 0
    dolu başlar. Kapanışta manifoldun buhar kovuğu hacmi bu değere
    ulaşınca enjektör ``empty`` olur.
    """
    name: str
    up: str
    down: str
    resistance: float
    density_kg_m3: float
    dome_volume_m3: float = 0.0
    role: str = 'injector'
    filled_kg: float = 0.0
    empty: bool = False
    #: Kapanışta: oda basıncı manifoldu geçince debi sıfır (gazın boşalan
    #: manifolda girmesi izlenmez, ters sıvı akışı uydurulmaz).
    one_way: bool = False
    primed_at_s: Optional[float] = None

    def __post_init__(self):
        require_positive(self.resistance, 'resistance', '[Pa.s^2/kg^2]')
        require_positive(self.density_kg_m3, 'density_kg_m3', '[kg/m^3]')
        require_non_negative(self.dome_volume_m3, 'dome_volume_m3', '[m^3]')

    @property
    def capacity_kg(self):
        return self.density_kg_m3 * self.dome_volume_m3

    @property
    def primed(self):
        return self.filled_kg >= self.capacity_kg

    def residual(self, m, p_u, p_d, t):
        if self.empty or (self.one_way and p_d >= p_u):
            return m, 1.0, 0.0, 0.0, 'm'
        return _quadratic(self, m, p_u, p_d, self.resistance * (
            1.0 if self.primed else FILLING_RESISTANCE_FACTOR))

    def delivered(self, m, dt):
        """Odaya geçen debi; geri akış (oda gazı) modellenmez: 0."""
        if self.primed:
            return max(m, 0.0)
        return max(self.filled_kg + m * dt - self.capacity_kg, 0.0) / dt

    def advance(self, m, dt, t):
        if not self.primed:
            self.filled_kg = max(self.filled_kg + m * dt, 0.0)
            if self.primed:
                self.primed_at_s = t


@dataclass
class EngineChamber(Chamber):
    """Ağın oda düğümü; içi ``ChamberCore``.

    ``oxidizer_links`` / ``fuel_links``: odaya giren enjektör adları.
    ``fuel_source(durum) → kg/s``: hibritte oksitleyici debisinden yakıt
    üretimi (gaz olarak girer). ``ignition`` None ise oda yanık başlar.
    ``delays_s`` ölü zamandır: enjektörden çıkan itici σ sonra yanma
    havuzuna katılır; yoldaki kütle ``in_flight_kg`` içinde sayılır.
    """
    core: Optional[ChamberCore] = None
    oxidizer_links: Tuple[str, ...] = ()
    fuel_links: Tuple[str, ...] = ()
    ignition: Optional[Ignition] = None
    fuel_source: Optional[object] = None
    lit_at_s: Optional[float] = None
    contact_s: float = 0.0
    history: List = field(default_factory=list)
    in_flight_kg: float = 0.0
    _debi: Optional[Dict] = None
    charge_at_ignition: Optional[Dict] = None

    def sources(self, t):
        a = self.ignition
        if a is None or a.gas_flow_kg_s == 0.0 or not a.active(t):
            q = a.power_W if a is not None and a.active(t) else 0.0
            return dict(gas_energy_W=q)
        of = a.gas_mixture_ratio
        _, cp, t_ad = self.core.gas.at(of, 1.0)
        w = a.gas_flow_kg_s
        return dict(gas_ox=w * of / (1.0 + of), gas_fuel=w / (1.0 + of),
                    gas_energy_W=w * cp * (a.gas_temperature_K - t_ad)
                    + a.power_W)

    def flows(self, bag_debi, dt):
        """(enjektörden çıkan, havuza katılan) debiler; [oks., yakıt]."""
        cikan, w = [0.0, 0.0], [0.0, 0.0]
        for k, adlar in enumerate((self.oxidizer_links, self.fuel_links)):
            for ad in adlar:
                b, m = bag_debi[ad]
                q = (b.delivered(m, dt) if hasattr(b, 'delivered')
                     else max(m, 0.0))
                cikan[k] += q
                gec = self.delays_s.get(ad, 0.0) / dt
                if gec > 0.0:
                    # Geçmiş en yeniden eskiye; başlangıçtan öncesi sabit
                    z = [q] + self._debi[ad]
                    i = int(gec)
                    q = ((1.0 - gec + i) * z[min(i, len(z) - 1)]
                         + (gec - i) * z[min(i + 1, len(z) - 1)])
                w[k] += q
        return cikan, w

    def _gecmise_yaz(self, bag_debi, cikan, w, dt):
        for ad, sigma in self.delays_s.items():
            b, m = bag_debi[ad]
            q = (b.delivered(m, dt) if hasattr(b, 'delivered')
                 else max(m, 0.0))
            z = self._debi[ad]
            z.insert(0, q)
            del z[int(sigma / dt) + 3:]
        self.in_flight_kg += dt * (sum(cikan) - sum(w))

    def trial(self, p, bag_debi, t, dt):
        cikan, w = self.flows(bag_debi, dt)
        ek = self.sources(t)
        if self.fuel_source is not None:
            ek['gas_fuel'] = ek.get('gas_fuel', 0.0) + \
                self.fuel_source.rate(self, w[0], dt)
        return (cikan, w), self.core.trial(p, dt, w[0], w[1], **ek)

    def start_history(self, debi0: Dict[str, float]):
        """Ölü zaman geçmişi: başlangıç debisi ve yoldaki kütle."""
        self._debi = {ad: [max(debi0[ad], 0.0)] for ad in self.delays_s}
        self.in_flight_kg = sum(max(debi0[ad], 0.0) * s
                                for ad, s in self.delays_s.items())

    def accept(self, akis, d, t, dt, bag_debi):
        w, c = akis[1], self.core
        c.commit(d)
        self._gecmise_yaz(bag_debi, akis[0], w, dt)
        if self.fuel_source is not None:
            self.fuel_source.commit(self, w[0], t, dt)
        self.history.append((t, d['p'], c.t, w[0], w[1], d['nozzle'],
                             c.s['uo'], c.s['uf'], d['burn'][0],
                             d['burn'][1], c.s['bo'], c.s['bf']))
        a = self.ignition
        if a is None or c.lit:
            return
        ikisi = c.s['uo'] > 0.0 and (c.s['uf'] > 0.0
                                     or self.fuel_source is not None)
        say = a.active(t) if a.delay_from_igniter else ikisi
        self.contact_s = self.contact_s + dt if say else 0.0
        if ikisi and self.contact_s >= a.delay_s and (a.hypergolic
                                                      or a.active(t)):
            c.lit, self.lit_at_s = True, t
            self.charge_at_ignition = {
                'oxidizer_kg': c.s['uo'], 'fuel_kg': c.s['uf'],
                'constant_volume_pressure_Pa': constant_volume_pressure(c)}


class Rotor:
    """Pompa mili: I·dω/dt = T_türbin - ΣT_pompa. Pompanın ``speed``i olur.

    Pompa torku benzeşim biçimindedir, T/T_a = a·n² + (1-a)·n·(Q/Q_a);
    ``shutoff_power_fraction`` a = kapalı vanada çekilen güç payı (pompanın
    eğrisinden, girdi). Türbin torku sabit nozul hızında parabolik verimin
    sonucudur: T/T_a = r·(2 - n), r = türbin debi oranı.
    """

    def __init__(self, *, inertia_kg_m2: float, design_speed_rad_s: float,
                 design_torque_Nm: float, turbine_flow_ratio: Callable,
                 pumps: Dict[str, Dict], initial_speed_ratio: float = 0.0,
                 drag_torque_Nm: float = 0.0):
        self.i = require_positive(inertia_kg_m2, 'inertia_kg_m2')
        self.w0 = require_positive(design_speed_rad_s, 'design_speed_rad_s')
        self.t0 = require_positive(design_torque_Nm, 'design_torque_Nm')
        self.ratio, self.pumps = turbine_flow_ratio, pumps
        self.drag = require_non_negative(drag_torque_Nm, 'drag_torque_Nm')
        self.n = require_non_negative(initial_speed_ratio,
                                      'initial_speed_ratio')
        self.history: List = []

    def __call__(self, t: float) -> float:
        return self.n

    def advance(self, t, dt, debiler, basinclar):
        n = self.n
        yuk = self.drag if n > 0.0 else 0.0
        for ad, d in self.pumps.items():
            a = d['shutoff_power_fraction']
            yuk += d['design_torque_Nm'] * (
                a * n * n + (1.0 - a) * n
                * max(debiler[ad], 0.0) / d['design_flow_kg_s'])
        r = max(float(self.ratio(t, basinclar, n)), 0.0)
        surucu = self.t0 * r * max(2.0 - n, 0.0)
        self.n = max(n + dt * (surucu - yuk) / (self.i * self.w0), 0.0)
        self.history.append((t, self.n, surucu, yuk))


class EngineNetwork(LiquidNetwork):
    """``LiquidNetwork`` + 0B oda + mil. Çözücü çekirdeği değişmez."""

    def __init__(self, nodes, links, rotor: Optional[Rotor] = None):
        super().__init__(nodes, links)
        self.rotor = rotor
        self.chambers = [n for n in self.free if isinstance(n, EngineChamber)]
        self._bag_ix = {b.name: i for i, b in enumerate(self.lumped)}

    def _debiler(self, x):
        ns = len(self.free)
        return {ad: (self.lumped[i], x[ns + i])
                for ad, i in self._bag_ix.items()}

    def _chamber_row(self, n, i, x, r, j, t, dt, gecmis, k):
        if not isinstance(n, EngineChamber):
            return super()._chamber_row(n, i, x, r, j, t, dt, gecmis, k)
        g, ns = n.pressure_per_flow, len(self.free)
        debi = self._debiler(x)
        p = x[i]

        def kalinti(p, debi):
            return (n.trial(p, debi, t, dt)[1]['p'] - p) / g
        r0 = kalinti(p, debi)
        r[i], j[i, :] = r0, 0.0
        h = 1e-6 * max(abs(p), 1e3)
        j[i, i] = (kalinti(p + h, debi) - r0) / h
        for ad in n.oxidizer_links + n.fuel_links:
            q = self._bag_ix[ad]
            b, m = debi[ad]
            e = 1e-6 * max(abs(m), 1e-3 * max(p, 1e3) / g)
            j[i, ns + q] = (kalinti(p, {**debi, ad: (b, m + e)}) - r0) / e

    def _boundary_step(self, x, t, dt, sabit, boru, kap, kovuk, *a):
        y = super()._boundary_step(x, t, dt, sabit, boru, kap, kovuk, *a)
        debi = self._debiler(y)
        for n in self.chambers:
            n.accept(*n.trial(y[self.ix[n.name]], debi, t, dt), t, dt, debi)
        for b in self.lumped:
            if isinstance(b, PrimedInjector):
                b.advance(debi[b.name][1], dt, t)
                iu = self.ix.get(b.up)
                if (iu is not None and b.dome_volume_m3 > 0.0
                        and kovuk[iu] >= b.dome_volume_m3):
                    b.empty = True
        if self.rotor is not None:
            self.rotor.advance(
                t, dt, {ad: m for ad, (_, m) in debi.items()},
                {**sabit, **{ad: float(y[i]) for ad, i in self.ix.items()}})
        return y


# ===========================================================================
# Kaynak terimleri: hibrit yakıt, katı tane
# ===========================================================================
def heating_time(*, conductivity_W_mK: float, density_kg_m3: float,
                 specific_heat_J_kgK: float, surface_temperature_K: float,
                 initial_temperature_K: float, heat_flux_W_m2: float
                 ) -> float:
    """Yüzeyin T_s'ye ısınma süresi; yarı sonsuz katı, sabit akı [s]."""
    d = require_positive(surface_temperature_K - initial_temperature_K,
                         'surface_temperature_K - initial_temperature_K')
    krc = (require_positive(conductivity_W_mK, 'conductivity_W_mK')
           * require_positive(density_kg_m3, 'density_kg_m3')
           * require_positive(specific_heat_J_kgK, 'specific_heat_J_kgK'))
    return 0.25 * math.pi * krc * (d / require_positive(
        heat_flux_W_m2, 'heat_flux_W_m2')) ** 2


class HybridFuel:
    """Yakıt üretimi ṁ_f = ρ·A_b·ṙ; ṙ → a·G_ox^n, ısıl gecikmeyle.

    Gecikme τ = κ/ṙ² katıdaki ısı tabakasının yenilenme süresidir
    (Karabeyoglu & Altman, J. Propulsion and Power 15(4), 1999; makale bu
    çalışmada AÇILMADI, KAYNAK DOĞRULANMADI — kararlı sınırı etkilemez).
    ``diffusivity_m2_s`` verilmezse yüzey debiyi anında izler.
    """

    def __init__(self, *, coefficient: float, exponent: float,
                 density_kg_m3: float, burning_area_m2: float,
                 port_area_m2: float,
                 diffusivity_m2_s: Optional[float] = None,
                 initial_rate_m_s: float = 0.0):
        self.a = require_positive(coefficient, 'coefficient')
        self.n = require_non_negative(exponent, 'exponent')
        self.rho_a = (require_positive(density_kg_m3, 'density_kg_m3')
                      * require_positive(burning_area_m2, 'burning_area_m2'))
        self.port = require_positive(port_area_m2, 'port_area_m2')
        self.kappa = (None if diffusivity_m2_s is None else
                      require_positive(diffusivity_m2_s, 'diffusivity_m2_s'))
        self.r = require_non_negative(initial_rate_m_s, 'initial_rate_m_s')

    def _yeni(self, oda, w_ox, dt):
        if not oda.core.lit or w_ox <= 0.0:
            hedef = 0.0
        else:
            hedef = self.a * (w_ox / self.port) ** self.n
        if self.kappa is None:
            return hedef
        hiz = max(hedef, self.r)
        if hiz <= 0.0:
            return 0.0
        z = dt * hiz * hiz / self.kappa
        return (self.r + z * hedef) / (1.0 + z)

    def rate(self, oda, w_ox, dt):
        return self.rho_a * self._yeni(oda, w_ox, dt)

    def commit(self, oda, w_ox, t, dt):
        self.r = self._yeni(oda, w_ox, dt)


# ===========================================================================
# Sonuç
# ===========================================================================
def tail_off(t_s, thrust_N, signal_s: float) -> Dict:
    """Kapatma sinyalinden sonraki itki integrali ve %10'a iniş süresi."""
    t, f = np.asarray(t_s, dtype=float), np.asarray(thrust_N, dtype=float)
    i = int(np.searchsorted(t, signal_s))
    if i >= len(t) - 1:
        return {'status': 'not_evaluated',
                'basis': 'the record ends before the shutdown signal'}
    f0 = float(np.interp(signal_s, t, f))
    tt, ff = np.r_[signal_s, t[i:]], np.r_[f0, f[i:]]
    alt = np.nonzero(ff <= 0.1 * f0)[0]
    return {'status': 'ok', 'cutoff_impulse_n_s': float(np.sum(
        0.5 * (ff[1:] + ff[:-1]) * np.diff(tt))),
        'time_to_10_percent_s': (float(tt[alt[0]] - signal_s)
                                 if len(alt) else None),
        'residual_thrust_n': float(ff[-1]),
        'basis': 'integral of thrust after the shutdown signal, to the end '
                 'of the record'}


def hard_start_assessment(*, peak_pressure_Pa: float,
                          charge_pressure_Pa: Optional[float],
                          limit_pressure_Pa: Optional[float],
                          design_pressure_Pa: float,
                          bound_pressure_Pa: Optional[float] = None) -> Dict:
    """Sert başlatma hükmü; sınır basıncı (MEOP/kanıt) çağırandan gelir.

    ``ok``: ateşleme anındaki birikim bir anda yansa bile sınır aşılmaz.
    ``marginal``: benzetim aşmıyor ama üst sınır (``bound_pressure_Pa``:
    birikim + besleme; verilmezse yalnız birikim) aşıyor.
    ``hard_start``: benzetilen tepe sınırı aşıyor.
    """
    out = {'peak_pressure_bar': peak_pressure_Pa / 1e5,
           'peak_over_design': peak_pressure_Pa / design_pressure_Pa,
           'charge_pressure_bar': (None if charge_pressure_Pa is None
                                   else charge_pressure_Pa / 1e5),
           'peak_bound_bar': (None if bound_pressure_Pa is None
                              else bound_pressure_Pa / 1e5)}
    if limit_pressure_Pa is None:
        return {**out, 'status': 'not_evaluated', 'verdict': None,
                'basis': 'no chamber limit pressure (MEOP or proof) was '
                         'supplied, so the peak has nothing to be compared '
                         'with'}
    if charge_pressure_Pa is None:
        return {**out, 'status': 'not_evaluated', 'verdict': None,
                'basis': 'the chamber did not ignite'}
    v = ('hard_start' if peak_pressure_Pa > limit_pressure_Pa else
         'marginal' if max(charge_pressure_Pa, bound_pressure_Pa or 0.0)
         > limit_pressure_Pa else 'ok')
    return {**out, 'status': 'ok', 'verdict': v,
            'limit_pressure_bar': limit_pressure_Pa / 1e5,
            'basis': 'simulated peak and constant-volume burn of the '
                     'propellant held at ignition'
                     + ('' if bound_pressure_Pa is None else
                        ' plus the steady pressure of the largest feed flow '
                        'after ignition')
                     + ', against the supplied chamber limit pressure'}


def warning_record(code: str, fallback: str, severity: str = 'warning',
                   **params) -> Dict:
    """Sözleşme biçiminde uyarı: {code, severity, params, fallback}."""
    return {'code': f'warn.{code}', 'severity': severity, 'params': params,
            'fallback': fallback}


def _report(t, p, core, thrust, design_p, limit_p, charge, lit_at,
            uyari, bound=None) -> Dict:
    t, p = np.asarray(t), np.asarray(p)
    f = np.array([thrust(x) for x in p]) if thrust is not None else None
    k = int(np.argmax(p))

    def ilk(oran):
        i = np.nonzero(p >= oran * design_p)[0]
        return float(t[i[0]]) if len(i) else None
    out = {'status': 'ok', 't_s': t, 'chamber_pressure_pa': p,
           'thrust_n': f, 'ignition_time_s': lit_at,
           'peak_pressure_pa': float(p[k]), 'peak_time_s': float(t[k]),
           'overshoot_fraction': float(p[k] / design_p - 1.0),
           'time_to_10_percent_s': ilk(0.1), 'time_to_90_percent_s':
           ilk(0.9), 'final_pressure_pa': float(p[-1]),
           'closure': core.closure(),
           'hard_start': hard_start_assessment(
               peak_pressure_Pa=float(p[k]), charge_pressure_Pa=charge,
               limit_pressure_Pa=limit_p, design_pressure_Pa=design_p,
               bound_pressure_Pa=None if bound is None
               else bound['total_pa']),
           'peak_pressure_bound': bound,
           'warnings': uyari, 'not_modelled': dict(NOT_MODELLED),
           'gas_basis': core.gas.basis,
           'basis': 'lumped chamber (mass, energy, composition), backward '
                    'Euler; steady limit equals the engine design point',
           'source': 'hrma.analysis.engine_transient'}
    if core.gas.clipped:
        uyari.append(warning_record(
            'transient.mixture_out_of_table', 'the chamber mixture left the '
            'tabulated O/F range; the end values were held', 'info'))
    return out


HISTORY = ('t_s', 'pressure_pa', 'temperature_k', 'oxidizer_in_kg_s',
           'fuel_in_kg_s', 'nozzle_kg_s', 'unburned_oxidizer_kg',
           'unburned_fuel_kg', 'oxidizer_burn_kg_s', 'fuel_burn_kg_s',
           'gas_oxidizer_kg', 'gas_fuel_kg')


def steady_burning(net: EngineNetwork, oda: EngineChamber, guess=1.0,
                   fuel=None) -> Dict:
    """Yanan odalı kararlı hal; c*(O/F) dış döngüyle eşlenir.

    Hibritte (``fuel``) yakıt debisi oksitleyiciden gelir ve odanın
    ``other_mass_flow_kg_s`` alanına yazılır.
    """
    for _ in range(200):
        s = net.steady(mass_flow_guess_kg_s=guess)
        m = s['mass_flow_kg_s']
        ox = sum(m[a] for a in oda.oxidizer_links)
        yk = sum(m[a] for a in oda.fuel_links)
        if fuel is not None:
            yk = fuel.rho_a * fuel.a * (ox / fuel.port) ** fuel.n
        c = oda.core.gas.c_star(ox / yk)
        fark = max(abs(c / oda.c_star_m_s - 1.0),
                   abs(yk - oda.other_mass_flow_kg_s) / yk
                   if fuel is not None else 0.0)
        oda.c_star_m_s = c
        if fuel is not None:
            oda.other_mass_flow_kg_s = yk
        if fark < 1e-14:
            break
    else:
        raise ValueError('the steady operating point did not converge')
    return {**s, 'mixture_ratio': ox / yk, 'oxidizer_kg_s': ox,
            'fuel_kg_s': yk}


def simulate_liquid(net: EngineNetwork, *, duration_s: float,
                    design_pressure_Pa: float,
                    thrust: Optional[NozzleThrust] = None,
                    limit_pressure_Pa: Optional[float] = None,
                    initial: Optional[Dict] = None, reaches_min: int = 6,
                    dt_s: Optional[float] = None,
                    shutdown_signal_s: Optional[float] = None) -> Dict:
    """Ağ + oda geçici çözümü. ``initial`` yoksa vanalar kapalı hal.

    Yanan başlangıç için önce ``steady_burning`` ve odada
    ``ChamberCore.burning`` kullanılır (``initial`` = kararlı çıktı).
    """
    if len(net.chambers) != 1:
        raise ValueError('exactly one EngineChamber is needed')
    oda = net.chambers[0]
    bas = initial if initial is not None else net.steady()
    oda.start_history(bas['mass_flow_kg_s'])
    ham = net.transient(duration_s, initial=bas, reaches_min=reaches_min,
                        dt_s=dt_s)
    if ham['status'] != 'computed':
        return {'status': 'not_evaluated', 'basis': str(
            ham.get('reason') or ham), 'warnings': []}
    uyari = [warning_record('transient.feed_network', u, 'info')
             for u in ham['warnings']]
    h = {ad: np.array(z) for ad, z in zip(HISTORY, zip(*oda.history))}
    if oda.ignition is not None and oda.lit_at_s is None:
        uyari.append(warning_record(
            'transient.no_ignition', 'the chamber never ignited: the '
            'ignition delay was not completed while the igniter was on',
            'critical'))
    out = _report(np.r_[0.0, h['t_s']], np.r_[
        bas['pressure_Pa'][oda.name], h['pressure_pa']], oda.core, thrust,
        design_pressure_Pa, limit_pressure_Pa,
        (oda.charge_at_ignition or {}).get('constant_volume_pressure_Pa'),
        oda.lit_at_s, uyari, bound=peak_pressure_bound(
            oda.core, h, oda.lit_at_s, (oda.charge_at_ignition or {}).get(
                'constant_volume_pressure_Pa'), oda.fuel_source))
    # Geri akış: oda basıncı manifoldu geçince enjektörden ters debi
    dt, ters = ham['numerics']['dt_s'], {}
    for b in net.lumped:
        if isinstance(b, PrimedInjector):
            m = ham['mass_flow_kg_s'][b.name]
            sure = dt * float(np.count_nonzero(m < -1e-9 * np.max(np.abs(m))))
            if sure > 0.0:
                ters[b.name] = sure
    if ters:
        uyari.append(warning_record(
            'transient.reverse_flow',
            'chamber gas pushes back through: ' + ', '.join(
            f'{k} ({1e3 * v:.2f} ms)' for k, v in ters.items())
            + '; the gas that enters the manifold is not tracked, so the '
            'refilling after it is optimistic', duration_s=dict(ters)))
    out.update(injectors=[b for b in net.lumped
                          if isinstance(b, PrimedInjector)],
               reverse_flow_s=ters, history=h, network=ham,
               charge_at_ignition=oda.charge_at_ignition, priming_time_s={
                   b.name: b.primed_at_s for b in net.lumped
                   if isinstance(b, PrimedInjector)
                   and b.dome_volume_m3 > 0.0},
               residence_time_s=oda.residence_time_s,
               in_flight_kg=oda.in_flight_kg)
    # Kapanışta manifoldda kalan sıvı (buhar/temizleme gazı kovuğu dışında)
    out['manifold_residual_kg'] = {
        b.name: (0.0 if b.empty else max(b.capacity_kg - b.density_kg_m3
                 * float(ham['cavity_m3'][b.up][-1]), 0.0))
        for b in net.lumped if isinstance(b, PrimedInjector)
        and b.dome_volume_m3 > 0.0 and b.up in ham['cavity_m3']}
    if net.rotor is not None:
        out['rotor'] = {k: np.array(z) for k, z in zip(
            ('t_s', 'speed_ratio', 'turbine_torque_Nm', 'load_torque_Nm'),
            zip(*net.rotor.history))}
    if shutdown_signal_s is not None:
        out['tail_off'] = (tail_off(out['t_s'], out['thrust_n'],
                                    shutdown_signal_s)
                           if thrust is not None else
                           {'status': 'not_evaluated',
                            'basis': 'no nozzle was supplied'})
    return out


#: Hibritte tek fark yakıtın kaynağıdır (``EngineChamber.fuel_source``).
simulate_hybrid = simulate_liquid


def simulate_solid(core: ChamberCore, *, burn_rate_m_s: Callable,
                   propellant_density_kg_m3: float,
                   burning_area_m2: float, flame_spread_s: float,
                   ignition_lag_s: float, duration_s: float, dt_s: float,
                   design_pressure_Pa: float,
                   igniter_flow_kg_s: Union[float, Callable] = 0.0,
                   igniter_temperature_K: Optional[float] = None,
                   thrust: Optional[NozzleThrust] = None,
                   limit_pressure_Pa: Optional[float] = None) -> Dict:
    """Katı motor: üç evre (SP-8051): gecikme, alev yayılması, dolma.

    Yanan yüzey gecikmeden sonra ``flame_spread_s`` boyunca doğrusal açılır.
    Serbest hacim ve yüzey sabittir (başlatma süresinde yanan kalınlık
    ihmal; ölçüsü ``web_burned_m`` olarak yazılır).
    """
    rho = require_positive(propellant_density_kg_m3,
                           'propellant_density_kg_m3')
    ab = require_positive(burning_area_m2, 'burning_area_m2')
    dt = require_positive(dt_s, 'dt_s', '[s]')
    yay = require_non_negative(flame_spread_s, 'flame_spread_s', '[s]')
    gec = require_non_negative(ignition_lag_s, 'ignition_lag_s', '[s]')
    _, cp, t_ad = core.gas.at(0.0, 1.0)
    t_ig = igniter_temperature_K
    akis = (igniter_flow_kg_s if callable(igniter_flow_kg_s)
            else lambda t: igniter_flow_kg_s)
    n = int(math.ceil(require_positive(duration_s, 'duration_s') / dt))
    kayit = np.empty((n + 1, 5))
    kayit[0] = 0.0, core.p, core.t, 0.0, 0.0
    web, uyari = 0.0, []
    for k in range(1, n + 1):
        t = k * dt
        oran = (0.0 if t < gec else 1.0 if yay == 0.0
                else min(1.0, (t - gec) / yay))
        r = burn_rate_m_s(core.p) if oran > 0.0 else 0.0
        web += r * dt
        w, wi = rho * r * ab * oran, float(akis(t))
        if wi > 0.0 and t_ig is None:
            raise ValueError('the igniter flow needs igniter_temperature_K')
        ek = dict(gas_fuel=w + wi, gas_energy_W=(
            wi * cp * (t_ig - t_ad) if wi > 0.0 else 0.0))

        def fark(p):
            return core.trial(p, dt, **ek)['p'] - p
        # trial(p) p ile azalır: tek kök; kesen yöntemi, sonra ikiye bölme
        ust = core.trial(core.pa, dt, **ek)['p'] + 1.0
        p = brentq(fark, 0.0, ust, xtol=1e-12 * ust, rtol=1e-14)
        d = core.trial(p, dt, **ek)
        core.commit(d)
        kayit[k] = t, d['p'], core.t, w, d['nozzle']
    tutustu = gec if gec <= duration_s else None
    if tutustu is None:
        uyari.append(warning_record(
            'transient.no_ignition', 'the ignition lag is longer than the '
            'simulated time', 'critical'))
    tepe = float(kayit[:, 1].max())
    out = _report(kayit[:, 0], kayit[:, 1], core, thrust,
                  design_pressure_Pa, limit_pressure_Pa,
                  tepe if tutustu is not None else None, tutustu, uyari)
    out['hard_start']['basis'] += ('; a solid grain holds no unburned '
                                   'charge, so the peak is its own bound')
    out['history'] = dict(zip(('t_s', 'pressure_pa', 'temperature_k',
                               'generated_kg_s', 'nozzle_kg_s'), kayit.T))
    out['web_burned_m'] = web
    return out


# ===========================================================================
# Motor yanıtından kurulum (/calculate_liquid, /calculate, /calculate_solid)
# ===========================================================================
def ramp(start_s: float, end_s: float, first: float = 0.0,
         last: float = 1.0) -> Callable[[float], float]:
    """Doğrusal vana hareketi (açıklık = C_d·A oranı)."""
    if end_s < start_s:
        raise ValueError('a valve ramp cannot end before it starts')

    def f(t):
        if t <= start_s:
            return first
        if t >= end_s:
            return last
        return first + (last - first) * (t - start_s) / (end_s - start_s)
    return f


def _missing(girdi: Dict, adlar: Sequence[str]) -> List[str]:
    return [a for a in adlar if girdi.get(a) is None]


def _not_evaluated(eksik: List[str], neden: str) -> Dict:
    return {'status': 'not_evaluated', 'missing': eksik, 'warnings': [],
            'basis': neden + ': ' + ', '.join(eksik)}


#: İsteğe bağlı: ``dead_time_s`` (iki enjektöre aynı ölü zaman).
LIQUID_INPUTS = (
    'line_length_m', 'line_wall_mm', 'ignition_delay_s', 'burn_time_s',
    'oxidizer_dome_volume_m3', 'fuel_dome_volume_m3', 'oxidizer_valve_s',
    'fuel_valve_s')
PUMP_INPUTS = ('rotor_inertia_kg_m2', 'shutoff_power_fraction',
               'shutoff_head_ratio')


def main_chamber_flow(result: Dict) -> Tuple[float, float, float]:
    """Ana odanın (debi [kg/s], Isp [s], Isp'nin ortam basıncı [Pa]).

    Açık çevrimde türbin debisi odadan geçmez; ayrımı ``mass_flow_ledger``
    yayımlar. Basınç beslemeli ve kapalı çevrimde bu blok YOKTUR, çünkü bütün
    debi odadan geçer. Deniz seviyesinde ayrılan nozulun deniz seviyesi
    Isp'si yayımlanmaz; o zaman vakum değerine oturtulur.
    """
    d = result.get('mass_flow_ledger')
    if d:
        m = d['main_injector_mass_flow_kg_s']
        deniz = d.get('main_chamber_isp_sea_level_s')
        vakum = d.get('main_chamber_isp_vacuum_s')
    else:
        m = result['total_mass_flow']
        deniz, vakum = result.get('isp_sea_level'), result.get('isp_vacuum')
    if deniz is not None:
        return m, deniz, P_SEA_LEVEL_PA
    if vakum is None:
        raise ValueError('the motor result publishes no specific impulse')
    return m, vakum, 0.0


def liquid_engine(result: Dict, inputs: Dict, *, mode: str = 'start') -> Dict:
    """Sıvı motor yanıtı + geçici rejim girdileri → çözülmeye hazır ağ.

    ``inputs`` anahtarları ``LIQUID_INPUTS``; pompalıda ``PUMP_INPUTS`` ve
    ``starter`` (t → türbin debisi oranı). Eksik olan varsa
    ``not_evaluated`` ve adları döner. ``mode`` 'shutdown' ise oda yanık,
    vana yasaları kapanıştır.
    """
    from hrma.analysis.liquid_network import feed_circuit
    from hrma.analysis.liquid_network_components import (PressureBoundary,
                                                         Tank,
                                                         resistance_from_drop)
    from hrma.analysis.water_hammer import FLUID_PROPERTIES, wave_speed
    fs = result['detailed_feed_system']
    pompali = bool(fs.get('turbopump_required'))
    eksik = _missing(inputs, LIQUID_INPUTS + (PUMP_INPUTS if pompali else ()))
    if eksik:
        return _not_evaluated(eksik, 'the start transient needs inputs the '
                              'engine result does not contain')
    bar = 1e5
    pc = result['chamber_pressure'] * bar
    at = 0.25 * math.pi * result['throat_diameter'] ** 2
    m_ana, isp_ana, p_isp = main_chamber_flow(result)
    of = result['mixture_ratio']
    debi = {'ox': m_ana * of / (1.0 + of), 'fuel': m_ana / (1.0 + of)}
    pa = inputs.get('ambient_pressure_Pa', P_SEA_LEVEL_PA)
    adlar = {'ox': result['oxidizer_type'], 'fuel': result['fuel_type']}
    gaz = GasModel.from_cea(oxidizer=adlar['ox'], fuel=adlar['fuel'],
                            pressure_Pa=pc, design_mixture_ratio=of,
                            effective_c_star_m_s=pc * at / m_ana) \
        if inputs.get('gas') is None else inputs['gas']
    v = result['component_sizing']['component_dimensions'][
        'chamber_volume'] * 1e-6
    n_mil = None
    if pompali:
        tur = fs['engine_cycle_solution']
        w0 = fs['turbopump_sizing']['turbine']['shaft_speed_rpm'] \
            * 2.0 * math.pi / 60.0
        a = inputs['shutoff_power_fraction']
        pompalar = {}
        for ek, uzun in (('ox', 'oxidizer'), ('fuel', 'fuel')):
            guc = [q['power_W'] for s in tur['shafts'] for q in s['pumps']
                   if q['propellant'] == uzun][0]
            pompalar[f'{ek}_pump'] = dict(
                design_torque_Nm=guc / w0, design_flow_kg_s=debi[ek],
                shutoff_power_fraction=a)
        tork = sum(q['design_torque_Nm'] for q in pompalar.values())
        n_mil = Rotor(inertia_kg_m2=inputs['rotor_inertia_kg_m2'],
                      design_speed_rad_s=w0, design_torque_Nm=tork,
                      turbine_flow_ratio=lambda *_: 0.0, pumps=pompalar,
                      initial_speed_ratio=0.0 if mode == 'start' else 1.0)
    dugum, bag, p_basma = [], [], {}
    for ek in ('ox', 'fuel'):
        d = result['feed_system']['pressure_drops'][
            'oxidizer_line' if ek == 'ox' else 'fuel_line']
        oz = FLUID_PROPERTIES[adlar[ek]]
        rho, cap = oz['density_kg_m3'], d['line_diameter_mm'] / 1e3
        ses, _ = wave_speed(oz['bulk_modulus_Pa'], rho, cap,
                            inputs['line_wall_mm'] / 1e3,
                            inputs.get('line_modulus_Pa', 193e9))
        dusum = dict(filter=(d['filters'] + d['tank_outlet']) * bar,
                     line=d['feed_lines'] * bar, valve=d['main_valve'] * bar,
                     injector=d['injector'] * bar)
        if d.get('regen_jacket'):
            dusum['jacket'] = d['regen_jacket'] * bar
        if inputs.get(f'{ek}_valve_drop_Pa') is not None:
            # Vana düşümü değişirse fark hattan alınır: toplam sabit kalır
            fark = inputs[f'{ek}_valve_drop_Pa'] - dusum['valve']
            dusum['valve'] += fark
            dusum['filter'] -= fark
        p_basma[ek] = pc + sum(dusum.values())
        uzun = 'oxidizer' if ek == 'ox' else 'fuel'
        hareket = inputs[f'{uzun}_valve_s']
        vana = (hareket if callable(hareket) else ramp(*hareket)
                if mode == 'start' else ramp(*hareket, 1.0, 0.0))
        pompa = None
        if pompali:
            p_tank = fs['tank_pressure_bar'] * bar
            h_n = (p_basma[ek] - p_tank) / (rho * G0)
            q_n = debi[ek] / rho
            k0 = inputs['shutoff_head_ratio']
            pompa = dict(head_coefficients=(k0 * h_n, 0.0,
                                            -(k0 - 1.0) * h_n / q_n ** 2),
                         speed=n_mil)
            kaynak = Tank(f'{ek}_tank', p_tank, rho)
        else:
            kaynak = PressureBoundary(f'{ek}_tank', p_basma[ek])
        c = feed_circuit(
            name=ek, mass_flow_kg_s=debi[ek], density_kg_m3=rho,
            wave_speed_m_s=ses, line_length_m=inputs['line_length_m'],
            line_diameter_m=cap, parallel_lines=int(d['n_parallel_lines']),
            drops_Pa=dusum, source=kaynak, chamber='chamber',
            manifold_volume_m3=max(inputs[f'{uzun}_dome_volume_m3'], 1e-6),
            pump=pompa, valve_opening=vana)
        hacim = inputs[f'{uzun}_dome_volume_m3']
        for nd in c['nodes']:
            if mode == 'shutdown' and nd.name == f'{ek}_manifold':
                nd = Junction(nd.name, nd.volume_m3, nd.wave_speed_m_s,
                              inputs.get(f'{uzun}_purge_pressure_Pa')
                              or oz['vapor_pressure_Pa'], rho)
            dugum.append(nd)
        for b in c['links']:
            if b.name == c['injector']:
                b = PrimedInjector(b.name, b.up, b.down, resistance_from_drop(
                    dusum['injector'], debi[ek]), rho, hacim,
                    filled_kg=0.0 if mode == 'start' else rho * hacim,
                    one_way=mode != 'start')
            bag.append(b)
    if pompali:
        b_gg = inputs.get('generator_injector_fraction', 0.0)
        ac = inputs.get('generator_valve') or (
            ramp(0.0, 0.0) if mode == 'start'
            else ramp(*inputs['oxidizer_valve_s'], 1.0, 0.0))
        dis = {f'{ek}_discharge': p for ek, p in p_basma.items()}
        starter = inputs.get('starter') or (lambda t: 0.0)

        def oran(t, p, n):
            # Üreteç: p_basma = (1-b)·r + b·r² (boğulmuş türbin + enjektör)
            z = max(min(p[k] / q for k, q in dis.items()), 0.0)
            r = z if b_gg <= 0.0 else (
                (b_gg - 1.0 + math.sqrt((1.0 - b_gg) ** 2 + 4.0 * b_gg * z))
                / (2.0 * b_gg))
            return ac(t) * r + starter(t)
        n_mil.ratio = oran
    ortak = dict(volume_m3=v, throat_area_m2=at, gas=gaz,
                 ambient_pressure_Pa=pa, burn_time_s=inputs['burn_time_s'],
                 retention=inputs.get('retention', 1.0),
                 heat_loss_W=inputs.get('heat_loss_W', 0.0))
    r, cp, t_ad = gaz.at(of, 1.0)
    c_y = pc * at / m_ana
    oda = EngineChamber(
        'chamber', at, c_y, v * c_y / (at * r * t_ad),
        ({'ox_injector': inputs['dead_time_s'],
          'fuel_injector': inputs['dead_time_s']}
         if inputs.get('dead_time_s') else {}), pa, 0.0,
        core=ChamberCore(**ortak), oxidizer_links=('ox_injector',),
        fuel_links=('fuel_injector',), ignition=(None if mode != 'start' else
        Ignition(delay_s=inputs['ignition_delay_s'],
                 **inputs.get('igniter', {}))))
    net = EngineNetwork(dugum + [oda], bag, n_mil)
    out = {'status': 'ok', 'network': net, 'chamber': oda,
           'design_pressure_Pa': pc, 'design_flows_kg_s': debi,
           # Ana odanın itkisi: türbin egzozu bu nozuldan geçmez
           'thrust': anchored_thrust(
               gamma=result['gamma'], area_ratio=result['expansion_ratio'],
               throat_area_m2=at, ambient_pressure_Pa=pa,
               anchor_pressure_Pa=pc, anchor_thrust_N=m_ana * G0 * isp_ana,
               anchor_ambient_Pa=p_isp)}
    if mode != 'start':
        s = steady_burning(net, oda, guess=m_ana)
        oda.core = ChamberCore.burning(
            pressure_Pa=s['pressure_Pa']['chamber'],
            mixture_ratio=s['mixture_ratio'],
            flows_kg_s=(s['oxidizer_kg_s'], s['fuel_kg_s']), **ortak)
        out['initial'] = s
    return out


HYBRID_INPUTS = (
    'line_length_m', 'line_diameter_mm', 'line_wall_mm', 'line_drop_Pa',
    'valve_drop_Pa', 'oxidizer_dome_volume_m3', 'oxidizer_valve_s',
    'burn_time_s', 'ignition_delay_s')


def hybrid_engine(motor: Dict, inputs: Dict, *, mode: str = 'start') -> Dict:
    """Hibrit yanıtın ``motor`` bloğu + girdiler → tek devreli ağ.

    ``ignition_delay_s`` ateşleyicinin açılışından yakıt yüzeyinin
    pirolize başlamasına kadardır (``heating_time`` ile hesaplanabilir).
    Oksitleyici tek fazlı sıvı sayılır: doymuş N₂O'da bu ilk dolum için
    iyimserdir (uyarı yazılır).
    """
    from hrma.analysis.liquid_network import feed_circuit
    from hrma.analysis.liquid_network_components import (PressureBoundary,
                                                         resistance_from_drop)
    from hrma.analysis.water_hammer import FLUID_PROPERTIES, wave_speed
    eksik = _missing(inputs, HYBRID_INPUTS)
    if eksik:
        return _not_evaluated(eksik, 'the start transient needs inputs the '
                              'hybrid result does not contain')
    pc, at = motor['chamber_pressure'] * 1e5, motor['throat_area']
    ox, yk = motor['mdot_ox'], motor['mdot_f']
    pa = inputs.get('ambient_pressure_Pa', P_SEA_LEVEL_PA)
    c_y = pc * at / (ox + yk)
    gaz = inputs.get('gas') or GasModel.constant(
        c_star_m_s=c_y, gamma=motor['gamma'],
        molar_mass=motor['molecular_weight'],
        mixture_ratio=motor['of_ratio'])
    adi = inputs.get('oxidizer', 'n2o')
    oz = FLUID_PROPERTIES[adi]
    rho, cap = oz['density_kg_m3'], inputs['line_diameter_mm'] / 1e3
    ses, _ = wave_speed(oz['bulk_modulus_Pa'], rho, cap,
                        inputs['line_wall_mm'] / 1e3,
                        inputs.get('line_modulus_Pa', 193e9))
    p_tank = motor['injector_design']['feed_pressure_bar'] * 1e5
    dusum = dict(line=inputs['line_drop_Pa'], valve=inputs['valve_drop_Pa'])
    dusum['injector'] = p_tank - pc - sum(dusum.values())
    if dusum['injector'] <= 0.0:
        raise ValueError('the line and valve drops leave no injector drop')
    hareket = inputs['oxidizer_valve_s']
    c = feed_circuit(
        name='ox', mass_flow_kg_s=ox, density_kg_m3=rho, wave_speed_m_s=ses,
        line_length_m=inputs['line_length_m'], line_diameter_m=cap,
        parallel_lines=1, drops_Pa=dusum, chamber='chamber',
        source=PressureBoundary('ox_tank', p_tank),
        manifold_volume_m3=max(inputs['oxidizer_dome_volume_m3'], 1e-6),
        valve_opening=(hareket if callable(hareket) else ramp(*hareket)
                       if mode == 'start' else ramp(*hareket, 1.0, 0.0)))
    hacim = inputs['oxidizer_dome_volume_m3']
    dugum = []
    for nd in c['nodes']:
        if mode == 'shutdown' and nd.name == 'ox_manifold':
            # Doymuş oksitleyici manifoldda zaten kaynama sınırındadır:
            # kovuk basıncı kararlı manifold basıncını aşamaz
            nd = Junction(nd.name, nd.volume_m3, nd.wave_speed_m_s, inputs.get(
                'manifold_vapor_pressure_Pa') or min(
                    oz['vapor_pressure_Pa'],
                    (pc + dusum['injector']) * (1.0 - 1e-6)), rho)
        dugum.append(nd)
    bag = [b if b.name != c['injector'] else PrimedInjector(
        b.name, b.up, b.down, resistance_from_drop(dusum['injector'], ox),
        rho, hacim, filled_kg=0.0 if mode == 'start' else rho * hacim,
        one_way=mode != 'start')
        for b in c['links']]
    d0, boy = motor['port_diameter_initial'], motor['grain_length']
    port = 0.25 * math.pi * d0 ** 2 * motor['port_count']
    yuzey = math.pi * d0 * boy * motor['port_count']
    # V310 G3: port düzeni olan motorda kesit düzenin kendisidir.
    duzen = (motor.get('grain_design') or {}).get('port_layout') or {}
    if duzen.get('flow_area_initial_m2'):
        port = duzen['flow_area_initial_m2']
        yuzey = duzen['burning_area_initial_m2']
    n = motor['of_shift']['regulated']['regression_exponent_n']
    hiz = motor['regression_rate']
    yakit = HybridFuel(
        coefficient=hiz / (ox / port) ** n, exponent=n,
        density_kg_m3=yk / (hiz * yuzey),
        burning_area_m2=yuzey,
        port_area_m2=port, diffusivity_m2_s=inputs.get('fuel_diffusivity'),
        initial_rate_m_s=0.0 if mode == 'start' else hiz)
    v = motor['chamber_volume_actual_m3']
    ortak = dict(volume_m3=v, throat_area_m2=at, gas=gaz,
                 ambient_pressure_Pa=pa, burn_time_s=inputs['burn_time_s'],
                 heat_loss_W=inputs.get('heat_loss_W', 0.0))
    r, _, t_ad = gaz.at(motor['of_ratio'], 1.0)
    oda = EngineChamber(
        'chamber', at, c_y, v * c_y / (at * r * t_ad), {}, pa, 0.0,
        core=ChamberCore(**ortak), oxidizer_links=('ox_injector',),
        fuel_source=yakit, ignition=(None if mode != 'start' else Ignition(
            delay_s=inputs['ignition_delay_s'], delay_from_igniter=True,
            **inputs.get('igniter', {}))))
    net = EngineNetwork(dugum + [oda], bag)
    out = {'status': 'ok', 'network': net, 'chamber': oda, 'fuel': yakit,
           'design_pressure_Pa': pc,
           'design_flows_kg_s': {'ox': ox, 'fuel': yk},
           'warnings': [warning_record(
               'transient.single_phase_oxidizer', 'the oxidizer is treated as '
               'a single-phase liquid; a saturated oxidizer flashes in the '
               'line and in the empty dome, which slows the filling')]
           if adi == 'n2o' else [],
           'thrust': anchored_thrust(
               gamma=motor['gamma'], area_ratio=motor['expansion_ratio'],
               throat_area_m2=at, ambient_pressure_Pa=pa,
               anchor_pressure_Pa=pc, anchor_thrust_N=motor['thrust'])}
    if mode != 'start':
        s = steady_burning(net, oda, guess=ox, fuel=yakit)
        oda.core = ChamberCore.burning(
            pressure_Pa=s['pressure_Pa']['chamber'],
            mixture_ratio=s['mixture_ratio'],
            flows_kg_s=(s['oxidizer_kg_s'], 0.0), **ortak)
        out['initial'] = s
    return out


SOLID_INPUTS = ('ignition_lag_s', 'flame_spread_s', 'igniter_flow_kg_s',
                'igniter_temperature_K')


def solid_engine(result: Dict, inputs: Dict) -> Dict:
    """Katı motor yanıtı + ateşleyici girdileri → başlatma sonucu.

    Yanma hızı motorun rejim tablosudur (r [mm/s] = a·p[MPa]^n). Motorun
    t = 0'daki düzeltmeleri (erozif vb.) tek çarpana indirgenir: yayımlanan
    debi / (ρ·A_b·r); çarpan sonuçta ``burn_rate_multiplier`` olarak yazılır.
    """
    eksik = _missing(inputs, SOLID_INPUTS)
    if eksik:
        return _not_evaluated(eksik, 'the ignition transient needs inputs '
                              'the solid motor result does not contain')
    ce = result['thrust_curve']
    ab, m0, p0 = ce['burn_area'][0], ce['mass_flow'][0], ce['pressure'][0]
    at = 0.25 * math.pi * (result['throat_diameter'] / 1e3) ** 2
    pa = inputs.get('ambient_pressure_Pa', P_SEA_LEVEL_PA)
    rho = result['density']
    # Tek aralıklı yasada (ör. APCP) yanıt rejim tablosu yayımlamaz
    rejim = (result.get('burn_rate_law') or {}).get('regimes')
    if not rejim:
        a, n = result['burn_rate_coefficient'], result['burn_rate_exponent']

        def yasa(p):
            return a * (p / 1e5) ** n
    else:
        def yasa(p):
            x = p / 1e6
            for q in rejim:
                if x <= q['p_max_mpa']:
                    break
            # Tablonun altında ilk rejim sürdürülür (ateşleme basıncı)
            return q['a'] * max(x, 1e-6) ** q['n'] / 1e3
    carpan = m0 / (rho * ab * yasa(p0 * 1e5))
    gaz = GasModel.constant(
        c_star_m_s=p0 * 1e5 * at / m0, gamma=result['gamma'],
        molar_mass=result['thermochemistry']['molecular_weight'])
    core = ChamberCore(
        volume_m3=result['grain_design']['case_free_volume_l'] * 1e-3,
        throat_area_m2=at, gas=gaz, ambient_pressure_Pa=pa,
        heat_loss_W=inputs.get('heat_loss_W', 0.0))
    itki = anchored_thrust(
        gamma=result['gamma'], area_ratio=result['expansion_ratio'],
        throat_area_m2=at, ambient_pressure_Pa=pa,
        anchor_pressure_Pa=p0 * 1e5, anchor_thrust_N=ce['thrust'][0])
    teta = core.v / (at * float(vandenkerckhove(result['gamma']))
                     * math.sqrt(gaz.r[0] * gaz.t_ad[0]))
    out = simulate_solid(
        core, burn_rate_m_s=lambda p: carpan * yasa(p),
        propellant_density_kg_m3=rho, burning_area_m2=ab,
        flame_spread_s=inputs['flame_spread_s'],
        ignition_lag_s=inputs['ignition_lag_s'],
        igniter_flow_kg_s=inputs['igniter_flow_kg_s'],
        igniter_temperature_K=inputs['igniter_temperature_K'],
        duration_s=inputs.get('duration_s', inputs['ignition_lag_s']
                              + inputs['flame_spread_s'] + 40.0 * teta),
        dt_s=inputs.get('dt_s', teta / 50.0), design_pressure_Pa=p0 * 1e5,
        thrust=itki, limit_pressure_Pa=inputs.get('limit_pressure_Pa'))
    out['burn_rate_multiplier'] = carpan
    out['residence_time_s'] = teta
    return out
