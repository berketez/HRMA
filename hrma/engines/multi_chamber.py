# -*- coding: utf-8 -*-
"""Tek turbopompalı çok odalı motor (RD-170: 4 oda, RD-180: 2 oda).

N özdeş oda aynı pompalardan, ortak ön yakıcıdan ve ortak türbinden beslenir.
Çevrim denklemlerinin hepsi debiye göre birinci dereceden homojendir (güç
∝ ṁ, basınç zinciri ṁ'dan bağımsız); bu yüzden iki yol aynı sonucu verir:

    solve_multi_chamber_cycle(N, ...)  → toplam debiyle çevrim çözümü +
                                         oda başına debi, itki, boğaz, ceket
    combine_chambers(yanıt, N)         → TEK odanın ``/calculate_liquid``
                                         yanıtından N odalı motor: oda başına
                                         enjektör ve soğutma o yanıtın
                                         kendisidir, çevrim N ile ölçeklenir
    scale_cycle_solution(çözüm, N)     → çevrim sözlüğünün kapsamlı (debi,
                                         güç) yapraklarını N ile çarpar

N = 1'de üçü de girdinin/``solve_cycle``'ın kendisini döndürür (bit-aynı).
Oda soğutması ve enjektörü burada yeniden MODELLENMEZ; tek odanın çözümü F/N
itkide mevcut motor hesabından gelir. Turbopompanın devri ve çapı debiyle
doğrusal değildir; ``must_resize`` listesindeki bloklar toplam debiyle
yeniden boyutlandırılır, buradan ölçeklenmiş kopyaları yayımlanmaz.

Kıyas: Sutton & Biblarz 9. baskı Tablo 11-3 (s. 408-409, NPO Energomash) RD-170
(4 oda, 2 ön yakıcı, bir türbin) ve s. 374 RD-180 (2 oda).
"""

import copy
import math
import numbers
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from hrma.analysis._input_guards import require_positive
from hrma.constants import G_0, PA_PER_BAR
from hrma.engines.cycle_power_balance import (
    INJECTOR_DP_FRAC_GAS_DEFAULT, CycleSolution, solve_cycle)

__all__ = ['solve_multi_chamber_cycle', 'combine_chambers',
           'scale_cycle_solution', 'single_chamber_request',
           'MultiChamberSolution', 'minimum_pitch_circle_diameter']

#: Türbin egzozunun ana odalara dağıldığı (sıcak gaz borusu olan) çevrimler.
HOT_GAS_MANIFOLD_CYCLES = ('staged_combustion', 'full_flow_staged_combustion',
                           'expander')

EQUAL_SPLIT_BASIS = (
    'N identical chambers share the manifolds equally; flow maldistribution '
    'between chambers is not modelled')


def _count(name: str, value) -> int:
    """Oda / ön yakıcı sayısı: 1 ya da daha büyük TAM sayı."""
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise ValueError(f'{name} must be a whole number of at least 1, '
                         f'got {value!r}')
    if value < 1:
        raise ValueError(f'{name} must be at least 1, got {value!r}')
    return int(value)


def minimum_pitch_circle_diameter(exit_diameter, n_chambers: int):
    """N eş dairenin birbirine değdiği yerleşim çemberinin çapı.

    D_yerleşim = D_e / sin(π/N); tek odada 0. Gimbal payı içermez.
    """
    n = _count('n_chambers', n_chambers)
    d = require_positive(exit_diameter, 'exit_diameter')
    return 0.0 if n == 1 else d / math.sin(math.pi / n)


# ===========================================================================
# Çevrim sözlüğünü ölçekleme
# ===========================================================================
#: Kapsamlı (debiyle doğrusal) yaprak: debi, güç, ısı, kütle, enerji.
#: Birim kütle başına olanlar (J/kg, kW/kg, Wh/kg) kapsamlı DEĞİLDİR.
_EXTENSIVE = re.compile(r'(_kg_s|_W|_w|_kw|_mw|_kg|_j)$')
_PER_MASS = re.compile(r'(_J_kg|_j_kg|_wh_kg|_kw_kg|_w_kg)$')


def _is_extensive(key: str) -> bool:
    return bool(_EXTENSIVE.search(key)) and not _PER_MASS.search(key)


def scale_cycle_solution(solution: Dict, n_chambers: int) -> Dict:
    """Tek odanın çevrim çözümü → N odanınki.

    ``solution``: ``CycleSolution.to_dict()`` ya da yanıttaki
    ``engine_cycle_solution``. Kapanmamış çözüm ölçeklenmez (ValueError).
    Çözücünün pompa notu (tam akışlı çevrimin çapraz besleme cümlesi) tek
    odanın sayılarını METİN olarak taşır; metin ölçeklenemez, sonuna bunu
    söyleyen bir ek konur.
    """
    n = _count('n_chambers', n_chambers)
    if not isinstance(solution, dict):
        raise ValueError('solution must be a dict')
    if n == 1:
        return copy.deepcopy(solution)
    if not solution.get('converged'):
        raise ValueError('only a converged cycle solution can be scaled')

    def walk(node: Any, extensive: bool) -> Any:
        if isinstance(node, dict):
            # ``turbine_bypass_kg_s`` gibi adı birim taşıyan sözlüğün
            # yaprakları da kapsamlıdır.
            return {k: (f'{v} [flow and power quoted for one of {n} '
                        'chambers]' if k == 'note' and v and ' kg/s' in v
                        else walk(v, extensive or _is_extensive(k)))
                    for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, extensive) for v in node]
        if (extensive and isinstance(node, (int, float))
                and not isinstance(node, bool)):
            return node * n
        return node
    return walk(solution, False)


# ===========================================================================
# Çözücü düzeyi
# ===========================================================================
@dataclass
class MultiChamberSolution:
    """Çevrim çözümü + oda başına döküm.

    ``cycle`` alanları doğrudan okunur (``sol.converged``, ``sol.shafts``);
    ``to_dict()`` N = 1'de çevrim sözlüğünün KENDİSİDİR.
    """
    cycle: CycleSolution
    multi_chamber: Dict

    def __getattr__(self, name):
        if name.startswith('__') or name == 'cycle':
            raise AttributeError(name)
        return getattr(self.cycle, name)

    def to_dict(self) -> Dict:
        out = self.cycle.to_dict()
        if self.multi_chamber['n_chambers'] > 1:
            out['multi_chamber'] = copy.deepcopy(self.multi_chamber)
        return out


def solve_multi_chamber_cycle(
        n_chambers: int, cycle_type: str, pc_bar: float, mdot_total: float,
        mr: float, fuel: str, oxidizer: str = 'lox', *,
        n_preburners: int = 1,
        hot_gas_duct_dp_bar: Optional[float] = None,
        c_star_m_s: Optional[float] = None,
        exit_diameter_m: Optional[float] = None,
        solver: Optional[Callable[..., CycleSolution]] = None,
        **cycle_kwargs) -> MultiChamberSolution:
    """N odalı motorun ortak çevrimi ve oda başına dökümü.

    ``mdot_total``: MOTORUN pompalanan toplam debisi. ``solver`` verilmezse
    ``solve_cycle(cycle_type, ...)``; verilirse ``solver(pc_bar, mdot_total,
    mr, fuel, oxidizer, **cycle_kwargs)`` çağrılır (elektrikli pompa, açık
    genleştirici) ve ``cycle_type`` yok sayılır.

    ``hot_gas_duct_dp_bar``: türbin çıkışından oda enjektörüne sıcak gaz
    borusunun basınç düşümü. Verilmezse kayıp hesaba girmez ve
    ``not_modelled`` içinde adıyla durur.
    """
    n = _count('n_chambers', n_chambers)
    n_pb = _count('n_preburners', n_preburners)
    mdot_total = require_positive(mdot_total, 'mdot_total')
    pc_bar = require_positive(pc_bar, 'pc_bar')
    if hot_gas_duct_dp_bar is not None:
        dp = require_positive(hot_gas_duct_dp_bar, 'hot_gas_duct_dp_bar')
        if solver is not None or cycle_type not in HOT_GAS_MANIFOLD_CYCLES:
            raise ValueError('hot_gas_duct_dp_bar applies only to cycles '
                             'whose turbine exhaust enters the chambers: '
                             + ', '.join(HOT_GAS_MANIFOLD_CYCLES))
        # Türbin çıkışı = Pc·(1 + oran) + boru düşümü; çözücünün tek
        # parametresi orandır, düşüm oraya eklenir.
        cycle_kwargs['gas_injector_dp_frac'] = (
            cycle_kwargs.get('gas_injector_dp_frac',
                             INJECTOR_DP_FRAC_GAS_DEFAULT) + dp / pc_bar)
    if solver is None:
        cycle = solve_cycle(cycle_type, pc_bar, mdot_total, mr, fuel,
                            oxidizer, **cycle_kwargs)
    else:
        cycle = solver(pc_bar, mdot_total, mr, fuel, oxidizer,
                       **cycle_kwargs)
    block: Dict = {'n_chambers': n, 'n_preburners': n_pb,
                   'flow_split_basis': EQUAL_SPLIT_BASIS}
    if not cycle.converged:
        block.update(status='not_converged', per_chamber=None,
                     basis='the common cycle did not close')
        return MultiChamberSolution(cycle, block)

    ch = cycle.main_chamber
    main = ch['mdot_kg_s']
    per = {
        'mdot_kg_s': main / n, 'mr': ch['mr'], 'pressure_bar': pc_bar,
        'inlet_streams': [dict(s, mdot_kg_s=s['mdot_kg_s'] / n)
                          for s in ch['inlet_streams']],
        'fuel_flow_kg_s': main / (1.0 + ch['mr']) / n}
    # İtki: ana oda Isp'si yalnız çağıran verdiyse
    isp_main = cycle.isp_engine_s
    if isp_main is not None and cycle.isp_loss_s is not None:
        isp_main = cycle.isp_engine_s + cycle.isp_loss_s
        per['thrust_n'] = main * isp_main * G_0 / n
        block['thrust_total_n'] = mdot_total * cycle.isp_engine_s * G_0
        block['turbine_exhaust_thrust_n'] = (block['thrust_total_n']
                                             - n * per['thrust_n'])
    else:
        per['thrust_n'] = None
        per['thrust_status'] = 'not_evaluated'
        block['thrust_total_n'] = None
    if c_star_m_s is not None:
        area = (per['mdot_kg_s'] * require_positive(c_star_m_s, 'c_star_m_s')
                / (pc_bar * PA_PER_BAR))
        per['throat_area_m2'] = area
        per['throat_diameter_m'] = math.sqrt(4.0 * area / math.pi)
        per['throat_basis'] = ('A_t = mdot * c_star / Pc per chamber '
                               '(throat discharge coefficient 1)')
    if exit_diameter_m is not None:
        block['minimum_pitch_circle_diameter_m'] = \
            minimum_pitch_circle_diameter(exit_diameter_m, n)
    if n_pb > 1 and cycle.preburners:
        block['preburners_per_unit'] = [
            {'name': p['name'], 'units': n_pb,
             'mdot_ox_kg_s': p['mdot_ox_kg_s'] / n_pb,
             'mdot_fuel_kg_s': p['mdot_fuel_kg_s'] / n_pb,
             'mdot_total_kg_s': p['mdot_total_kg_s'] / n_pb}
            for p in cycle.preburners]
    block.update(status='ok', per_chamber=per, mdot_total_kg_s=mdot_total,
                 not_modelled=_not_modelled(n, hot_gas_duct_dp_bar, cycle))
    return MultiChamberSolution(cycle, block)


def _not_modelled(n, duct_dp, cycle) -> List[str]:
    out = []
    if n > 1:
        out.append('chamber_to_chamber_flow_maldistribution')
        if duct_dp is None and any(
                s.get('phase') == 'gas'
                for s in cycle.main_chamber['inlet_streams']):
            out.append('hot_gas_duct_pressure_loss')
    return out


# ===========================================================================
# Yanıt düzeyi
# ===========================================================================
def single_chamber_request(request: Dict, n_chambers: int) -> Dict:
    """N odalı motorun isteği → tek odanın ``/calculate_liquid`` isteği.

    Yalnız ``thrust`` N'e bölünür; basınç, O/F ve süre aynıdır. N = 1'de
    isteğin kopyasıdır.
    """
    n = _count('n_chambers', n_chambers)
    out = copy.deepcopy(request)
    if n > 1:
        out['thrust'] = require_positive(request.get('thrust'), 'thrust') / n
    return out


#: Oda başına yayımlanan alanlar: (blok, ad, yanıttaki yol, birim). Değerler
#: tek oda yanıtının KENDİSİDİR.
PER_CHAMBER_FIELDS = (
    ('geometry', 'throat_diameter_mm', 'throat_diameter_mm', 'mm'),
    ('geometry', 'exit_diameter_mm', 'exit_diameter_mm', 'mm'),
    ('geometry', 'chamber_diameter_mm', 'chamber_diameter_mm', 'mm'),
    ('geometry', 'chamber_length_mm', 'chamber_length_mm', 'mm'),
    ('performance', 'thrust_n', 'thrust', 'N'),
    ('performance', 'thrust_vacuum_n', 'thrust_vacuum', 'N'),
    ('performance', 'mass_flow_kg_s', 'total_mass_flow', 'kg/s'),
    ('performance', 'chamber_pressure_bar', 'chamber_pressure', 'bar'),
    ('injector', 'element_count', 'injector_design.number_of_elements', '-'),
    ('injector', 'pressure_drop_ox_bar',
     'injector_design.injection_pressure_drop_ox_bar', 'bar'),
    ('injector', 'pressure_drop_fuel_bar',
     'injector_design.injection_pressure_drop_fuel_bar', 'bar'),
    ('injector', 'ox_orifice_diameter_mm',
     'injector_design.oxidizer_orifice_diameter_mm', 'mm'),
    ('injector', 'fuel_orifice_diameter_mm',
     'injector_design.fuel_orifice_diameter_mm', 'mm'),
    ('cooling', 'coolant_flow_kg_s', 'cooling_system.coolant_flow_rate',
     'kg/s'),
    ('cooling', 'heat_load_kw', 'cooling_system.heat_load_to_regen_coolant',
     'kW'),
    ('cooling', 'pressure_drop_bar', 'cooling_system.cooling_pressure_drop',
     'bar'),
    ('cooling', 'coolant_exit_temperature_k',
     'cooling_system.coolant_exit_temperature', 'K'),
    ('cooling', 'channel_count', 'cooling_system.cooling_channels', '-'),
)

#: Motor toplamı = N × tek oda (paralel akış ve paralel ceket).
ENGINE_TOTAL_FIELDS = (
    ('thrust_n', 'thrust', 'N'), ('thrust_vacuum_n', 'thrust_vacuum', 'N'),
    ('mass_flow_kg_s', 'total_mass_flow', 'kg/s'),
    ('oxidizer_flow_kg_s', 'oxidizer_flow', 'kg/s'),
    ('fuel_flow_kg_s', 'fuel_flow', 'kg/s'),
    ('coolant_heat_load_kw', 'cooling_system.heat_load_to_regen_coolant',
     'kW'))

#: Debiyle doğrusal olmayan bloklar: tek oda yanıtındaki değerleri N odalı
#: motora ait DEĞİLDİR; toplam debiyle yeniden boyutlandırılır.
MUST_RESIZE = (
    'detailed_feed_system.turbopump_analysis',
    'detailed_feed_system.valve_feedline', 'turbopump_system',
    'propellant_tanks', 'autogenous_pressurization', 'engine_mass_estimate',
    'cost_analysis', 'manufacturing_analysis')


def _lookup(root: Dict, path: str):
    cur: Any = root
    for part in path.split('.'):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    if isinstance(cur, bool) or not isinstance(cur, (int, float)):
        return None
    return cur if math.isfinite(cur) else None


def combine_chambers(chamber_response: Dict, n_chambers: int,
                     n_preburners: int = 1) -> Dict:
    """Tek oda yanıtından N odalı motorun bloğu.

    ``chamber_response``: itkisi F/N olan TEK odanın ``/calculate_liquid``
    yanıtı (``single_chamber_request``). Dönüş::

        {'status', 'n_chambers', 'per_chamber': {geometry, performance,
         injector, cooling}, 'engine_totals', 'engine_cycle_solution',
         'must_resize', 'absent_in_response', 'layout', 'basis'}

    Yanıtta olmayan alan ``None`` kalır ve ``absent_in_response``'a yazılır.
    """
    n = _count('n_chambers', n_chambers)
    n_pb = _count('n_preburners', n_preburners)
    if not isinstance(chamber_response, dict):
        raise ValueError('chamber_response must be a dict')
    absent: List[str] = []
    per: Dict[str, Dict] = {}
    for group, name, path, _unit in PER_CHAMBER_FIELDS:
        v = _lookup(chamber_response, path)
        if v is None:
            absent.append(path)
        per.setdefault(group, {})[name] = v
    totals = {}
    for name, path, _unit in ENGINE_TOTAL_FIELDS:
        v = _lookup(chamber_response, path)
        if v is None and path not in absent:
            absent.append(path)
        totals[name] = None if v is None else v * n
    cyc = ((chamber_response.get('detailed_feed_system') or {})
           .get('engine_cycle_solution'))
    if isinstance(cyc, dict) and cyc.get('converged'):
        cycle, status = scale_cycle_solution(cyc, n), 'ok'
        basis = ('extensive leaves (flow, power) of the single chamber cycle '
                 'solution times N: every cycle equation is first order in '
                 'the mass flow at fixed pressures')
    else:
        cycle, status = None, 'not_converged'
        basis = 'the single chamber response holds no converged cycle'
    d_e = per['geometry']['exit_diameter_mm']
    layout = {'minimum_pitch_circle_diameter_mm': (
        None if d_e is None else minimum_pitch_circle_diameter(d_e, n)),
        'basis': 'exit circles touching on the pitch circle; no gimbal '
                 'clearance'}
    if n > 1 and cycle is not None:
        cycle['multi_chamber'] = {
            'status': 'ok', 'n_chambers': n, 'n_preburners': n_pb,
            'flow_split_basis': EQUAL_SPLIT_BASIS,
            'per_chamber': {
                'mdot_kg_s': cycle['main_chamber']['mdot_kg_s'] / n,
                'mr': cycle['main_chamber']['mr'],
                'thrust_n': per['performance']['thrust_n']}}
    return {
        'status': status, 'basis': basis, 'n_chambers': n,
        'n_preburners': n_pb, 'flow_split_basis': EQUAL_SPLIT_BASIS,
        'per_chamber': per, 'engine_totals': totals,
        'engine_cycle_solution': cycle, 'layout': layout,
        'must_resize': [] if n == 1 else [
            p for p in MUST_RESIZE
            if _has_path(chamber_response, p)],
        'absent_in_response': absent}


#: Motor yolunun yayımladığı üst düzey alanların kapsamı (kod; metni ekran
#: kurar): bu alanlar MOTORUN toplamıdır, geometri TEK odanındır.
ENGINE_SCOPE_FIELDS = ('thrust', 'thrust_vacuum', 'total_mass_flow',
                       'oxidizer_flow', 'fuel_flow', 'engine_mass_estimate')
CHAMBER_SCOPE_FIELDS = ('throat_diameter', 'exit_diameter',
                        'chamber_diameter', 'chamber_length',
                        'injector_design', 'cooling_system',
                        'structural_analysis')


def engine_block(results: Dict, n_chambers: int) -> Dict:
    """N odalı motorun yanıtına eklenen ``multi_chamber`` bloğu.

    ``results``: motor toplamıyla çözülmüş ``/calculate_liquid`` yanıtı
    (``LiquidRocketEngine``; pompa, hat, tank ve kütle toplam debiyle, boğaz,
    enjektör ve ceket oda başına çözülür). Oda başına debi ve itki toplamın
    N'de biridir; başka hesap yapılmaz.
    """
    n = _count('n_chambers', n_chambers)
    per: Dict[str, Optional[float]] = {}
    for name, path in (('thrust_n', 'thrust'),
                       ('thrust_vacuum_n', 'thrust_vacuum'),
                       ('mass_flow_kg_s', 'total_mass_flow'),
                       ('oxidizer_flow_kg_s', 'oxidizer_flow'),
                       ('fuel_flow_kg_s', 'fuel_flow')):
        v = _lookup(results, path)
        per[name] = None if v is None else v / n
    for name, path in (
            ('throat_diameter_mm', 'throat_diameter_mm'),
            ('exit_diameter_mm', 'exit_diameter_mm'),
            ('coolant_flow_kg_s', 'cooling_system.coolant_flow_rate'),
            ('coolant_heat_load_kw',
             'cooling_system.heat_load_to_regen_coolant')):
        per[name] = _lookup(results, path)
    q = per['coolant_heat_load_kw']
    d_e = per['exit_diameter_mm']
    missing = ['chamber_to_chamber_flow_maldistribution']
    cyc = ((results.get('detailed_feed_system') or {})
           .get('engine_cycle_solution') or {})
    if any(s.get('phase') == 'gas' for s in (
            (cyc.get('main_chamber') or {}).get('inlet_streams') or [])):
        missing.append('hot_gas_duct_pressure_loss')
    return {
        'status': 'ok', 'n_chambers': n, 'per_chamber': per,
        'coolant_heat_load_total_kw': None if q is None else q * n,
        'minimum_pitch_circle_diameter_mm': (
            None if d_e is None else minimum_pitch_circle_diameter(d_e, n)),
        'engine_scope_fields': list(ENGINE_SCOPE_FIELDS),
        'chamber_scope_fields': list(CHAMBER_SCOPE_FIELDS),
        'not_modelled': missing, 'flow_split_basis': EQUAL_SPLIT_BASIS,
        'basis': (
            'thrust, propellant flow, pumps, lines, tanks and mass are those '
            'of the whole engine; the throat, the injector, the cooling '
            'jacket and the wall are those of one chamber. The pitch circle '
            'is the smallest on which the exit circles touch, without gimbal '
            'clearance')}


def _has_path(root: Dict, path: str) -> bool:
    cur: Any = root
    for part in path.split('.'):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return True
