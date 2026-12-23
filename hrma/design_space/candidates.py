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
import io
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from hrma.analysis.flight_vehicle import normalize
from hrma.constants import G_0
from hrma.data.materials_db import get_material
from hrma.engines.combustion_analysis import CombustionAnalyzer
# Çevrim güç dengesinin CEA kaydı taşıyan yakıtları (modülün kendi tablosu).
from hrma.engines.cycle_power_balance import _CEA_FUEL as CYCLE_FUELS
from hrma.engines.hybrid_rocket_engine import (
    HybridRocketEngine, hybrid_of_band, resolve_hybrid_c_star_efficiency)
from hrma.engines.liquid_rocket_engine import (
    LIQUID_HYPERGOLIC_PAIRS, LiquidRocketEngine)
from hrma.engines.solid_rocket_engine import (
    GRAIN_CLASS_NOT_DETERMINED_SHAPE, SolidRocketEngine, _catalog_burn_rate)

from . import config as C
from . import constraints as K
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


def _var_eps(p_a_bar: float) -> Variable:
    if p_a_bar <= 0.0:
        return Variable('expansion_ratio', '',
                        _const(*C.VACUUM_EXPANSION_BAND),
                        'vacuum ambient: searched directly (method choice)')
    alt, ust = C.EXIT_PRESSURE_RATIO_BAND

    def sinir(d):
        pc = d['chamber_pressure_bar']
        # p_e/p_a büyükken ε küçüktür. Pc düşükken p_e, boğaz basıncının
        # (0,56 Pc) altında tutulur; ε ≥ 1,5 motorların alt bandıdır.
        lo = expansion_ratio_for(pc, min(ust * p_a_bar, 0.45 * pc))
        hi = expansion_ratio_for(pc, min(alt * p_a_bar, 0.40 * pc))
        lo = max(lo, 1.5)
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
              'expander': ('turbopump', 'turbine bypass valve')}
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
                  ('expander', 'regenerative'))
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
                                  'solid.insulation_thickness_mm'), eps]
                out.append(Architecture(
                    'solid', f'solid|{ad}|{g}', ad,
                    {'propellant_type': it, 'grain_type': g}, tuple(deg) + gorev,
                    ('steel', 'aluminum'), _SUB_SOLID))
    if 'liquid' in req.motor_classes:
        for ad, (ox, fu) in req.propellants_of('liquid'):
            for cyc, cool in LIQUID_LAYOUTS:
                if cyc == 'expander' and fu not in EXPANDER_FUELS:
                    continue
                bant = ('liquid.pressure_fed.chamber_pressure_bar'
                        if cyc == 'pressure_fed'
                        else 'liquid.pump_fed.chamber_pressure_bar')
                deg = [_var_band('chamber_pressure_bar', 'bar', bant),
                       Variable('of_ratio', '',
                                _const(*C.LIQUID_OF_BANDS[(fu, ox)]),
                                'method choice inside OF_OPTIMUM_SCAN_BAND '
                                'of the liquid engine'), eps]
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


# --- Gerçek motor -----------------------------------------------------------


@contextlib.contextmanager
def _quiet():
    """Motorların konsol satırlarını susturur (sayıya dokunmaz)."""
    with contextlib.redirect_stdout(io.StringIO()):
        yield


class EngineRefused(ValueError):
    """Motor bu girdiyi adıyla reddetti (tasarım yok, sayı yok)."""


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
               propellant_cache: Optional[Dict[Any, Dict[str, Any]]] = None
               ) -> Dict[str, Any]:
    """``request`` gövdesini gerçek motor sınıfıyla çözer.

    ``screening`` yalnız hibrittedir: motorun kendi beyanlı yürüyüşsüz kipi
    (``uq_mode=True, track_performance=False``). O kipte bulunan hiçbir sayı
    yayımlanmaz; aday tam motorla yeniden koşulur.
    ``advice=False`` yalnız sıvıdadır: danışma taraması atlanır, adayın
    sayıları aynıdır (:class:`_LiquidEngineWithoutAdvice`).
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
                r = SolidRocketEngine(overrides=ov, **ctor
                                      ).calculate_performance()
                if r.get('error'):
                    raise EngineRefused(str(r['error'])[:400])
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
            return r
    except EngineRefused:
        raise
    except (ValueError, ArithmeticError, KeyError, TypeError, IndexError,
            RuntimeError) as e:
        raise EngineRefused(f'{type(e).__name__}: {str(e)[:360]}') from e


# --- Ölçütler (tek tanım, üç sınıfta aynı) ----------------------------------

def _tank_shell_kg(tank: Dict[str, Any], density: float) -> Optional[float]:
    """Hibrit oksitleyici tankı kabuk kütlesi, motorun YAYIMLADIĞI ölçülerden.

    Hibrit motor tankı ölçer ama tartmaz; sıvı motor tartar. Aynı bağıntı
    kullanılır (``LiquidRocketEngine`` tank kartı: silindir π·D·L ve iki uç
    2·π·r², cidar kalınlığıyla), yalnız uçlar kendi kalınlığıyla.
    """
    d, l, t, tu = (K.num(tank.get(k)) for k in
                   ('diameter_m', 'length_m', 'wall_thickness_m',
                    'end_closure_thickness_m'))
    if None in (d, l, t, tu):
        return None
    return density * (math.pi * d * l * t + 2 * math.pi * (d / 2) ** 2 * tu)


def metrics_of(motor_class: str, results: Dict[str, Any],
               screen_ref: Optional[Dict[str, float]] = None
               ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """(ölçütler, araç şeması). Isp = teslim edilen toplam itki / (g0 ×
    harcanan itici): üç sınıfta tek tanım, motorun yayımladığı iki sayıdan.
    """
    v = normalize(motor_class, results)
    f = v['flight_thrust']
    i_del = K.num(f.get('total_impulse_ns'))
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
        disarida.append({'key': 'injector', 'reason': 'not in the engine dry '
                         'mass (dry_mass_basis of the hybrid engine)'})
        tank_kg = None
        if screen_ref is not None:
            # Yürüyüşsüz kipte tank bloğu koşmaz: tank kütlesi ve yığın boyu
            # tam motorlu referanstan oranlanır (yalnız arama içi kestirim).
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
        else:
            tanklar = v.get('propellant_tanks') or []
            malz = K.get(results, 'oxidizer_tank_pressure_vessel', 'material')
            if tanklar and malz:
                tank_kg = _tank_shell_kg(tanklar[0],
                                         float(get_material(malz)['density']))
        kalemler.append({'key': 'tank_structure', 'mass_kg': tank_kg})
    elif motor_class == 'liquid':
        rezerv = sum(k['mass_kg'] for k in kalemler
                     if k['key'] == 'reserve_propellant')
        for k in K.get(results, 'component_sizing', 'not_weighed') or []:
            disarida.append({'key': str(k.get('key')),
                             'reason': 'not weighed by the liquid engine'})
        for k in v.get('vehicle_items_not_in_engine') or []:
            disarida.append({'key': str(k.get('key')),
                             'reason': 'vehicle item, not estimated by HRMA'})
        if results.get('cooling_type') == 'ablative':
            disarida.append({'key': 'ablative_liner_nozzle', 'reason':
                             'the liquid engine publishes no nozzle liner '
                             'area; only the chamber liner is weighed here'})
        disarida.append({'key': 'pressurant_bottle', 'reason': 'not modelled '
                         'by the liquid engine (pressurant_tanks_status)'})
        astar = K.get(results, 'thermal_protection',
                      'passive_thermal_protection', 'chamber_liner') or {}
        if astar.get('thickness_status') == 'sized':
            # Motor astarı boyutlandırır ama tartmaz: kamara silindiri alanı
            # × yayımlanan kalınlık × yoğunluk (malzeme kaydı 'ablative').
            alan = (math.pi * K.num(results.get('chamber_diameter_mm')) * 1e-3
                    * K.num(results.get('chamber_length_mm')) * 1e-3)
            kalemler.append({
                'key': 'ablative_liner_chamber_only',
                'mass_kg': alan * K.num(astar.get('thickness')) * 1e-3
                * float(get_material('ablative')['density'])})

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
    }
    if eksik:
        m['mass_missing'] = eksik
    return m, v


# --- İstek gövdeleri --------------------------------------------------------

def _hybrid_request(a: Architecture, d, req, thrust, burn_time):
    ox, fu = a.options['oxidizer_type'], a.options['fuel_type']
    return {
        'thrust': thrust, 'burn_time': burn_time, 'oxidizer_type': ox,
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
    core = outer_mm * d.get('core_ratio', 0.1)
    r_a, r_n = _catalog_burn_rate(it)
    q = {
        'grain_type': g, 'propellant_type': it, 'chamber_diameter': outer_mm,
        'grain_length': length_mm, 'core_diameter': core,
        'chamber_pressure': d['chamber_pressure_bar'],
        'burn_rate_a': float(r_a), 'burn_rate_n': float(r_n),
        'expansion_ratio': d['expansion_ratio'],
        'case_material': d['material'], 'yield_strength_source': 'material',
        'safety_factor': req.safety_factor, 'nozzle_material': 'graphite',
        'grain_support': 'cartridge_loaded',
        'insulation_thickness': d['insulation_thickness_mm'],
        'atm_pressure': req.ambient_pressure_bar * 100.0,
    }
    if g == 'bates':
        q['grain_count'] = bates_segments(length_mm, outer_mm, core)
    return q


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
    }
    if req.ambient_pressure_bar <= 0.0:
        q['design_ambient_mode'] = 'vacuum'
    elif abs(req.ambient_pressure_bar - 1.01325) > 1e-9:
        q['design_ambient_mode'] = 'pressure'
        q['design_ambient_pressure_bar'] = req.ambient_pressure_bar
    if feed_pressure is not None:
        q['feed_pressure'] = feed_pressure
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
    _start: Dict[str, float] = field(default_factory=dict)
    _gaps: Dict[Tuple[str, str], List[str]] = field(default_factory=dict)

    # -- tek koşu --
    def _run(self, cls, q, screening=False):
        if screening:
            self.screen_runs[cls] += 1
        else:
            self.engine_runs[cls] += 1
        return run_engine(cls, q, analyzer=self.analyzer
                          if cls == 'hybrid' else None, screening=screening,
                          advice=False,
                          propellant_cache=self._propellants)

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

    def _size_solid(self, a, d, thrust, burn_time):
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
            r = self._run('solid', q)
            m, v = metrics_of('solid', r)
            i, t = m['total_impulse_ns'], m['burn_time_s']
            if not i or not t:
                raise EngineRefused('the solid engine published no thrust '
                                    'curve for this grain')
            ei, et = i / i_hedef, t / burn_time
            puan = max(abs(ei - 1) / C.IMPULSE_REL_TOL,
                       abs(et - 1) / (0.5 * C.THRUST_TIME_REL_TOL))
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
        return en_iyi[1:]

    def _size_liquid(self, a, d, thrust, burn_time):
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
        m, v = metrics_of('liquid', r)
        return q, r, m, v

    def _size(self, a, d, thrust, burn_time, screening):
        if a.motor_class == 'hybrid':
            return self._size_hybrid(a, d, thrust, burn_time, screening)
        if a.motor_class == 'solid':
            return self._size_solid(a, d, thrust, burn_time)
        return self._size_liquid(a, d, thrust, burn_time)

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

    def _size_mission(self, a, d, screening):
        gorev = self.req.mission
        twr = d['liftoff_thrust_to_weight']
        # İlk nokta: aynı mimarinin son çözümündeki itki sistemi / araç kütle
        # oranı; yoksa 10. Yalnız ilk tahmin; döngü gerçek motorun kütlesi ve
        # uçuşuyla düzeltir.
        oran = self._start.get(a.key, 10.0)
        m0 = (1.0 + oran) * (gorev.payload_kg + gorev.airframe_dry_mass_kg)
        thrust = twr * m0 * G_0
        i_ns = 0.7 * m0 * 200.0 * G_0
        hedef = gorev.apogee_m * (1.0 + C.APOGEE_AIM_REL)
        son = None
        for _ in range(C.MISSION_MAX_ITER):
            q, r, m, v = self._size(a, d, thrust, i_ns / thrust, screening)
            if None in (m['total_impulse_ns'], m['dry_mass_kg'],
                        m['propellant_burned_kg'], m['outer_diameter_m']):
                m['flight_reason'] = 'mass or impulse not published'
                return q, r, m, v
            g = self._flight_inputs(m, v)
            u = fly(gorev, g, None if screening
                    else v['flight_thrust'].get('thrust_curve'))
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
            c = required_impulse(gorev, g, twr, hedef)
            if c['status'] != 'ok':
                m['flight_reason'] = c['reason']
                m['apogee_m'] = None
                m['apogee_limit_m'] = c.get('apogee_limit_m')
                break
            yeni = c['total_impulse_ns']
            if h is not None and son is not None:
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
            self._start[a.key] = m['loaded_mass_kg'] / (
                gorev.payload_kg + gorev.airframe_dry_mass_kg)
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
                    r = self._run('solid', q)
                    risk = K.get(r, 'structural_analysis', 'grain_structural',
                                 'crack_propagation_risk')
                    self._gaps[('solid', g)] = (
                        [risk] if risk == GRAIN_CLASS_NOT_DETERMINED_SHAPE
                        else [])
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
        if None in (kg, ox, m['total_impulse_ns'],
                    K.num(tank.get('diameter_m'))):
            return 'the reference run published no oxidizer tank'
        self._screen_ref = {
            'delivery': m['total_impulse_ns'] / (f * t),
            'tank_kg_per_ox_kg': kg / ox, 'ox_kg': ox,
            'tank_d_m': tank['diameter_m'], 'tank_l_m': tank['length_m']}
        return None

    def evaluate(self, a: Architecture, d: Dict[str, Any], *,
                 screening: bool = False) -> Dict[str, Any]:
        """Bir tasarım noktası → aday satırı (her zaman sözlük döner)."""
        satir = {
            'id': candidate_id(a, d), 'motor_class': a.motor_class,
            'architecture': a.key, 'propellant': a.propellant,
            'options': dict(a.options), 'variables': dict(d),
            'complexity': {'subsystem_count': len(a.subsystems),
                           'subsystems': list(a.subsystems)},
            'fidelity': 'screening' if screening else 'full_engine'}
        try:
            if self.req.mission is not None:
                q, r, m, v = self._size_mission(a, d, screening)
            else:
                q, r, m, v = self._size(a, d, self.req.thrust_n,
                                        self.req.burn_time_s, screening)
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
    r = run_engine(motor_class, request, analyzer=None)
    m, v = metrics_of(motor_class, r)
    if req.mission is not None:
        e = Evaluator(req, analyzer=None)
        u = fly(req.mission, e._flight_inputs(m, v),
                v['flight_thrust'].get('thrust_curve'))
        m['apogee_m'], m['flight_reason'] = u['apogee_m'], u['reason']
    kis = K.evaluate(motor_class, r, m, req)
    return {'metrics': m, 'constraints': kis, **K.summarize(kis)}
