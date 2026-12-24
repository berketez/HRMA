# -*- coding: utf-8 -*-
"""Çevrim bileşen/akış grafiği — motor yanıtından düğüm-kenar listesi.

Saf dönüşüm: sözlük → sözlük. Hiçbir sayı HESAPLANMAZ; her sayı yanıttaki
değerin kendisidir ve kaynağının yolunu (``source_path``) taşır. Yanıtta
olmayan sayı ``absent_in_response`` durumuyla, değeri ``None`` olarak yazılır
(B1_tasarim.md §1.6, TP-4). Şema çizimi ve bileşen tablosu AYNI listeden
beslenir (``component_table``), iki yerde iki sayı olamaz.

    build_cycle_graph(response)      → {'status', 'nodes', 'edges', 'shafts'}
    component_table(graph)           → düz satır listesi
    verify_graph(response, graph)    → yanıttan sapan niceliklerin listesi
    continuity_residuals(graph)      → düğüm başına Σgiren − Σçıkan (denetim)

``response``: ``/calculate_liquid`` sonucu (ya da aynı anahtarları taşıyan
sözlük); zorunlu tek kök ``detailed_feed_system.engine_cycle_solution``.

Turbopompa tasarım modüllerinin çıktısı yanıta bağlandığında beklenen yer
``detailed_feed_system.turbopump_design`` (``DESIGN_ROOT``):
``{'shaft_architecture': rotor_design.resolve_shafts(...)}``. Bugün yanıtta
yoktur; dişli kutusu düğümü ancak o alan ``geared`` dediğinde çizilir.
"""

import math
import re
from typing import Any, Dict, List, Optional, Tuple

__all__ = ['build_cycle_graph', 'component_table', 'verify_graph',
           'continuity_residuals', 'resolve_path', 'DESIGN_ROOT']

FEED_ROOT = 'detailed_feed_system'
CYCLE_ROOT = FEED_ROOT + '.engine_cycle_solution'
DESIGN_ROOT = FEED_ROOT + '.turbopump_design'
SIZING_ROOT = FEED_ROOT + '.turbopump_analysis'

SIDES = ('oxidizer', 'fuel')
#: Egzozu ana odaya girmeyen çevrimler (cycle_power_balance.OPEN_CYCLE_TYPES
#: ile aynı küme; eşitlik testte sınanır, burada motor modülü çağrılmaz).
OPEN_CYCLES = ('gas_generator', 'tap_off', 'expander_bleed')
#: Türbini ceketten çıkan yakıtla dönen çevrimler.
EXPANDER_CYCLES = ('expander', 'expander_bleed')

_TOKEN = re.compile(r'([^.\[\]]+)|\[(\d+)\]')
_MISSING = object()


# ===========================================================================
# Yol çözücü ve nicelik kopyası
# ===========================================================================
def resolve_path(root: Any, path: str) -> Any:
    """``a.b[0].c`` yolunu çözer; yoksa ``KeyError``."""
    cur = root
    for name, idx in _TOKEN.findall(path):
        if name:
            if not isinstance(cur, dict) or name not in cur:
                raise KeyError(path)
            cur = cur[name]
        else:
            if not isinstance(cur, (list, tuple)) or int(idx) >= len(cur):
                raise KeyError(path)
            cur = cur[int(idx)]
    return cur


def _get(root, path, default=None):
    try:
        return resolve_path(root, path)
    except KeyError:
        return default


def _q(root, path: Optional[str], unit: str) -> Dict:
    """Tek nicelik: yanıttaki değerin KENDİSİ + yolu + durumu."""
    if path is None:
        return {'value': None, 'unit': unit, 'source_path': None,
                'status': 'absent_in_response'}
    v = _get(root, path, _MISSING)
    if v is _MISSING:
        status, v = 'absent_in_response', None
    elif v is None:
        status = 'null_in_response'
    elif isinstance(v, bool) or not isinstance(v, (int, float)):
        status, v = 'not_a_number_in_response', None
    elif not math.isfinite(v):
        status, v = 'not_finite_in_response', None
    else:
        status = 'reported'
    return {'value': v, 'unit': unit, 'source_path': path, 'status': status}


# ===========================================================================
# Grafik
# ===========================================================================
class _Builder:
    def __init__(self, root):
        self.root = root
        self.nodes: List[Dict] = []
        self.edges: List[Dict] = []
        self.ids = set()

    def node(self, nid, kind, label, side=None, **paths):
        if nid not in self.ids:
            self.ids.add(nid)
            self.nodes.append({
                'id': nid, 'kind': kind, 'label': label, 'side': side,
                'quantities': {k: _q(self.root, p, u)
                               for k, (p, u) in paths.items()}})
        return nid

    def edge(self, a, b, phase, mdot=None, pressure=None, temperature=None,
             station='source_outlet', pressure_unit='bar', power=None):
        """``station``: basıncın kenarın HANGİ ucuna ait olduğu.

        ``power``: yalnız elektrik kenarlarında (batarya → motor) taşınan güç.
        """
        for n in (a, b):
            if n not in self.ids:
                raise ValueError(f'edge endpoint {n!r} is not a node')
        self.edges.append({
            'id': f'{a}->{b}', 'from': a, 'to': b, 'phase': phase,
            'pressure_station': station,
            'quantities': {
                'mass_flow': _q(self.root, mdot, 'kg/s'),
                'pressure': _q(self.root, pressure, pressure_unit),
                'temperature': _q(self.root, temperature, 'K')}})
        if power is not None:
            self.edges[-1]['quantities']['power'] = _q(self.root, power, 'W')


def _stream_role(label: Any) -> Optional[Tuple[str, Optional[str]]]:
    """Ana oda giriş akışının kaynağı: ('liquid', taraf) | ('turbine', kip)."""
    if label == 'liquid oxidizer':
        return 'liquid', 'oxidizer'
    if label == 'liquid fuel':
        return 'liquid', 'fuel'
    if isinstance(label, str) and label.endswith('(turbine exhaust)'):
        return 'turbine', ('ox_rich' if label.startswith('ox-rich')
                           else 'fuel_rich')
    return None


def _refuse(status, reason):
    return {'status': status, 'reason': reason, 'cycle_type': None,
            'nodes': [], 'edges': [], 'shafts': [], 'notes': []}


def build_cycle_graph(response: Dict) -> Dict:
    """Yanıttan bileşen grafiği; çözüm yoksa boş grafik + adlı durum."""
    if not isinstance(response, dict):
        raise ValueError('response must be a dict')
    sol = _get(response, CYCLE_ROOT)
    if not isinstance(sol, dict):
        return _refuse('no_cycle_solution', f'{CYCLE_ROOT} is not in the '
                       'response, so there is no solved cycle to draw')
    cycle = sol.get('cycle_type') or sol.get('solver_cycle')
    if not sol.get('converged'):
        out = _refuse('cycle_not_converged', 'the cycle power balance did '
                      'not converge; no flow in it is a solved flow')
        out['cycle_type'] = cycle
        return out

    b = _Builder(response)
    notes: List[str] = []
    shafts = sol.get('shafts') or []
    pbs = sol.get('preburners') or []
    streams = _get(sol, 'main_chamber.inlet_streams') or []
    C, F = CYCLE_ROOT, FEED_ROOT

    # --- pompalar ve türbinler: hangi mil, hangi sıra ---------------------
    pump_path: Dict[str, str] = {}
    pump_shaft: Dict[str, int] = {}
    for i, sh in enumerate(shafts):
        for j, p in enumerate(sh.get('pumps') or []):
            pump_path[p.get('propellant')] = f'{C}.shafts[{i}].pumps[{j}]'
            pump_shaft[p.get('propellant')] = i
    unknown = set(pump_path) - set(SIDES)
    if unknown:
        raise ValueError(f'unknown pump propellant label(s): '
                         f'{sorted(map(str, unknown))}')

    liquid = {}
    turbine_streams = []
    for k, s in enumerate(streams):
        role = _stream_role(s.get('label'))
        if role is None:
            raise ValueError('unknown main chamber inlet stream label: '
                             f"{s.get('label')!r}")
        path = f'{C}.main_chamber.inlet_streams[{k}]'
        if role[0] == 'liquid':
            liquid[role[1]] = path
        else:
            turbine_streams.append((role[1], path))

    # --- depolar, pompalar, besleme hatları --------------------------------
    for side in SIDES:
        b.node(f'tank_{side}', 'tank', f'{side} tank', side,
               pressure=(f'{F}.tank_pressure_bar', 'bar'))
        pump = f'{SIZING_ROOT}.{side}_pump'
        if side in pump_path:
            pp = pump_path[side]
            b.node(f'pump_{side}', 'pump', f'{side} pump', side,
                   mass_flow=(f'{pp}.mdot_kg_s', 'kg/s'),
                   inlet_pressure=(f'{pp}.inlet_pressure_bar', 'bar'),
                   discharge_pressure=(f'{pp}.discharge_pressure_bar',
                                       'bar'),
                   power=(f'{pp}.power_W', 'W'),
                   efficiency=(f'{pp}.efficiency', '-'),
                   speed=(f'{pump}.rotational_speed', 'rpm'),
                   impeller_diameter=(f'{pump}.impeller_diameter', 'm'))
        v = f'{F}.valve_feedline.{side}_line'
        b.node(f'feed_line_{side}', 'feed_line',
               f'{side} feed line and main valve', side,
               line_pressure_drop=(f'{v}.budget.line_dp_Pa', 'Pa'),
               valve_pressure_drop=(f'{v}.budget.valve_dp_Pa', 'Pa'),
               valve_required_kv=(f'{v}.valve.capacity.kv_required',
                                  'm3/h at 1 bar'),
               line_inner_diameter=(f'{v}.line.inputs.line_id_m', 'm'),
               line_velocity=(f'{v}.line.flow.velocity_m_s', 'm/s'))

    # --- yanma tarafı -------------------------------------------------------
    b.node('injector', 'injector', 'main injector',
           pressure_drop_oxidizer=(
               'injector_design.injection_pressure_drop_ox_bar', 'bar'),
           pressure_drop_fuel=(
               'injector_design.injection_pressure_drop_fuel_bar', 'bar'),
           elements=('injector_design.number_of_elements', '-'))
    # Çok odalı motor: N oda tek düğümdür, sayı ve oda başına debi yazılır.
    n_ch = _get(sol, 'multi_chamber.n_chambers')
    many = {} if not n_ch else {
        'chamber_count': (f'{C}.multi_chamber.n_chambers', '-'),
        'mass_flow_per_chamber': (
            f'{C}.multi_chamber.per_chamber.mdot_kg_s', 'kg/s')}
    b.node('chamber', 'chamber', ('combustion chamber' if not n_ch
                                  else f'{n_ch} combustion chambers'),
           pressure=('chamber_pressure', 'bar'),
           temperature=('chamber_temperature', 'K'),
           mass_flow=(f'{C}.main_chamber.mdot_kg_s', 'kg/s'),
           mixture_ratio=(f'{C}.main_chamber.mr', '-'), **many)
    b.node('nozzle', 'nozzle', 'main nozzle',
           throat_diameter=('throat_diameter', 'm'),
           expansion_ratio=('expansion_ratio', '-'),
           thrust=('thrust', 'N'))

    # --- ön yakıcılar -------------------------------------------------------
    pb_of_mode: Dict[str, str] = {}
    for i, p in enumerate(pbs):
        q = f'{C}.preburners[{i}]'
        nid = b.node(
            f'preburner_{i}',
            ('gas_generator' if cycle in OPEN_CYCLES else 'preburner'),
            str(p.get('name', 'preburner')).replace('_', ' '),
            mixture_ratio=(f'{q}.of_ratio', '-'),
            pressure=(f'{q}.pressure_bar', 'bar'),
            temperature=(f'{q}.temperature_K', 'K'),
            mass_flow=(f'{q}.mdot_total_kg_s', 'kg/s'))
        pb_of_mode[p.get('mode')] = nid

    # --- soğutma ceketi -----------------------------------------------------
    # v3.1.0 A33: dump ceketi paralel koldur (soğutucu enjektöre dönmez);
    # seri rejeneratif ceket düğümü çizilmez.
    jacket = (cycle in EXPANDER_CYCLES
              or (_get(response, 'cooling_system.coolant_flow_rate')
                  is not None
                  and _get(response, 'cooling_type') != 'dump_cooling'))
    bleed_only = (cycle == 'expander_bleed'
                  and _get(sol, 'regen_jacket.coolant_branch') == 'bleed')
    if cycle == 'expander_bleed':
        # Bu çevrimin ceketi çözümün kendi enerji dengesindedir.
        j = f'{C}.regen_jacket'
        b.node('regen_jacket', 'regen_jacket', 'regenerative jacket', 'fuel',
               heat_load=(f'{j}.heat_required_kw', 'kW'),
               pressure_drop=(f'{j}.branch_pressure_drop_bar', 'bar'),
               coolant_flow=(f'{j}.coolant_flow_kg_s', 'kg/s'),
               inlet_temperature=(f'{j}.inlet_temperature_k', 'K'),
               exit_temperature=(f'{j}.exit_temperature_k', 'K'))
    elif jacket:
        r = 'cooling_system'
        b.node('regen_jacket', 'regen_jacket', 'regenerative jacket', 'fuel',
               heat_load=(f'{r}.heat_load_to_regen_coolant', 'kW'),
               pressure_drop=(f'{r}.cooling_pressure_drop', 'bar'),
               coolant_flow=(f'{r}.coolant_flow_rate', 'kg/s'),
               inlet_temperature=(f'{r}.coolant_inlet_temperature', 'K'),
               exit_temperature=(f'{r}.coolant_exit_temperature', 'K'))

    # --- türbinler ----------------------------------------------------------
    turbines: List[Tuple[str, str, str]] = []
    for i, sh in enumerate(shafts):
        if not isinstance(sh.get('turbine'), dict):
            continue
        t = f'{C}.shafts[{i}].turbine'
        props = [p.get('propellant') for p in sh.get('pumps') or []]
        mode = ('ox_rich' if props == ['oxidizer'] else 'fuel_rich')
        card = f'{SIZING_ROOT}.turbine' if len(shafts) == 1 else None
        nid = b.node(
            f'turbine_{i}', 'turbine',
            ('turbine' if len(shafts) == 1
             else f"{sh.get('name')} turbine"),
            mass_flow=(f'{t}.mdot_kg_s', 'kg/s'),
            inlet_temperature=(f'{t}.inlet_temp_K', 'K'),
            inlet_pressure=(f'{t}.inlet_pressure_bar', 'bar'),
            pressure_ratio=(f'{t}.pressure_ratio', '-'),
            exit_pressure=(f'{t}.exit_pressure_bar', 'bar'),
            exit_temperature=(f'{t}.exit_temp_K', 'K'),
            efficiency=(f'{t}.efficiency', '-'),
            power=(f'{t}.power_W', 'W'),
            mean_diameter=(card and f'{card}.mean_diameter_m', 'm'),
            stage_count=(card and f'{card}.stage_count', '-'))
        turbines.append((nid, t, mode))

    # ======================================================================
    # Kenarlar
    # ======================================================================
    split = sol.get('pump_stage_split') or {}
    boosted = {s for s in SIDES
               if _get(split, f'{s}.boost_stage_mdot_kg_s') is not None}

    # tank → pompa → hat
    for side in SIDES:
        if side not in pump_path:
            b.edge(f'tank_{side}', f'feed_line_{side}', 'liquid',
                   f'{liquid[side]}.mdot_kg_s' if side in liquid else None,
                   f'{F}.tank_pressure_bar')
            continue
        pp = pump_path[side]
        b.edge(f'tank_{side}', f'pump_{side}', 'liquid', f'{pp}.mdot_kg_s',
               f'{pp}.inlet_pressure_bar', station='destination_inlet')
        if side in boosted:
            sp = f'{C}.pump_stage_split.{side}'
            b.edge(f'pump_{side}', f'feed_line_{side}', 'liquid',
                   (f'{liquid[side]}.mdot_kg_s' if side in liquid else None),
                   f'{sp}.main_stage_discharge_bar')
        else:
            b.edge(f'pump_{side}', f'feed_line_{side}', 'liquid',
                   f'{pp}.mdot_kg_s', f'{pp}.discharge_pressure_bar')

    # hat → tüketiciler (ön yakıcılar, enjektör, genişletme türbini)
    consumers: Dict[str, List[Dict]] = {s: [] for s in SIDES}
    for i, p in enumerate(pbs):
        for side, key in (('oxidizer', 'mdot_ox_kg_s'),
                          ('fuel', 'mdot_fuel_kg_s')):
            mdot = f'{C}.preburners[{i}].{key}'
            if side in boosted:
                b.edge(f'pump_{side}', f'preburner_{i}', 'liquid', mdot,
                       f'{C}.pump_stage_split.{side}.'
                       'boost_stage_discharge_bar')
            else:
                consumers[side].append({
                    'to': f'preburner_{i}', 'mdot': mdot, 'pressure': None,
                    'rank': (1 if p.get('mode', '').startswith(
                        'ox' if side == 'oxidizer' else 'fuel') else 2)})
    for side, path in liquid.items():
        consumers[side].append({
            'to': 'injector', 'mdot': f'{path}.mdot_kg_s',
            'pressure': f'{path}.pressure_bar', 'rank': 0})
    if cycle in EXPANDER_CYCLES and turbines:
        nid, t, _ = turbines[0]
        consumers['fuel'].append({
            'to': nid, 'mdot': f'{t}.mdot_kg_s',
            'pressure': f'{t}.inlet_pressure_bar',
            'temperature': f'{t}.inlet_temp_K', 'phase': 'gas',
            # Ceketi yalnız sızdırma kolu soğutuyorsa ceket türbin kolundadır
            'rank': -1 if bleed_only else 0})

    for side in SIDES:
        line = f'feed_line_{side}'
        dest = sorted(consumers[side], key=lambda c: c['rank'])
        for n, c in enumerate(dest):
            src = line
            temp = c.get('temperature')
            if side == 'fuel' and jacket and n == 0:
                # Ceket, yakıtın ANA kolundadır (en küçük rank)
                bleed_cycle = cycle == 'expander_bleed'
                r = f'{C}.regen_jacket' if bleed_cycle else 'cooling_system'
                b.edge(line, 'regen_jacket', 'liquid',
                       (f'{r}.coolant_flow_kg_s' if bleed_cycle
                        else c['mdot']),
                       f'{F}.valve_feedline.fuel_line.budget.'
                       'delivery_pressure_Pa',
                       (f'{r}.inlet_temperature_k' if bleed_cycle
                        else f'{r}.coolant_inlet_temperature'),
                       pressure_unit='Pa')
                src = 'regen_jacket'
                temp = temp or (f'{r}.exit_temperature_k' if bleed_cycle
                                else f'{r}.coolant_exit_temperature')
            elif side == 'fuel' and cycle == 'expander_bleed' \
                    and not bleed_only:
                src = 'regen_jacket'      # bütün yakıt ceketten geçer
            b.edge(src, c['to'], c.get('phase', 'liquid'), c['mdot'],
                   c['pressure'], temp, station='destination_inlet')

    # sıcak gaz: ön yakıcı/oda → türbin → egzoz lülesi ya da enjektör
    for nid, t, mode in turbines:
        if cycle == 'tap_off':
            src = 'chamber'
        elif pbs:
            src = (pb_of_mode.get(mode)
                   or (next(iter(pb_of_mode.values()))
                       if len(pb_of_mode) == 1 else None))
            if src is None:
                raise ValueError(f'no preburner feeds {nid} (mode {mode})')
        else:
            src = None
        if src is not None:
            b.edge(src, nid, 'gas', f'{t}.mdot_kg_s',
                   f'{t}.inlet_pressure_bar', f'{t}.inlet_temp_K',
                   station='destination_inlet')
        if cycle == 'expander_bleed' and nid != turbines[-1][0]:
            continue                      # seri: egzoz son türbindendir
        if cycle in OPEN_CYCLES:
            b.node('turbine_exhaust_nozzle', 'turbine_exhaust_nozzle',
                   'turbine exhaust nozzle',
                   isp_design_ambient=(f'{C}.secondary_exhaust_isp_s', 's'),
                   isp_vacuum=(f'{C}.secondary_exhaust_isp_vac_s', 's'))
            b.edge(nid, 'turbine_exhaust_nozzle', 'gas', f'{t}.mdot_kg_s',
                   f'{t}.exit_pressure_bar', f'{t}.exit_temp_K')
    if cycle == 'expander_bleed' and len(turbines) == 2:
        # Seri türbinler; debi farkı ötekinin çevresinden geçer.
        (n1, t1, _), (n2, t2, _) = turbines
        by = f'{C}.bleed.turbine_bypass_kg_s'
        around_first = (_get(response, f'{by}.fuel_turbine') or 0.0) > 0.0
        b.edge(n1, n2, 'gas',
               f'{t1 if around_first else t2}.mdot_kg_s',
               f'{t1}.exit_pressure_bar', f'{t1}.exit_temp_K')
        if around_first:
            b.edge('regen_jacket', n2, 'gas', f'{by}.fuel_turbine',
                   f'{t2}.inlet_pressure_bar',
                   f'{C}.regen_jacket.exit_temperature_k',
                   station='destination_inlet')
        elif (_get(response, f'{by}.ox_turbine') or 0.0) > 0.0:
            b.edge(n1, 'turbine_exhaust_nozzle', 'gas', f'{by}.ox_turbine',
                   f'{t1}.exit_pressure_bar', f'{t1}.exit_temp_K')
    for mode, path in turbine_streams:
        src = (turbines[0][0] if len(turbines) == 1 else
               next((n for n, _, m in turbines if m == mode), None))
        if src is None:
            raise ValueError(f'no turbine matches the inlet stream at {path}')
        b.edge(src, 'injector', 'gas', f'{path}.mdot_kg_s',
               f'{path}.pressure_bar', f'{path}.temperature_K',
               station='destination_inlet')

    b.edge('injector', 'chamber', 'mixed',
           f'{C}.main_chamber.mdot_kg_s', 'chamber_pressure',
           station='destination_inlet')
    b.edge('chamber', 'nozzle', 'gas', f'{C}.main_chamber.mdot_kg_s',
           'chamber_pressure', 'chamber_temperature')

    # --- elektrikli pompa: batarya → evirici + motor (akış değil, güç) -----
    motors: Dict[int, str] = {}
    for i, sh in enumerate(shafts):
        if not isinstance(sh.get('motor'), dict):
            continue
        m = f'{C}.shafts[{i}].motor'
        b.node('battery', 'battery', 'battery',
               power=(f'{C}.electric_drive.battery_power_W', 'W'),
               mass=(f'{C}.battery.mass_kg', 'kg'),
               mass_at_burnout=(f'{C}.battery.mass_at_burnout_kg', 'kg'),
               energy=(f'{C}.battery.energy_delivered_j', 'J'))
        motors[i] = b.node(
            f'motor_{i}', 'electric_motor',
            f"{sh.get('name')} motor and inverter", sh.get('name'),
            power=(f'{m}.shaft_power_W', 'W'),
            efficiency=(f'{m}.efficiency', '-'),
            inverter_efficiency=(f'{m}.inverter_efficiency', '-'))
        b.edge('battery', motors[i], 'electric',
               power=f'{m}.inverter_input_power_W')

    # ======================================================================
    # Miller ve dişli
    # ======================================================================
    shaft_rows = []
    for i, sh in enumerate(shafts):
        members = [f"pump_{p.get('propellant')}"
                   for p in sh.get('pumps') or []]
        members += [n for n, t, _ in turbines
                    if t == f'{C}.shafts[{i}].turbine']
        members += [motors[i]] if i in motors else []
        shaft_rows.append({
            'id': f'shaft_{i}', 'label': str(sh.get('name')),
            'members': members, 'quantities': {
                'pump_power': _q(response, f'{C}.shafts[{i}].pump_power_W',
                                 'W'),
                'turbine_power': _q(response,
                                    f'{C}.shafts[{i}].turbine_power_W',
                                    'W')}})
    arch = _get(response, f'{DESIGN_ROOT}.shaft_architecture')
    arch_name = arch.get('architecture') if isinstance(arch, dict) else None
    if arch_name == 'geared':
        g = f'{DESIGN_ROOT}.shaft_architecture.gear'
        b.node('gearbox', 'gearbox', 'gearbox (not sized)',
               ratio=(f'{g}.ratio', '-'),
               meshes=(f'{g}.meshes_required', '-'))
    speeds = [_get(response, f'{SIZING_ROOT}.{s}_pump.rotational_speed')
              for s in SIDES]
    if (arch_name is None and len(shafts) == 1
            and len(set(pump_shaft.values())) == 1 and len(pump_shaft) == 2
            and None not in speeds and speeds[0] != speeds[1]):
        notes.append(
            'the cycle solution puts both pumps on one power balance while '
            'the pump sizing gives them different speeds; no shaft '
            'architecture (geared, common shaft or separate turbopumps) has '
            'been selected, so no gearbox is drawn')
    if cycle == 'tap_off':
        notes.append(
            'the solver lists the injector-to-chamber flows without the gas '
            'tapped from the chamber, so the flows at the injector and the '
            'chamber do not add up by exactly the turbine flow')
    kol = _get(response, f"{pump_path.get('fuel')}.coolant_branch_kg_s") \
        if pump_path.get('fuel') else None
    if kol:
        notes.append(
            f'the fuel pump and line also carry {kol:.3g} kg/s of film or '
            'dump coolant; that branch leaves before the injector and is '
            'not drawn')
    if pbs and set(SIDES) - boosted:
        notes.append(
            'the preburner branch is drawn after the feed line because the '
            'feed line model carries the full pump flow; a separate '
            'preburner valve is not modelled')
    return {
        'status': 'drawn', 'reason': None, 'cycle_type': cycle,
        'nodes': b.nodes, 'edges': b.edges, 'shafts': shaft_rows,
        'shaft_architecture': arch_name or 'not_selected', 'notes': notes,
        '_basis': ('every number is a copy of the response value at '
                   'source_path; nothing is computed in this graph. Phases '
                   'are the solver assumptions (constant-density liquid '
                   'upstream of the injector or preburner).')}


# ===========================================================================
# Tablo ve denetim
# ===========================================================================
def _quantities(graph):
    for group in ('nodes', 'edges', 'shafts'):
        for item in graph[group]:
            for name, q in item['quantities'].items():
                yield group, item, name, q


def component_table(graph: Dict) -> List[Dict]:
    """Şemayla AYNI nesnelerden düz tablo (kopya değil, aynı değerler)."""
    return [dict(q, group=group, component=item['id'],
                 kind=item.get('kind', group[:-1]),
                 label=item.get('label', item['id']), quantity=name)
            for group, item, name, q in _quantities(graph)]


def verify_graph(response: Dict, graph: Dict) -> List[Dict]:
    """Yanıttaki değerden sapan nicelikler (boş liste = bit-aynı)."""
    out = []
    for group, item, name, q in _quantities(graph):
        fresh = _q(response, q['source_path'], q['unit'])
        same = (type(fresh['value']) is type(q['value'])
                and fresh['value'] == q['value']
                and fresh['status'] == q['status'])
        if not same:
            out.append({'group': group, 'id': item['id'], 'quantity': name,
                        'source_path': q['source_path'],
                        'graph': q['value'], 'response': fresh['value'],
                        'status': fresh['status']})
    return out


def continuity_residuals(graph: Dict) -> List[Dict]:
    """Σgiren − Σçıkan debi, düğüm başına (denetim; grafiğe YAZILMAZ).

    Yalnız iki yönü de olan ve bütün debileri yanıtta bulunan düğümler.
    """
    out = []
    for n in graph['nodes']:
        flows = {}
        for key in ('to', 'from'):
            flows[key] = [e['quantities']['mass_flow']['value']
                          for e in graph['edges'] if e[key] == n['id']]
        if not flows['to'] or not flows['from'] \
                or None in flows['to'] + flows['from']:
            continue
        total = math.fsum(flows['to'])
        diff = total - math.fsum(flows['from'])
        out.append({'node': n['id'], 'residual_kg_s': diff,
                    'relative': diff / total if total else None})
    return out
