"""N₂O kendinden basınçlı tank — DENGE DIŞI iki düğümlü boşalma modeli.

Üründeki ``tank_blowdown.N2OTankBlowdown`` tankı tek sıcaklıkta, her an doygun
sayar. Gerçekte sıvı, basınç düşerken hemen kaynamaz: kızgın (superheated)
kalır, basınç doymanın altına iner (çukur), kabarcıklar büyüyünce buharlaşma
yetişir ve basınç toparlanır; sıvı bitince uzun bir buhar kuyruğu kalır. Bu
modül o süreci iki düğümle (sıvı havuzu, buhar) çözer.

MODEL
-----
Durum: ``m_l, U_l, V_l`` (sıvı), ``m_v, U_v`` (buhar; kabarcıklar dahil),
``V_b`` (havuz içindeki kabarcık hacmi), isteğe bağlı duvar enerjileri ve
basınçlandırma gazı. İki düğüm aynı basınçtadır; sıcaklıkları farklıdır.

* Kütle/enerji: açık sistem birinci yasası, her düğüm için
  ``dU/dt = Σ ṁ_i h_i + Q − P dV/dt``. ``P dV`` işi iki düğümde ters
  işaretlidir ve toplamda birebir gider: toplam kütle ve enerji integratörün
  doğrusal değişmezidir.
* Hacim: ``V_l + V_v = V`` ve ``P_l = P_v`` kısıtının türevinden ``dV_l/dt``.
* Hâl denklemi: CoolProp ``NitrousOxide`` (Lemmon & Span 2006), yani
  ``tank_blowdown.N2OSaturation`` ile AYNI kaynak. Kızgın sıvı ve aşırı
  soğumuş buhar aynı Helmholtz denkleminin yarı kararlı dalından okunur.

Buharlaşma kapanışları (``EvaporationClosure``):

``bubble``  Kabarcık nüfusu: birim sıvı hacminde ``n`` kabarcık (TEK serbest
    sayı), yarıçap ısı yayınımıyla büyür. Büyüme katsayısı Labuntsov
    yaklaşımı (Scriven 1959 tam çözümünün iki sınırını tam verir; testte tam
    çözümle karşılaştırılır), yükselen kabarcıkta Ranz & Marshall 1952.
    Kabarcıklar havuzu sürüklenme akısıyla (Harmathy 1960 uç hızı) terk eder.
``surface``  Zilliac & Karabeyoglu (AIAA 2005-3549) yaklaşımı: serbest
    yüzeyde doğal taşınım, ampirik ``E`` çarpanıyla. Bildirinin metnine
    ulaşılamadı (ücretli); yöntem Szymborski & Kardaś 2022 §1.1'deki
    aktarımdan yazıldı.
``relaxation``  ``ṁ = m_l c_p (T_l − T_s)/(h_fg τ)``; τ → 0 DENGE sınırıdır.

Buhar tarafı: genleşen buhar doyma altına soğuyunca ``fog_time_s`` ile
yoğuşur (Casalino & Pastrone'un "buhar doygun kalır" varsayımı τ → 0
sınırıdır; aktarım yine Szymborski & Kardaş 2022).

Taşınım özellikleri CoolProp'ta N₂O için YOKTUR; NBS Technical Note 693
(Hanley 1977) Tablo 6 (doymuş sıvı) ve Eş. 31 / Tablo 1 (seyreltik gaz)
kullanılır. Kaynağın kendi belirsizliği: viskozite ±%6, ısıl iletkenlik ±%8
(kritik bölgede ±%20).

SINIRLAR
--------
* Havuz tek sıcaklıktadır; istenirse başlangıç tabakalaşması karışmasız üst
  sınırıyla taşınır (``liquid_stratification_k``). Kabarcık boyu tektir.
* Kritik noktanın üstü ve üçlü noktanın altı hesaplanmaz (fail-closed).
* Buhar taşınım özellikleri seyreltik gaz değeridir (yoğunluk düzeltmesi yok).
* Basınçlandırma gazı Dalton karışımıdır; sıvıda çözünme yok. Sıvı bitince
  gaz ve N₂O buharı donmuş bileşimle birlikte çıkar. Gazlı tankta ağızdaki
  iki fazlı akış ayrık fazlıdır (``InjectorFeed._separated``).
* İki fazlı çıkış (``TankOutlet``) isteğe bağlıdır; tek boyutlu yüzey
  yüksekliğine ve yatay boruda ölçülmüş kol bağıntılarına dayanır.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np

from hrma.constants import G_0 as G0
from hrma.analysis.tank_blowdown import (N2O_P_TRIPLE, N2O_T_CRIT,
                                         N2O_T_TRIPLE)

try:
    import CoolProp.CoolProp as _CP
    COOLPROP_AVAILABLE = True
except ImportError:  # pragma: no cover - paket CoolProp'u taşır
    _CP = None
    COOLPROP_AVAILABLE = False

FLUID = 'NitrousOxide'

#: Tek düğümlü kuyruğa geçişte sıvının ilk sıvıya oranı (sayısal eşik).
LIQUID_EXHAUSTED_FRACTION = 1e-4
#: Kabarcık tohum yarıçapı [m]. R² zamanla doğrusal büyüdüğü için sonuç
#: tohuma duyarsızdır (duyarlılık testte ölçülür).
BUBBLE_SEED_RADIUS_M = 1.0e-5
#: Basınç eşitliği kısıtının sayısal düzeltme hızı [1/s] (Baumgarte).
_PRESSURE_RELAXATION_1_S = 200.0

#: Akış bitişi: tank basıncı geri basıncın bu katına inince. Tank geri
#: basınca √ΔP ile teğet yaklaşır; tam eşitlikte olay kökü belirsizdir.
_BACK_PRESSURE_MARGIN = 1.0 + 1e-5

# --- Taşınım özellikleri: NBS TN 693 (Hanley 1977) ------------------------
_LBM_FT_S = 1.4881639   # lbm/(ft·s) -> Pa·s
_BTU_HR_FT_F = 1.7307347  # BTU/(hr·ft·°F) -> W/(m·K)
# Tablo 6 — doymuş sıvı: T [°R], η [lbm/(ft·s)], λ [BTU/(hr·ft·°F)]
_NBS_T6 = np.array([
    (332.64, 2.5188e-4, .11312), (359.68, 1.9866e-4, .10210),
    (409.66, 1.3464e-4, .084157), (419.67, 1.2516e-4, .080840),
    (437.67, 1.0998e-4, .075034), (455.67, 9.6711e-5, .069392),
    (464.67, 9.0656e-5, .066617), (473.67, 8.4921e-5, .063863),
    (482.67, 7.9464e-5, .061126), (491.67, 7.4250e-5, .058405),
    (500.67, 6.8980e-5, .055536), (509.67, 6.3901e-5, .052725),
    (518.67, 5.8956e-5, .050018), (527.67, 5.4078e-5, .047495),
    (536.67, 4.9158e-5, .045266), (545.67, 4.4106e-5, .043498),
    (555.57, 3.8150e-5, .042357)])
_NBS_TK = _NBS_T6[:, 0] / 1.8
_NBS_MU = _NBS_T6[:, 1] * _LBM_FT_S
_NBS_K = _NBS_T6[:, 2] * _BTU_HR_FT_F
# Tablo 1 — seyreltik gaz, Eş. 31: Σ c_i T^((i-4)/3), i = 1..9 (T^-1 … T^5/3)
_NBS_GV = (.2546211337e7, -.1670382040e7, .2898185505e6, .3474760268e5,
           -.1674096936e5, .1445438546e4, .8767956930e2, -.1932828150e2,
           .7959594290)
_NBS_GT = (-.1550251226e7, .9682908726e6, -.2120883669e6, .1779303821e5,
           -.9793550977e3, .3480491811e3, -.6424000898e2, .4582750314e1,
           -.1120206739)


def liquid_transport(T_K: float) -> Dict[str, float]:
    """Doymuş sıvı N₂O viskozitesi ve ısıl iletkenliği (NBS TN 693 Tablo 6).

    Tablo 184,8–308,65 K arasıdır; dışında sayı üretilmez."""
    T = float(T_K)
    if not _NBS_TK[0] <= T <= _NBS_TK[-1]:
        raise ValueError(
            f'{T:.2f} K is outside the saturated-liquid N2O transport table '
            f'[{_NBS_TK[0]:.1f}, {_NBS_TK[-1]:.1f}] K (NBS TN 693, Table 6)')
    return {'mu_pa_s': float(np.interp(T, _NBS_TK, _NBS_MU)),
            'k_w_mk': float(np.interp(T, _NBS_TK, _NBS_K))}


def dilute_gas_transport(T_K: float) -> Dict[str, float]:
    """Seyreltik N₂O gazı η ve λ (NBS TN 693 Eş. 31, Tablo 1; 180–900 K)."""
    T = float(T_K)
    if not 180.0 <= T <= 900.0:
        raise ValueError(f'{T:.2f} K is outside 180-900 K (NBS TN 693 Eq. 31)')
    c = T ** (1.0 / 3.0)
    p = [c ** k for k in range(-3, 6)]
    return {'mu_pa_s': sum(a * b for a, b in zip(_NBS_GV, p)) * 1e-7,
            'k_w_mk': sum(a * b for a, b in zip(_NBS_GT, p)) * 1e-3}


# --- Kabarcık büyümesi ------------------------------------------------------

def bubble_growth_beta(jakob: float) -> float:
    """R = 2β√(αt) büyüme katsayısı — Labuntsov yaklaşımı.

    β = √(3/π)·Ja·[1 + ½(π/6Ja)^(2/3) + π/6Ja]^½.  İki sınır tam çözümle
    (Scriven, Chem. Eng. Sci. 10, 1959) özdeştir: Ja → ∞'da Plesset–Zwick
    √(3/π)Ja, Ja → 0'da yarı kararlı √(Ja/2). Labuntsov'un özgün metni
    okunmadı ("kaynak doğrulanmadı"); bağıntı ``scriven_beta`` ile sınanır.
    """
    ja = float(jakob)
    if ja <= 0.0:
        return 0.0
    s = math.pi / (6.0 * ja)
    return math.sqrt(3.0 / math.pi) * ja * math.sqrt(
        1.0 + 0.5 * s ** (2.0 / 3.0) + s)


def scriven_beta(jakob: float) -> float:
    """Scriven tam çözümü (ρ_v ≪ ρ_l sınırı), sayısal kök. Yalnız sınama için.

    Ja = 2β² ∫₀¹ exp(−β²[(1−ζ)^−2 − 2ζ − 1]) dζ."""
    from scipy.integrate import quad
    from scipy.optimize import brentq

    def ja_of(b):
        f = lambda z: math.exp(-b * b * ((1.0 - z) ** -2 - 2.0 * z - 1.0)) \
            if z < 1.0 else 0.0
        return 2.0 * b * b * quad(f, 0.0, 1.0, epsabs=1e-13, epsrel=1e-11,
                                  limit=400)[0]
    ja = float(jakob)
    hi = 2.0 * bubble_growth_beta(ja) + 1e-9
    return float(brentq(lambda b: ja_of(b) - ja, 1e-9, hi, xtol=1e-12))


def bubble_rise_velocity(sigma, rho_l, rho_v, g=G0) -> float:
    """Çarpık (distorted) kabarcık uç hızı: 1,53(σgΔρ/ρ_l²)^¼ (Harmathy 1960,
    AIChE J. 6:281)."""
    return 1.53 * (max(sigma, 0.0) * g * max(rho_l - rho_v, 0.0)
                   / rho_l ** 2) ** 0.25


# --- Girdiler ---------------------------------------------------------------

@dataclass(frozen=True)
class EvaporationClosure:
    """Sıvı → buhar geçişinin kapanışı.

    kind: ``bubble`` | ``surface`` | ``relaxation``.
    bubble_number_per_m3: ``bubble`` için birim sıvı hacmindeki kabarcık sayısı.
        Varsayılan değer Zilliac–Karabeyoglu deneyi "Case 2"ye oturtulmuştur;
        ayrıntı kanıt dizinindeki ``dogrulama.json``.
    enhancement: ``surface`` için E çarpanı (kaynak yalnız mertebeyi verir: 1e3).
    relaxation_time_s: ``relaxation`` için τ.
    fog_time_s: aşırı soğumuş buharın yoğuşma süresi.
    """
    kind: str = 'bubble'
    bubble_number_per_m3: Optional[float] = None
    enhancement: Optional[float] = None
    relaxation_time_s: Optional[float] = None
    fog_time_s: float = 0.02

    def __post_init__(self):
        need = {'bubble': 'bubble_number_per_m3', 'surface': 'enhancement',
                'relaxation': 'relaxation_time_s'}
        if self.kind not in need:
            raise ValueError(f'unknown evaporation closure {self.kind!r}')
        v = getattr(self, need[self.kind])
        if v is None or not math.isfinite(v) or v <= 0.0:
            raise ValueError(f"closure '{self.kind}' needs a positive "
                             f'{need[self.kind]}')
        if not (math.isfinite(self.fog_time_s) and self.fog_time_s > 0.0):
            raise ValueError('fog_time_s must be positive')

    @classmethod
    def equilibrium(cls, tau_s=1e-5):
        """Denge sınırı: iki yöndeki geçiş de τ ile (çok hızlı)."""
        return cls(kind='relaxation', relaxation_time_s=tau_s,
                   fog_time_s=tau_s)


@dataclass(frozen=True)
class TankWall:
    """Isıl kütleli duvar (tek boyutlu, iki parçalı: ıslak/kuru)."""
    mass_kg: float
    specific_heat_j_kgk: float
    inner_area_m2: float
    initial_temperature_k: Optional[float] = None  # None: akışkanla aynı

    def __post_init__(self):
        for n in ('mass_kg', 'specific_heat_j_kgk', 'inner_area_m2'):
            v = getattr(self, n)
            if not (math.isfinite(v) and v > 0.0):
                raise ValueError(f'wall {n} must be positive')


# --- Drenaj ağzı: gaz emme altında iki fazlı çıkış --------------------------

#: Durgun tankta dipten boşalma, gaz emme başlangıcı (Lubin & Springer,
#: J. Fluid Mech. 29:385, 1967). Tam metin okunmadı; katsayı ``sivi_tank``
#: kulvarında türetimle denetlendi.
PULL_THROUGH_COEFFICIENT = 0.69
#: Yukarı bakan ağza sıvı sürüklenmesinin başlangıcı: h_b = 1,67·ṁ_g^0,4 /
#: (g ρ_g Δρ)^0,2 (Smoglie & Reimann, Int. J. Multiphase Flow 12:609, 1986;
#: RELAP5/MOD3 el kitabı NUREG/CR-5535 "horizontal stratification
#: entrainment"). KAYNAK DOĞRULANMADI: iki belgenin de metnine ulaşılamadı,
#: bağıntı ve katsayılar bilinen biçimleriyle yazıldı.
ENTRAINMENT_COEFFICIENT = 1.67


def pull_through_quality(level_ratio, rho_l, rho_g):
    """Dipteki ağızda karışım kalitesi; R = yükseklik / gaz emme yüksekliği.

    x = X₀^(2,5R)·[1 − ½R(1+R)·X₀^(1−R)]^½, X₀ = 1,15/(1 + √(ρ_l/ρ_g)).
    R ≥ 1: 0 (yalnız sıvı), R = 0: 1 (yalnız buhar). Smoglie & Reimann'ın
    aşağı bakan kol bağıntısı (yatay boruda ölçülmüş; tank için aktarım
    KABUL). Kaynak doğrulanmadı: bkz. ``ENTRAINMENT_COEFFICIENT``."""
    R = float(level_ratio)
    if R >= 1.0:
        return 0.0
    if R <= 0.0:
        return 1.0
    x0 = min(1.15 / (1.0 + math.sqrt(rho_l / rho_g)), 1.0)
    return x0 ** (2.5 * R) * math.sqrt(max(
        1.0 - 0.5 * R * (1.0 + R) * x0 ** (1.0 - R), 0.0))


def entrainment_quality(gap_ratio):
    """Yüzeyin ÜSTÜNDEKİ (yukarı bakan) ağızda kalite: R^(3,25(1−R)²).

    R = ağız–yüzey aralığı / sürüklenme başlangıç aralığı. R ≥ 1: 1 (yalnız
    buhar), R → 0: 0 (ağız sıvıya değiyor). Kaynak doğrulanmadı."""
    R = float(gap_ratio)
    if R >= 1.0:
        return 1.0
    if R <= 0.0:
        return 0.0
    return R ** (3.25 * (1.0 - R) ** 2)


def _segment_area(h, D):
    """Yatay silindirde h derinliğindeki sıvının kesit alanı."""
    h = min(max(h, 0.0), D)
    a = 2.0 * math.acos(1.0 - 2.0 * h / D)
    return D * D / 8.0 * (a - math.sin(a))


@dataclass(frozen=True)
class TankOutlet:
    """Drenaj ağzının yeri ve tankın yönü.

    orientation: ``vertical`` (eksen düşey, düz dip) | ``horizontal``.
    lip_height_m: ağız kenarının tank dibinden yüksekliği. 0: dipten çıkış
        (gaz emme bağıntısı). > 0: dik boru ya da çıkıntılı bağlantı; yüzey
        ağzın altına inince buhar sıvıyı sürükler, aralık büyüyünce
        sürüklenme biter ve kalan sıvı tankta kalır.
    Ağız sıvının altındayken dik boruda gaz emme sayılmaz (basitleştirme).
    """
    orientation: str = 'vertical'
    lip_height_m: float = 0.0
    onset_coefficient: float = PULL_THROUGH_COEFFICIENT
    entrainment_coefficient: float = ENTRAINMENT_COEFFICIENT

    def __post_init__(self):
        if self.orientation not in ('vertical', 'horizontal'):
            raise ValueError(f'unknown tank orientation {self.orientation!r}')
        if not (math.isfinite(self.lip_height_m) and self.lip_height_m >= 0.0):
            raise ValueError('lip_height_m cannot be negative')
        for n in ('onset_coefficient', 'entrainment_coefficient'):
            if not getattr(self, n) > 0.0:
                raise ValueError(f'{n} must be positive')

    def level_m(self, pool_volume_m3, tank_volume_m3, D):
        """Havuz hacminden (kabarcıklar dahil) yüzey yüksekliği."""
        A = math.pi / 4.0 * D * D
        f = min(max(pool_volume_m3 / tank_volume_m3, 0.0), 1.0)
        if self.orientation == 'vertical':
            return f * tank_volume_m3 / A
        if f in (0.0, 1.0):
            return f * D
        from scipy.optimize import brentq
        return brentq(lambda h: _segment_area(h, D) - f * A, 0.0, D,
                      xtol=1e-15 * D, rtol=1e-14)

    def pool_volume_m3(self, level_m, tank_volume_m3, D):
        """``level_m`` işlevinin tersi."""
        A = math.pi / 4.0 * D * D
        if self.orientation == 'vertical':
            return A * level_m
        return tank_volume_m3 * _segment_area(level_m, D) / A

    def surface_area_m2(self, level_m, tank_volume_m3, D):
        A = math.pi / 4.0 * D * D
        if self.orientation == 'vertical':
            return A
        h = min(max(level_m, 1e-4 * D), (1.0 - 1e-4) * D)
        return 2.0 * tank_volume_m3 / A * math.sqrt(h * (D - h))

    def target(self, level_m, mdot, x, rho_l, rho_g, g):
        """→ (yarı kararlı kalite, tepki süresi [s]).

        Başlangıç yükseklikleri o anki sıvı (dip) ya da buhar (dik boru)
        debisiyle; yüzeyin tepki süresi √(h_b/g)."""
        dr = rho_l - rho_g
        if self.lip_height_m <= 0.0:
            q = max((1.0 - x) * mdot, 1e-9) / rho_l
            hb = self.onset_coefficient * (q * q * rho_l / (g * dr)) ** 0.2
            return (pull_through_quality(level_m / hb, rho_l, rho_g),
                    math.sqrt(hb / g))
        gap = self.lip_height_m - level_m
        hb = self.entrainment_coefficient * max(x * mdot, 1e-9) ** 0.4 / (
            g * rho_g * dr) ** 0.2
        # ağız yeni açılırken x → 0 ve h_b → 0: aralık oranı toplam debiyle
        # hesaplanan başlangıç aralığından küçük tutulmaz
        hb = max(hb, 0.25 * self.entrainment_coefficient * mdot ** 0.4
                 / (g * rho_g * dr) ** 0.2)
        return entrainment_quality(gap / hb), math.sqrt(max(hb, 1e-3) / g)


class TankStateError(ValueError):
    """Durum fiziksel zarfın dışında; sayı üretilmez."""


class _Eos:
    """CoolProp HEOS sarmalayıcısı: (T, ρ) doğrudan, yarı kararlı dal dahil."""

    def __init__(self, fluid=FLUID):
        if not COOLPROP_AVAILABLE:
            raise RuntimeError('CoolProp is required for the non-equilibrium '
                               'N2O tank model; no table fallback exists for '
                               'metastable states')
        self.liq = _CP.AbstractState('HEOS', fluid)
        self.liq.specify_phase(_CP.iphase_liquid)
        self.gas = _CP.AbstractState('HEOS', fluid)
        self.gas.specify_phase(_CP.iphase_gas)
        self.sat = _CP.AbstractState('HEOS', fluid)
        self.any = _CP.AbstractState('HEOS', fluid)

    @staticmethod
    def solve_T(st, rho, u, T0):
        """u(T, ρ) = u → T (Newton; c_v > 0 olduğundan kök tek)."""
        T = T0
        for _ in range(60):
            st.update(_CP.DmassT_INPUTS, rho, T)
            dT = (u - st.umass()) / st.cvmass()
            if abs(dT) > 15.0:
                dT = math.copysign(15.0, dT)
            T += dT
            if not 120.0 < T < 1500.0:
                raise TankStateError(f'temperature inversion left the EOS '
                                     f'range (rho={rho:.4g}, u={u:.6g})')
            if abs(dT) < 1e-10 * T:
                break
        st.update(_CP.DmassT_INPUTS, rho, T)
        return T

    def saturation_at_p(self, p):
        if not N2O_P_TRIPLE < p < self.sat.p_critical() * 0.9999:
            raise TankStateError(f'{p / 1e5:.3f} bar has no N2O saturation '
                                 'state (triple point 0.878 bar, critical '
                                 'point 72.45 bar)')
        s = self.sat
        s.update(_CP.PQ_INPUTS, p, 0.0)
        return {'T': s.T(), 'h_l': s.saturated_liquid_keyed_output(_CP.iHmass),
                'h_v': s.saturated_vapor_keyed_output(_CP.iHmass),
                'rho_l': s.saturated_liquid_keyed_output(_CP.iDmass),
                'rho_v': s.saturated_vapor_keyed_output(_CP.iDmass),
                'sigma': s.surface_tension()}

    def saturation_at_T(self, T):
        if not N2O_T_TRIPLE < T < N2O_T_CRIT:
            raise TankStateError(f'{T:.2f} K has no N2O saturation state')
        s = self.sat
        s.update(_CP.QT_INPUTS, 0.0, T)
        return {'p': s.p(), 'rho_l': s.rhomass(), 'u_l': s.umass(),
                'h_l': s.hmass(),
                'rho_v': s.saturated_vapor_keyed_output(_CP.iDmass),
                'u_v': s.saturated_vapor_keyed_output(_CP.iUmass),
                'h_v': s.saturated_vapor_keyed_output(_CP.iHmass)}


def equilibrium_state(volume_m3, mass_kg, energy_j, eos=None):
    """(V, m, U) → tek düğümlü denge hâli (CoolProp D-U çözümü)."""
    e = (eos or _Eos()).any
    e.update(_CP.DmassUmass_INPUTS, mass_kg / volume_m3, energy_j / mass_kg)
    q = e.Q() if e.phase() == _CP.iphase_twophase else None
    return {'P': e.p(), 'T': e.T(), 'h': e.hmass(), 'quality': q,
            'rho': mass_kg / volume_m3, 's': e.smass()}


class _GasMixture:
    """Tek düğümlü N₂O (gerekirse ıslak) + basınçlandırma gazı karışımı.

    Dalton: iki gaz aynı hacim ve sıcaklıkta, P = P_N₂O + P_gaz. Debi:
    donmuş bileşimle izentropik genleşmede en büyük akı (gaz → 0'da HEM)."""

    def __init__(self, n2o, gas, V, T0):
        self.n, self.g, self.V, self._T = n2o, gas, V, T0
        self._x = 0.12          # boğulma sıcaklık düşüşünün ilk tahmini

    def props(self, rn, rg, T):
        """→ P, u, s (hacim ve toplam kütle başına)."""
        self.n.update(_CP.DmassT_INPUTS, rn, T)
        self.g.update(_CP.DmassT_INPUTS, rg, T)
        r = rn + rg
        return (self.n.p() + self.g.p(),
                (rn * self.n.umass() + rg * self.g.umass()) / r,
                (rn * self.n.smass() + rg * self.g.smass()) / r)

    def state(self, mn, mg, U):
        rn, rg = mn / self.V, max(mg, 0.0) / self.V
        u = U / (mn + mg)
        a, b = self._T, self._T * 1.001
        fa = self.props(rn, rg, a)[1] - u
        for _ in range(60):     # sekant: u(T) tekdüze (c_v > 0)
            fb = self.props(rn, rg, b)[1] - u
            if fb == fa or abs(b - a) < 1e-11 * b:
                break
            c = b - fb * (b - a) / (fb - fa)
            a, fa, b = b, fb, min(max(c, b - 15.0), b + 15.0)
        T = self._T = b
        P, u, sm = self.props(rn, rg, T)
        two = self.n.phase() == _CP.iphase_twophase
        r = rn + rg
        return {'P': P, 'P_n2o': self.n.p(), 'P_l': P, 'T_l': T, 'T_v': T,
                'h_v': u + P / r, 'h_l': u + P / r, 's_v': sm, 's_l': sm,
                'rho_v': r, 'rho_l': r, 'm_l': 0.0, 'm_v': mn, 'm_g': mg,
                'V_l': 0.0, 'V_b': 0.0, 'V_v': self.V, 'phase': 'vapour',
                'quality': self.n.Q() if two else 1.0,
                'vapour_flux': self._flux(rn, rg, T, P, u + P / r, sm)}

    def _expand(self, rn, rg, T0, h0, s0, x):
        """T = T₀(1 − x)'e izentropik genleşme → (P, G)."""
        T = T0 * (1.0 - x)

        def ds(q):
            k = math.exp(q)
            return self.props(k * rn, k * rg, T)[2] - s0
        a, b = 4.0 * math.log(1.0 - x), 3.0 * math.log(1.0 - x) - 1e-4
        fa = ds(a)
        for _ in range(40):
            fb = ds(b)
            if fb == fa or abs(b - a) < 1e-11:
                break
            a, fa, b = b, fb, b - fb * (b - a) / (fb - fa)
        k = math.exp(b)
        P, u, _ = self.props(k * rn, k * rg, T)
        r = k * (rn + rg)
        return P, r * math.sqrt(max(2.0 * (h0 - u - P / r), 0.0))

    def _flux(self, rn, rg, T0, P0, h0, s0):
        def flux(p1, p2):
            """p1 < P₀ (hat kaybı): akı ve geri basınç oranla ölçeklenir."""
            f = p1 / P0
            pb = p2 / f
            if pb >= P0:
                return {'G': 0.0, 'choked': False, 'p_station_pa': p2,
                        'quality': 1.0}
            e = lambda x: self._expand(rn, rg, T0, h0, s0, x)
            x = self._x
            for _ in range(8):   # en büyük akı: üç noktalı parabol
                h = 0.12 * x
                (pa, ga), (pm, gm), (pc, gc) = e(x - h), e(x), e(x + h)
                c = ga - 2.0 * gm + gc
                step = 0.5 * h * (ga - gc) / c if c < 0.0 else (
                    h if gc > ga else -h)
                step = max(-2.0 * h, min(2.0 * h, step))
                x = min(max(x + step, 1e-3), 0.4)
                if abs(step) < 0.25 * h:
                    break
            self._x = x
            pc, g = e(x)
            if pb > pc:   # boğulmamış: P(x) = pb kökü
                from scipy.optimize import brentq
                x = brentq(lambda q: e(q)[0] - pb, 1e-9, x, xtol=1e-10)
                return {'G': f * e(x)[1], 'choked': False,
                        'p_station_pa': p2, 'quality': 1.0}
            return {'G': f * g, 'choked': True, 'p_station_pa': f * pc,
                    'quality': 1.0}
        return flux


# --- Model ------------------------------------------------------------------

# durum vektörü sırası
(_ML, _UL, _VL, _MV, _UV, _VB, _EWL, _EWV, _MOUT, _HOUT, _QEXT,
 _XOUT, _MG) = range(13)
N_TANK = 13


@dataclass
class NonequilibriumN2OTank:
    """İki düğümlü N₂O tankı.

    tank_volume_m3, initial_temperature_k zorunlu; sıvı ya
    ``liquid_fill_fraction`` ya da ``total_mass_kg`` ile verilir.
    ``inner_diameter_m`` kabarcıkların yükselme kesitini belirler (zorunlu:
    ``bubble`` ve ``surface`` kapanışlarında ve duvar modelinde).
    ``residual_liquid_kg``: çıkışa ulaşamayan sıvı (gaz emme / kör hacim);
    bu kütleye inince çıkış buhara döner. Varsayılan 0, ``feed_coupling``
    gaz emme yüksekliğinden hesaplayabilir.
    ``pressurant``: {'fluid': 'Nitrogen'|'Helium', 'mass_kg': …} ya da
    {'fluid': …, 'pressure_pa': toplam basınç}.
    ``outlet``: verilirse çıkış, yüzey ağza yaklaşınca iki fazlı olur
    (``TankOutlet``); kalan sıvı öngörüdür, ``residual_liquid_kg`` verilmez.
    ``liquid_stratification_k``: ateşlemede üst − alt sıvı sıcaklığı [K],
    kütle boyunca doğrusal. ``initial_temperature_k`` ÜST katmandır (basıncı
    o belirler). Katmanlar karışmaz, sırayla çıkar: karışmasız üst sınır; 0
    K tam karışmış alt sınırdır (kabarcık karıştırması modellenmez).
    """
    tank_volume_m3: float
    initial_temperature_k: float
    closure: EvaporationClosure
    liquid_fill_fraction: Optional[float] = None
    total_mass_kg: Optional[float] = None
    inner_diameter_m: Optional[float] = None
    residual_liquid_kg: float = 0.0
    wall: Optional[TankWall] = None
    pressurant: Optional[Dict] = None
    outlet: Optional[TankOutlet] = None
    liquid_stratification_k: float = 0.0
    axial_acceleration_m_s2: float = G0
    warnings: List[str] = field(default_factory=list)

    def __post_init__(self):
        self.eos = _Eos()
        V, T = float(self.tank_volume_m3), float(self.initial_temperature_k)
        if not (math.isfinite(V) and V > 0.0):
            raise ValueError('tank_volume_m3 must be positive')
        sat = self.eos.saturation_at_T(T)
        if (self.liquid_fill_fraction is None) == (self.total_mass_kg is None):
            raise ValueError('give exactly one of liquid_fill_fraction and '
                             'total_mass_kg')
        if self.liquid_fill_fraction is not None:
            f = float(self.liquid_fill_fraction)
        else:
            f = (float(self.total_mass_kg) / V - sat['rho_v']) / (
                sat['rho_l'] - sat['rho_v'])
        if not 0.0 < f < 1.0:
            raise TankStateError(
                f'the liquid would occupy {f:.3f} of the tank volume at '
                f'{T:.2f} K; a two-phase start needs a value between 0 and 1')
        if (self.closure.kind != 'relaxation' or self.wall is not None) \
                and not (self.inner_diameter_m and self.inner_diameter_m > 0.0):
            raise ValueError('inner_diameter_m is needed by this closure and '
                             'by the wall model')
        self.fill0 = f
        Vl = f * V
        rho_l, u_l = sat['rho_l'], sat['u_l']
        self._gas = None
        self._mixture = None
        self.m_gas = 0.0
        if self.pressurant is not None:
            self._gas = _CP.AbstractState('HEOS', self.pressurant['fluid'])
            self._gas.specify_phase(_CP.iphase_gas)
            Vv = V - Vl
            if 'mass_kg' in self.pressurant:
                self.m_gas = float(self.pressurant['mass_kg'])
            else:
                dp = float(self.pressurant['pressure_pa']) - sat['p']
                if dp <= 0.0:
                    raise ValueError('pressurant total pressure must exceed '
                                     'the N2O saturation pressure')
                g = _CP.AbstractState('HEOS', self.pressurant['fluid'])
                g.update(_CP.PT_INPUTS, dp, T)
                self.m_gas = g.rhomass() * Vv
            self._gas.update(_CP.DmassT_INPUTS, self.m_gas / Vv, T)
            p_tot = sat['p'] + self._gas.p()
            # sıvı toplam basınca sıkışır (T sabit, hacim sabit → kütle artar)
            self.eos.sat.update(_CP.PT_INPUTS, p_tot, T)
            rho_l, u_l = self.eos.sat.rhomass(), self.eos.sat.umass()
        dT_strat = float(self.liquid_stratification_k)
        if not (math.isfinite(dT_strat) and dT_strat >= 0.0):
            raise ValueError('liquid_stratification_k cannot be negative')
        if dT_strat > 0.0:   # ortalama sıvı, üst katmandan ΔT/2 soğuk
            if T - dT_strat <= N2O_T_TRIPLE:
                raise TankStateError('the cold end of the stratified liquid '
                                     'is below the triple point')
            p_top = sat['p'] + (self._gas.p() if self.m_gas else 0.0)
            self.eos.any.update(_CP.PT_INPUTS, p_top, T - 0.5 * dT_strat)
            rho_l, u_l = self.eos.any.rhomass(), self.eos.any.umass()
        if self.outlet is not None:
            if self.residual_liquid_kg > 0.0:
                raise ValueError('residual_liquid_kg is a prediction when an '
                                 'outlet is given; pass only one of them')
            if not self.inner_diameter_m:
                raise ValueError('the outlet model needs inner_diameter_m')
        self.m_l0 = rho_l * Vl
        self.m_v0 = sat['rho_v'] * (V - Vl)
        self.m0 = self.m_l0 + self.m_v0
        y = np.zeros(N_TANK)
        y[_ML], y[_UL], y[_VL] = self.m_l0, self.m_l0 * u_l, Vl
        y[_MV], y[_UV] = self.m_v0, self.m_v0 * sat['u_v']
        if self.m_gas:
            y[_UV] += self.m_gas * self._gas.umass()
        if self.closure.kind == 'bubble':
            y[_VB] = (self.closure.bubble_number_per_m3 * Vl
                      * 4.0 / 3.0 * math.pi * BUBBLE_SEED_RADIUS_M ** 3)
        if self.wall is not None:
            Tw = self.wall.initial_temperature_k or T
            C = self.wall.mass_kg * self.wall.specific_heat_j_kgk
            y[_EWL], y[_EWV] = C * f * Tw, C * (1.0 - f) * Tw
        y[_MG] = self.m_gas
        self.y0 = y
        self._T_v = T
        self._T_l = T - 0.5 * dT_strat
        self._last_liquid = (rho_l, u_l)
        self.u_reference = float(y[_UL] + y[_UV])
        self.area_m2 = (math.pi / 4.0 * self.inner_diameter_m ** 2
                        if self.inner_diameter_m else None)

    # ---- düğüm hâlleri ----

    def node_states(self, y) -> Dict:
        """Durum vektöründen iki düğümün hâli (basınç, sıcaklık, entalpi)."""
        V = self.tank_volume_m3
        ml, Vl, mv, ul = y[_ML], y[_VL], y[_MV], y[_UL]
        # Örtük integratör, bitiş olayını ararken m_l < 0 deneyebilir. Olay
        # eşiğinin ALTINDAKİ bu deneme noktalarında son geçerli sıvının özgül
        # hâli kullanılır; olay kökü eşikte bulunduğu için yayımlanan hiçbir
        # örnek bu dala düşmez.
        floor = 0.2 * LIQUID_EXHAUSTED_FRACTION * self.m_l0
        if ml < floor or Vl <= 0.0:
            rho, u = self._last_liquid
            ml, Vl, ul = floor, floor / rho, floor * u
        else:
            self._last_liquid = (ml / Vl, ul / ml)
        Vv = V - Vl
        if mv <= 0.0 or Vv <= 0.0:
            raise TankStateError('the vapour node emptied (the tank is full '
                                 'of liquid)')
        L, G = self.eos.liq, self.eos.gas
        rl, rv = ml / Vl, mv / Vv
        mg = max(float(y[_MG]), 0.0) if self.m_gas else 0.0
        Tl = self.eos.solve_T(L, rl, ul / ml, self._T_l)
        if self.m_gas:
            Tv = self._mix_T(rv, y[_UV], mv, Vv, mg)
            pg, hg = self._gas.p(), self._gas.hmass()
        else:
            Tv = self.eos.solve_T(G, rv, y[_UV] / mv, self._T_v)
            pg, hg = 0.0, 0.0
        self._T_l, self._T_v = Tl, Tv
        pn = G.p()
        return {'P': pn + pg, 'P_n2o': pn, 'P_l': L.p(), 'T_l': Tl, 'T_v': Tv,
                'rho_l': rl, 'rho_v': rv, 'h_l': L.hmass(), 'h_v': G.hmass(),
                's_l': L.smass(), 's_v': G.smass(), 'V_v': Vv, 'h_gas': hg,
                'm_g': mg,
                'V_b': max(y[_VB], 0.0), 'm_l': ml, 'm_v': mv, 'V_l': Vl,
                **self._outflow_state(y, L, ml, rl, Tl)}

    def _outflow_state(self, y, L, ml, rl, Tl):
        """Tankı terk eden sıvının hâli (en alt katman) ve çıkış kalitesi."""
        half = 0.0
        out = {'half_span_k': 0.0, 'x_out': 0.0, 'T_out': Tl,
               'h_out': L.hmass(), 's_out': L.smass(), 'rho_out': rl}
        if self.liquid_stratification_k > 0.0:
            half = 0.5 * self.liquid_stratification_k * min(ml / self.m_l0,
                                                            1.0)
            cp = L.cpmass()
            out.update(half_span_k=half, T_out=Tl - half,
                       h_out=L.hmass() - cp * half,
                       s_out=L.smass() + cp * math.log((Tl - half) / Tl),
                       rho_out=rl * (1.0 + half
                                     * L.isobaric_expansion_coefficient()))
        if self.outlet is not None:
            out['x_out'] = min(max(float(y[_XOUT]), 0.0), 1.0)
        return out

    @staticmethod
    def _superheat(s, Ts):
        """→ (havuzun etkin kızgınlığı, yüzey kızgınlığı) [K].

        Tabakalı havuzda yalnız doymanın üstündeki katmanlar kaynar: doğrusal
        profilin artı kısmının havuz ortalaması."""
        d, dT = s['half_span_k'], s['T_l'] - Ts
        if d <= 0.0 or dT >= d or dT <= -d:
            return dT, dT + d
        return (dT + d) ** 2 / (4.0 * d), dT + d

    def _mix_T(self, rv, U, mv, Vv, mg):
        G, g = self.eos.gas, self._gas
        T = self._T_v
        rg = mg / Vv
        for _ in range(60):
            G.update(_CP.DmassT_INPUTS, rv, T)
            g.update(_CP.DmassT_INPUTS, rg, T)
            dT = (U - mv * G.umass() - mg * g.umass()) / (
                mv * G.cvmass() + mg * g.cvmass())
            T += max(-15.0, min(15.0, dT))
            if abs(dT) < 1e-10 * T:
                break
        G.update(_CP.DmassT_INPUTS, rv, T)
        g.update(_CP.DmassT_INPUTS, rg, T)
        return T

    # ---- faz geçişi ----

    def _evaporation(self, s, sat_t, sat_s):
        """→ (ṁ_kabarcık, ṁ_yüzey, ṁ_sis, Q_v): kg/s, W.

        ṁ > 0: sıvı → buhar. ``sat_t``: toplam basınçtaki doyma (havuz içi
        kaynama), ``sat_s``: N₂O kısmi basıncındaki doyma (yüzey, sis)."""
        c = self.closure
        L, G = self.eos.liq, self.eos.gas
        hfg = sat_s['h_v'] - sat_s['h_l']
        cp_l, cp_v = L.cpmass(), G.cpmass()
        mb = ms = 0.0
        if c.kind == 'relaxation':
            # Sıvının fazla ısısı; T_l < T_s ise yoğuşma (aynı hız)
            q = (s['m_l'] * cp_l * self._superheat(s, sat_s['T'])[0]
                 / c.relaxation_time_s)
            ms = q / hfg
        else:
            tr = liquid_transport(min(max(s['T_l'], _NBS_TK[0]), _NBS_TK[-1]))
            k, mu = tr['k_w_mk'], tr['mu_pa_s']
            rl = s['rho_l']
            alpha = k / (rl * cp_l)
            pr = mu * cp_l / k
            dTs = self._superheat(s, sat_s['T'])[1]
            # serbest yüzey: türbülanslı doğal taşınım, Nu = 0,15 Ra^(1/3)
            # (Lloyd & Moran, J. Heat Transfer 96:443, 1974; yatay levha)
            ra_l3 = (abs(self.axial_acceleration_m_s2)
                     * abs(L.isobaric_expansion_coefficient() * dTs)
                     / (mu / rl * alpha))
            h_nc = 0.15 * k * ra_l3 ** (1.0 / 3.0)
            E = c.enhancement if c.kind == 'surface' else 1.0
            ms = E * h_nc * self._free_surface_m2(s) * dTs / hfg
            if c.kind == 'bubble' and sat_t is not None:
                dT = self._superheat(s, sat_t['T'])[0]
                hfg_t = sat_t['h_v'] - sat_t['h_l']
                n = c.bubble_number_per_m3 * s['V_l']
                R = (3.0 * s['V_b'] / (4.0 * math.pi * n)) ** (1.0 / 3.0)
                ja = rl * cp_l * abs(dT) / (sat_t['rho_v'] * hfg_t)
                u_b = bubble_rise_velocity(sat_t['sigma'], rl, sat_t['rho_v'],
                                           self.axial_acceleration_m_s2)
                nu = 2.0 + 0.6 * math.sqrt(2.0 * R * rl * u_b / mu) \
                    * pr ** (1.0 / 3.0)
                if dT > 0.0 and ja > 1e-12:
                    # RṘ = 2β²α ve q = Nu k ΔT/2R → Nu = 4β²/Ja
                    nu = max(nu, 4.0 * bubble_growth_beta(ja) ** 2 / ja)
                mb = 2.0 * math.pi * n * R * k * nu * dT / hfg_t
        # buhar düğümü: doymanın altına soğuyan buhar sis olarak yoğuşur
        dTv = sat_s['T'] - s['T_v']
        fog = 0.0
        if dTv > 0.0:
            fog = s['m_v'] * cp_v * dTv / (hfg * c.fog_time_s)
        qv = 0.0
        if c.kind == 'relaxation' and dTv < 0.0:
            # denge sınırında kızgın buhar da yüzeyle ısıl dengeye gelir
            qv = s['m_v'] * cp_v * dTv / c.fog_time_s
        return mb, ms, fog, qv

    def _free_surface_m2(self, s):
        o = self.outlet
        if o is None or o.orientation == 'vertical':
            return self.area_m2
        D, V = self.inner_diameter_m, self.tank_volume_m3
        return o.surface_area_m2(o.level_m(s['V_l'] + s['V_b'], V, D), V, D)

    # ---- duvar ----

    def _wall_fluxes(self, y, s, phi):
        """Duvardan sıvıya ve buhara ısı [W]. Düşey levha doğal taşınımı,
        Churchill & Chu (Int. J. Heat Mass Transfer 18:1323, 1975)."""
        w = self.wall
        C = w.mass_kg * w.specific_heat_j_kgk
        Twl = y[_EWL] / (C * max(phi, 1e-6))
        Twv = y[_EWV] / (C * max(1.0 - phi, 1e-6))
        H = self.tank_volume_m3 / self.area_m2 if self.area_m2 else None
        L, G = self.eos.liq, self.eos.gas

        def h_cc(st, rho, tr, dT, length):
            k, mu, cp = tr['k_w_mk'], tr['mu_pa_s'], st.cpmass()
            ra = (abs(self.axial_acceleration_m_s2)
                  * st.isobaric_expansion_coefficient() * abs(dT)
                  * length ** 3 * rho * rho * cp / (mu * k))
            pr = mu * cp / k
            nu = (0.825 + 0.387 * ra ** (1 / 6)
                  / (1.0 + (0.492 / pr) ** (9 / 16)) ** (8 / 27)) ** 2
            return nu * k / length
        ql = qv = 0.0
        if phi > 1e-6:
            tr = liquid_transport(min(max(s['T_l'], _NBS_TK[0]), _NBS_TK[-1]))
            dT = Twl - s['T_l']
            ql = h_cc(L, s['rho_l'], tr, dT, max(phi * H, 1e-3)) \
                * w.inner_area_m2 * phi * dT
        if phi < 1.0 - 1e-6:
            dT = Twv - s['T_v']
            qv = h_cc(G, s['rho_v'], dilute_gas_transport(max(s['T_v'], 180.0)),
                      dT, max((1 - phi) * H, 1e-3)) \
                * w.inner_area_m2 * (1.0 - phi) * dT
        return ql, qv, Twl, Twv

    # ---- iki düğümlü türev ----

    def rhs(self, y, mdot_out, draining_liquid=True, states=None):
        """dy/dt. ``mdot_out`` tankı terk eden toplam debi [kg/s]."""
        s = states or self.node_states(y)
        L, G = self.eos.liq, self.eos.gas
        p_crit = 0.9999 * self.eos.sat.p_critical()
        sat_s = self.eos.saturation_at_p(s['P_n2o'])
        sat_t = sat_s
        if self.m_gas:
            sat_t = (self.eos.saturation_at_p(s['P']) if s['P'] < p_crit
                     else None)
        # çıkıştaki kabarcık payı: sıvı aşağı hızı kabarcık uç hızını aşarsa
        x_out, rise = 0.0, 0.0
        dy = np.zeros_like(y)
        if self.closure.kind == 'bubble':
            rl, rvs = s['rho_l'], sat_s['rho_v']
            u_b = bubble_rise_velocity(sat_s['sigma'], rl, rvs,
                                       self.axial_acceleration_m_s2)
            a = s['V_b'] / (s['V_b'] + s['V_l'])
            # düzgün hacimsel kaynamada sürüklenme akısı: yüzeyden çıkan
            # j = U∞·2ā/(1−ā) (ā ortalama boşluk; ā → 0'da kesin 2ā: boşluk
            # tabanda 0'dan yüzeyde 2ā'ya doğrusal artar)
            A_s = self._free_surface_m2(s)
            rise = u_b * A_s * 2.0 * a / max(1.0 - a, 1e-3)
            if draining_liquid:
                w_down = mdot_out / (rl * A_s)
                a_out = a * max(1.0 - u_b / max(w_down, 1e-12), 0.0)
                x_out = a_out * rvs / (a_out * rvs + (1.0 - a_out) * rl)
        # ağızdaki kalite (gaz emme / sürüklenme): sıvı payı küçülür
        out_l = (mdot_out * (1.0 - s['x_out']) * (1.0 - x_out)
                 if draining_liquid else 0.0)
        out_v = mdot_out - out_l
        # buhar düğümünün çıkışı N₂O ve basınçlandırma gazını kütle payıyla
        # taşır (karışık gaz alanı)
        out_g = out_v * s['m_g'] / (s['m_g'] + s['m_v']) if s['m_g'] else 0.0
        out_n = out_v - out_g
        mb, ms, fog, qv = self._evaporation(s, sat_t, sat_s)
        hls, hvs = sat_s['h_l'], sat_s['h_v']
        hvb = sat_t['h_v'] if sat_t is not None else hvs
        # yüzey geçişi: sıvı h_ls ile ayrılır, ısı m_s·h_fg sıvıdan gelir;
        # toplamda sıvı h_vs kaybeder, buhar h_vs kazanır. Yoğuşmada tersi.
        ev = mb + ms
        dml = -out_l - ev + fog
        dmv = -out_n + ev - fog
        Hl = -out_l * s['h_out'] - mb * hvb - ms * hvs + fog * hls - qv
        Hv = -out_n * s['h_v'] - out_g * s['h_gas'] + mb * hvb + ms * hvs - fog * hls + qv
        if self.wall is not None:
            phi = min(max((s['V_l'] + s['V_b']) / self.tank_volume_m3, 0.0),
                      1.0)
            ql, qw, Twl, Twv = self._wall_fluxes(y, s, phi)
            Hl += ql
            Hv += qw
            dy[_EWL] -= ql
            dy[_EWV] -= qw
        # hacim kısıtı: her düğüm için dP = A + B·dV
        def node(st, m, V, dm, H, P):
            rho = m / V
            p_r = st.first_partial_deriv(_CP.iP, _CP.iDmass, _CP.iT)
            p_T = st.first_partial_deriv(_CP.iP, _CP.iT, _CP.iDmass)
            u_r = st.first_partial_deriv(_CP.iUmass, _CP.iDmass, _CP.iT)
            cv = m * st.cvmass()
            r0, r1 = dm / V, -rho / V            # ρ̇ = r0 + r1·V̇
            t0 = (H - dm * st.umass() - m * u_r * r0) / cv
            t1 = (-P - m * u_r * r1) / cv        # Ṫ = t0 + t1·V̇
            return p_r * r0 + p_T * t0, p_r * r1 + p_T * t1
        Al, Bl = node(L, s['m_l'], s['V_l'], dml, Hl, s['P'])
        if not self.m_gas:
            Av, Bv = node(G, s['m_v'], s['V_v'], dmv, Hv, s['P'])
        else:
            Av, Bv = self._mixture_coefficients(s, dmv, -out_g, Hv)
        dVl = (Av - Al) / (Bl + Bv)
        # sürüklenen sayısal basınç farkını söndür
        dVl += _PRESSURE_RELAXATION_1_S * (s['P'] - s['P_l']) / (Bl + Bv)
        W = s['P'] * dVl
        dy[_ML], dy[_UL], dy[_VL] = dml, Hl - W, dVl
        dy[_MV], dy[_UV] = dmv, Hv + W
        if self.closure.kind == 'bubble':
            dP = Av - Bv * dVl
            kappa = 1.0 / s['P']   # kabarcık genleşmesi (birinci mertebe)
            dy[_VB] = (mb / sat_s['rho_v'] - s['V_b'] * kappa * dP - rise
                       - (mdot_out * (1.0 - s['x_out']) * x_out
                          / sat_s['rho_v'] if draining_liquid else 0.0))
            if y[_VB] <= 0.0:
                dy[_VB] = max(dy[_VB], 0.0)
        if self.wall is not None:
            C = self.wall.mass_kg * self.wall.specific_heat_j_kgk
            dphi = (dVl + dy[_VB]) / self.tank_volume_m3
            Tmove = Twl if dphi < 0.0 else Twv
            dy[_EWL] += C * dphi * Tmove
            dy[_EWV] -= C * dphi * Tmove
        dy[_MOUT] = mdot_out
        dy[_MG] = -out_g
        dy[_HOUT] = (out_l * s['h_out'] + out_n * s['h_v']
                     + out_g * s['h_gas'])
        if self.outlet is not None and draining_liquid:
            o, D, V = self.outlet, self.inner_diameter_m, self.tank_volume_m3
            xt, tau = o.target(o.level_m(s['V_l'] + s['V_b'], V, D), mdot_out,
                               s['x_out'], s['rho_l'],
                               s['rho_v'] + s['m_g'] / s['V_v'],
                               abs(self.axial_acceleration_m_s2))
            dy[_XOUT] = (xt - y[_XOUT]) / tau
        return dy

    def _mixture_coefficients(self, s, dmv, dmg, Hv):
        G, g, V = self.eos.gas, self._gas, s['V_v']
        parts = ((G, s['m_v'], dmv), (g, s['m_g'], dmg))
        cv = sum(m * st.cvmass() for st, m, _ in parts)
        t0, t1, p0, p1, pT = Hv, -s['P'], 0.0, 0.0, 0.0
        for st, m, dm in parts:
            r0, r1 = dm / V, -m / V ** 2
            u_r = st.first_partial_deriv(_CP.iUmass, _CP.iDmass, _CP.iT)
            p_r = st.first_partial_deriv(_CP.iP, _CP.iDmass, _CP.iT)
            t0 -= dm * st.umass() + m * u_r * r0
            t1 -= m * u_r * r1
            p0 += p_r * r0
            p1 += p_r * r1
            pT += st.first_partial_deriv(_CP.iP, _CP.iT, _CP.iDmass)
        return p0 + pT * t0 / cv, p1 + pT * t1 / cv

    def _phase_state(self, y, phase):
        """``node_states`` + evre; gazlı buhar çıkışında karışım akısı."""
        s = self.node_states(y)
        s['phase'] = phase
        if s['m_g'] > 0.0 and (phase == 'vapour' or s['x_out'] > 0.0):
            if self._mixture is None:
                self._mixture = _GasMixture(self.eos.any, self._gas,
                                            self.tank_volume_m3, s['T_v'])
            rn, rg = s['rho_v'], s['m_g'] / s['V_v']
            r, T = rn + rg, s['T_v']
            P, u, sm = self._mixture.props(rn, rg, T)
            s['vapour_flux'] = self._mixture._flux(rn, rg, T, P, u + P / r, sm)
            # rhs aynı düğüm nesnelerinin son hâlini okur: geri kur
            self.node_states(y)
        return s

    # ---- yürüyüş ----

    def simulate(self, outflow: Callable, t_end_s: float, *,
                 extra0: Sequence[float] = (), extra_rhs=None,
                 back_pressure_pa=None, vapour_tail=True, rtol=1e-8,
                 output_dt_s=0.02, stop_events=()) -> Dict:
        """Tankı boşaltır.

        outflow(t, state, extra) → ṁ [kg/s]; ``state`` alanları ``node_states``
        artı ``phase`` ('liquid'|'vapour'). extra_rhs(t, state, extra, ṁ)
        → d(extra)/dt bağlaşık denklemler (oda, port) içindir.
        back_pressure_pa(t) verilirse tank basıncı ona inince akış biter.
        """
        from scipy.integrate import solve_ivp
        extra0 = np.asarray(extra0, float)
        ne = len(extra0)
        rec = {k: [] for k in ('time_s', 'tank_pressure_pa',
                               'liquid_temperature_k', 'vapour_temperature_k',
                               'liquid_mass_kg', 'vapour_mass_kg',
                               'mdot_kg_s', 'void_fraction', 'liquid_superheat_k',
                               'outflow_quality', 'liquid_density_kg_m3',
                               'vapour_density_kg_m3', 'phase')}
        ext: List[np.ndarray] = []
        m_stop = max(self.residual_liquid_kg,
                     LIQUID_EXHAUSTED_FRACTION * self.m_l0)
        notes: Dict = {'liquid_exhausted_s': None}
        scale = np.array([self.m0, abs(self.u_reference) + self.m0 * 1e5,
                          self.tank_volume_m3, self.m0,
                          abs(self.u_reference) + self.m0 * 1e5,
                          self.tank_volume_m3, 1e6, 1e6, self.m0,
                          self.m0 * 1e5, 1e6, 1.0, self.m0])
        atol = np.r_[scale * rtol * 1e-2, np.full(ne, rtol * 1e-2)]

        def bp(t):
            return None if back_pressure_pa is None else back_pressure_pa(t)

        def run(t0, y0, draining):
            phase = 'liquid' if draining else 'vapour'

            refused = []

            def f(t, z):
                # Örtük adımın DENEME noktası fiziksel zarfın dışına
                # düşebilir: sonlu olmayan türev adımı küçülttürür. Çözüm
                # gerçekten oraya gidiyorsa integratör durur, neden yazılır.
                try:
                    s = self._phase_state(z[:N_TANK], phase)
                    md = max(float(outflow(t, s, z[N_TANK:])), 0.0)
                    d = self.rhs(z[:N_TANK], md, draining, s)
                except TankStateError as h:
                    refused[:] = [str(h)]
                    return np.full(len(z), np.nan)
                if ne:
                    d = np.r_[d, extra_rhs(t, s, z[N_TANK:], md)]
                return d

            def ev_liq(t, z):
                return z[_ML] - (m_stop if draining else
                                 LIQUID_EXHAUSTED_FRACTION * self.m_l0 * 0.5)
            ev_liq.terminal, ev_liq.direction = True, -1

            def ev_bp(t, z):
                b = bp(t)
                P = self.node_states(z[:N_TANK])['P']
                return P - max(b * _BACK_PRESSURE_MARGIN if b is not None
                               else 0.0, 1.02 * N2O_P_TRIPLE)
            ev_bp.terminal, ev_bp.direction = True, -1
            evs = [ev_liq, ev_bp] + list(stop_events)
            sol = solve_ivp(f, (t0, t_end_s), y0, method='BDF', rtol=rtol,
                            atol=atol, events=evs, dense_output=True,
                            first_step=1e-6, max_step=0.25)
            if sol.status < 0:
                raise TankStateError(' '.join(
                    ['integration failed: ' + sol.message] + refused))
            ts = self._grid(t0, sol.t[-1], output_dt_s)
            for t in ts:
                z = sol.sol(t) if t < sol.t[-1] else sol.y[:, -1]
                s = self._phase_state(z[:N_TANK], phase)
                self._record(rec, t, s, max(float(outflow(
                    t, s, z[N_TANK:])), 0.0), phase)
                ext.append(z[N_TANK:].copy())
            return sol

        b0 = bp(0.0)
        p0 = self.node_states(self.y0)['P']
        if b0 is not None and p0 <= b0:
            raise TankStateError(
                f'the tank pressure ({p0 / 1e5:.2f} bar) does not exceed the '
                f'back pressure ({b0 / 1e5:.2f} bar): no outflow')
        y = np.r_[self.y0, extra0]
        sol = run(0.0, y, True)
        end = self._reason(sol)
        t, y = sol.t[-1], sol.y[:, -1]
        if end == 'liquid_exhausted':
            notes['liquid_exhausted_s'] = float(t)
            notes['mass_at_exhaustion_kg'] = float(y[_ML] + y[_MV])
            notes['pressure_at_exhaustion_pa'] = rec['tank_pressure_pa'][-1]
            if vapour_tail:
                if y[_ML] > 2.0 * LIQUID_EXHAUSTED_FRACTION * self.m_l0:
                    sol = run(t, y, False)
                    end = self._reason(sol)
                    t, y = sol.t[-1], sol.y[:, -1]
                if end == 'liquid_exhausted' and t < t_end_s:
                    end, t, y = self._single_node_tail(
                        t, y, t_end_s, outflow, extra_rhs, bp, rec, ext,
                        output_dt_s, rtol, atol, stop_events)
        if self.outlet is not None:
            self._liquid_flow_end(rec, notes)
        return self._result(rec, ext, y, end, notes)

    def _liquid_flow_end(self, rec, notes):
        """Çıkan HACMİN yarısı buhar olduğu an ve o anda kalan sıvı.

        Basınç eğrisinin kırılmasını hacim debisi belirler (tankın kalan
        gazı o hacmi doldurmak için genleşir); kütle payı değil."""
        x = np.array(rec['outflow_quality'])
        rv = np.array(rec['vapour_density_kg_m3'])
        rl = np.array(rec['liquid_density_kg_m3'])
        a = x / rv / (x / rv + (1.0 - x) / rl)
        t, m = np.array(rec['time_s']), np.array(rec['liquid_mass_kg'])
        i = int(np.argmax(a >= 0.5))
        if a[i] < 0.5:
            return
        j = max(i - 1, 0)
        w = 0.0 if i == j else (0.5 - a[j]) / (a[i] - a[j])
        notes['liquid_exhausted_s'] = float(t[j] + w * (t[i] - t[j]))
        res = float(m[j] + w * (m[i] - m[j]))
        notes['residual_liquid_kg'] = res
        notes['residual_liquid_fraction'] = res / self.m_l0
        notes['mass_at_exhaustion_kg'] = res + float(
            rec['vapour_mass_kg'][i])
        notes['pressure_at_exhaustion_pa'] = rec['tank_pressure_pa'][i]

    def _single_node_tail(self, t0, y, t_end, outflow, extra_rhs, bp, rec,
                          ext, dt, rtol, atol, stop_events):
        """Sıvı bitti: kalan her şey tek düğüm, gerçek gaz (gerekirse ıslak).

        Genleşen doymuş buhar kısmen yoğuşur; yoğuşan pay buharla birlikte
        çıkar (homojen denge). dm/dt = −ṁ, dU/dt = −ṁ h + Q_duvar."""
        from scipy.integrate import solve_ivp
        V, A = self.tank_volume_m3, self.eos.any
        ne = len(y) - N_TANK
        z0 = np.r_[y[_ML] + y[_MV], y[_UL] + y[_UV], y[_EWL] + y[_EWV],
                   y[_MOUT], y[_HOUT], y[_MG], y[N_TANK:]]
        mix = None
        if self.m_gas:
            mix = _GasMixture(A, self._gas, V, self._T_v)

        def st(z):
            if mix is not None:
                return mix.state(z[0], z[5], z[1])
            A.update(_CP.DmassUmass_INPUTS, z[0] / V, z[1] / z[0])
            two = A.phase() == _CP.iphase_twophase
            return {'P': A.p(), 'P_n2o': A.p(), 'P_l': A.p(), 'T_l': A.T(),
                    'T_v': A.T(), 'h_v': A.hmass(), 'h_l': A.hmass(),
                    's_v': A.smass(), 's_l': A.smass(), 'rho_v': z[0] / V,
                    'rho_l': z[0] / V, 'm_l': 0.0, 'm_v': z[0], 'V_l': 0.0,
                    'V_b': 0.0, 'V_v': V, 'phase': 'vapour', 'm_g': 0.0,
                    'quality': A.Q() if two else 1.0}

        def f(t, z):
            s = st(z)
            md = max(float(outflow(t, s, z[6:])), 0.0)
            q = 0.0
            if self.wall is not None:
                C = self.wall.mass_kg * self.wall.specific_heat_j_kgk
                Tw = z[2] / C
                k, mu = (dilute_gas_transport(max(s['T_v'], 180.0))[n]
                         for n in ('k_w_mk', 'mu_pa_s'))
                L = V / self.area_m2 if self.area_m2 else V ** (1 / 3)
                cp = 5.0 * A.gas_constant() / A.molar_mass() if \
                    A.phase() == _CP.iphase_twophase else A.cpmass()
                # gazlı kuyrukta taşınım N₂O'nun özellikleriyle (yaklaşım)
                ra = (G0 * abs(Tw - s['T_v']) / s['T_v'] * L ** 3
                      * s['rho_v'] ** 2 * cp / (mu * k))
                pr = mu * cp / k
                nu = (0.825 + 0.387 * ra ** (1 / 6)
                      / (1 + (0.492 / pr) ** (9 / 16)) ** (8 / 27)) ** 2
                q = nu * k / L * self.wall.inner_area_m2 * (Tw - s['T_v'])
            wg = z[5] / (z[0] + z[5])   # karışım aynı bileşimle çıkar
            d = [-md * (1.0 - wg), -md * s['h_v'] + q, -q, md, md * s['h_v'],
                 -md * wg]
            if ne:
                d = np.r_[d, extra_rhs(t, s, z[6:], md)]
            return d

        def ev_bp(t, z):
            b = bp(t)
            return st(z)['P'] - max(b * _BACK_PRESSURE_MARGIN if b is not None
                                    else 0.0, 1.02 * N2O_P_TRIPLE)
        ev_bp.terminal, ev_bp.direction = True, -1
        a = np.r_[atol[_ML], atol[_UL], atol[_EWL], atol[_MOUT], atol[_HOUT],
                  atol[_MG], atol[N_TANK:]]
        sol = solve_ivp(f, (t0, t_end), z0, method='BDF', rtol=rtol, atol=a,
                        events=[ev_bp] + list(stop_events), dense_output=True,
                        first_step=1e-6, max_step=0.25)
        if sol.status < 0:
            raise TankStateError('vapour tail integration failed: '
                                 + sol.message)
        for t in self._grid(t0, sol.t[-1], dt)[1:]:
            z = sol.sol(t) if t < sol.t[-1] else sol.y[:, -1]
            s = st(z)
            self._record(rec, t, s, max(float(outflow(t, s, z[6:])), 0.0),
                         'vapour')
            ext.append(z[6:].copy())
        z = sol.y[:, -1]
        out = np.zeros(N_TANK + ne)
        out[_MV], out[_UV], out[_EWV] = z[0], z[1], z[2]
        out[_MOUT], out[_HOUT], out[_MG] = z[3], z[4], z[5]
        out[N_TANK:] = z[6:]
        end = 'time_limit' if sol.status == 0 else (
            'tank_pressure_reached_back_pressure' if len(sol.t_events[0])
            else 'stop_event')
        return end, sol.t[-1], out

    @staticmethod
    def _grid(t0, t1, dt):
        n = max(int(math.floor((t1 - t0) / dt)), 0)
        g = [t0 + k * dt for k in range(n + 1)]
        if t1 - g[-1] > 1e-9:
            g.append(t1)
        return g

    @staticmethod
    def _reason(sol):
        if sol.status == 0:
            return 'time_limit'
        if len(sol.t_events[0]):
            return 'liquid_exhausted'
        if len(sol.t_events[1]):
            return 'tank_pressure_reached_back_pressure'
        return 'stop_event'

    def _record(self, rec, t, s, md, phase):
        rec['time_s'].append(float(t))
        rec['tank_pressure_pa'].append(float(s['P']))
        rec['liquid_temperature_k'].append(
            float(s['T_l']) if s['m_l'] > 0.0 else None)
        rec['vapour_temperature_k'].append(float(s['T_v']))
        rec['liquid_mass_kg'].append(float(s['m_l']))
        rec['vapour_mass_kg'].append(float(s['m_v']))
        rec['mdot_kg_s'].append(float(md))
        pool = s['V_l'] + s['V_b']
        rec['void_fraction'].append(float(s['V_b'] / pool) if pool > 0 else None)
        rec['liquid_superheat_k'].append(
            float(s['T_l'] - self.eos.saturation_at_p(s['P_n2o'])['T'])
            if s['m_l'] > 0.0 else None)
        rec['outflow_quality'].append(
            float(s['x_out']) if phase == 'liquid' else 1.0)
        rec['liquid_density_kg_m3'].append(float(s['rho_l']))
        # buhar düğümünün toplam yoğunluğu (tek düğümlü kuyrukta rho_v zaten
        # toplamdır)
        rec['vapour_density_kg_m3'].append(float(
            s['rho_v'] + (s['m_g'] / s['V_v'] if s['m_l'] > 0.0 else 0.0)))
        rec['phase'].append(phase)

    def _result(self, rec, ext, y, end, notes):
        y0 = self.y0
        m_end = y[_ML] + y[_MV] + y[_MG]
        m0 = self.m0 + self.m_gas
        e0 = y0[_UL] + y0[_UV] + y0[_EWL] + y0[_EWV]
        e1 = y[_UL] + y[_UV] + y[_EWL] + y[_EWV]
        out = dict(rec)
        out.update(notes)
        out.update({
            'status': 'ok', 'end_event': end,
            'extra': np.array(ext) if ext and len(ext[0]) else None,
            'mass_closure': float(abs(m_end + y[_MOUT] - m0) / m0),
            'energy_closure': float(abs(e1 + y[_HOUT] - e0)
                                    / max(abs(y[_HOUT]), 1.0)),
            'delivered_mass_kg': float(y[_MOUT]),
            'residual_mass_kg': float(m_end),
            'initial_liquid_kg': float(self.m_l0),
            'initial_vapour_kg': float(self.m_v0),
            'warnings': list(self.warnings),
            'basis': ('two-node non-equilibrium self-pressurised N2O tank '
                      '(liquid pool / vapour, CoolProp Lemmon & Span 2006 '
                      f"EOS), evaporation closure '{self.closure.kind}'"),
            'source': 'hrma/analysis/nitrous_tank_nonequilibrium.py'})
        return out


def pressure_dip(time_s, pressure_pa, window_s=2.0):
    """Çukur derinliği: P₀ − min P(t ≤ pencere), çukur anı ve toparlanma."""
    t, p = np.asarray(time_s, float), np.asarray(pressure_pa, float)
    m = t <= t[0] + window_s
    i = int(np.argmin(p[m]))
    after = p[(t >= t[i]) & (t <= t[i] + window_s)]
    return {'depth_pa': float(p[0] - p[i]), 'time_s': float(t[i]),
            'recovery_pa': float(after.max() - p[i])}
