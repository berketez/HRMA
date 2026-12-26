"""Mimari adayları, tasarım değişkenleri ve gerçek motorla değerlendirme.

Bir *mimari* ayrık kararlar demetidir (hibrit: yakıt + port sayısı; katı:
itici + tane tipi; sıvı: itici + çevrim + soğutma); her mimarinin kendi
sürekli değişkenleri vardır. Değerlendirme deponun motor sınıflarıdır
(:func:`run_engine`); burada performans modeli yoktur. Keşif katmanı motor
sonucunu DEĞİŞTİRMEZ: adayın ``request`` gövdesi doğrudan motora verilince
aynı sayılar çıkar (bekçi: ``test_v36_tasarim_kesif.py``).

Gereksinimi tutturmak için yalnız motorun GİRDİLERİ ölçeklenir (itki, tane
çapı ve boyu, tank basıncı); motorun içine dokunulmaz.
"""

import contextlib
import functools
import io
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from hrma.analysis.flight_vehicle import normalize
from hrma.analysis.regen_cooling import channel_fit_limit
from hrma.constants import G_0
from hrma.data import burn_rate_db
from hrma.data.materials_db import get_material
from hrma.engines.combustion_analysis import CombustionAnalyzer
# Çevrim güç dengesinin CEA kaydı taşıyan yakıtları (modülün kendi tablosu).
from hrma.engines.cycle_power_balance import _CEA_FUEL as CYCLE_FUELS
from hrma.engines.hybrid_rocket_engine import (
    HybridRocketEngine, hybrid_of_band, resolve_hybrid_c_star_efficiency)
from hrma.engines.liquid_rocket_engine import (
    COOLING_CHANNEL_LAND_DEFAULT_M, COOLING_CHANNEL_WIDTH_DEFAULT_M,
    LIQUID_HYPERGOLIC_PAIRS, LIQUID_INPUT_BANDS, NOZZLE_TYPE_DEFAULT,
    REGEN_LINER_THICKNESS_M, LiquidRocketEngine)
from hrma.engines.solid_rocket_engine import (
    GRAIN_CLASS_NOT_APPLICABLE_NO_PORT, GRAIN_CLASS_NOT_DETERMINED_SHAPE,
    SOLID_MIN_DESIGN_EXPANSION_RATIO,
    SolidRocketEngine, _catalog_burn_rate)
from hrma.export.motor_geometry import (liquid_results_to_motor_geometry,
                                         solid_results_to_motor_geometry)

from . import config as C
from . import constraints as K
from . import mass_items
from .requirements import RequirementSet, fly, required_impulse

# --- Mimari tanımı ----------------------------------------------------------


@dataclass(frozen=True)
class Variable:
    """Sürekli tasarım değişkeni. ``bounds(d)``: önceki değişkenlere bağlı
    aralık (ε'nun aralığı oda basıncıyla kayar)."""
    name: str
    unit: str
    bounds: Callable[[Dict[str, Any]], Tuple[float, float]]
    basis: str

    def decode(self, u: float, d: Dict[str, Any],
               motor_class: str = '') -> float:
        lo, hi = self.bounds(d)
        adim = C.RESOLUTION_BY_CLASS.get(motor_class, {}).get(
            self.name, C.RESOLUTION.get(self.name))
        v = lo + min(max(float(u), 0.0), 1.0) * (hi - lo)
        if adim:
            v = round(round(v / adim) * adim, 6)
            # Yuvarlama aralığın dışına taşamaz.
            if v < lo - 1e-9:
                v = round(v + adim, 6)
            if v > hi + 1e-9:
                v = round(v - adim, 6)
            if not lo - 1e-9 <= v <= hi + 1e-9:
                v = round(0.5 * (lo + hi), 6)   # aralık adımdan dar
        return float(v)

    def encode(self, value: float, d: Dict[str, Any]) -> float:
        """``decode``un tersi: tasarım değeri → birim küp [0, 1]."""
        lo, hi = self.bounds(d)
        if hi <= lo:
            return 0.5
        return min(max((float(value) - lo) / (hi - lo), 0.0), 1.0)


@dataclass(frozen=True)
class Architecture:
    motor_class: str
    key: str
    propellant: str
    options: Dict[str, Any]
    variables: Tuple[Variable, ...]
    materials: Tuple[str, ...]
    subsystems: Tuple[str, ...]

    def decode(self, u, material_index: int = 0) -> Dict[str, Any]:
        """Birim küpteki nokta → tasarım değişkenleri (adlı, birimli)."""
        d: Dict[str, Any] = {'material': self.materials[
            int(material_index) % len(self.materials)]}
        for v, x in zip(self.variables, u):
            d[v.name] = v.decode(x, d, self.motor_class)
        return d

    def encode(self, d: Dict[str, Any]) -> Tuple[int, Tuple[float, ...]]:
        """Tasarım değişkenleri → (malzeme sırası, birim küp noktası)."""
        return (self.materials.index(d['material']),
                tuple(v.encode(d[v.name], d) for v in self.variables))


#: Motor kanal genişliğini ve hız hedefini girdi olarak kabul ediyor mu?
#: (3.1.0 yaması: ``yamalar/sivi_kanal_kesiti.patch``). Kabul etmiyorsa kesit
#: motorun sabitidir ve değişken olarak SUNULMAZ (istek gövdesi motorda
#: karşılıksız kalmasın).
CHANNEL_SECTION_IS_INPUT = {'cooling_channel_width',
                            'coolant_velocity_target'} <= set(
                                LIQUID_INPUT_BANDS)


def expansion_ratio_for(pc_bar: float, pe_bar: float,
                        gamma: float = C.EXPANSION_SEARCH_GAMMA) -> float:
    """p_e için izentropik ε (Sutton & Biblarz 9. baskı, denk. 3-25).

    Yalnız arama aralığını kurar; yayımlanan performansa girmez.
    """
    r = pe_bar / pc_bar
    g = gamma
    ters = ((g + 1) / 2) ** (1 / (g - 1)) * r ** (1 / g) * math.sqrt(
        (g + 1) / (g - 1) * (1 - r ** ((g - 1) / g)))
    return 1.0 / ters


def _const(lo, hi):
    return lambda d: (lo, hi)


def _var_band(name, unit, anahtar):
    lo, hi, dayanak = C.SEARCH_BANDS[anahtar]
    return Variable(name, unit, _const(lo, hi), dayanak)


def _var_eps(p_a_bar: float, floor: float = 1.5) -> Variable:
    if p_a_bar <= 0.0:
        return Variable('expansion_ratio', '',
                        _const(*C.VACUUM_EXPANSION_BAND),
                        'vacuum ambient: searched directly (method choice)')
    alt, ust = C.EXIT_PRESSURE_RATIO_BAND

    def sinir(d):
        pc = d['chamber_pressure_bar']
        # p_e/p_a büyükken ε küçüktür. Pc düşükken p_e, boğaz basıncının
        # (0,56 Pc) altında tutulur; ``floor`` motorun kabul ettiği en küçük
        # orandır (hibrit ve sıvı 1,5; katı 2,5).
        lo = expansion_ratio_for(pc, min(ust * p_a_bar, 0.45 * pc))
        hi = expansion_ratio_for(pc, min(alt * p_a_bar, 0.40 * pc))
        lo = max(lo, floor)
        return lo, max(hi, lo + 0.1)
    return Variable(
        'expansion_ratio', '', sinir,
        f'isentropic epsilon for p_e/p_a in [{alt}, {ust}] at gamma '
        f'{C.EXPANSION_SEARCH_GAMMA}; the lower end sits just above the '
        f'Summerfield limit of the engines')


# Karmaşıklık = alt sistem TÜRÜ sayısı (adlı liste, aday satırında yazılı).
# Maliyet ya da güvenilirlik puanı DEĞİLDİR; kaynaklı bir ağırlık olmadığı
# için hiçbir alt sistem ötekinden ağır sayılmaz.
_SUB_SOLID = ('case', 'propellant grain', 'nozzle', 'igniter',
              'forward closure')
_SUB_HYBRID = ('combustion chamber', 'fuel grain', 'nozzle', 'igniter',
               'injector', 'oxidizer tank', 'main oxidizer valve')
_SUB_LIQUID = ('thrust chamber', 'nozzle', 'injector', 'oxidizer tank',
               'fuel tank', 'main oxidizer valve', 'main fuel valve',
               'tank pressurization')
_SUB_CYCLE = {'pressure_fed': (),
              'gas_generator': ('turbopump', 'gas generator',
                                'gas generator valves'),
              'expander': ('turbopump', 'turbine bypass valve'),
              'expander_bleed': ('turbopump', 'turbine bypass valve',
                                 'turbine exhaust nozzle'),
              'electric_pump': ('electric pumps', 'inverters', 'battery')}
_SUB_COOLING = {'regenerative': ('cooling jacket',),
                'ablative': ('ablative liner',)}

HYBRID_PORT_COUNTS = (1, 4, 7)
SOLID_GRAINS = ('bates', 'star', 'finocyl', 'end_burner')
#: (çevrim, soğutma) çiftleri. Genleştirici çevrim ceket ısısıyla döner,
#: yani yalnız rejeneratif ve yalnız çözücünün kabul ettiği yakıtlarla.
LIQUID_LAYOUTS = (('pressure_fed', 'ablative'),
                  ('pressure_fed', 'regenerative'),
                  ('gas_generator', 'regenerative'),
                  ('gas_generator', 'ablative'),
                  ('expander', 'regenerative'),
                  ('expander_bleed', 'regenerative'),
                  ('electric_pump', 'regenerative'))
#: Elektrikli pompada batarya ve motor verisi motorun kaynaklı kümesinden
#: gelir (``electric_pump_cycle.DRIVE_PARAMETER_SETS``); değişken değildir.
ELECTRIC_DRIVE_SET = 'yu_2020'
EXPANDER_FUELS = ('lh2', 'methane')
#: Sayılmayan mimariler, nedeniyle (rapor ``not_enumerated`` alanı).
NOT_ENUMERATED = (
    {'motor_class': 'liquid', 'option': 'staged_combustion / '
     'full_flow_staged_combustion / tap_off cycles',
     'reason': 'the plan limits this layer to preliminary cycle choices; '
               'preburner design is outside it'},
    {'motor_class': 'hybrid', 'option': 'externally pressurized oxidizer feed',
     'reason': 'the hybrid engine does not size the pressurant bottle, so the '
               'mass would be understated'},
    {'motor_class': 'solid', 'option': 'wagon_wheel / slotted grains',
     'reason': 'same status as star and finocyl: the engine has no strain '
               'verdict for non-circular ports, so they cannot be scored'},
)


def enumerate_architectures(req: RequirementSet) -> List[Architecture]:
    """Gereksinimin izin verdiği mimariler, sabit sırada."""
    eps = _var_eps(req.ambient_pressure_bar)
    gorev = () if req.mission is None else (Variable(
        'liftoff_thrust_to_weight', '',
        _const(req.mission.min_liftoff_thrust_to_weight,
               req.mission.max_liftoff_thrust_to_weight),
        'mission requirement (user range)'),)
    out: List[Architecture] = []
    if 'hybrid' in req.motor_classes:
        for ad, (ox, fu) in req.propellants_of('hybrid'):
            lo, hi = hybrid_of_band(ox, fu)['band']
            for n in HYBRID_PORT_COUNTS:
                out.append(Architecture(
                    'hybrid', f'hybrid|{ad}|{n}-port', ad,
                    {'oxidizer_type': ox, 'fuel_type': fu, 'port_count': n},
                    (_var_band('chamber_pressure_bar', 'bar',
                               'hybrid.chamber_pressure_bar'),
                     Variable('of_ratio', '', _const(lo, hi),
                              'hybrid_of_band() of the hybrid engine'),
                     _var_band('initial_gox_kg_m2_s', 'kg/m2/s',
                               'hybrid.initial_gox_kg_m2_s'), eps) + gorev,
                    ('steel_304', 'aluminum_6061'), _SUB_HYBRID))
    if 'solid' in req.motor_classes:
        for ad, (it,) in req.propellants_of('solid'):
            for g in SOLID_GRAINS:
                deg = [_var_band('chamber_pressure_bar', 'bar',
                                 'solid.chamber_pressure_bar')]
                if g != 'end_burner':
                    deg.append(_var_band('core_ratio', '',
                                         'solid.core_ratio'))
                deg += [_var_band('insulation_thickness_mm', 'mm',
                                  'solid.insulation_thickness_mm'),
                        _var_eps(req.ambient_pressure_bar,
                                 SOLID_MIN_DESIGN_EXPANSION_RATIO)]
                out.append(Architecture(
                    'solid', f'solid|{ad}|{g}', ad,
                    {'propellant_type': it, 'grain_type': g}, tuple(deg) + gorev,
                    ('steel', 'aluminum'), _SUB_SOLID))
    if 'liquid' in req.motor_classes:
        for ad, (ox, fu) in req.propellants_of('liquid'):
            for cyc, cool in LIQUID_LAYOUTS:
                if cyc in ('expander', 'expander_bleed') \
                        and fu not in EXPANDER_FUELS:
                    continue
                bant = ('liquid.pressure_fed.chamber_pressure_bar'
                        if cyc == 'pressure_fed'
                        else 'liquid.pump_fed.chamber_pressure_bar')
                deg = [_var_band('chamber_pressure_bar', 'bar', bant),
                       Variable('of_ratio', '',
                                _const(*C.LIQUID_OF_BANDS[(fu, ox)]),
                                'method choice inside OF_OPTIMUM_SCAN_BAND '
                                'of the liquid engine'), eps]
                if cool == 'regenerative':
                    # Isıl kısıtı belirleyen geometri: büzülme oranı hazne
                    # ısı yükünü, kanal sayısı ve genişliği soğutucu
                    # tarafını değiştirir.
                    deg += [_var_band('contraction_ratio', '',
                                      'liquid.contraction_ratio'),
                            _var_band('cooling_channel_fill', '',
                                      'liquid.cooling_channel_fill'),
                            _var_band('liner_thickness_mm', 'mm',
                                      'liquid.liner_thickness_mm')]
                    if f'liquid.film_cooling_percent.{fu}' in C.SEARCH_BANDS:
                        deg.append(_var_band(
                            'film_cooling_percent', '%',
                            f'liquid.film_cooling_percent.{fu}'))
                    if CHANNEL_SECTION_IS_INPUT:
                        deg.append(_var_band(
                            'cooling_channel_width_mm', 'mm',
                            'liquid.cooling_channel_width_mm'))
                        # Hız hedefi yalnız süperkritik (gaz benzeri)
                        # soğutucuda aranır; RP-1 sıvıdır, motorun hedefi
                        # SP-8087'nin sıvı sınırının içindedir.
                        if f'liquid.coolant_velocity.{fu}' in C.SEARCH_BANDS:
                            deg.append(_var_band(
                                'coolant_velocity_target_m_s', 'm/s',
                                f'liquid.coolant_velocity.{fu}'))
                hiper = (fu, ox) in LIQUID_HYPERGOLIC_PAIRS
                out.append(Architecture(
                    'liquid', f'liquid|{ad}|{cyc}|{cool}', ad,
                    {'oxidizer_type': ox, 'fuel_type': fu,
                     'engine_cycle': cyc, 'cooling_type': cool}, tuple(deg) + gorev,
                    # Ablatif astar arkasındaki cidarı motor 1200 K'de
                    # sınar; dayanım eğrisi oraya uzanan tek malzeme
                    # Inconel 625'tir (ötekiler "veri dışı" hükmü alır).
                    # Rejeneratifte bakır (C101) denendi: 18 noktanın
                    # 18'inde motorun astar gerilme hükmü geçmedi.
                    (('cucrzr',) if cool == 'regenerative'
                     else ('inconel_625',)),
                    _SUB_LIQUID + (() if hiper else ('igniter',))
                    + _SUB_CYCLE[cyc] + _SUB_COOLING[cool]))
    return out


def _critical_pressure_bar(fuel: str) -> Optional[float]:
    """Soğutucunun kritik basıncı (CoolProp, NIST hâl denklemleri)."""
    ad = {'methane': 'Methane', 'lh2': 'ParaHydrogen'}.get(fuel)
    if ad is None:
        return None
    from CoolProp.CoolProp import PropsSI
    return PropsSI('Pcrit', ad) / 1e5


#: Başlangıçta kanal ve astar (birim küp): kesit girdiyse dar kanal + ince
#: astar (cidar sıcaklığı ve ısıl gerilme birlikte düşer); 3 mm'lik sabit
#: kanalda ince astar eğilmeden kalır, orada orta kalınlık.
_THERMAL_START = {
    'cooling_channel_fill': {True: 1.0, False: 1.0},
    'liner_thickness_mm': {True: 0.0, False: 0.5},
    'cooling_channel_width_mm': {True: 0.05},
    'coolant_velocity_target_m_s': {True: 0.6},
    # Görevde kalkış itki/ağırlığının alt ucu: yüksek ivme alçakta yüksek
    # hız, yani sürükleme kaybı demektir. Ölçüldü (10 kg, 100 km; LOX/RP-1 gaz
    # jeneratörü, 43 bar, O/F 1,9, astar 0,7 mm; 24 Ara 2026): 4'te 412, 5'te
    # 500, 6'da 654 kg kalkış; 10'da uygun nokta yok. 0,1 (= 5) ile başlayan
    # derin arama 4'e inmiyordu.
    'liftoff_thrust_to_weight': {True: 0.0, False: 0.0},
}

#: LOX/RP-1 rejeneratif başlangıçları. Birincisi filmsizdir (düşük basınç,
#: yakıtça zengin: motorun uygun bulduğu nokta); ikincisi örnek sıvı motorun
#: bölgesi (%14 film). Yazılmayan değişken ``_THERMAL_START``tan gelir.
RP1_JACKET_STARTS = (
    {'chamber_pressure_bar': 30.0, 'of_ratio': 1.6,
     'film_cooling_percent': 0.0},
    {'chamber_pressure_bar': 35.0, 'of_ratio': 2.0,
     'film_cooling_percent': 14.0, 'contraction_ratio': 6.0,
     'liner_thickness_mm': 0.7},
    {'chamber_pressure_bar': 30.0, 'of_ratio': 2.0,
     'film_cooling_percent': 10.0, 'contraction_ratio': 6.0,
     'liner_thickness_mm': 0.6})


def _hybrid_start(a: Architecture, of_position: float) -> List[float]:
    out: List[float] = []
    d: Dict[str, Any] = {}
    for v in a.variables:
        if v.name in HYBRID_MISSION_START:
            x = v.encode(HYBRID_MISSION_START[v.name], d)
        else:
            x = {'of_ratio': of_position,
                 'liftoff_thrust_to_weight': 0.0}.get(v.name, 0.5)
        d[v.name] = v.decode(x, d, a.motor_class)
        out.append(x)
    return out


def thermal_starts(a: Architecture) -> List[Tuple[int, Tuple[float, ...]]]:
    """Isıl kısıttan türetilen başlangıç noktaları (malzeme, birim küp).

    Cidarı sınırlayan bağıntılar basınç ve karışım oranını dar bir banda
    sıkıştırır; rastgele örnekleme o bandı çoğu kez ıskalar. Noktalar yalnız
    aramanın nereden başlayacağını söyler, hüküm yine motorundur:

    * LOX/RP-1 ceket: kuruma pay verilmez (NASA TP-2862 ölçümü), bu yüzden
      cidar yalnız düşük basınçta, film soğutmayla ve dar kanalla tutar.
      Başlangıç, örnek sıvı motorun bulunduğu bölge (``RP1_JACKET_STARTS``).
    * Metan ve LH2 ceket: soğutucu kritik basıncın üstünde kalmalıdır
      (altında ceket çözümü doymada durur); başlangıç kritik basınca göre.
    * Ablatif: astar gerilemesi ısı akısıyla, akı P_c^0,8 ile artar (Bartz):
      başlangıç düşük basınç, yakıtça zengin.
    """
    if a.motor_class != 'liquid':
        # Hibrit ve katıda ısıl bant yoktur; görevde aralığın ortası, kalkış
        # itki/ağırlığı alt uçta.
        if not any(v.name == 'liftoff_thrust_to_weight'
                   for v in a.variables):
            return []
        if a.motor_class == 'hybrid':
            return [(0, tuple(_hybrid_start(a, u_of)))
                    for u_of in HYBRID_MISSION_OF_POSITIONS]
        return [(0, tuple(
            _THERMAL_START['liftoff_thrust_to_weight'][True]
            if v.name == 'liftoff_thrust_to_weight' else 0.5
            for v in a.variables))]
    fu, soguk = a.options['fuel_type'], a.options['cooling_type']
    deg = {v.name: v for v in a.variables}
    pc_lo, pc_hi = deg['chamber_pressure_bar'].bounds({})
    of_lo, of_hi = deg['of_ratio'].bounds({})
    if soguk == 'regenerative' and fu == 'rp1':
        noktalar = RP1_JACKET_STARTS
    elif soguk == 'regenerative':
        # Kritik basıncın üstü ve basınç bandının alt üçte biri: LH2'de
        # kritik basınç (13 bar) bandın altında kalır, ceket orada boğulur.
        p0 = max(1.15 * (_critical_pressure_bar(fu) or pc_lo),
                 pc_lo + (pc_hi - pc_lo) / 6.0)
        noktalar = [{'chamber_pressure_bar': p0,
                     'of_ratio': of_lo + k * (of_hi - of_lo)}
                    for k in (0.0, 0.2, 0.4)]
    else:
        noktalar = [{'chamber_pressure_bar': pc_lo + k * (pc_hi - pc_lo),
                     'of_ratio': of_lo + m * (of_hi - of_lo)}
                    for k, m in ((0.05, 0.1), (0.3, 0.1))]
    out = []
    for nokta in noktalar:
        u: List[float] = []
        d: Dict[str, Any] = {}
        for v in a.variables:
            hedef = nokta.get(v.name)
            x = (v.encode(hedef, d) if hedef is not None else
                 _THERMAL_START.get(v.name, {}).get(
                     CHANNEL_SECTION_IS_INPUT, 0.5))
            d[v.name] = v.decode(x, d, a.motor_class)
            u.append(x)
        if tuple(u) not in [t for _, t in out]:
            out.append((0, tuple(u)))
    return out


# --- Gerçek motor -----------------------------------------------------------


@contextlib.contextmanager
def _quiet():
    """Motorların konsol satırlarını susturur (sayıya dokunmaz)."""
    with contextlib.redirect_stdout(io.StringIO()):
        yield


class EngineRefused(ValueError):
    """Motor bu girdiyi adıyla reddetti (tasarım yok, sayı yok)."""


def page_limit_violation(motor_class: str,
                         request: Dict[str, Any]) -> Optional[str]:
    """Motor ekranının girdi bandını (``FORM_LIMITS``) aşan ilk alan.

    Motor sınıfı bandı denetlemez, ucu denetler; bant dışı aday burada
    "uygun" görünüp motor ekranında reddediliyordu (ölçüldü: KNDX, 1,3 kN,
    2,3 s; uçtan yanan tane 23,9 mm, ekranın alt sınırı 50 mm).
    """
    from hrma.validation.motor_validation import FORM_LIMITS
    for alan, (lo, hi, birim) in FORM_LIMITS.get(motor_class, {}).items():
        v = K.num(request.get(alan))
        if v is not None and not lo <= v <= hi:
            return (f'the {motor_class} motor page accepts {alan} between '
                    f'{lo:g} and {hi:g} {birim}'.rstrip() + f', this design '
                    f'needs {v:g}')
    return None


def new_analyzer() -> CombustionAnalyzer:
    """Hibrit adaylar arasında paylaşılabilen yanma çözücüsü. Sonuç
    önbelleksiz koşuyla bit-aynıdır (bekçili)."""
    return CombustionAnalyzer(memoize=True)


class _LiquidEngineWithoutAdvice(LiquidRocketEngine):
    """Gerçek sıvı motor; yalnız danışma amaçlı "Isp'yi en büyük yapan O/F"
    taraması atlanır (motor başına 50 CEA noktası). Bayrak motorun KENDİ prob
    bayrağıdır (performans haritası probları). Adayın okuduğu hiçbir sayı ve
    hüküm değişmez: bekçi satırı tam motorla ve ``/calculate_liquid`` ile
    bit-aynı karşılaştırır; :func:`recheck` de tam motoru koşar."""
    _harita_probu = True


def run_engine(motor_class: str, request: Dict[str, Any], *,
               analyzer: Optional[CombustionAnalyzer] = None,
               screening: bool = False, advice: bool = True,
               propellant_cache: Optional[Dict[Any, Dict[str, Any]]] = None,
               drawn: bool = False) -> Dict[str, Any]:
    """``request`` gövdesini gerçek motor sınıfıyla çözer.

    ``screening``: hibritte motorun kendi beyanlı yürüyüşsüz kipi
    (``uq_mode=True, track_performance=False``); katıda örnekleme kipi (motor
    çizilip tartılmaz). O kipte bulunan hiçbir sayı yayımlanmaz; aday tam
    motorla yeniden koşulur.
    ``advice=False`` yalnız sıvıdadır: danışma taraması atlanır, adayın
    sayıları aynıdır (:class:`_LiquidEngineWithoutAdvice`).
    ``drawn``: sıvıda kapak (ve enjektör plakası), ablatifte ayrıca kabuk ve
    astar, motor ekranındaki gibi çizilen montajdan okunur (montaj 1-3 s;
    yalnız son liste ve denetim).
    """
    try:
        with _quiet():
            if motor_class == 'hybrid':
                kw = dict(request)
                if screening:
                    kw.update(uq_mode=True, track_performance=False)
                return HybridRocketEngine(combustion_analyzer=analyzer,
                                          **kw).calculate()
            if motor_class == 'solid':
                ov = dict(request)
                ctor = {k: ov[k] for k in
                        ('grain_type', 'propellant_type', 'chamber_diameter',
                         'grain_length', 'core_diameter', 'chamber_pressure',
                         'burn_rate_a', 'burn_rate_n')}
                m = SolidRocketEngine(overrides=ov, **ctor)
                # Genişleme oranı arama değişkenidir: motorun kendisi
                # ortam basıncına genişletmesin (ucun
                # ``fixed_expansion_ratio`` alanıyla aynı yöntem).
                if ov.get('fixed_expansion_ratio') is not None:
                    m.pin_expansion_ratio(ov['fixed_expansion_ratio'])
                # Eleme: motorun kendi örnekleme kipi (Monte Carlo ile aynı).
                # İtki, süre ve hükümler aynıdır; montaj kurulmaz, kuru kütle
                # kestirimdir.
                m._skip_diagnostic_models = bool(screening)
                r = m.calculate_performance()
                if r.get('error'):
                    raise EngineRefused(str(r['error'])[:400])
                # Ucun ortak geometri bloğu: motorun dış çapı çizilen nozulu
                # da kapsar (``flight_vehicle``). Blok yokken çap, motor
                # ekranınınkinden küçük çıkıyordu (ölçüldü: 85,3 ve 87,3 mm).
                r['motor_geometry'] = solid_results_to_motor_geometry(r)
                return r
            ctor = {k: request[k] for k in
                    ('thrust', 'chamber_pressure', 'mixture_ratio',
                     'fuel_type', 'oxidizer_type', 'cooling_type',
                     'injector_type')}
            cift = (request['fuel_type'], request['oxidizer_type'])
            sinif = (LiquidRocketEngine if advice
                     else _LiquidEngineWithoutAdvice)
            m = sinif(
                overrides=dict(request),
                propellant_data=(propellant_cache or {}).get(cift), **ctor)
            if propellant_cache is not None and cift not in propellant_cache:
                # Motorun kendi veri deposundan BİR kez okunur (uq_adapters
                # ile aynı yol): her adayda dosya kilidi ve depo okuması yok.
                propellant_cache[cift] = dict(m.web_propellant_data)
            # Pc–O/F tasarım haritası adayın hiçbir sayısına girmez; motorun
            # kendi beyanlı atlama kipi (uq_adapters ile aynı).
            m._skip_optimization_maps = True
            r = m.calculate_performance()
            r['_design_space_separation_refusal'] = (
                m.fixed_nozzle_separation_refusal() is not None)
            if drawn:
                # Uç ile aynı sıra: ortak geometri, sonra montajın kütlesi.
                # Yokken satır 169,5 kg, açılan motor 181,9 kg diyordu
                # (LOX/RP-1, 10 bar, 24 Ara 2026): kabuğun ön ucundaki
                # yakıt geçitleri yalnız montajda tartılıyor. Rejeneratif
                # motorda plaka en sıcak cidarın dayanımıyla boyutlanıyordu:
                # satır 429,8 kg, açılan motor 429,1 kg (LOX/RP-1, 73 kN).
                r['motor_geometry'] = liquid_results_to_motor_geometry(r)
                m.declare_drawn_head_end_mass(r)
            return r
    except EngineRefused:
        raise
    except (ValueError, ArithmeticError, KeyError, TypeError, IndexError,
            RuntimeError) as e:
        raise EngineRefused(f'{type(e).__name__}: {str(e)[:360]}') from e


# --- Ölçütler (tek tanım, üç sınıfta aynı) ----------------------------------

def _tank_shell_kg(tank: Dict[str, Any], density: float) -> Optional[float]:
    """Hibrit oksitleyici tankı kabuk kütlesi, motorun YAYIMLADIĞI ölçülerden.

    3.1.0'dan beri hibrit motor kabuğu kendisi tartar ve kuru kütlesine
    ekler; bu işlev yalnız kalemi yayımlamayan koşu içindir. Aynı bağıntı
    kullanılır (``LiquidRocketEngine`` tank kartı: silindir π·D·L ve iki uç
    2·π·r², cidar kalınlığıyla), yalnız uçlar kendi kalınlığıyla.

    3.1.0 A1 (CV-9): motor başlık tipini yayımlıyorsa kabuk hacmi sıvı motorun
    ortak bağıntısından (``tank_mass_properties.TankMeridian``: gövde halkası +
    başlıkların Steiner hacmi), yani çizilen katının hacmi.
    """
    d, l, t, tu = (K.num(tank.get(k)) for k in
                   ('diameter_m', 'length_m', 'wall_thickness_m',
                    'end_closure_thickness_m'))
    if None in (d, l, t, tu):
        return None
    tip = tank.get('head_type')
    if tip is not None:
        from hrma.analysis import tank_mass_properties as tmp
        k = tmp.HEAD_DEPTH_TO_RADIUS.get(tip)
        if k is None:
            return None
        try:
            m = tmp.TankMeridian(tip, d / 2, l - k * d, t, tu)
        except ValueError:
            return None
        return density * m.shell_volumes_m3()['total']
    return density * (math.pi * d * l * t + 2 * math.pi * (d / 2) ** 2 * tu)


def _solid_scale(results: Dict[str, Any]) -> Optional[float]:
    """Elemede çizilmeyen parçaların kütle ölçeği ``p D² ρ/σ_akma`` (yalnız
    oran kurmak için). Üs ölçümdendir: çizilen 36 motorda (27,5-80 bar, tane
    47-235 mm) p·D² sabiti %17, benzerlik kuralının p·D³'ü %37 dağılıyor
    (kanıt ``V310/bit-ucus-tasarim/olcum/eleme_us.txt``); uç halkası ve
    tutucunun genişliği çapla değil sabit payla gidiyor."""
    c = K.get(results, 'structural_analysis', 'case_analysis') or {}
    p, d, sy = (K.num(results.get('chamber_pressure')),
                K.num(results.get('chamber_diameter')),
                K.num(c.get('yield_strength_mpa')))
    malz = c.get('case_material')
    if None in (p, d, sy) or not malz:
        return None
    return p * d ** 2 * float(get_material(malz)['density']) / sy


def _undrawn_estimate_kg(results: Dict[str, Any],
                         ref: Dict[str, float]) -> Optional[float]:
    """Elemede çizilmeyen parçaların kestirimi [kg].

    Referans motorun payı ölçekle taşınır. Segman bu basınç ve çapta DIN 472
    kapasitesiyle tutmuyorsa birleşim cıvatalı olur ve çok daha ağırdır:
    referansın cıvatalı payı kullanılır."""
    x = _solid_scale(results)
    if x is None:
        return None
    k = ref['per_scale']
    if ref.get('bolted_per_scale') and ref.get('ring_offset_mm'):
        from hrma.data import fastener_tables as ft
        c = K.get(results, 'structural_analysis', 'case_analysis') or {}
        d1 = ref['ring_offset_mm'] + float(results['chamber_diameter'])
        s = ft.retaining_ring_for_bore(d1)
        yuk = (float(results['chamber_pressure']) / 10.0 * math.pi / 4.0
               * d1 * d1 * float(c.get('design_safety_factor') or 1.0))
        if s is None or 1e3 * min(
                s['F_N_kN'] * float(c['yield_strength_mpa'])
                / ft.DIN472_GROOVE_REFERENCE_YIELD_MPA, s['F_R_kN']) < yuk:
            k = ref['bolted_per_scale']
    return k * x


#: Kütlenin nereden geldiği (ekran bunu yazar): çizilen motorun bütün
#: parçaları ya da kestirim.
MASS_DRAWN, MASS_ESTIMATE = 'drawn_assembly', 'estimate'


def _mass_source(motor_class: str, results: Dict[str, Any],
                 items: List[Dict[str, Any]], screened: bool) -> str:
    if screened or motor_class == 'liquid':
        # Sıvı motorun kütlesi yayımlanmış motorların bağıntısındandır.
        return MASS_ESTIMATE
    if motor_class == 'solid':
        return (MASS_DRAWN if K.get(
            results, 'design_summary', 'masses', 'inert_breakdown',
            'source') == 'drawn_assembly' else MASS_ESTIMATE)
    return (MASS_DRAWN if any(k['key'] == 'drawn_motor_parts'
                              for k in items) else MASS_ESTIMATE)


def metrics_of(motor_class: str, results: Dict[str, Any],
               screen_ref: Optional[Dict[str, float]] = None, *,
               flight: bool = False, drawn: Optional[bool] = None
               ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """(ölçütler, araç şeması). Isp = teslim edilen toplam itki / (g0 ×
    harcanan itici): üç sınıfta tek tanım, motorun yayımladığı iki sayıdan.

    ``drawn``: dış çap, uçuş ekranındaki gibi çizilen motorun en geniş
    parçasından (flanş, manifold). Hibrit ve katının tam koşusunda her zaman;
    sıvıda montaj yalnız bunun için kurulduğundan arama vermez, son liste
    verir (:meth:`Evaluator.evaluate`).
    """
    if drawn is None:
        drawn = screen_ref is None and motor_class != 'liquid'
    if drawn and motor_class == 'hybrid':
        mass_items.drawn_hybrid_motor(results)
    v = normalize(motor_class, results, assembly=drawn)
    f = v['flight_thrust']
    i_del = K.num(f.get('total_impulse_ns'))
    if motor_class == 'liquid' and not flight and K.get(
            results, 'design_ambient', 'is_sea_level') is False:
        # Uçuş itkisi deniz seviyesi referanslıdır; vakum ya da irtifa
        # tasarımında gereksinim o ortamdadır ve motorun kendi yayımladığı
        # toplam itki okunur (deniz seviyesinde ikisi aynı sayıdır).
        i_del = K.num(results.get('total_impulse'))
    t = K.num(f.get('burn_time'))
    yanan = K.num(f.get('propellant_consumed_kg'))
    yuklu = K.num(f.get('propellant_loaded_kg'))
    kalan = K.num(f.get('propellant_residual_kg')) or 0.0
    govde = v['airframe_resolved'] or {}
    kalemler = [{'key': k['key'], 'mass_kg': k['mass_kg']}
                for k in v.get('engine_inert_mass_items') or []]
    disarida: List[Dict[str, str]] = []
    rezerv = 0.0
    boy = K.num(govde.get('length_behind_nose_m')) or K.num(
        v.get('engine_length_m'))
    cap = max([x for x in (K.num(govde.get('body_diameter_m')),
                           K.num(v.get('engine_od_m'))) if x is not None],
              default=None)

    if motor_class == 'hybrid':
        tank_kg = None
        if screen_ref is not None:
            # Yürüyüşsüz kipte tank bloğu koşmaz: tank kütlesi ve yığın boyu
            # tam motorlu referanstan oranlanır (yalnız arama içi kestirim).
            # Enjektör plakası da öyle: et ∝ çap, kütle ∝ çap³.
            ox = K.num(results.get('oxidizer_mass'))
            if ox is not None:
                tank_kg = screen_ref['tank_kg_per_ox_kg'] * ox
                d_tank = (screen_ref['tank_d_m']
                          * (ox / screen_ref['ox_kg']) ** (1 / 3))
                l_tank = (screen_ref['tank_l_m']
                          * (ox / screen_ref['ox_kg']) ** (1 / 3))
                boy = None if boy is None else (
                    K.num(v['engine_length_m']) + l_tank)
                cap = None if cap is None else max(cap, d_tank)
            d_k = K.num(results.get('chamber_diameter'))
            if d_k is not None and cap is not None:
                # Flanşın payı: referans motorun çizilen dış çapı / hazne çapı.
                cap = max(cap, screen_ref['od_per_chamber'] * d_k)
            if d_k is not None and screen_ref.get('injector_kg') is not None:
                kalemler.append({
                    'key': 'injector_plate',
                    'mass_kg': screen_ref['injector_kg']
                    * (d_k / screen_ref['chamber_diameter_m']) ** 3})
        else:
            tanklar = v.get('propellant_tanks') or []
            malz = K.get(results, 'oxidizer_tank_pressure_vessel', 'material')
            if tanklar and malz:
                tank_kg = _tank_shell_kg(tanklar[0],
                                         float(get_material(malz)['density']))
        # 3.1.0: tam hibrit koşusu tankın kabuğunu kendi kaleminde verir;
        # ikinci kez eklenmez. Yürüyüşsüz tarama ve tankı boyutlanmamış
        # motorda kalem burada kurulur.
        if not any(k['key'] == 'tank_structure' for k in kalemler):
            kalemler.append({'key': 'tank_structure', 'mass_kg': tank_kg})
    elif motor_class == 'solid' and screen_ref is not None:
        # Eleme: çizilmeyen parçaların (arka birleşim, nozul gövdesi,
        # yalıtım) payı bir tam montajdan p·D³·(ρ/σ) ile ölçeklenir.
        cap = None if cap is None else cap * screen_ref.get('od_ratio', 1.0)
        kalemler.append({
            'key': 'undrawn_parts_estimate',
            'mass_kg': _undrawn_estimate_kg(results, screen_ref)})
    elif motor_class == 'liquid':
        rezerv = sum(k['mass_kg'] for k in kalemler
                     if k['key'] == 'reserve_propellant')
        # Enjektör ve şişe aşağıda parça modülüyle tartılır.
        for k in K.get(results, 'component_sizing', 'not_weighed') or []:
            if k.get('key') != 'injector_assembly':
                disarida.append({'key': str(k.get('key')),
                                 'reason': 'not weighed by the liquid engine'})
        # Y7: baş taraf tartılamadıysa motorun kütlesi alt sınırdır.
        alt = K.get(results, 'component_sizing', 'dry_mass_lower_bound') or {}
        disarida += [{'key': p, 'reason': str(alt.get('reason'))[:300]}
                     for p in alt.get('parts') or []
                     if p in ('head_end', 'head_end_part')]
        for k in v.get('vehicle_items_not_in_engine') or []:
            disarida.append({'key': str(k.get('key')),
                             'reason': 'vehicle item, not estimated by HRMA'})
    if screen_ref is None:
        ek, yok = mass_items.added_items(motor_class, results)
        # Sıvıda şişe ve gaz aracın kendi kalemlerindedir; iki kez sayılmaz.
        var = {k['key'] for k in kalemler}
        kalemler += [k for k in ek if k['key'] not in var]
        adli = {k['key'] for k in yok}
        disarida = [k for k in disarida if k['key'] not in adli] + yok

    eksik = [k['key'] for k in kalemler if K.num(k['mass_kg']) is None]
    olu = None if (eksik or not kalemler) else float(
        sum(k['mass_kg'] for k in kalemler))
    kuru = None if olu is None else olu - rezerv
    yuk = None if (olu is None or yuklu is None) else olu + yuklu
    m = {
        'total_impulse_ns': i_del, 'burn_time_s': t,
        'average_thrust_n': (None if None in (i_del, t) or t <= 0
                             else i_del / t),
        'isp_s': (None if None in (i_del, yanan) or yanan <= 0
                  else i_del / (yanan * G_0)),
        'dry_mass_kg': kuru, 'loaded_mass_kg': yuk,
        'propellant_burned_kg': yanan, 'propellant_unburned_kg':
            rezerv + kalan,
        'length_m': boy, 'outer_diameter_m': cap,
        'mass_items': kalemler, 'mass_not_included': disarida,
        # Birleşimi çizilemeyen hibritin kütlesi alt sınırdır (H8).
        'mass_source': _mass_source(motor_class, results, [] if any(
            q['key'] in ('head_joint', 'aft_joint') for q in disarida)
            else kalemler,
                                    screen_ref is not None),
    }
    if motor_class == 'liquid' and K.get(
            results, 'detailed_feed_system', 'feed_system_type') == \
            'turbopump':
        m['engine_mass_cross_check'] = mass_items.engine_mass_cross_check(
            results)
    if motor_class == 'liquid' and results.get('cooling_type') == \
            'regenerative':
        c = results.get('cooling_system') or {}
        # Süperkritik marş (LH2, metan) izin sıcaklığını ayrıca yayımlamaz;
        # hükmün okuduğu sayı astar malzemesinin kaydındadır.
        izin = K.num(K.get(results, 'thermal_protection', 'station_march',
                           'material_allowable_K'))
        astar = next((k.get('material_key') for k in K.get(
            results, 'structural_analysis', 'chamber_structure',
            'wall_layers') or [] if k.get('role') == 'liner'), None)
        if izin is None and astar:
            izin = K.num(get_material(astar).get('allowable_temperature'))
        m['cooling'] = {
            'wall_temperature_k': K.num(c.get('wall_temperature_solved_K')),
            'allowable_k': izin,
            'channel_count': c.get('cooling_channels'),
            'channel_width_mm': K.num(c.get('channel_width_mm')),
            'channel_height_mm': K.num(c.get('channel_height_mm')),
            'coolant_velocity_m_s': K.num(c.get('coolant_velocity'))}
    if eksik:
        m['mass_missing'] = eksik
    return m, v


# --- İstek gövdeleri --------------------------------------------------------

def _hybrid_request(a: Architecture, d, req, thrust, burn_time):
    ox, fu = a.options['oxidizer_type'], a.options['fuel_type']
    return {
        'thrust': round(thrust, 3), 'burn_time': burn_time,
        'oxidizer_type': ox,
        'fuel_type': fu, 'of_ratio': d['of_ratio'],
        'chamber_pressure': d['chamber_pressure_bar'],
        'atmospheric_pressure': req.ambient_pressure_bar,
        'expansion_ratio': d['expansion_ratio'],
        'initial_gox': d['initial_gox_kg_m2_s'],
        'port_count': a.options['port_count'],
        'chamber_material': d['material'], 'nozzle_material': 'graphite',
        'safety_factor': req.safety_factor,
        # /calculate ile aynı c* verimi (tek çözümleyici, kaynaklı).
        'eta_c_star': resolve_hybrid_c_star_efficiency(ox, fu)['eta_engine'],
    }


def bates_segments(length_mm, outer_mm, core_mm) -> int:
    """Nötr yanan BATES bölüt sayısı: L0 = (3·D + d)/2 (R. Nakka, "BATES
    grain" boyutlandırma bağıntısı; alan başta ve sonda eşit)."""
    return max(1, int(round(length_mm / (0.5 * (3 * outer_mm + core_mm)))))


def _solid_request(a: Architecture, d, req, outer_mm, length_mm):
    it, g = a.options['propellant_type'], a.options['grain_type']
    # Uç yanmada göbek yoktur; motorun kurucu geometri kapısı sayı ister.
    # Mikron basamağı: istekteki sayı formda okunur kalsın.
    core = round(outer_mm * d.get('core_ratio', 0.1), 3)
    r_a, r_n = _catalog_burn_rate(it)
    q = {
        'grain_type': g, 'propellant_type': it, 'chamber_diameter': outer_mm,
        'grain_length': length_mm, 'core_diameter': core,
        'chamber_pressure': d['chamber_pressure_bar'],
        'burn_rate_a': float(r_a), 'burn_rate_n': float(r_n),
        # Yanma hızı yasası adıyla: motor, adı verilmeyen KNDX/KNSB'de
        # parçalı yasayı kendiliğinden kullanır, form ise seçiciyi 'custom'
        # (tek üslü) gönderir; ikisi başka toplam itki verir.
        'burn_rate_preset': it if burn_rate_db.has_law(it) else 'custom',
        'fixed_expansion_ratio': d['expansion_ratio'],
        'case_material': d['material'], 'yield_strength_source': 'material',
        'safety_factor': req.safety_factor, 'nozzle_material': 'graphite',
        'grain_support': 'cartridge_loaded',
        'insulation_thickness': d['insulation_thickness_mm'],
        'atm_pressure': req.ambient_pressure_bar * 100.0,
        **C.SOLID_FORM_EFFICIENCIES,
    }
    if g == 'bates':
        q['grain_count'] = bates_segments(length_mm, outer_mm, core)
    return q


def channel_count_for(thrust_n: float, d: Dict[str, Any],
                      ambient_bar: float) -> Optional[int]:
    """Doluluk oranı → kanal sayısı; tam dolulukta ``None`` (motor kendisi
    sığdırır).

    Boğaz çapı motordan önce bilinmez: ideal itki katsayısıyla (γ = 1,2;
    Sutton & Biblarz 9. baskı, denk. 3-30) kestirilir ve sığma ölçütü motorun
    kendi işlevinden okunur. Kestirim sığandan fazlasını vermesin diye pay
    bırakılır; istekte duran sayı kesindir, sığıp sığmadığına motor bakar.
    """
    f = d['cooling_channel_fill']
    if f >= 1.0 - 1e-9:
        return None
    g, pc, eps = C.EXPANSION_SEARCH_GAMMA, d['chamber_pressure_bar'], d[
        'expansion_ratio']
    lo, hi = 1e-6, 0.56
    for _ in range(60):        # ε azalan bir işlevdir: ikiye bölme
        r = math.sqrt(lo * hi)
        lo, hi = (r, hi) if expansion_ratio_for(1.0, r) > eps else (lo, r)
    r = math.sqrt(lo * hi)
    cf = math.sqrt(2 * g * g / (g - 1) * (2 / (g + 1)) ** ((g + 1) / (g - 1))
                   * (1 - r ** ((g - 1) / g))) + (r - ambient_bar / pc) * eps
    r_t = math.sqrt(thrust_n / (cf * pc * 1e5) / math.pi)
    w = d.get('cooling_channel_width_mm')
    n = channel_fit_limit(
        r_t, d.get('liner_thickness_mm', 1e3 * REGEN_LINER_THICKNESS_M)
        * 1e-3,
        COOLING_CHANNEL_WIDTH_DEFAULT_M if w is None else w * 1e-3,
        COOLING_CHANNEL_LAND_DEFAULT_M)['n_max']
    return max(4, int(C.CHANNEL_FIT_MARGIN * f * n))


#: Sıvı motor formunun yoğunluk ve viskozite kutularına yazdığı anlamlı
#: basamak (``static/ui/js/sivi_form.js`` BAS_YOG, BAS_TASI). Bekçi:
#: ``tests/test_v310_tasarim_uc.py`` iki kaynağın sayısını karşılaştırır.
FORM_DENSITY_DIGITS = 6
FORM_VISCOSITY_DIGITS = 4


@functools.lru_cache(maxsize=None)
def form_fluid_properties(propellant: str) -> Tuple[Optional[float],
                                                    Optional[float]]:
    """İticinin depolama durumundaki (yoğunluk [kg/m³], viskozite [Pa·s])
    değeri, motor formunun doldurduğu basamakla.

    Motor ekranı bu iki kutuyu ``/api/get-propellant-properties``ten doldurur;
    aday onlarsız (motorun tablo değeriyle) çözülürse aynı motor o ekranda
    başka sayı verir (ölçüldü: LOX/metan 25 kN'de Isp 279,47586 ve 279,47615
    s). Kaynak ucun kaynağıdır (CoolProp, ``DEFAULT_STORAGE_STATE``);
    çözülemeyen iticide ``None``: form da o kutuyu boş bırakır.
    """
    from hrma.data.open_source_propellant_api import propellant_api
    try:
        p = propellant_api.get_coolprop_properties(propellant)
    except Exception:       # veri katmanı arızası: sayı uydurulmaz
        return None, None
    rho, mu = (K.num((p or {}).get(k)) for k in ('density', 'viscosity'))
    # Depolama durumu tanımlı olmayan akışkanda (etanol: 298 K'de sıvı) form
    # da kutuyu boş bırakır.
    if rho is None or not rho > 0.0 or p.get('phase') != 'liquid (saturated)':
        return None, None
    return (float(f'{rho:.{FORM_DENSITY_DIGITS}g}'),
            float(f'{mu:.{FORM_VISCOSITY_DIGITS}g}') if mu else None)


def _liquid_request(a: Architecture, d, req, thrust, burn_time,
                    feed_pressure=None):
    q = {
        'thrust': thrust, 'max_burn_duration': burn_time,
        'chamber_pressure': d['chamber_pressure_bar'],
        'mixture_ratio': d['of_ratio'], 'fuel_type': a.options['fuel_type'],
        'oxidizer_type': a.options['oxidizer_type'],
        'cooling_type': a.options['cooling_type'],
        'injector_type': 'unlike_impinging',
        'engine_cycle': a.options['engine_cycle'],
        'nozzle_expansion_ratio': d['expansion_ratio'],
        'chamber_material': d['material'],
        'combustion_efficiency': req.liquid_combustion_efficiency_pct,
        'safety_factor': req.safety_factor,
        # Motorun kendi varsayılanı; adıyla yazılır, çünkü formun seçicisi
        # başka bir varsayılanla (konik) doğar.
        'nozzle_type': NOZZLE_TYPE_DEFAULT,
    }
    if a.options['engine_cycle'] == 'electric_pump':
        from hrma.engines.electric_pump_cycle import DRIVE_PARAMETER_SETS
        from hrma.engines.liquid_rocket_engine import ELECTRIC_DRIVE_FIELDS
        kume = DRIVE_PARAMETER_SETS[ELECTRIC_DRIVE_SET]
        q.update({alan: round(getattr(kume, ad) / carpan, 9)
                  for alan, (ad, carpan) in ELECTRIC_DRIVE_FIELDS.items()})
    for rol in ('fuel', 'oxidizer'):
        rho, mu = form_fluid_properties(a.options[f'{rol}_type'])
        if rho is not None:
            q[f'{rol}_density'] = rho
        if mu is not None:
            q[f'{rol}_viscosity'] = mu
    if req.ambient_pressure_bar <= 0.0:
        q['design_ambient_mode'] = 'vacuum'
    elif abs(req.ambient_pressure_bar - 1.01325) > 1e-9:
        q['design_ambient_mode'] = 'pressure'
        q['design_ambient_pressure_bar'] = req.ambient_pressure_bar
    if feed_pressure is not None:
        q['feed_pressure'] = feed_pressure
    if 'contraction_ratio' in d:
        q['contraction_ratio'] = d['contraction_ratio']
        n = channel_count_for(thrust, d, req.ambient_pressure_bar)
        if n is not None:
            q['cooling_channels'] = n
        q['chamber_wall_thickness'] = d['liner_thickness_mm']
        for ad, alan in (('film_cooling_percent', 'film_cooling_percent'),
                         ('cooling_channel_width_mm', 'cooling_channel_width'),
                         ('coolant_velocity_target_m_s',
                          'coolant_velocity_target')):
            if ad in d:
                q[alan] = d[ad]
    return q


# --- Gereksinime boyutlandırma ----------------------------------------------


@dataclass
class Evaluator:
    """Adayları gereksinime boyutlandırır ve değerlendirir.

    Sayaçlar yayımlanır (kaç gerçek motor koşusu). Önbellek yalnız AYNI
    istek gövdesi içindir.
    """
    req: RequirementSet
    analyzer: Any = field(default_factory=new_analyzer)
    engine_runs: Dict[str, int] = field(default_factory=lambda: {
        c: 0 for c in C.MOTOR_CLASSES})
    screen_runs: Dict[str, int] = field(default_factory=lambda: {
        c: 0 for c in C.MOTOR_CLASSES})
    _screen_ref: Dict[str, float] = field(default_factory=dict)
    _propellants: Dict[Any, Dict[str, Any]] = field(default_factory=dict)
    _feed: Dict[str, float] = field(default_factory=dict)
    _start: Dict[str, Tuple[float, float]] = field(default_factory=dict)
    _gaps: Dict[Tuple[str, str], List[str]] = field(default_factory=dict)

    # -- tek koşu --
    def _run(self, cls, q, screening=False, drawn=False):
        if screening:
            self.screen_runs[cls] += 1
        else:
            self.engine_runs[cls] += 1
        return run_engine(cls, q, analyzer=self.analyzer
                          if cls == 'hybrid' else None, screening=screening,
                          advice=False,
                          propellant_cache=self._propellants, drawn=drawn)

    # -- F, t verilince motor --
    def _size_hybrid(self, a, d, thrust, burn_time, screening):
        i_hedef = thrust * burn_time
        ref = self._screen_ref or None
        oran = ref['delivery'] if ref else 0.9
        if screening:
            q = _hybrid_request(a, d, self.req, thrust / oran, burn_time)
            r = self._run('hybrid', q, True)
            m, v = metrics_of('hybrid', r, ref)
            # Yürüyüşsüz kip istenen itkiyi döner; teslim oranı referanstan.
            for k in ('total_impulse_ns', 'average_thrust_n', 'isp_s'):
                m[k] = None if m[k] is None else m[k] * oran
            return q, r, m, v
        for _ in range(4):
            q = _hybrid_request(a, d, self.req, thrust / oran, burn_time)
            r = self._run('hybrid', q)
            m, v = metrics_of('hybrid', r)
            if m['total_impulse_ns'] is None:
                break
            sapma = m['total_impulse_ns'] / i_hedef
            if abs(sapma - 1.0) <= 0.3 * C.IMPULSE_REL_TOL:
                break
            oran *= sapma
        return q, r, m, v

    def _size_solid(self, a, d, thrust, burn_time, screening=False):
        i_hedef = thrust * burn_time
        g = a.options['grain_type']
        rho = float(K.num(_solid_density(a.options['propellant_type'])))
        phi = d.get('core_ratio', 0.0)
        # Başlangıç: 7 mm/s yanma hızı, 200 s Isp. Yalnız ilk tahmin; döngü
        # motorun kendi süresine ve itkisine göre düzeltir.
        web = 7.0 * burn_time
        kutle = i_hedef / (200.0 * G_0)
        if g == 'end_burner':
            boy = web
            cap = 1e3 * math.sqrt(4 * kutle / (rho * math.pi * boy * 1e-3))
        else:
            cap = 2 * web / (1 - phi)
            boy = 1e3 * kutle / (rho * math.pi / 4 * (1 - phi ** 2)
                                 * (cap * 1e-3) ** 2)
        en_iyi = None
        for _ in range(C.SIZING_MAX_ITER):
            if min(cap, boy) < C.SOLID_MIN_GRAIN_MM:
                raise EngineRefused(
                    'no grain of this family meets the burn time and the '
                    'total impulse together: the sizing loop left the '
                    f'geometry range (outer diameter {cap:.0f} mm, length '
                    f'{boy:.1f} mm)')
            q = _solid_request(a, d, self.req, round(cap, 3), round(boy, 3))
            # Döngü örnekleme kipiyle koşar: itki ve süre tam motorla aynı.
            r = self._run('solid', q, True)
            m, v = metrics_of('solid', r, self._solid_ref())
            i, t = m['total_impulse_ns'], m['burn_time_s']
            if not i or not t:
                raise EngineRefused('the solid engine published no thrust '
                                    'curve for this grain')
            ei, et = i / i_hedef, t / burn_time
            puan = max(abs(ei - 1) / C.IMPULSE_REL_TOL,
                       abs(et - 1) / C.thrust_time_tol('solid'))
            if en_iyi is None or puan < en_iyi[0]:
                en_iyi = (puan, q, r, m, v)
            if puan <= 0.5:
                break
            if g == 'end_burner':
                yeni_boy = boy / et
                cap *= math.sqrt(boy / yeni_boy / ei)
                boy = yeni_boy
            else:
                k = min(max(1.0 / et, 0.5), 2.0)
                cap *= k
                boy *= min(max(1.0 / (ei * k * k), 0.25), 4.0)
        if screening:
            return en_iyi[1:]
        # Son nokta tam montajla tartılır: uca giden motorun kütlesi.
        q = en_iyi[1]
        r = self._run('solid', q)
        m, v = metrics_of('solid', r)
        return q, r, m, v

    def _solid_ref(self):
        return self._screen_ref or {'per_scale': 0.0}

    def calibrate_solid(self, a: Architecture) -> Optional[str]:
        """Bir TAM montaj: elemenin kuru kütle kestirimi buradan ölçeklenir.
        Referans yanlışsa yalnız sıralama etkilenir; son listedeki adaylar
        yeniden tartılır."""
        if self._screen_ref:
            return None
        d = a.decode([0.5] * len(a.variables))
        f, t = ((self.req.thrust_n, self.req.burn_time_s)
                if self.req.mission is None else (3000.0, 3.0))
        try:
            q, r, m, _v = self._size_solid(a, d, f, t)
        except EngineRefused as e:
            return str(e)
        try:
            h = metrics_of('solid', self._run('solid', q, True),
                           {'per_scale': 0.0})[0]
            hizli = h['dry_mass_kg']
        except EngineRefused as e:
            return str(e)
        x = _solid_scale(r)
        if None in (x, hizli, m['dry_mass_kg']) or \
                m['mass_source'] != MASS_DRAWN:
            return 'the reference motor could not be assembled'
        b = K.get(r, 'structural_analysis', 'aft_closure_joint') or {}
        eksik = max(m['dry_mass_kg'] - hizli, 0.0)
        # Kasanın üstüne taşan parça (uç halkası) dış çapı büyütür.
        ref = {'per_scale': eksik / x, 'od_ratio':
               m['outer_diameter_m'] / h['outer_diameter_m']}
        segman, civata = (K.num(b.get(t + '_mass_kg')) for t in
                          ('retaining_ring', 'bolted'))
        if b.get('type') == 'retaining_ring' and None not in (segman, civata):
            ref.update(
                bolted_per_scale=(eksik - segman + civata) / x,
                # Segmanın çapı tanenin çapından sabit payla büyüktür (cidar,
                # astar, tutucu): aynı 24 segmanda pay 31-59 mm, oran
                # 1,22-1,72.
                ring_offset_mm=float(b['designation'].split(' - ')[1]
                                     .split(' x ')[0])
                - float(r['chamber_diameter']))
        self._screen_ref = ref
        return None

    def _size_liquid(self, a, d, thrust, burn_time, drawn=False):
        if a.options['engine_cycle'] != 'pressure_fed':
            q = _liquid_request(a, d, self.req, thrust, burn_time)
            r = self._run('liquid', q)
        else:
            # Tank basıncı motorun kendi önerisidir (oda + enjektör + ceket +
            # hat kaybı + beyan edilen pay): ilk koşu öneriyi verir, ikincisi
            # tankı o basınçla boyutlandırır.
            # Aynı aday görev döngüsünde yeniden boyutlanırken önceki değerle
            # başlar; öneri ondan 0,05 bar'dan fazla büyükse tekrar koşar.
            anahtar = candidate_id(a, d)
            besle = self._feed.get(anahtar)
            for _ in range(3):
                q = _liquid_request(a, d, self.req, thrust, burn_time, besle)
                r = self._run('liquid', q)
                e = r.get('injection_system') or {}
                oneri = [K.num(e.get(k)) for k in (
                    'recommended_fuel_tank_pressure_with_margin',
                    'recommended_ox_tank_pressure_with_margin')]
                if None in oneri:
                    break
                yeni = round(max(oneri), 2)
                if besle is not None and besle - 0.5 <= yeni <= besle + 0.05:
                    break
                besle = yeni
                self._feed[anahtar] = besle
        if drawn:
            r = self._run('liquid', q, drawn=True)
        m, v = metrics_of('liquid', r, flight=self.req.mission is not None,
                          drawn=drawn)
        return q, r, m, v

    def _size(self, a, d, thrust, burn_time, screening, drawn=False):
        if a.motor_class == 'hybrid':
            return self._size_hybrid(a, d, thrust, burn_time, screening)
        if a.motor_class == 'solid':
            return self._size_solid(a, d, thrust, burn_time, screening)
        return self._size_liquid(a, d, thrust, burn_time, drawn)

    # -- görev --
    def _flight_inputs(self, m, v):
        f = v['flight_thrust']
        return {
            'thrust_n': m['average_thrust_n'],
            'burn_time_s': m['burn_time_s'],
            'total_impulse_ns': m['total_impulse_ns'],
            'propellant_burned_kg': m['propellant_burned_kg'],
            'dead_mass_kg': m['dry_mass_kg'] + m['propellant_unburned_kg'],
            'diameter_m': m['outer_diameter_m'],
            'nozzle_exit_area_m2': f.get('nozzle_exit_area_m2'),
            'thrust_reference_pressure_pa':
                f.get('thrust_reference_pressure_pa')}

    def _size_mission(self, a, d, screening, drawn=False):
        gorev = self.req.mission
        twr = d['liftoff_thrust_to_weight']
        # İlk nokta: aynı mimarinin son çözümündeki itki sistemi / araç kütle
        # oranı ve özgül toplam itki; yoksa 10 ve 1400 m/s. Yalnız ilk tahmin;
        # döngü gerçek motorun kütlesi ve uçuşuyla düzeltir.
        oran, oz_itki = self._start.get(a.key, (10.0, 0.7 * 200.0 * G_0))
        m0 = (1.0 + oran) * (gorev.payload_kg + gorev.airframe_dry_mass_kg)
        thrust = twr * m0 * G_0
        i_ns = m0 * oz_itki
        hedef = gorev.apogee_m * (1.0 + C.APOGEE_AIM_REL)
        son = None
        # Gerçek motorla uçurulan (toplam itki, apoje, istenen itki) üçlüleri.
        ucan: List[Tuple[float, float, float]] = []
        sabit: Optional[float] = None
        for tur in range(C.MISSION_MAX_ITER):
            q, r, m, v = self._size(a, d, thrust, i_ns / thrust, screening,
                                    drawn)
            if tur == 0:
                # Erken eleme: uçuştan bağımsız kısıtı ağır bozulan aday
                # uçurulmaz (cidar sıcaklığı itkiyle az değişir).
                bozan = [k for k in K.engine_constraints(
                    a.motor_class, r, self.req, screening=screening)
                    if k['status'] == K.FAIL]
                if sum(k['violation'] for k in bozan) \
                        > C.MISSION_EARLY_EXIT_VIOLATION:
                    m['apogee_m'] = None
                    m['flight_not_run'] = True
                    m['flight_reason'] = (
                        'not flown: the engine already violates '
                        + ', '.join(k['name'] for k in bozan)
                        + ' at the first sizing')
                    return q, r, m, v
            if None in (m['total_impulse_ns'], m['dry_mass_kg'],
                        m['propellant_burned_kg'], m['outer_diameter_m']):
                m['flight_reason'] = 'mass or impulse not published'
                return q, r, m, v
            g = self._flight_inputs(m, v)
            egri = (None if screening
                    else v['flight_thrust'].get('thrust_curve'))
            u = fly(gorev, g, egri)
            m['apogee_m'] = u['apogee_m']
            m['flight_reason'] = u['reason']
            m['flight'] = u
            m0 = (gorev.payload_kg + gorev.airframe_dry_mass_kg
                  + m['loaded_mass_kg'])
            m['liftoff_mass_kg'] = m0
            m['liftoff_thrust_to_weight'] = m['average_thrust_n'] / (m0 * G_0)
            son = (q, r, m, v)
            h = u['apogee_m']
            twr_ok = abs(m['liftoff_thrust_to_weight'] / twr - 1) <= 0.1
            if h is not None and twr_ok and abs(h / hedef - 1) <= 0.01:
                break
            if h:
                ucan.append((m['total_impulse_ns'], h, thrust))
            alt = max((p for p in ucan if p[1] < hedef), default=None)
            ust = min((p for p in ucan if p[1] >= hedef), default=None)
            if alt and ust and alt[0] < ust[0]:
                # Hedef iki GERÇEK uçuşun arasında: log-log ara değer.
                # Ölçekli araç kütle oranını sabit tutar; küçük motorda oran
                # değişir ve yalnız onunla yürüyen döngü salınıyordu (kalkış
                # itki/ağırlık 4'te 8 adımda %6 sapma).
                if sabit is None and ust[0] / alt[0] < C.MISSION_STEP_RATIO:
                    # Aralık daraldı ama hedef tutmuyor: kütle bu itkide
                    # basamak atlıyor (standart levha, tam sayı kanal).
                    # İtki üst uçta dondurulur, yalnız süre değiştirilir;
                    # kalkış itki/ağırlığı toleransın içinde kalır.
                    sabit, ucan = ust[2], [ust]
                    i_ns = ust[0] * hedef / ust[1]
                    thrust = sabit
                    continue
                y = math.log(hedef / alt[1]) / math.log(ust[1] / alt[1])
                i_ns = alt[0] * (ust[0] / alt[0]) ** y
                thrust = sabit or twr * G_0 * (
                    gorev.payload_kg + gorev.airframe_dry_mass_kg
                    + m['loaded_mass_kg'] * i_ns / m['total_impulse_ns'])
                continue
            if sabit is not None and h:
                i_ns *= hedef / h
                continue
            c = required_impulse(gorev, g, twr, hedef)
            if c['status'] != 'ok':
                m['flight_reason'] = c['reason']
                m['apogee_m'] = None
                m['apogee_limit_m'] = c.get('apogee_limit_m')
                break
            yeni = c['total_impulse_ns']
            if h is not None and egri:
                # Ölçekli araç sabit itkiyle uçar, gerçek motor kendi
                # eğrisiyle: aradaki apoje farkı hedefe geri verilir.
                sanal = fly(gorev, dict(g))['apogee_m']
                if sanal and h:
                    c2 = required_impulse(gorev, g, twr,
                                          hedef * sanal / h, yeni)
                    if c2['status'] == 'ok':
                        yeni = c2['total_impulse_ns']
            k = yeni / m['total_impulse_ns']
            i_ns = yeni
            thrust = twr * G_0 * (
                gorev.payload_kg + gorev.airframe_dry_mass_kg
                + m['loaded_mass_kg'] * k)
        m = son[2]
        if m.get('apogee_m') is not None:
            arac = gorev.payload_kg + gorev.airframe_dry_mass_kg
            self._start[a.key] = (
                m['loaded_mass_kg'] / arac,
                m['total_impulse_ns'] / (arac + m['loaded_mass_kg']))
        return son

    # -- dış arayüz --
    def architecture_gap(self, a: Architecture) -> List[str]:
        """Motorun bu mimari için HİÇBİR noktada hüküm veremediği kısıt.

        Boş liste = engel yok. Tasarım değişkeni bunu değiştirmez; bütçe
        harcanmadan nedeniyle listelenir.
        """
        kabul = self.req.accept_not_evaluated
        if a.motor_class == 'hybrid' and 'data.regression' not in kabul:
            q = _hybrid_request(a, a.decode([0.5] * len(a.variables)),
                                self.req, 3000.0, 10.0)
            anahtar = ('hybrid', a.propellant)
            if anahtar not in self._gaps:
                try:
                    r = self._run('hybrid', q, True)
                    self._gaps[anahtar] = [
                        k for k in K.warning_codes(r.get('design_warnings'))
                        if k in K.REGRESSION_DATA_CODES]
                except EngineRefused as e:
                    self._gaps[anahtar] = [str(e)]
            kodlar = self._gaps[anahtar]
            if kodlar:
                return ['data.regression: no measured regression data for '
                        'this fuel in the hybrid engine: '
                        + ', '.join(kodlar)]
        if a.motor_class == 'solid' and 'grain.strain' not in kabul:
            g = a.options['grain_type']
            if ('solid', g) not in self._gaps:
                q = _solid_request(a, a.decode([0.5] * len(a.variables)),
                                   self.req, 100.0, 300.0)
                try:
                    r = self._run('solid', q, True)
                    risk = K.get(r, 'structural_analysis', 'grain_structural',
                                 'crack_propagation_risk')
                    self._gaps[('solid', g)] = (
                        [risk] if risk in (
                            GRAIN_CLASS_NOT_DETERMINED_SHAPE,
                            GRAIN_CLASS_NOT_APPLICABLE_NO_PORT) else [])
                except EngineRefused:
                    # Bu ölçüde kurulamadı; hüküm aramaya bırakılır.
                    self._gaps[('solid', g)] = []
            if self._gaps[('solid', g)]:
                return ['grain.strain: the grain strain model of the solid '
                        'engine has no verdict for this port shape: '
                        + self._gaps[('solid', g)][0]]
        if a.motor_class == 'liquid' and 'cycle.balance' not in kabul \
                and a.options['fuel_type'] not in CYCLE_FUELS:
            return ['cycle.balance: the engine cycle solver has no gas data '
                    f"for fuel '{a.options['fuel_type']}' (it covers "
                    f"{', '.join(sorted(CYCLE_FUELS))}), so neither pump "
                    'power nor the required tank pressure is evaluated']
        return []

    def calibrate_hybrid(self, a: Architecture) -> Optional[str]:
        """Bir TAM motor koşusu: yürüyüşsüz taramanın teslim oranı ve tank
        ölçeği buradan gelir. Tek referans bütün yakıtlara yeter: tank
        oksitleyiciyle (N2O) ölçeklenir, teslim oranı yakıtla az değişir ve
        tam motor döngüsü onu zaten düzeltir."""
        if self._screen_ref:
            return None
        d = a.decode([0.5] * len(a.variables))
        f, t = ((self.req.thrust_n, self.req.burn_time_s)
                if self.req.mission is None else (3000.0, 10.0))
        try:
            q = _hybrid_request(a, d, self.req, f, t)
            r = self._run('hybrid', q)
        except EngineRefused as e:
            return str(e)
        m, v = metrics_of('hybrid', r)
        tank = (v.get('propellant_tanks') or [{}])[0]
        kg = next((k['mass_kg'] for k in m['mass_items']
                   if k['key'] == 'tank_structure'), None)
        ox = K.num(r.get('oxidizer_mass'))
        d_k, d_dis = (K.num(r.get('chamber_diameter')),
                      K.num(v.get('engine_od_m')))
        if None in (kg, ox, m['total_impulse_ns'], d_k, d_dis,
                    K.num(tank.get('diameter_m'))):
            return 'the reference run published no oxidizer tank'
        # 3.1.0 (B29): plaka ve öbür çizilen parçalar (flanş, cıvata, nozul
        # gövdesi) birlikte çap³ ile ölçeklenir; biri eksikse kestirim yok.
        cizilen = [k['mass_kg'] for k in m['mass_items'] if k['key'] in
                   ('injector_plate', 'drawn_motor_parts')]
        plaka = sum(cizilen) if len(cizilen) == 2 else None
        self._screen_ref = {
            'injector_kg': plaka,
            'chamber_diameter_m': d_k, 'od_per_chamber': d_dis / d_k,
            'delivery': m['total_impulse_ns'] / (f * t),
            'tank_kg_per_ox_kg': kg / ox, 'ox_kg': ox,
            'tank_d_m': tank['diameter_m'], 'tank_l_m': tank['length_m']}
        return None

    def evaluate(self, a: Architecture, d: Dict[str, Any], *,
                 screening: bool = False, drawn: bool = False
                 ) -> Dict[str, Any]:
        """Bir tasarım noktası → aday satırı (her zaman sözlük döner).

        ``drawn``: sıvı adayın dış çapı da çizilen motordan (son liste)."""
        satir = {
            'id': candidate_id(a, d), 'motor_class': a.motor_class,
            'architecture': a.key, 'propellant': a.propellant,
            'options': dict(a.options), 'variables': dict(d),
            'complexity': {'subsystem_count': len(a.subsystems),
                           'subsystems': list(a.subsystems)},
            'fidelity': 'screening' if screening else 'full_engine'}
        try:
            if self.req.mission is not None:
                q, r, m, v = self._size_mission(a, d, screening, drawn)
            else:
                q, r, m, v = self._size(a, d, self.req.thrust_n,
                                        self.req.burn_time_s, screening,
                                        drawn)
            bant = page_limit_violation(a.motor_class, q)
            if bant:
                raise EngineRefused(bant)
        except EngineRefused as e:
            satir.update(status='rejected', reasons=[
                f'engine.refused: {e}'], request=None, metrics=None,
                constraints=[], waived=[],
                total_violation=C.NOT_SCORED_PENALTY)
            return satir
        m['complexity'] = len(a.subsystems)
        kis = K.evaluate(a.motor_class, r, m, self.req,
                         screening=screening)
        ozet = K.summarize(kis)
        satir.update(request=q, metrics=m, constraints=kis, **ozet)
        satir['engine_warnings'] = sorted(set(
            K.warning_codes(r.get('input_warnings')
                            if a.motor_class == 'liquid'
                            else r.get('design_warnings'), 'warning')))
        return satir


def _solid_density(propellant_type: str) -> float:
    from hrma.engines.solid_rocket_engine import _PROPELLANT_CATALOG
    return _PROPELLANT_CATALOG[propellant_type]['density']


def candidate_id(a: Architecture, d: Dict[str, Any]) -> str:
    return a.key + '|' + ','.join(f'{k}={d[k]}' for k in sorted(d))


def recheck(motor_class: str, request: Dict[str, Any], req: RequirementSet,
            ) -> Dict[str, Any]:
    """Aday isteğini TEMİZ motorla (paylaşılan önbelleksiz) yeniden koşar ve
    bütün kısıtları yeniden okur. Pareto noktalarının denetimi budur."""
    r = run_engine(motor_class, request, analyzer=None, drawn=True)
    m, v = metrics_of(motor_class, r, flight=req.mission is not None,
                      drawn=True)
    if req.mission is not None:
        e = Evaluator(req, analyzer=None)
        u = fly(req.mission, e._flight_inputs(m, v),
                v['flight_thrust'].get('thrust_curve'))
        m['apogee_m'], m['flight_reason'] = u['apogee_m'], u['reason']
    kis = K.evaluate(motor_class, r, m, req)
    return {'metrics': m, 'constraints': kis, **K.summarize(kis)}
