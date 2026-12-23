"""Tam motora eklenen gruplar: besleme hatları, gimbal, turbopompa (B16).

Motorun kendi montajı (``assembly_model``) dönel ve standart parçalardır;
buradaki parçalar serbest yerleşimli katılardır (boru süpürmesi, vana,
çatal, kanat). Bu modül onları montaja EK GRUP olarak bağlar: grup numarası
70 ve üstüdür, motorun kendi grupları ve parçaları değişmez.

    ek = size_extra_groups(plan, motor_data, motor_type, mount)   # OCC'siz
    katilar = build_extra_solids(ek)                              # OCC
    modeller = extra_models(ek, katilar)                          # STEP/GLB

Ölçüler hesap modüllerinden gelir: hat ve gimbal ``cad_feed_system``
(``part_feed_lines``, ``part_gimbal``), pompa ``turbopump_design`` →
``turbopump_housing``. Burada yazılan tek yeni gövde, pompa çıkışını hat
kollarına bağlayan basma dağıtıcısıdır (``size_discharge_header``).

NE ÇİZİLMEZ
-----------
Girdisi ya da hesabı olmayan parça çizilmez; kimliği, nedeni ve eksik alan
adıyla parça listesinin ``missing`` satırına yazılır. Varsayılan gimbal
açısı, hat yük çarpanı ya da malzeme UYDURULMAZ.

POMPANIN YERİ
-------------
Hatların esnek mafsalları pompa basıncını taşır (tasarım basıncı pompa
çıkışıdır); yani yalnız itki odası döner, pompalar araç tarafında durur.
İki kolu olan itici için pompa çıkışı motor ekseninde bir T parçasına, tek
kollu itici için doğrudan hatta bağlanır. Pompanın dönme açısı ve öteki
pompadan uzaklığı, yönlü kutularla yapılan en küçük yer aramasıdır
(``PLACEMENT_CLEARANCE_MM``); kesin hüküm OCC ortak hacmidir.
"""

import math
from typing import Dict, List, Optional

import numpy as np

from hrma.analysis import part_feed_lines as pfl
from hrma.analysis import part_flange_joint as pf
from hrma.analysis import part_retention as pr
from hrma.analysis import part_seals as ps_seal
from hrma.analysis.pipe_stress import size_pipe_wall
from hrma.data import fastener_tables as ft
from hrma.data.materials_db import canonical_name, get_material

#: Ek grupların STEP ağacındaki adları (sıra = montaj sırası).
FEED_GROUP = '70_feed'
FEED_FASTENER_GROUP = '75_feed_fasteners'
GIMBAL_GROUP = '80_gimbal'
GIMBAL_FASTENER_GROUP = '85_gimbal_fasteners'
PUMP_GROUPS = {'fuel': '90_turbopump_fuel', 'ox': '95_turbopump_ox'}
EXTRA_GROUPS = (FEED_GROUP, FEED_FASTENER_GROUP, GIMBAL_GROUP,
                GIMBAL_FASTENER_GROUP, PUMP_GROUPS['fuel'],
                PUMP_GROUPS['ox'])

#: Gimbal ve hat girdileri: ``mount`` sözlüğünün ek alanları (birim adda).
FEED_INPUTS = ('gimbal_actuator_arm_mm', 'gimbal_material',
               'thrust_offset_mm', 'slew_acceleration_deg_s2',
               'actuator_supply', 'actuator_supply_pressure_bar',
               'line_load_factor_g', 'pipe_material')

GENERATOR_ID = 'hrma.export.assembly_feed.size_discharge_header'

#: Pompa tarafındaki itici adı -> hat tarafı (``part_feed_lines.SIDES``).
_PUMP = {'ox': ('oxidizer_pump', 'TO', 'ox'), 'fuel': ('fuel_pump', 'TF',
                                                      'fuel')}
_SIDE_TEXT = {'ox': 'oxidizer', 'fuel': 'fuel'}

#: Yayımlanan pompa/türbin malzeme adı -> ``materials_db`` anahtarı. 713C
#: veritabanında yoktur; aynı aileden 718 ile çizilir ve bu parçada yazılır.
PUBLISHED_MATERIAL = {'Stainless Steel 316L': 'ss_316',
                      'Inconel 718': 'inconel_718',
                      'Inconel 713C': 'inconel_718'}
#: Motor yanıtının yayımlamadığı turbopompa malzemeleri: kullanıcı girdisi
#: değildir, TURBO-CAD örneğinin seçimidir (``assumed`` olarak yazılır).
PUMP_MATERIAL_RULE = {
    'impeller': 'al_7075_t6', 'shaft': 'steel_4340',
    'center_housing': 'inconel_718', 'bearing': 'steel_4340',
    'wear_ring': 'brass_c360', 'bolt': 'steel_4340'}

#: Pompa yer aramasında kutular arasında bırakılan boşluk [mm]
#: (``part_feed_lines`` WRAP_CLEARANCE_RULE ile aynı sayı).
PLACEMENT_CLEARANCE_MM = pfl.LAYOUT_RULES['WRAP_CLEARANCE_RULE']['value']
#: Yer aramasının adımları: mil açısı [°], uzaklık [mm].
PLACEMENT_ANGLE_STEP_DEG = 15.0
PLACEMENT_STEP_MM = 5.0
PLACEMENT_RANGE_MM = 600.0

LAYOUT_RULES = dict(pfl.LAYOUT_RULES, **{
    'TEE_TAPER_RULE': {
        'value': 30.0, 'class': 'layout', 'replaced_by': None,
        'constant': 'assembly_feed.LAYOUT_RULES',
        'text': 'assumed: the tee wall tapers to the pipe wall at 30 deg '
                'and ends in half a pipe diameter of straight weld land'},
    'PUMP_POSITION_RULE': {
        'value': PLACEMENT_CLEARANCE_MM, 'class': 'layout',
        'replaced_by': None,
        'constant': 'assembly_feed.PLACEMENT_CLEARANCE_MM',
        'text': 'assumed: the pumps stand ahead of the vehicle interface '
                'plane, shafts parallel for the gear drive, at the smallest '
                'offset that keeps 6 mm between their envelopes'}})
SOURCES = dict(pfl.SOURCES, **{
    'method:tee': {
        'kind': 'solver', 'text': 'tee wall by area replacement: the metal '
        'cut by the branch is put back inside the reinforcement zone',
        'citation': 'ASME B31.3 para. 304.3.3 (standard text not opened)',
        'page': None, 'confidence': 'page_not_verified'},
    'method:diffuser': {
        'kind': 'solver', 'text': 'conical diffuser from the pump exit bore '
        'to the line bore', 'citation': 'NASA SP-8109 sec. 3.4.1.3 via hrma '
        'turbopump_design.design_conical_diffuser', 'page': None,
        'confidence': 'module'}})

#: Çizilmeyen komşu donanım: her pompalı motorda adıyla yazılır.
PUMP_NOT_MODELLED = (
    ('T90', 'gearbox', 'the gears between the two pump shafts are not sized; '
     'the shafts end in plain stubs'),
    ('T91', 'gas_generator', 'the gas generator is solved as a cycle '
     'balance only; its chamber, injector and hot-gas duct are not sized'),
    ('T92', 'turbine_exhaust_duct', 'the turbine exhaust duct is not '
     'sized'),
    ('T93', 'pump_suction_lines', 'the lines from the tanks to the pump '
     'inlets belong to the vehicle and have no route'),
    ('T94', 'pump_mounting_brackets', 'the pumps are drawn on their '
     'discharge flanges; the brackets that carry their weight are not '
     'sized'))


class ExtraGroupError(ValueError):
    """Ek grup kurulamadı: makine kodu + cümle."""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


# ---------------------------------------------------------------------------
# Turbopompa boyutlama (motor yanıtından)
# ---------------------------------------------------------------------------
def _path(d, yol):
    for k in yol.split('.'):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def pump_fed(motor_data) -> Optional[bool]:
    """Motorun çevrimi pompalı mı? Yanıt söylemiyorsa ``None``."""
    v = _path(motor_data, 'turbopump_system.turbopumps_required')
    if v is None:
        v = _path(motor_data, 'detailed_feed_system.turbopump_required')
    return v if isinstance(v, bool) else None


def pump_materials(motor_data, side):
    """Rol -> ``(anahtar, kayıt)`` ve kaynak metinleri."""
    pompa = _PUMP[side][0]
    alan = f'feed_system.turbopump.{pompa}.material'
    ad = _path(motor_data, alan)
    secim = dict(PUMP_MATERIAL_RULE)
    kaynak = {k: {'rule': 'typical turbopump material (TURBO-CAD example); '
                  'the engine result does not publish it'} for k in secim}
    if PUBLISHED_MATERIAL.get(ad):
        secim['pump_housing'] = PUBLISHED_MATERIAL[ad]
        kaynak['pump_housing'] = {'field': alan}
    else:
        secim['pump_housing'] = 'aluminum_6061'
        kaynak['pump_housing'] = {'rule': 'typical pump housing alloy'}
    t_alan = 'feed_system.turbopump.turbine.material'
    t_ad = _path(motor_data, t_alan)
    for rol in ('disc', 'turbine_housing'):
        secim[rol] = PUBLISHED_MATERIAL.get(t_ad, 'inconel_718')
        kaynak[rol] = {'field': t_alan}
        if t_ad == 'Inconel 713C':
            kaynak[rol]['note'] = ('the result names Inconel 713C, which has '
                                   'no material record; drawn with Inconel '
                                   '718')
    return {k: (v, get_material(v)) for k, v in secim.items()}, kaynak


def size_turbopump_unit(motor_data, side) -> Dict:
    """Bir pompanın yerleşimi. Yakıt milinde türbin de vardır (dişli mimari:
    TURBO-CAD kararı). Dönen: ``{'unit', 'pump', ...}`` ya da
    ``{'reason', 'fields'}``."""
    from hrma.analysis import (rotor_design, turbopump_design,
                               turbopump_housing)
    from hrma.engines import liquid_rocket_engine as lre
    pompa, on, _h = _PUMP[side]
    kok = f'detailed_feed_system.turbopump_sizing.{pompa}'
    boy = _path(motor_data, kok)
    alan = {
        'd2': f'feed_system.turbopump.{pompa}.impeller_diameter',
        'p_out': 'feed_system.pressure_drops.pump_discharge_pressure_'
                 + side,
        'p_in': 'feed_system.tank_pressure_bar',
        'power': f'turbopump_system.{side}_pump_power'}
    v = {k: pr.positive(_path(motor_data, y)) for k, y in alan.items()}
    eksik = [alan[k] for k in v if v[k] is None]
    if not isinstance(boy, dict) or boy.get('status') != 'modelled':
        eksik.append(kok)
    if eksik:
        return {'reason': 'the pump solution does not publish the inputs of '
                'the pump geometry', 'fields': eksik,
                'reason_code': 'input_required'}
    malz, kaynak = pump_materials(motor_data, side)
    try:
        p = turbopump_design.design_pump(
            boy, impeller_diameter_m=v['d2'],
            blade_exit_angle_deg=lre.PUMP_BLADE_EXIT_ANGLE_DEG,
            blade_count=lre.PUMP_BLADE_COUNT,
            hydraulic_efficiency=lre.PUMP_HYDRAULIC_EFFICIENCY)
        if p['status'] != 'designed':
            return {'reason': p.get('withheld_reason') or p['status'],
                    'fields': [kok], 'reason_code': p['status']}
        ortak = dict(unit=side, prefix=on, materials=malz,
                     discharge_pressure_Pa=v['p_out'] * 1e5,
                     inlet_pressure_Pa=v['p_in'] * 1e5)
        tur = _turbine(motor_data, boy) if side == 'fuel' else {}
        n = boy['shaft_speed']['selected_rpm']
        if tur.get('design'):
            r = rotor_design.design_turbopump_rotor(
                speed_rpm=n, shaft_power_W=tur['power_W'],
                pump_power_W=v['power'] * 1e3, pump_design=p,
                turbine_design=tur['design'],
                shaft_material=malz['shaft'][1],
                impeller_material=malz['impeller'][1],
                disc_material=malz['disc'][1],
                disc_temperature_K=tur['gas']['total_temperature_K'],
                propellant_class='hydrogen' if boy['inputs'][
                    'density_kg_m3'] < 100.0 else 'dense')
            u = turbopump_housing.turbopump_unit(
                p, shaft={k: r['shaft'][k] for k in (
                    'bearing_bore_m', 'pump_seat_diameter_m')},
                turbine=tur['design'], turbine_gas=tur['gas'], rotor=r,
                **ortak)
        else:
            d = rotor_design.shaft_diameter(
                power_W=v['power'] * 1e3, speed_rpm=n,
                yield_strength_Pa=malz['shaft'][1]['yield_strength'],
                turbine_overhung=False)
            otur = rotor_design.pump_seat_diameter(
                torsion_diameter_m=d['torsion_diameter_m'],
                bearing_bore_m=d['bearing_bore_m'],
                hub_diameter_m=p['impeller']['eye']['hub_diameter_m'])
            u = turbopump_housing.turbopump_unit(
                p, shaft={'bearing_bore_m': d['bearing_bore_m'],
                          'pump_seat_diameter_m': otur['diameter_m']},
                **ortak)
        _tap_discharge(u)
    except ValueError as exc:       # TurbopumpLayoutError de ValueError'dır
        return {'reason': str(exc), 'fields': [kok],
                'reason_code': getattr(exc, 'code', 'layout_failed')}
    return {'unit': u, 'pump': p, 'turbine': tur, 'material_source': kaynak,
            'discharge_pressure_bar': v['p_out']}


def _turbine(motor_data, boy):
    """Türbin tasarımı ve gazı; girdisi yoksa ``{'reason', 'fields'}``."""
    from hrma.analysis.turbine_design import design_turbine
    cev = 'detailed_feed_system.engine_cycle_solution'
    on = _path(motor_data, cev + '.preburners')
    on = on[0] if isinstance(on, list) and on else {}
    gaz = on.get('gas') or {}
    pi = pr.positive(_path(motor_data,
                           'feed_system.turbopump.turbine.pressure_ratio'))
    guc = pr.positive(_path(motor_data, cev + '.turbine_power_total_W'))
    debi = pr.positive(_path(motor_data, cev + '.turbine_mdot_total_kg_s'))
    deger = {cev + '.preburners[0].gas.' + k: pr.positive(gaz.get(k))
             for k in ('cp_J_kgK', 'gamma', 'molecular_weight')}
    deger.update({
        cev + '.preburners[0].temperature_K': pr.positive(
            on.get('temperature_K')),
        cev + '.preburners[0].pressure_bar': pr.positive(
            on.get('pressure_bar')),
        'feed_system.turbopump.turbine.pressure_ratio': pi,
        cev + '.turbine_power_total_W': guc,
        cev + '.turbine_mdot_total_kg_s': debi})
    eksik = [k for k, v in deger.items() if v is None]
    if eksik:
        return {'reason': 'the turbine gas state is not published for this '
                'cycle', 'fields': eksik}
    p0 = on['pressure_bar'] * 1e5
    g = {k: gaz[k] for k in ('cp_J_kgK', 'gamma', 'molecular_weight')}
    try:
        t = design_turbine(
            architecture='velocity_compounded', stage_count=1, gas=g,
            inlet_total_temperature_K=on['temperature_K'],
            inlet_total_pressure_Pa=p0, exit_static_pressure_Pa=p0 / pi,
            mass_flow_kg_s=debi, required_power_W=guc,
            shaft_speed_rpm=boy['shaft_speed']['selected_rpm'])
    except ValueError as exc:
        return {'reason': str(exc), 'fields': [cev]}
    return {'design': t, 'power_W': guc, 'gas': dict(
        g, total_temperature_K=on['temperature_K'], total_pressure_Pa=p0,
        mass_flow_kg_s=debi, exit_pressure_Pa=p0 / pi)}


# ---------------------------------------------------------------------------
# Basma dağıtıcısı: pompa çıkışı -> hat kolları
# ---------------------------------------------------------------------------
def pump_discharge(unit) -> Dict:
    """Son kademenin çıkış flanşı, birimin kendi eksenlerinde."""
    from hrma.analysis.turbopump_housing import _bolting
    son = [p for p in unit['parts'] if 'volute_housing' in p['name']][-1]
    d = son['dims']
    c = d['discharge']
    r = c['bore_mm'] / 2.0
    b = _bolting(0.0, r, r + d['wall_mm'])
    merkez = 0.5 * (d['outer_diameter_mm'] - d['throat_diameter_mm']) \
        - d['wall_mm']
    return {'point_mm': np.array([unit['stations_mm']['volute_center'][-1],
                                  merkez, c['length_mm']]),
            'bore_mm': c['bore_mm'], 'wall_mm': d['wall_mm'],
            'outer_r_mm': c['outer_diameter_mm'] / 2.0,
            'thickness_mm': c['thickness_mm'], 'size': b['size'],
            'count': b['count'], 'ring_r_mm': b['ring_r_mm'],
            'hole_mm': b['hole_mm']}


def _tap_discharge(unit):
    """Çıkış flanşının delikleri dişlidir: flanşın arkası salyangoz gövdesine
    0,3–0,5 mm kadar yakındır, somun ve cıvata başı sığmaz (OCC: yakıt
    pompasında 8 çakışan çift, 23 Ara 2026). Delik anma çapında çizilir;
    birimin öteki dişli delikleri de öyledir."""
    d = pump_discharge(unit)
    p = [q for q in unit['parts'] if 'volute_housing' in q['name']][-1]
    n = 0
    for s in p['geometry']['steps']:
        if s['op'] != 'cut' or s['shape'] != 'cylinder' or \
                s['axis'] != [0.0, 0.0, 1.0] or \
                abs(s['radius_mm'] - d['hole_mm'] / 2.0) > 1e-9:
            continue
        o = np.array(s['origin_mm'][:2]) - d['point_mm'][:2]
        if abs(math.hypot(*o) - d['ring_r_mm']) < 1e-6:
            s['radius_mm'] = float(d['size'][1:]) / 2.0
            n += 1
    if n != d['count']:
        raise ExtraGroupError('pump_flange_holes_not_found', 'the bolt holes '
                              'of the pump discharge flange were not found')
    p['declared'] = list(p['declared']) + [
        'discharge flange holes are tapped: no nut fits between the flange '
        'and the housing; threads are not drawn']


def thread_strip_capacity_n(size, engagement_mm, yield_mpa):
    """Dişli deliğin sıyırma sınırı: hatve silindirinin yarısı, kayma akması
    (von Mises). ISO metrik profil; sadeleştirilmiş, güvenli tarafta."""
    d = ft.nominal_diameter_mm(size)
    d2 = d - 0.6495 * ft.THREAD_PITCH_MM[size]
    return 0.5 * math.pi * d2 * engagement_mm * yield_mpa / math.sqrt(3.0)


def tee_wall_mm(run_bore, branch_bore, t_run, t_branch) -> Dict:
    """T parçasının eti: dalın kestiği et takviye bölgesinde geri konur
    (B31.3 304.3.3, dik dal, pahta payı ve pul yok). Her iki kolun eti
    birlikte ``THICKNESS_STEP_MM`` adımıyla artar."""
    d1 = branch_bore
    kes = t_run * d1
    T = max(t_run, t_branch)
    for _i in range(400):
        d2 = max(d1, 2.0 * T + d1 / 2.0)
        L4 = 2.5 * T
        a2 = (2.0 * d2 - d1) * (T - t_run)
        a3 = 2.0 * L4 * (T - t_branch)
        if a2 + a3 >= kes:
            return {'wall_mm': T, 'zone_run_mm': d2, 'zone_branch_mm': L4,
                    'removed_mm2': kes, 'added_mm2': a2 + a3,
                    'ratio': (a2 + a3) / kes}
        T = pr.ceil_step(T + 1e-6)
    raise ExtraGroupError('tee_wall_not_found', 'no tee wall replaces the '
                          'metal cut by the branch')


class _Header:
    """Bir iticinin dağıtıcı parçalarını yazar (grup ``70_feed``)."""

    def __init__(self, led, ln, side):
        self.led, self.ln, self.side = led, ln, side
        self.mat = {'key': ln['material'], 'field':
                    'detailed_feed_system.valve_feedline.*.'
                    'pipe_structural_material'}
        self.w = pfl.LAYOUT_RULES['WELD_STRAIGHT_RULE']['value']
        self.fn = 'hrma.export.assembly_feed.'
        self.mates = []

    def wall(self, bore):
        r = size_pipe_wall(
            inner_diameter_m=bore / 1e3, material=self.ln['material'],
            design_pressure_bar=self.ln['wall']['design_pressure_bar'],
            temperature_K=self.ln['inputs']['temperature_k'])
        if r['status'] != 'computed':
            raise ExtraGroupError('header_wall_not_computed', r.get('reason')
                                  or 'the pipe wall is not computed')
        return r['wall_thickness_selected_mm']

    # -- hat ucundaki karşı flanş -----------------------------------------
    def line_flange(self, ad, v):
        """``L21-<hat>-interface``in karşı flanşı ve cıvataları."""
        fl, ln = self.ln['flange'], self.ln
        ri, ro, t = ln['bore_mm'] / 2.0, ln['od_mm'] / 2.0, fl['thickness_mm']
        q = [0.0, v[1], v[2]] if math.hypot(v[1], v[2]) > 1.0 else [0, 1, 0]
        # Çerçeve yüzdedir ve +X'e (hatta) bakar; gövde −s tarafındadır.
        fr = pfl.frame(v, [1.0, 0.0, 0.0], q)
        yaz = _Dims(self.led, ln)
        self.led.shape(
            f'L29-{ad}-flange', f'{ad}_supply_flange', FEED_GROUP, 'flange',
            'pressure_boundary', self.mat, fr,
            [pfl._rev([-t - pfl.NECK_MM, ri], [0, ri], [0, fl['outer_r_mm']],
                      [-t, fl['outer_r_mm']], [-t, ro],
                      [-t - pfl.NECK_MM, ro])]
            + pfl._bolt_holes(fl, -t - 1.0, t + 2.0), yaz.flange(fl),
            'vehicle', safety=yaz.flange_safety(fl), interfaces=[
                {'kind': 'bolted_face', 'with': f'L21-{ad}-interface',
                 'bolts': fl['count'], 'size': fl['size']},
                {'kind': 'butt_weld', 'with': 'supply pipe'}])
        # Baş hat tarafında, somun pompa tarafında.
        ters = pfl.frame(np.asarray(v) + [t, 0, 0], [-1.0, 0, 0], q)
        s, q_ = np.asarray(ters['s_dir']), np.asarray(ters['q_dir'])
        n = np.cross(s, q_)
        cer = [pfl.frame(np.asarray(ters['origin_mm']) + fl[
            'bolt_circle_r_mm'] * (math.cos(a) * q_ + math.sin(a) * n), s,
            q_) for a in (math.pi / fl['count'] * (2 * i + 1)
                          for i in range(fl['count']))]
        pfl.fastener_set(self.led, f'L28-{ad}-interface',
                         f'{ad}_interface', cer, fl['size'], fl['bolt'],
                         2 * t, 'vehicle', f'L28-{ad}-interface',
                         'line_flange', fl['property_class'])
        return -t - pfl.NECK_MM

    # -- pompa flanşı -------------------------------------------------------
    def pump_flange_design(self, dis, wall):
        """Pompa çıkışının karşı flanşı: cıvata dairesi pompanınkidir; et
        ve cıvata sınıfı hat tasarım basıncıyla denetlenir."""
        ln = self.ln
        mal = get_material(ln['material'])
        sy = float(mal['yield_strength']) / 1e6
        ri = dis['bore_mm'] / 2.0
        metal = ln['flange']['metal_seal']
        gl = ps_seal._metal_gland(dis['bore_mm']) if metal else \
            ps_seal.face_gland(0.070)
        yer = dis['ring_r_mm'] - dis['hole_mm'] / 2.0 - 1.0
        out = {'gland': gl, 'metal_seal': metal, 'seal_fits': False,
               'compound': ln['flange'].get('compound')}
        if gl is not None:
            g_in = ri + 1.0
            out.update(groove_in_mm=g_in,
                       groove_out_mm=g_in + gl['groove_width_mm'])
            out['seal_fits'] = out['groove_out_mm'] <= yer + 1e-9
        seal_d = 2.0 * (out['groove_out_mm'] if out['seal_fits'] else yer)
        shell = {'yield': sy, 'props': mal, 'r_bore': ri, 'wall': wall,
                 'r_outer': ri + wall, 'load_wall': wall}
        geo = {'outer_r': dis['outer_r_mm'], 'hole_d': dis['hole_mm'],
               'seal_d': seal_d, 'bolt_circle_d': 2.0 * dis['ring_r_mm']}
        p, sf = ln['pressure_mpa'], ln['sf']
        ring = pf._flange_thickness(p, sf, shell, geo, max(
            2.0 * gl['groove_depth_mm'] if gl else 0.0, dis['thickness_mm']))
        if ring is None:
            raise ExtraGroupError('pump_flange_not_found', 'no thickness '
                                  'carries the pump discharge flange load')
        yuk = pf.hh_bolt_load(p, dis['bore_mm'], seal_d, 0.5 * (
            shell['r_outer'] + dis['outer_r_mm']) * 2.0,
            pf.FLANGE_FACTOR_BOLTS)['W_b']
        # Vida karşı flanştan girer, pompa flanşına vidalanır. Boyu standart,
        # ucu pompa flanşının arkasıyla aynı yüzdedir: et buna göre artar.
        dis_boy, pul = dis['thickness_mm'], ft.PLAIN_WASHER[dis['size']]['h']
        L = next((v for v in sorted(ft.BOLT_LENGTH_SERIES_MM)
                  if v - pul - dis_boy >= ring['thickness_mm'] - 1e-9), None)
        if L is None:
            raise ExtraGroupError('pump_bolt_length', 'no standard screw '
                                  'length fits the pump discharge flange')
        t = L - pul - dis_boy
        for cls in ('8.8', '10.9', '12.9'):
            b = pf.evaluate_bolts(dis['size'], cls, dis['count'],
                                  t + 0.5 * dis_boy, yuk,
                                  [(ln['material'], sy, 0.0)], sf)
            if b['ok']:
                break
        siyirma = thread_strip_capacity_n(
            dis['size'], dis_boy, dis['yield_mpa']) / (yuk / dis['count'])
        civata = {'length_mm': float(L), 'standard': 'ISO 4017'}
        ring = dict(ring, thickness_mm=t)
        out.update(thread_strip_SF=siyirma, engagement_mm=dis_boy)
        out.update(thickness_mm=ring['thickness_mm'], ring_SF=ring[
            'safety_factors'], bolt_SF=b['safety_factors'],
            property_class=cls, bolts_ok=b['ok'] and siyirma >= sf,
            bolt_load_n=yuk, bolt=civata, bore_mm=dis['bore_mm'], wall_mm=wall)
        return out

    def pump_flange(self, P, dis, fl):
        """``P``: pompa çıkış yüzünün merkezi (motor eksenlerinde), yüz +X'e
        bakar. ``dis['phase_dir']``: pompanın cıvata sıfır yönü."""
        ln, led, s = self.ln, self.led, self.side
        t, ri = fl['thickness_mm'], dis['bore_mm'] / 2.0
        ro = ri + fl['wall_mm']
        fr = pfl.frame(P, [-1.0, 0.0, 0.0], dis['phase_dir'])
        kalip = {'count': dis['count'], 'bolt_circle_r_mm': dis['ring_r_mm'],
                 'hole_mm': dis['hole_mm'], 'thickness_mm': t}
        ops = [pfl._rev([-t - pfl.NECK_MM, ri], [0, ri],
                        [0, dis['outer_r_mm']], [-t, dis['outer_r_mm']],
                        [-t, ro], [-t - pfl.NECK_MM, ro])]
        ops += pfl._bolt_holes(kalip, -t - 1.0, t + 2.0)
        if fl['seal_fits']:
            d = fl['gland']['groove_depth_mm']
            ops.append(dict(pfl._rev(
                [-d, fl['groove_in_mm']], [1, fl['groove_in_mm']],
                [1, fl['groove_out_mm']], [-d, fl['groove_out_mm']]),
                op='cut'))
        led.shape(
            f'L29-{s}-pump-flange', f'{s}_pump_discharge_flange', FEED_GROUP,
            'flange', 'pressure_boundary', self.mat, fr, ops, {
                'thickness_mm': led.calc(t, 'line_flange', self.fn
                                         + 'pump_flange_design', 'ring and '
                                         'pipe junction stress, not thinner '
                                         'than the pump flange'),
                'bolt_circle_mm': led.calc(
                    2 * dis['ring_r_mm'], 'line_flange', 'hrma.analysis.'
                    'turbopump_housing._port_flange', 'the pump discharge '
                    'flange pattern'),
                'bore_mm': led.calc(dis['bore_mm'], 'diffuser', 'hrma.'
                                    'analysis.turbopump_design.design_'
                                    'conical_diffuser', 'exit of the volute '
                                    'diffuser')}, 'vehicle',
            safety=dict({f'ring_{k}': v for k, v in fl['ring_SF'].items()},
                        **{f'bolt_{k}': v for k, v in fl['bolt_SF'].items()
                           if v is not None},
                        bolt_thread_strip_SF=fl['thread_strip_SF'],
                        target=ln['sf']),
            interfaces=[{'kind': 'bolted_face', 'with': self.volute_id,
                         'bolts': dis['count'], 'size': dis['size']},
                        {'kind': 'butt_weld', 'with': 'supply pipe'}])
        if fl['seal_fits']:
            self._seal(fr, fl)
        else:
            led.skip(f'L27-{s}-pump', f'{s}_pump_discharge_seal',
                     FEED_FASTENER_GROUP, 'seal', 'seal', 'fit_failed',
                     'the seal groove does not fit between the bore and the '
                     'bolt holes of the pump discharge flange', fields=[
                         'feed_system.turbopump'])
        s_, q_ = np.asarray(fr['s_dir']), np.asarray(fr['q_dir'])
        n = np.cross(s_, q_)
        cer = [pfl.frame(np.asarray(P) - t * s_ + dis['ring_r_mm'] * (
            math.cos(a) * q_ + math.sin(a) * n), s_, q_)
            for a in (math.pi / dis['count'] * (2 * i + 1)
                      for i in range(dis['count']))]
        pfl.fastener_set(led, f'L28-{s}-pump', f'{s}_pump_discharge', cer,
                         dis['size'], fl['bolt'], t, 'vehicle',
                         f'L28-{s}-pump', 'line_flange',
                         fl['property_class'])
        # Dişli delik: somun ve arka pul yoktur.
        led.parts[:] = [p for p in led.parts if p['id'] not in (
            f'L28-{s}-pump-nuts', f'L28-{s}-pump-washers-nut')]
        return t + pfl.NECK_MM

    def _seal(self, fr, fl):
        led, gl = self.led, fl['gland']
        d2 = gl['section_in'] * 25.4
        h = min(gl['groove_depth_mm'], d2)
        gen = min(ps_seal.ring_width_mm(d2, h), gl['groove_width_mm'] - 0.02)
        kesit = ps_seal.installed_section(
            0.5 * (fl['groove_in_mm'] + fl['groove_out_mm']), 0.0, h, gen)
        mal = ({'key': 'inconel_718', 'note': 'metal O-ring; tube wall not '
                'drawn'} if fl['metal_seal'] else
               ps_seal._ring_material(fl['compound'], None))
        tablo = 'NASA SP-125 table ' + ('9-6' if fl['metal_seal'] else '9-5')
        led.shape(f'L27-{self.side}-pump',
                  f'{self.side}_pump_discharge_seal', FEED_FASTENER_GROUP,
                  'seal', 'seal', mal, fr, [pfl._rev(
                      *[(-h + v, u) for u, v in kesit])], {
                      'section_diameter_mm': led.calc(
                          d2, 'line_flange', 'hrma.analysis.part_seals',
                          tablo),
                      'groove_depth_mm': led.calc(
                          gl['groove_depth_mm'], 'line_flange',
                          'hrma.analysis.part_seals', tablo)}, 'vehicle',
                  declared=['metal O-ring, drawn solid' if fl['metal_seal']
                            else f"elastomer {fl['compound']}, drawn as "
                            'installed'])

    # -- borular ve T ---------------------------------------------------------
    def pipe(self, pid, ad, corners, bore, wall, bend, not_=''):
        """Köşe zincirinden boru; sıfır boylu zincir parça üretmez."""
        rt = pfl.route_mm(corners, bend)
        boy = rt['length_m'] * 1e3
        led = self.led
        led.pipe(pid, ad, self.mat, rt, 0.0, boy, bore, bore + 2.0 * wall, {
            'bore_mm': led.field(bore, self.ln['inputs']['bore_mm_field'])
            if bore == self.ln['bore_mm'] else led.calc(
                bore, 'diffuser', 'hrma.analysis.turbopump_design.'
                'design_conical_diffuser', 'pump discharge bore'),
            'wall_mm': led.calc(
                wall, 'pipe_wall', 'hrma.analysis.pipe_stress.'
                'size_pipe_wall', 'design peak '
                f"{self.ln['wall']['design_pressure_bar']:.1f} bar"),
            'bend_radius_mm': led.rule(bend, 'BEND_RADIUS_RULE'),
            'length_mm': led.calc(boy, 'route', self.fn
                                  + 'size_discharge_header',
                                  'between the neighbouring parts')},
            'vehicle', interfaces=[{'kind': 'butt_weld',
                                    'with': 'neighbours'}],
            safety={'wall_required_mm': wall, 'target': None})
        return rt

    def tee(self, c, a, t_dir, wb, bore_b):
        """Eksenindeki T: kollar ±``a``, dal ``t_dir``. Döner (kol ucu, dal
        ucu) uzaklıkları."""
        ln, led = self.ln, self.led
        ri, ro = ln['bore_mm'] / 2.0, ln['od_mm'] / 2.0
        rb, rbo = bore_b / 2.0, bore_b / 2.0 + wb
        k = tee_wall_mm(ln['bore_mm'], bore_b, ln['wall_mm'], wb)
        T, tan = k['wall_mm'], math.tan(math.radians(
            LAYOUT_RULES['TEE_TAPER_RULE']['value']))
        R, B = ri + T, rb + T
        hb = max(k['zone_run_mm'], B + 1.0)
        he = hb + (R - ro) / tan
        H = pr.ceil_step(he + self.w * 2.0 * ro)
        vb = R + k['zone_branch_mm']
        ve = vb + (B - rbo) / tan
        V = pr.ceil_step(ve + self.w * 2.0 * rbo)
        fr = pfl.frame(c, a, t_dir)
        govde = pfl._rev([-H, 0], [H, 0], [H, ro], [he, ro], [hb, R],
                         [-hb, R], [-he, ro], [-H, ro])
        ops = [govde, pfl._cyl('add', 'q', [0, 0, 0], B, vb)]
        # Dalın konik geçişi: q ekseninde dönel gövde yoktur; konik yerine
        # kademeli üç silindir (30° içinde kalır).
        n = 3
        for i in range(n):
            f = (i + 1.0) / n
            ops.append(pfl._cyl('add', 'q', [0, 0, 0],
                                B + (rbo - B) * f if i < n - 1 else rbo,
                                vb + (ve - vb) * f if i < n - 1 else V))
        ops += [pfl._cyl('cut', 's', [-H - 1, 0, 0], ri, 2 * H + 2),
                pfl._cyl('cut', 'q', [0, 0, 0], rb, V + 1.0)]
        led.shape(
            f'L29-{self.side}-tee', f'{self.side}_supply_tee', FEED_GROUP,
            'feed', 'pressure_boundary', self.mat, fr, ops, {
                'wall_mm': led.calc(T, 'tee', self.fn + 'tee_wall_mm',
                                    'area replacement at the branch'),
                'run_bore_mm': led.field(ln['bore_mm'],
                                         ln['inputs']['bore_mm_field']),
                'branch_bore_mm': led.calc(
                    bore_b, 'diffuser', 'hrma.analysis.turbopump_design.'
                    'design_conical_diffuser', 'pump discharge bore'),
                'run_length_mm': led.rule(2 * H, 'TEE_TAPER_RULE'),
                'branch_length_mm': led.rule(V, 'TEE_TAPER_RULE')},
            'vehicle', safety={'area_replacement_ratio': k['ratio'],
                               'target': 1.0},
            interfaces=[{'kind': 'butt_weld', 'with': 'supply pipe'}] * 3,
            declared=['one-piece machined tee; inner edges are sharp'])
        return H, V, k

    def diffuser(self, s0, yz, d, bore_in, wall_in):
        """Pompa çapından hat çapına koni; ``s0`` x'inden +X'e."""
        from hrma.analysis.turbopump_design import design_conical_diffuser
        ln, led = self.ln, self.led
        kon = design_conical_diffuser(
            inlet_diameter_m=bore_in / 1e3, outlet_diameter_m=ln['bore_mm']
            / 1e3, flow_m3_s=d)
        L = kon['length_m'] * 1e3
        ri, ro = bore_in / 2.0, bore_in / 2.0 + wall_in
        fr = pfl.frame([s0, *yz], [1.0, 0, 0], [0.0, *yz])
        led.shape(
            f'L29-{self.side}-diffuser', f'{self.side}_supply_diffuser',
            FEED_GROUP, 'feed', 'pressure_boundary', self.mat, fr,
            [pfl._rev([0, ri], [L, ln['bore_mm'] / 2.0],
                      [L, ln['od_mm'] / 2.0], [0, ro])], {
                'inlet_bore_mm': led.calc(
                    bore_in, 'diffuser', 'hrma.analysis.turbopump_design.'
                    'design_conical_diffuser', 'pump discharge bore'),
                'outlet_bore_mm': led.field(ln['bore_mm'],
                                            ln['inputs']['bore_mm_field']),
                'length_mm': led.calc(
                    L, 'diffuser', 'hrma.analysis.turbopump_design.'
                    'design_conical_diffuser', 'included angle '
                    f"{kon['included_angle_deg']:g} deg")}, 'vehicle',
            interfaces=[{'kind': 'butt_weld', 'with': 'supply pipe'}] * 2)
        return s0 + L


class _Dims:
    """Hat flanşı ölçüleri ve emniyeti (``_Line`` ile aynı alanlar)."""

    def __init__(self, led, ln):
        self.led, self.ln = led, ln

    flange = pfl._Line.flange_dims
    flange_safety = pfl._Line.flange_safety


# ---------------------------------------------------------------------------
# Yerleşim: yönlü kutular
# ---------------------------------------------------------------------------
def _box(lo, hi, R=None, t=None):
    """``(merkez, eksenler, yarı boylar)``."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    R = np.eye(3) if R is None else R
    t = np.zeros(3) if t is None else t
    return R @ (0.5 * (lo + hi)) + t, R, 0.5 * (hi - lo)


def _separated(A, B, pay):
    """Ayıran eksen denetimi, bütün çiftlerde: ``A[i]`` ile ``B[j]`` kutusu
    ``pay`` kadar ayrık mı? Döner ``(len(A), len(B))`` mantık dizisi."""
    (ca, Ra, ha), (cb, Rb, hb) = A, B
    n, m = len(ca), len(cb)
    d = cb[None] - ca[:, None]                                  # n, m, 3
    Ua = np.broadcast_to(np.swapaxes(Ra, 1, 2)[:, None], (n, m, 3, 3))
    Ub = np.broadcast_to(np.swapaxes(Rb, 1, 2)[None], (n, m, 3, 3))
    X = np.cross(Ua[:, :, :, None, :], Ub[:, :, None, :, :]).reshape(
        n, m, 9, 3)
    E = np.concatenate([Ua, Ub, X], axis=2)                     # n, m, 15, 3
    boy = np.linalg.norm(E, axis=3)
    iyi = boy > 1e-9
    E = E / np.where(iyi, boy, 1.0)[..., None]
    ra = np.einsum('nmkj,nmj->nmk', np.abs(np.einsum(
        'nmkx,nmjx->nmkj', E, Ua)), np.broadcast_to(ha[:, None], (n, m, 3)))
    rb = np.einsum('nmkj,nmj->nmk', np.abs(np.einsum(
        'nmkx,nmjx->nmkj', E, Ub)), np.broadcast_to(hb[None], (n, m, 3)))
    ara = np.abs(np.einsum('nmkx,nmx->nmk', E, d)) - ra - rb
    return np.any((ara > pay) & iyi, axis=2)


def _stack(kutular):
    """Kutu listesi -> ``(merkezler, eksenler, yarı boylar)`` dizileri."""
    return tuple(np.array([k[i] for k in kutular], float) for i in range(3))


def unit_boxes(unit) -> List:
    """Birimi kapsayan kutular, kendi eksenlerinde ``[(lo, hi)]``."""
    from hrma.analysis.turbopump_housing import meridional_polygons
    pol = meridional_polygons(unit)
    out = []
    for p in unit['parts']:
        g = pol[p['id']]
        if not g.is_empty:
            x0, _r0, x1, r1 = g.bounds
            if 'volute_housing' in p['name']:
                r1 = max(r1, p['dims']['outer_diameter_mm'] / 2.0)
            out.append(([x0, -r1, -r1], [x1, r1, r1]))
        for s in p['geometry']['steps']:
            if s['op'] != 'add' or s['shape'] not in ('cylinder', 'cone'):
                continue
            o, a = np.array(s['origin_mm']), np.array(s['axis'])
            r = max(s['radius_mm'], s.get('radius_end_mm', 0.0))
            q = np.stack([o, o + a * s['length_mm']])
            pay = r * np.sqrt(np.clip(1.0 - a * a, 0.0, 1.0))
            out.append(((q.min(0) - pay).tolist(),
                        (q.max(0) + pay).tolist()))
        d = (p['dims'] or {}).get('discharge')
        if d:
            i = int(p['name'].rsplit('_', 1)[1]) - 1
            c = 0.5 * (p['dims']['outer_diameter_mm']
                       - p['dims']['throat_diameter_mm']) - p['dims'][
                           'wall_mm']
            x, r = unit['stations_mm']['volute_center'][i], d[
                'outer_diameter_mm'] / 2.0
            out.append(([x - r, c - r, 0.0], [x + r, c + r,
                                              d['length_mm']]))
    # Büyük kutunun içindekiler elenir.
    out.sort(key=lambda b: -np.prod(np.subtract(b[1], b[0])))
    kal = []
    for lo, hi in out:
        if not any(all(k[0][i] <= lo[i] + 1e-9 and hi[i] <= k[1][i] + 1e-9
                       for i in range(3)) for k in kal):
            kal.append((lo, hi))
    return kal


def pump_rotation(shaft_angle_deg):
    """Birim eksenleri -> motor eksenleri: çıkış (+z) → +X, mil (+x) → YZ
    düzleminde verilen açı."""
    a = math.radians(shaft_angle_deg)
    s = np.array([0.0, math.cos(a), math.sin(a)])
    X = np.array([1.0, 0.0, 0.0])
    return np.column_stack([s, np.cross(X, s), X])


def _placed_boxes(boxes, R, t):
    return [_box(lo, hi, R, t) for lo, hi in boxes]


def _clear(A, B, pay=PLACEMENT_CLEARANCE_MM):
    return bool(np.all(_separated(_stack(A), _stack(B), pay)))


def size_discharge_header(feed, pumps, context=None) -> Dict:
    """Pompa yerleri ve basma dağıtıcısının parçaları.

    ``feed``: ``size_feed_system`` sonucu (hatlar çizilmişse). ``pumps``:
    ``{'ox': size_turbopump_unit(...), 'fuel': ...}``. Döner ``{'parts',
    'not_modelled', 'placements': {yan: {'R', 't', ...}}, 'checks'}``.
    """
    led = pfl.FeedLedger('liquid', SOURCES, LAYOUT_RULES, GENERATOR_ID)
    kollar = {}
    for ad, y in feed['layout'].items():
        v = np.array(y['routes']['vehicle']['segments'][0]['start_m']) * 1e3
        kollar.setdefault(y['side'], []).append((ad, v))
    x_if = min(v[0] for k in kollar.values() for _a, v in k)
    cift = [s for s in kollar if len(kollar[s]) == 2 and np.linalg.norm(
        kollar[s][0][1][1:] + kollar[s][1][1][1:]) < 1e-6]
    tek = [s for s in kollar if len(kollar[s]) == 1]
    if sorted(cift + tek) != sorted(kollar):
        raise ExtraGroupError('line_pattern_not_supported', 'the discharge '
                              'header is drawn for one line or two opposite '
                              'lines per propellant')
    # Eksenel dal alan çift, pompası en büyük olandır; öteki yandan çıkar.
    hacim = {s: float(np.prod(np.max([np.subtract(h, a) for a, h in
                                      unit_boxes(pumps[s]['unit'])],
                                     axis=0))) for s in kollar}
    eksenel = max(cift, key=lambda s: hacim[s]) if cift else None
    sira = [s for s in cift if s != eksenel] + (
        [eksenel] if eksenel else []) + tek
    H, veri = {}, {}
    engel = []          # yer aramasının kutuları (hepsi araç tarafında)
    x_a = x_if
    for s in sira:
        ln = feed['lines'][s]
        h = H[s] = _Header(led, ln, s)
        dis = pump_discharge(pumps[s]['unit'])
        dis['yield_mpa'] = float(get_material(next(
            p['material'] for p in pumps[s]['unit']['parts']
            if 'volute_housing' in p['name']))['yield_strength']) / 1e6
        h.volute_id = [p['id'] for p in pumps[s]['unit']['parts']
                       if 'volute_housing' in p['name']][-1]
        wb = h.wall(dis['bore_mm'])
        fl = h.pump_flange_design(dis, wb)
        ro, rb = ln['od_mm'] / 2.0, ln['bend_radius_mm']
        x_b = 0.0
        for ad, v in kollar[s]:
            x_b = v[0] + h.line_flange(ad, v.tolist())
            engel.append(_box([x_b - 8.0, v[1] - ln['flange']['outer_r_mm'],
                               v[2] - ln['flange']['outer_r_mm']],
                              [x_if, v[1] + ln['flange']['outer_r_mm'],
                               v[2] + ln['flange']['outer_r_mm']]))
        k = veri[s] = {'dis': dis, 'fl': fl, 'wall': wb, 'x_b': x_b,
                       'lines': kollar[s]}
        if s in tek:
            continue
        # Kol düzlemi: dirsek + düz pay; ikinci çift öncekinin gerisinde.
        x_c = min(x_b - h.w * 2 * ro - rb, x_a)
        c = np.array([x_c, 0.0, 0.0])
        a = kollar[s][0][1] * [0, 1, 1]
        a = a / np.linalg.norm(a)
        t_dir = np.array([-1.0, 0, 0]) if s == eksenel else np.cross(
            [1.0, 0, 0], a)
        boy_kol, boy_dal, tw = h.tee(c, a, t_dir, wb, dis['bore_mm'])
        rk = ro + tw['wall_mm']
        for i, (ad, v) in enumerate(kollar[s]):
            u = a if i == 0 else -a
            uc = np.array([x_c, v[1], v[2]])
            h.pipe(f'L29-{s}-arm-{i + 1}', f'{s}_supply_arm_{i + 1}',
                   [c + boy_kol * u, uc, [x_b, v[1], v[2]]], ln['bore_mm'],
                   ln['wall_mm'], rb)
            Rk = np.column_stack([[1.0, 0, 0], u, np.cross([1.0, 0, 0], u)])
            engel.append((c + 0.5 * np.linalg.norm(v[1:]) * u, Rk, np.array(
                [rk, 0.5 * np.linalg.norm(v[1:]) + rk, rk])))
            engel.append(_box([x_c - ro, v[1] - ro, v[2] - ro],
                              [x_b, v[1] + ro, v[2] + ro]))
        k.update(centre=c, dir=t_dir, branch=boy_dal, tee=tw, r_env=rk)
        x_a = x_c - 2 * rk - PLACEMENT_CLEARANCE_MM - 2.0 * ro
    yer = _place(sira, eksenel, tek, veri, H, pumps, engel, feed)
    for s in sira:
        _connect(H[s], veri[s], yer[s], s, eksenel, tek, pumps[s])
    led.checks['discharge_header'] = {
        s: _header_check(H[s], veri[s], yer[s]) for s in sira}
    r = led.result()
    return {'parts': r['parts'], 'not_modelled': r['not_modelled'],
            'sources': r['sources'], 'checks': r['checks'],
            'placements': yer}


def _trunk_bend(k):
    return pfl.LAYOUT_RULES['BEND_RADIUS_RULE']['value'] * (
        k['dis']['bore_mm'] + 2.0 * k['wall'])


def _pump_pose(k, R, P):
    return np.asarray(P) - R @ k['dis']['point_mm']


def _place(sira, eksenel, tek, veri, H, pumps, engel, feed):
    """Her pompanın mil açısı ve yeri: en küçük uzaklık, miller paralel."""
    kutu = {s: unit_boxes(pumps[s]['unit']) for s in sira}
    acilar = np.arange(0.0, 360.0, PLACEMENT_ANGLE_STEP_DEG)
    adim = np.arange(0.0, PLACEMENT_RANGE_MM, PLACEMENT_STEP_MM)
    son = pfl.NECK_MM

    def nokta(s, u):
        """``u`` serbest uzaklığında pompa yüzünün merkezi ve dal kutuları."""
        k, w = veri[s], H[s].w
        ro = k['dis']['bore_mm'] / 2.0 + k['wall']
        fl = k['fl']['thickness_mm'] + son
        if s in tek:
            v = k['lines'][0][1]
            Q = pumps[s]['pump']['fluid']['flow_m3_s']
            from hrma.analysis.turbopump_design import \
                design_conical_diffuser
            ln = H[s].ln
            L = design_conical_diffuser(
                inlet_diameter_m=k['dis']['bore_mm'] / 1e3,
                outlet_diameter_m=ln['bore_mm'] / 1e3, flow_m3_s=Q)[
                    'length_m'] * 1e3 if k['dis']['bore_mm'] < ln[
                        'bore_mm'] else 0.0
            P = np.array([k['x_b'] - L - 2.0 * w * ln['od_mm'] - u - fl,
                          v[1], v[2]])
            return P, [_box([P[0], v[1] - ln['od_mm'] / 2, v[2]
                             - ln['od_mm'] / 2], [
                                 k['x_b'], v[1] + ln['od_mm'] / 2,
                                 v[2] + ln['od_mm'] / 2])]
        c, d = k['centre'], k['dir']
        if s == eksenel:
            P = c + d * (k['branch'] + 2.0 * w * 2 * ro + u + fl)
            return P, [_box([P[0], -ro, -ro], [c[0], ro, ro])]
        rb = _trunk_bend(k)
        yan = k['branch'] + rb + 2.0 * w * 2 * ro + u
        P = c + d * yan + np.array([-(rb + 2.0 * w * 2 * ro + fl), 0, 0])
        Rk = np.column_stack([[1.0, 0, 0], d, np.cross([1.0, 0, 0], d)])
        return P, [(c + 0.5 * yan * d, Rk, np.array([ro, 0.5 * yan + ro,
                                                    ro])),
                   (0.5 * (P + c + d * yan), np.eye(3), np.array(
                       [0.5 * abs(P[0] - c[0]) + ro, ro, ro]))]
    en = None
    ana = eksenel or sira[0]
    diger = [s for s in sira if s != ana]
    P0 = {}
    # Sabit engeller: kendi flanşının önündeki bağlantı kutuları hariç.
    for a in acilar:
        R = pump_rotation(a)
        for u in adim:
            P, dal = nokta(ana, u)
            A = _placed_boxes(kutu[ana], R, _pump_pose(veri[ana], R, P))
            govde = [b for b in A]
            if _clear(govde, engel):
                P0[a] = (u, P, A, dal, R)
                break
    for a, (u0, Pa, A, dal0, R0) in P0.items():
        if not diger:
            puan = (u0, a)
            if en is None or puan < en[0]:
                en = (puan, {ana: (a, R0, Pa)})
            continue
        s = diger[0]
        for b in (a, (a + 180.0) % 360.0):
            R = pump_rotation(b)
            for u in adim:
                P, dal = nokta(s, u)
                t = _pump_pose(veri[s], R, P)
                B = _placed_boxes(kutu[s], R, t)
                if _clear(B, engel) and _clear(B, A) and _clear(
                        B, dal0) and _clear(A, dal):
                    mil = [Q @ [veri_u['shaft_end'], 0, 0] + q
                           for Q, q, veri_u in (
                               (R0, _pump_pose(veri[ana], R0, Pa),
                                pumps[ana]['unit']['stations_mm']),
                               (R, t, pumps[s]['unit']['stations_mm']))]
                    puan = (round(u0 + u, 6), round(float(np.linalg.norm(
                        mil[0] - mil[1])), 6), a, b)
                    if en is None or puan < en[0]:
                        en = (puan, {ana: (a, R0, Pa), s: (b, R, P)})
                    break
    if en is None:
        raise ExtraGroupError('pump_position_not_found', 'no pump position '
                              f'within {PLACEMENT_RANGE_MM:g} mm keeps the '
                              'pumps clear of each other and of the lines')
    return {s: {'shaft_angle_deg': float(a), 'R': R, 't': _pump_pose(
        veri[s], R, P), 'discharge_mm': P}
        for s, (a, R, P) in en[1].items()}


def _connect(h, k, yer, s, eksenel, tek, pompa):
    """Pompa flanşı ve pompadan T'ye (ya da hatta) giden boru."""
    P, R = yer['discharge_mm'], yer['R']
    dis = k['dis']
    # Pompanın ilk cıvata yönü: birimin +x'i (``_port_flange``: u).
    dis['phase_dir'] = R[:, 0].tolist()
    boy = h.pump_flange(P, dis, k['fl'])
    x = P + [boy, 0.0, 0.0]
    if s in tek:
        v, ln = k['lines'][0][1], h.ln
        x1 = h.diffuser(x[0], [v[1], v[2]], pompa['pump']['fluid'][
            'flow_m3_s'], dis['bore_mm'], k['wall']) \
            if dis['bore_mm'] < ln['bore_mm'] else x[0]
        h.pipe(f'L29-{s}-supply', f'{s}_supply_pipe',
               [[x1, v[1], v[2]], [k['x_b'], v[1], v[2]]], ln['bore_mm'],
               ln['wall_mm'], ln['bend_radius_mm'])
        return
    c, d = k['centre'], k['dir']
    bas = c + k['branch'] * d
    if s == eksenel:
        kose = [x, bas]
    else:
        kose = [x, [c[0], P[1], P[2]], bas]
    h.pipe(f'L29-{s}-trunk', f'{s}_supply_trunk', [list(q) for q in kose],
           dis['bore_mm'], k['wall'], _trunk_bend(k))


def _header_check(h, k, yer):
    q = h.ln['inputs']
    toplam = q['velocity_m_s'] * math.pi / 4.0 * (h.ln['bore_mm'] / 1e3) \
        ** 2 * len(k['lines'])
    hiz = toplam / (math.pi / 4.0 * (k['dis']['bore_mm'] / 1e3) ** 2)
    return {'ok': bool(k['fl']['bolts_ok']),
            'pump_exit_velocity_m_s': hiz,
            'pump_exit_velocity_head_bar': 0.5 * q['density'] * hiz ** 2
            / 1e5,
            'loss_note': 'the split and bends of this header are NOT in the '
                         'pressure budget of the engine; one velocity head '
                         'of the pump exit is the scale of that loss',
            'seal_fits': k['fl']['seal_fits'],
            'shaft_angle_deg': yer['shaft_angle_deg'],
            'discharge_mm': yer['discharge_mm'].tolist()}


# ---------------------------------------------------------------------------
# Tek giriş: bütün ek gruplar
# ---------------------------------------------------------------------------
def _missing(pid, ad, grup, rol, sinif, kod, neden, alanlar=()):
    return {'id': pid, 'name': ad, 'group': grup, 'role': rol,
            'class': sinif, 'kind': 'not_modelled', 'reason_code': kod,
            'reason': neden, 'fields_looked_for': list(alanlar)}


#: Hattı ya da araca bağlantısı hesaplanmayan motorlar: adlı eksik satırlar.
_NO_CALCULATION = {
    'hybrid': (
        ('H30', 'vehicle_attachment', GIMBAL_GROUP, 'mount', 'structural',
         'no attachment calculation exists for the hybrid motor (the mount '
         'module sizes the liquid engine only)', ('engine_mount',)),),
    'solid': (
        ('S30', 'vehicle_attachment', GIMBAL_GROUP, 'mount', 'structural',
         'no attachment calculation exists for the solid motor (the mount '
         'module sizes the liquid engine only)', ('engine_mount',)),)}


def size_extra_groups(plan, motor_data, motor_type, mount=None,
                      empty_state=None) -> Dict:
    """Bütün ek grupların kayıtları (OCC'siz).

    ``plan``: ``assembly_full.size_full_motor`` çıktısı. ``mount``: araca
    bağlantı ve hat girdileri (``gimbal_range`` ± ``FEED_INPUTS``).
    ``empty_state``: motorun boş kütle durumu (``assembly_mass``); gimbal
    ataletini verir, yoksa burada hesaplanır.

    Döner: ``groups`` (``[{'group', 'parts'}]``), ``not_modelled``,
    ``supersedes``, ``checks``, ``sources`` ve katı kurucularının girdisi
    ``feed``, ``pumps``, ``placements``.
    """
    from hrma.export import cad_feed_system as cfs
    ek = {'motor_type': motor_type, 'feed': None, 'pumps': {},
          'placements': {}, 'parts': [], 'not_modelled': [], 'checks': {},
          'sources': {}, 'supersedes': []}
    if motor_type != 'liquid':
        ek['not_modelled'] = [
            _missing(p, a, g, r, c, 'calc_not_available', n, f)
            for p, a, g, r, c, n, f in _NO_CALCULATION.get(motor_type, ())]
        if motor_type == 'hybrid':
            _add_feed(ek, cfs.size_hybrid_line(plan, motor_data, mount))
        return _finish(ek)
    girdi = {k: v for k, v in (mount or {}).items() if v is not None}

    def atalet(x):
        durum = empty_state
        if durum is None:
            from hrma.export.assembly_mass import mass_properties
            from hrma.export.assembly_model import build_models
            durum = mass_properties(build_models(plan, drop_invalid=True),
                                    'liquid', motor_data)['empty']
        return cfs.pivot_inertia_kg_m2(durum, x)
    feed = cfs.size_feed_system(plan, motor_data,
                                dict(girdi, engine_inertia_of=atalet))
    _add_feed(ek, feed)
    ek['supersedes'] = cfs.assembly_records(feed)['supersedes']
    _add_pumps(ek, motor_data)
    return _finish(ek)


def _add_feed(ek, feed):
    ek['feed'] = feed
    ek['checks'].update(feed['checks'])
    ek['sources'].update(feed['sources'])
    ek['parts'] += [_normalise(p) for p in feed['parts']]
    ek['not_modelled'] += feed['not_modelled']


def _add_pumps(ek, motor_data):
    pompali = pump_fed(motor_data)
    if not pompali:
        for s in ('ox', 'fuel'):
            ek['not_modelled'].append(_missing(
                f'{_PUMP[s][1]}00', f'{s}_turbopump', PUMP_GROUPS[s], 'feed',
                'pressure_boundary',
                'not_applicable' if pompali is False else 'input_required',
                'the engine cycle is pressure fed: the tanks push the '
                'propellant, so there is no turbopump' if pompali is False
                else 'the result does not say whether the cycle has pumps',
                ('turbopump_system.turbopumps_required',)))
        return
    hatlar = {y['side'] for y in ek['feed']['layout'].values()}
    birim = {}
    for s in ('ox', 'fuel'):
        b = size_turbopump_unit(motor_data, s)
        if 'unit' in b and s in hatlar:
            birim[s] = b
            continue
        if 'unit' in b:
            b = {'reason': 'the pump stands on the feed lines, and the feed '
                 'lines are not drawn (see part L20)', 'reason_code':
                 'input_required', 'fields': [f for n in ek['not_modelled']
                                              if n['id'] == 'L20' for f in
                                              n['fields_looked_for']]}
        ek['not_modelled'].append(_missing(
            f'{_PUMP[s][1]}00', f'{s}_turbopump', PUMP_GROUPS[s], 'feed',
            'pressure_boundary', _reason_code(b['reason_code']), b['reason'],
            b['fields']))
    ek['not_modelled'] += [
        _missing(p, a, PUMP_GROUPS['fuel'], 'feed', 'structural',
                 'calc_not_available', n) for p, a, n in PUMP_NOT_MODELLED]
    if set(birim) != hatlar or not birim:
        for s in birim:
            ek['not_modelled'].append(_missing(
                f'{_PUMP[s][1]}00', f'{s}_turbopump', PUMP_GROUPS[s], 'feed',
                'pressure_boundary', 'calc_status_not_sized', 'the two pumps '
                'share one discharge layout and the other pump is not drawn'))
        return
    try:
        h = size_discharge_header(ek['feed'], birim)
    except (ExtraGroupError, ValueError) as exc:
        for s in birim:
            ek['not_modelled'].append(_missing(
                f'{_PUMP[s][1]}00', f'{s}_turbopump', PUMP_GROUPS[s], 'feed',
                'pressure_boundary', 'calc_status_not_sized', str(exc)))
        return
    ek['pumps'], ek['placements'] = birim, h['placements']
    ek['parts'] += [_normalise(p) for p in h['parts']]
    ek['header_parts'] = h['parts']
    ek['not_modelled'] += h['not_modelled']
    ek['checks'].update(h['checks'])
    ek['sources'].update(h['sources'])
    for s in ('fuel', 'ox'):
        b = birim[s]
        ek['parts'] += [_pump_record(p, b, h['placements'][s])
                        for p in b['unit']['parts']]
        for n in b['unit']['not_modelled']:
            if n['id'] == 'gear_drive':     # T90 ile aynı donanım
                continue
            ek['not_modelled'].append(_missing(
                f"{_PUMP[s][1]}-{n['id']}", f"{s}_{n['id']}",
                PUMP_GROUPS[s], 'feed', 'structural',
                _reason_code(n['reason_code']),
                n['reason']))
        ek['checks'][f'turbopump_{s}'] = {
            'ok': None, 'warnings': b['unit']['warnings'],
            'swept_clearances_mm': b['unit']['clearances_mm']}
        if s == 'fuel' and not b['turbine'].get('design'):
            ek['not_modelled'].append(_missing(
                'TF-turbine', 'turbine', PUMP_GROUPS[s], 'feed',
                'structural', 'input_required', b['turbine']['reason'],
                b['turbine']['fields']))


#: Turbopompanın kendi neden kodları -> parça listesinin ortak kodları.
_REASON_CODE = {'not_designed': 'calc_not_available', 'no_room': 'fit_failed'}


def _reason_code(kod):
    """Parça listesinin tanıdığı kod. Birimin yerleşim hatası (ör. tabloda
    olmayan yatak) "hesap bu parçayı boyutlandırmadı"dır; asıl kod cümlenin
    başındadır."""
    from hrma.export.bom_export import REASON_TEXT_TR
    kod = _REASON_CODE.get(kod, kod)
    return kod if kod in REASON_TEXT_TR else 'calc_status_not_sized'


def _finish(ek):
    grup = {}
    for p in ek['parts']:
        grup.setdefault(p['group'], []).append(p)
    bilinmeyen = set(grup) - set(EXTRA_GROUPS)
    if bilinmeyen:
        raise ExtraGroupError('extra_group_unknown', f'{sorted(bilinmeyen)}')
    ek['groups'] = [{'group': g, 'parts': grup[g]} for g in EXTRA_GROUPS
                    if g in grup]
    kimlik = [p['id'] for p in ek['parts']]
    ad = [n for p in ek['parts'] for n in solid_names(p)]
    if len(set(kimlik)) != len(kimlik) or len(set(ad)) != len(ad):
        raise ExtraGroupError('extra_part_duplicate', 'two extra parts carry '
                              'the same id or name')
    gorulen, tekil = set(), []
    for n in ek['not_modelled']:
        if n['id'] not in gorulen:
            gorulen.add(n['id'])
            tekil.append(n)
    ek['not_modelled'] = tekil
    return ek


# ---------------------------------------------------------------------------
# Kayıt birleştirme
# ---------------------------------------------------------------------------
def _normalise(p):
    """Hat ve gimbal kaydı: grup ≥ 70, ad STEP kuralına uygun."""
    q = dict(p)
    q['name'] = p['name'].replace('-', '_').lower()
    if p['group'] not in EXTRA_GROUPS:
        gimbal = p['id'][1:2] == '3'
        q['group'] = GIMBAL_FASTENER_GROUP if gimbal else FEED_FASTENER_GROUP
    if p.get('designation'):
        q['designation'] = p['designation']
    return q


_PUMP_CLASS = {'fastener': 'fastener', 'seal': 'seal'}
_PUMP_PRESSURE = ('pump_housing', 'inlet_housing', 'center_housing',
                  'turbine_manifold', 'turbine_casing', 'turbine_static')
#: Malzeme kaydındaki rol (``_Unit.add`` çağrılarının sırası).
_PUMP_MATERIAL_ROLE = {
    'inducer': 'impeller', 'impeller': 'impeller', 'spinner': 'shaft',
    'shaft': 'shaft', 'pump_housing': 'pump_housing',
    'inlet_housing': 'pump_housing', 'center_housing': 'center_housing',
    'bearing': 'bearing', 'cage': 'wear_ring', 'turbine_rotor': 'disc',
    'turbine_static': 'disc', 'turbine_manifold': 'turbine_housing',
    'turbine_casing': 'turbine_housing', 'fastener': 'bolt'}
_PUMP_DIM_SOURCE = (
    (('tip_diameter', 'hub_diameter', 'lead', 'blade_count', 'exit_width',
      'outer_diameter', 'blade_thickness', 'thickness_inlet'),
     'hrma.analysis.turbopump_design.design_pump'),
    (('passages', 'throat_width', 'mean_diameter', 'blade_height', 'vanes',
      'height', 'opening', 'axial_width'),
     'hrma.analysis.turbine_design.design_turbine'),
    (('bearing_diameter', 'pump_seat_diameter'),
     'hrma.analysis.rotor_design'))


def _pump_dims(p, unit):
    """Turbopompa ölçüleri, her biri kaynağıyla. Ham sayılar
    ``turbopump_housing``ten gelir; kaynağı ölçünün adından okunur."""
    out, ham = {}, dict(p.get('dims') or {})
    if not ham:
        for s in p['geometry']['steps']:
            ham.update({k: v for k, v in s.items() if k in (
                'd_mm', 'length_mm', 'across_flats_mm')})
    dokum = unit['assumed'].get('casting_wall_min_mm', {}).get('value')
    std = ham.pop('standard', None)
    yatak = ham.pop('source', None) if 'series' in ham else None
    for k in ('size', 'property_class', 'series'):
        ham.pop(k, None)

    def kaynak(ad, v):
        if std:
            return {'kind': 'standard', 'table': std}
        if yatak:
            return {'kind': 'standard', 'table': yatak}
        if ad.startswith('wall') and v == dokum:
            return {'kind': 'assumed', 'rule': 'casting_wall_min_mm'}
        kok = ad.rsplit('_mm', 1)[0]
        fn = next((f for adlar, f in _PUMP_DIM_SOURCE if any(
            kok.startswith(a) for a in adlar)),
            'hrma.analysis.turbopump_housing.turbopump_unit')
        return {'kind': 'solver', 'field': fn}

    def yaz(ad, v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            out[ad] = {'value': float(v), 'source': kaynak(ad, v)}
        elif isinstance(v, dict):
            for a, b in v.items():
                yaz(f'{ad}_{a}', b)
        elif isinstance(v, (list, tuple)):
            for i, b in enumerate(v):
                kok = ad.rsplit('_mm', 1)
                yaz(f'{kok[0]}_{i + 1}' + ('_mm' if len(kok) > 1 else ''), b)
    for ad, v in ham.items():
        yaz(ad, v)
    return out


def _pump_record(p, b, yer):
    """``turbo_csg`` kaydı → montaj kaydı (yer, malzeme, ölçü kaynağı)."""
    unit, rol = b['unit'], p['role']
    malz_rol = _PUMP_MATERIAL_ROLE.get(rol)
    kaynak = next((b['material_source'][r] for r in (
        [malz_rol] if malz_rol else []) if r in b['material_source']), {
            'rule': 'typical turbopump material (TURBO-CAD example)'})
    mal = {'key': canonical_name(p['material']) or p['material']}
    if 'field' in kaynak:
        mal['field'] = kaynak['field']
    if kaynak.get('note') or kaynak.get('rule'):
        mal['note'] = kaynak.get('note') or kaynak['rule']
    d = p.get('dims') or {}
    q = {
        'id': p['id'], 'name': p['name'].lower(),
        'group': PUMP_GROUPS[unit['unit']], 'subgroup': p['subgroup'],
        'role': {'fastener': 'fastener', 'seal': 'seal'}.get(rol, 'feed'),
        'unit_role': rol, 'class': _PUMP_CLASS.get(
            rol, 'pressure_boundary' if rol in _PUMP_PRESSURE
            else 'structural'),
        'material': mal, 'load_bearing': True, 'color': p['color'],
        'drawn': True, 'rotating': p['rotating'],
        'geometry': dict(p['geometry'], placement={
            'rotation': np.round(yer['R'], 12).tolist(),
            'translation_mm': np.round(yer['t'], 9).tolist()},
            surface_sets=sorted({s['set'] for s in p['geometry']['steps']
                                 if 'set' in s})),
        'dims': _pump_dims(p, unit), 'declared': list(p['declared']),
        'face_tags': {}, 'motion': 'vehicle', 'interfaces': [],
        'count': next((int(s['count']) for s in p['geometry']['steps']
                       if s['op'] == 'add' and s['shape'] in (
                           'hex_bolts', 'balls')), 1)}
    if d.get('standard'):
        q['designation'] = (f"{d['standard']} - {d['size']} x "
                            f"{d['length_mm']:g} - {d['property_class']}")
    return q


def solid_names(p):
    """STEP/GLB yaprak adları (``assembly_solids.node_names`` kuralı)."""
    n = p['count']
    if n == 1:
        return [p['name']]
    b = max(2, len(str(n)))
    return [f"{p['name']}_{i + 1:0{b}d}" for i in range(n)]


# ---------------------------------------------------------------------------
# Katılar ve montaj modelleri
# ---------------------------------------------------------------------------
class ExtraPart:
    """Ek parçanın ``PartModel`` yüzü: STEP, GLB ve sahne kaydı motorun
    parçalarıyla aynı yoldan yazılır. Kesiti ve deliği çözülmez; bu yüzden
    analitik eşleşme, süpürme ve kütle işlevlerine GİRMEZ."""

    family = std = placed = radial = section = yz_section = None
    instances = grooves = channels = holes = ()
    joins = ()
    in_place = False

    def __init__(self, rec, solids, volume_tol=None):
        self.record, self.solids = rec, solids
        self.solid_names = solid_names(rec)
        self.kind = rec['geometry']['kind']
        self.volume_tol = volume_tol
        kutu = rec['bbox_xyz_mm']
        self.x_range = tuple(kutu[0])
        self.r_max = max(math.hypot(y, z) for y in kutu[1]
                         for z in kutu[2])
        self.mesh_r = rec['mesh_r_mm']
        self.mesh_key, self.frames = None, None
        self.folded = any(o['shape'] == 'bellows' for o in
                          rec['geometry'].get('ops') or ())
        if self.kind == 'placed_csg':
            from hrma.export.cad_feed_system import _frame_rt
            from hrma.export.motor_assembly import canonical_json
            self.frames = [_frame_rt(f) for f in rec['geometry']['frames']]
            self.mesh_key = canonical_json(_rounded(rec['geometry']['ops']))
        self.welded_to = tuple(rec.get('welded_to') or ())

    id = property(lambda s: s.record['id'])
    name = property(lambda s: s.record['name'])
    cls = property(lambda s: s.record.get('class'))
    count = property(lambda s: s.record['count'])
    is_seal = property(lambda s: s.record.get('class') == 'seal')


#: Turbopompa katısının STEP geri okumasındaki bağıl hacim bandı
#: (``cad_turbopump.STEP_VOLUME_REL_TOL``; B-spline yüzler).
def _pump_volume_tol():
    from hrma.export.cad_turbopump import STEP_VOLUME_REL_TOL
    return STEP_VOLUME_REL_TOL


def build_extra_solids(ek, progress=None, stages=None) -> Dict:
    """``{kimlik: [katı, ...]}``: motor eksenlerinde, adlı, renkli.

    ``progress(ad)``: biten parça. ``stages``: kurulacak kümeler
    (``'feed'``, ``'pumps'``); verilmezse ikisi de. Turbopompanın yerel
    katıları ``ek['pump_solids']``ta saklanır (dönen parça çakışma denetimi
    birimin kendi eksenlerinde yapılır).
    """
    from build123d import Color
    from hrma.export import cad_feed_system as cfs
    from hrma.export import cad_turbopump as ctp
    from hrma.export.cad_solids import _hex_rgb
    stages = stages or ('feed', 'pumps')
    bildir = progress or (lambda ad: None)
    kayit = {p['id']: p for p in ek['parts']}
    out = {}

    def yaz(rec, ks, say=True):
        renk = _hex_rgb(rec['color'])
        for k, ad in zip(ks, solid_names(rec)):
            k.label, k.color = ad, Color(*renk)
        if len(ks) != rec['count'] or not all(k.is_valid for k in ks):
            raise ExtraGroupError('extra_solid_invalid', f"part {rec['id']}: "
                                  f"{len(ks)} solids for a count of "
                                  f"{rec['count']}, or an invalid solid")
        kutu = [_remember_box(k, rec['count'] == 1) for k in ks]
        rec['bbox_xyz_mm'] = [[min(getattr(b.min, e) for b in kutu),
                               max(getattr(b.max, e) for b in kutu)]
                              for e in 'XYZ']
        rec['mesh_r_mm'] = 0.5 * max(max(
            getattr(b.max, e) - getattr(b.min, e) for e in 'XYZ')
            for b in kutu)
        out[rec['id']] = ks
        if say:
            bildir(rec['name'])
    if 'feed' in stages:
        for rec in ek['parts']:
            if rec['geometry']['kind'] != 'turbo_csg':
                yaz(rec, cfs.build_part(rec))
    if 'pumps' in stages:
        ek.setdefault('pump_solids', {})
        for s, b in list(ek['pumps'].items()):
            yer = ek['placements'][s]
            try:
                yerel = ctp.build_unit_solids(b['unit'], progress=bildir)
            except ctp.TurboCadError as exc:
                _drop_pump(ek, s, exc)
                continue
            ek['pump_solids'][s] = yerel
            for p in b['unit']['parts']:
                yaz(kayit[p['id']], [cfs._transform(k, yer['R'], yer['t'])
                                     for k in yerel[p['id']]], say=False)
    return out


def _drop_pump(ek, s, exc):
    """Katısı kurulamayan pompa çizilmez, nedeniyle eksik listesine geçer;
    motorun, hatların ve öteki pompanın montajı sürer. Çıkış flanşının conta
    ve vidası da düşer (tutacakları yüz yoktur). Kayıtlar yerinde değişir:
    plan aynı listeleri taşır."""
    dus = {p['id'] for p in ek['pumps'][s]['unit']['parts']}
    dus |= {p['id'] for p in ek['parts'] if p['id'] == f'L27-{s}-pump'
            or p['id'].startswith(f'L28-{s}-pump')}
    ek['parts'][:] = [p for p in ek['parts'] if p['id'] not in dus]
    for g in ek['groups']:
        g['parts'] = [p for p in g['parts'] if p['id'] not in dus]
    ek['groups'][:] = [g for g in ek['groups'] if g['parts']]
    kayit = _missing(
        {'ox': 'TO00', 'fuel': 'TF00'}[s], f'{s}_turbopump', PUMP_GROUPS[s],
        'feed', 'pressure_boundary', 'calc_status_not_sized', f'the {s} pump '
        f'is sized, but its solid could not be built: {exc}')
    ek['not_modelled'].append(kayit)
    plan = ek.get('attached_plan')
    if plan is not None:
        plan['not_modelled'].append(kayit)
    ek['pumps'].pop(s)
    ek['placements'].pop(s, None)


def _remember_box(k, optimal):
    """Sınır kutusu bir kez hesaplanır (çift taramasında binlerce okuma).
    ``optimal`` False: OCC'nin hızlı, biraz geniş kutusu; çift elemesinde
    güvenli taraftadır (bağlantı elemanları, kat kat hızlı)."""
    kutu = k.bounding_box(optimal=optimal)
    hesapla = k.bounding_box

    def bounding_box(tolerance=None, optimal=True):
        return kutu if tolerance is None else hesapla(tolerance, optimal)
    k.bounding_box = bounding_box
    return kutu


def extra_models(ek, solids) -> Dict:
    """Kurulmuş katıların ``ExtraPart`` sözlüğü (kayıt sırasıyla)."""
    tol = _pump_volume_tol()
    return {p['id']: ExtraPart(
        p, solids[p['id']], tol if p['geometry']['kind'] == 'turbo_csg'
        else None) for p in ek['parts'] if p['id'] in solids}


# ---------------------------------------------------------------------------
# Eşleşmeler: kayıttaki yüzlerden
# ---------------------------------------------------------------------------
#: Yüzlerin çakışık sayıldığı uzaklık [mm]; ölçüler aynı kayıttan gelir.
FACE_TOL_MM = 1e-6


def _end_faces(p) -> List[Dict]:
    """Parçanın eksene dik halka yüzleri: nokta, dışa yön, iç/dış yarıçap."""
    geo, out = p['geometry'], []
    if geo['kind'] == 'sweep_pipe':
        for s, y in ((geo['s0_mm'], -1.0), (geo['s1_mm'], 1.0)):
            f = pfl.route_frame(geo['route'], s, [0.0123, 0.3, 0.7])
            out.append((np.array(f['origin_mm']), y * np.array(f['s_dir']),
                        geo['inner_diameter_mm'] / 2.0,
                        geo['outer_diameter_mm'] / 2.0))
    elif geo['kind'] == 'placed_csg' and p['count'] == 1:
        f = geo['frames'][0]
        s, q = np.array(f['s_dir']), np.array(f['q_dir'])
        o = np.array(f['origin_mm'])
        eks = {'s': s, 'q': q, 'n': np.cross(s, q)}
        delik = {}
        for op in geo['ops']:
            if op['op'] == 'cut' and op['shape'] == 'cylinder' and \
                    abs(op['p0'][1]) + abs(op['p0'][2]) < 1e-9:
                delik[op['axis']] = min(op['r'], delik.get(op['axis'],
                                                           math.inf))
        for op in geo['ops']:
            if op['op'] != 'add':
                continue
            if op['shape'] == 'revolve':
                n = op['profile']
                alan = sum(a[0] * b[1] - b[0] * a[1]
                           for a, b in zip(n, n[1:] + n[:1]))
                for a, b in zip(n, n[1:] + n[:1]):
                    if abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) > 1e-9:
                        y = math.copysign(1.0, (b[1] - a[1]) * alan)
                        out.append((o + a[0] * s, y * s, max(
                            min(a[1], b[1]), delik.get('s', 0.0)),
                            max(a[1], b[1])))
            elif op['shape'] == 'cylinder' and op['axis'] != 's':
                e = eks[op['axis']]
                uc = o + op['p0'][0] * s + op['p0'][1] * q + op['p0'][2] \
                    * np.cross(s, q) + op['length'] * e
                out.append((uc, e, delik.get(op['axis'], 0.0), op['r']))
            elif op['shape'] == 'bellows':
                u = 0.5 * op['convolutions'] * op['pitch'] \
                    - 0.25 * op['pitch'] + 0.5 * op['wall']
                for y in (-1.0, 1.0):
                    out.append((o + y * u * s, y * s, op['root_r']
                                - op['wall'], op['root_r'] + op['height']
                                - op['wall'] / 2.0))
    return [{'part': p['id'], 'p': a, 'n': b, 'ri': c, 'ro': d}
            for a, b, c, d in out]


#: Cıvata takımının birleştirdiği gimbal parçaları (``part_gimbal`` adları).
_GIMBAL_JOINTS = {'gimbal_engine': ('L32', 'L34-plate'),
                  'gimbal_vehicle': ('L30', 'L35-hub')}


def extra_mates(ek, engine_parts) -> List[Dict]:
    """Ek parçaların eşleşmeleri.

    Kaynak yalnız kayıttır: çakışık halka yüzleri (boru ucu, flanş yüzü,
    motorun giriş ağzı; cıvata dairesi geçiyorsa cıvatalı, geçmiyorsa alın
    kaynağı), kelepçenin ve ağzın kendi borusu ve kayıtta kimliği
    açık yazılı karşı parça. Karşı parçası bulunamayan bildirim eşleşme
    olmaz."""
    parca = {p['id']: p for p in ek['parts']}
    motor = {p['id'] for p in engine_parts}
    yuz = [f for p in ek['parts'] if p['geometry']['kind'] != 'turbo_csg'
           for f in _end_faces(p)]
    girisler = pfl.inlet_ends(engine_parts, 'L04-ox') \
        + pfl.inlet_ends(engine_parts, 'L04-fuel') + [
            dict(g, id='H05') for g in pfl.inlet_ends(
                [dict(p, id='H05-1') for p in engine_parts
                 if p['id'] == 'H05'], 'H05')]
    for g in girisler:
        yuz.append({'part': g['id'], 'p': np.array(g['point_mm']),
                    'n': np.array(g['outward']), 'ri': g['inner_r_mm'],
                    'ro': g['outer_r_mm']})
    for s, yer in ek['placements'].items():
        d = pump_discharge(ek['pumps'][s]['unit'])
        govde = [p['id'] for p in ek['pumps'][s]['unit']['parts']
                 if 'volute_housing' in p['name']][-1]
        yuz.append({'part': govde, 'p': np.array(yer['discharge_mm']),
                    'n': np.array([1.0, 0, 0]), 'ri': d['bore_mm'] / 2.0,
                    'ro': d['outer_r_mm']})
    out, gorulen = [], set()

    def ekle(a, b, tur, **k):
        anahtar = (*sorted((a, b)), tur)
        if a != b and anahtar not in gorulen:
            gorulen.add(anahtar)
            out.append(dict({'id': f'X{len(out) + 1:03d}', 'a': a, 'b': b,
                             'kind': tur}, **k))
    duzlem = [_bolt_circle(p) for p in ek['parts'] if p['id'].endswith(
        '-bolts') and p['geometry']['kind'] == 'placed_csg'
        and p['count'] > 2]

    def civatali(o):
        return any(_in_grip(k, o) for k in duzlem)
    P = np.array([f['p'] for f in yuz])
    for i, f in enumerate(yuz):
        for j in np.nonzero(np.linalg.norm(P[i + 1:] - f['p'], axis=1)
                            < FACE_TOL_MM)[0] + i + 1:
            g = yuz[j]
            if f['part'] == g['part'] or f['n'] @ g['n'] > -1.0 + 1e-9 or \
                    min(f['ro'], g['ro']) - max(f['ri'], g['ri']) < 0.01:
                continue
            conta = any(parca.get(x['part'], {}).get('class') == 'seal'
                        for x in (f, g))
            kaynak = not conta and not civatali(f['p'])
            ekle(f['part'], g['part'], 'seal_contact' if conta else
                 'butt_weld' if kaynak else 'bolted_face',
                 point_mm=[float(v) for v in f['p']],
                 axis=[float(v) for v in f['n']])
    # Ağız ve kelepçe kendi borusunda.
    borular = [p for p in ek['parts'] if p['geometry']['kind']
               == 'sweep_pipe']
    for p in ek['parts']:
        geo = p['geometry']
        if geo['kind'] != 'placed_csg' or p['id'][1:4] not in (
                '25-', '26-'):
            continue
        o = np.array(geo['frames'][0]['origin_mm'])
        for b in borular:
            g = b['geometry']
            if _on_route(g, o):
                ekle(p['id'], b['id'], 'fillet_weld' if p['id'][1:4]
                     == '25-' else 'clamped')
    for p in ek['parts']:
        for f in p['interfaces']:
            w = f.get('with')
            if isinstance(w, str) and (w in parca or w in motor):
                ekle(p['id'], w, f['kind'])
        for on in (('L24-', '-pins'),):
            if p['id'].startswith(on[0]) and p['id'].endswith(on[1]):
                kok = p['id'][:-len(on[1])]
                for uc in ('a', 'b'):
                    if kok + uc in parca:
                        ekle(p['id'], kok + uc, 'pin_joint')
    return out


def _bolt_circle(p):
    """Cıvata takımının ekseni: merkez, yön (başa → somuna), gövde boyu."""
    fr = p['geometry']['frames']
    return (np.mean([f['origin_mm'] for f in fr], axis=0),
            np.array(fr[0]['s_dir']),
            next(o['length'] for o in p['geometry']['ops']
                 if o['shape'] == 'cylinder'))


def _in_grip(k, o):
    """Nokta cıvata dairesinin ekseninde ve sıkma boyunun içinde mi?"""
    d = np.asarray(o) - k[0]
    u = float(d @ k[1])
    return 0.0 < u < k[2] and float(np.linalg.norm(d - u * k[1])) \
        < FACE_TOL_MM


def _on_route(g, o):
    """Nokta borunun ekseninde ve boru parçasının aralığında mı?"""
    for seg in g['route']['segments']:
        if seg['kind'] != 'straight':
            continue
        a, b = (np.array(seg[k]) * 1e3 for k in ('start_m', 'end_m'))
        L = seg['length_m'] * 1e3
        u = float((o - a) @ (b - a)) / L
        s = seg['s0_m'] * 1e3 + u
        if -1e-6 <= u <= L + 1e-6 and np.linalg.norm(
                o - a - u * (b - a) / L) < 1e-6 and \
                g['s0_mm'] - 1e-6 <= s <= g['s1_mm'] + 1e-6:
            return True
    return False


# ---------------------------------------------------------------------------
# Montaj sırası
# ---------------------------------------------------------------------------
WELD_KINDS = ('butt_weld', 'fillet_weld', 'full_penetration_weld')

NOT_SEQUENCED_TEXT = {
    'pump_internal': 'the turbopump unit has no mating and seal records '
                     'between its own parts, so its build order is not '
                     'defined',
    'no_mate': 'no record says which part this one is mounted on, so its '
               'step is not defined'}


def _fastener_sets(ek, mates):
    """``{kök kimlik: {'parts', 'joins', 'seal'}}``: cıvata takımları ve
    sıktıkları parçalar."""
    parca = {p['id']: p for p in ek['parts']}
    out = {}
    for p in ek['parts']:
        if p['class'] != 'fastener' or p['geometry']['kind'] == 'turbo_csg':
            continue
        kok = p['id'].rsplit('-bolts', 1)[0].rsplit('-nuts', 1)[0]
        kok = kok.rsplit('-washers-', 1)[0]
        out.setdefault(kok, {'parts': {}, 'joins': (), 'seal': None,
                             'joint': p.get('joint')})['parts'][
            p['id'][len(kok) + 1:]] = p
    for kok, t in out.items():
        c = t['parts'].get('bolts')
        if t['joint'] in parca and t['joint'] + '-cap' in parca:
            t['joins'] = (t['joint'], t['joint'] + '-cap')
            continue
        if t['joint'] in _GIMBAL_JOINTS:
            t['joins'] = tuple(i for i in _GIMBAL_JOINTS[t['joint']]
                               if i in parca)
            continue
        if c is None:
            continue
        if c['count'] < 3:
            continue
        k = _bolt_circle(c)
        for e in mates:
            if e['kind'] == 'bolted_face' and e.get('point_mm') and \
                    _in_grip(k, e['point_mm']):
                t['joins'], t['plane'] = (e['a'], e['b']), e['point_mm']
                break
    for p in ek['parts']:
        if p['class'] != 'seal' or p['geometry']['kind'] == 'turbo_csg':
            continue
        o = np.array(p['geometry']['frames'][0]['origin_mm'])
        for t in out.values():
            if t.get('plane') is not None and np.linalg.norm(
                    np.array(t['plane']) - o) < 1e-6:
                t['seal'] = p
    return out


def extra_sequence(ek, mates, engine_parts, first_step) -> Dict:
    """Ek parçaların takma adımları ve sırası tanımlı olmayanlar.

    Sıra bağlantı çizgesinden çıkar: bir parça ancak kaydı kendisini takılı
    bir parçaya bağlıyorsa yerleşir; önce conta, sonra karşı parça, sonra
    cıvata. Takma YOLU hesaplanmaz (``path_checked`` False): parça adımında
    yerinde belirir, hareket uydurulmaz.

    Turbopompa çıkış flanşına BÜTÜN olarak takılır; kendi parçalarının sırası
    kayıtsızdır, o adım ``order_not_defined`` taşır ve birim adlarıyla
    ``units_without_order``da durur. Hiçbir kaydın yerine bağlamadığı parça
    ``not_sequenced`` listesindedir."""
    from hrma.export.assembly_sequence import tightening_order
    parca = {p['id']: p for p in ek['parts']}
    yerde = {p['id'] for p in engine_parts}
    kok = {i: i for i in parca}

    def bul(i):
        while kok[i] != i:
            i = kok[i]
        return i
    takim = _fastener_sets(ek, mates)
    bagli = {p['id'] for t in takim.values() for p in t['parts'].values()} \
        | {t['seal']['id'] for t in takim.values() if t['seal']}
    for e in mates:
        if e['kind'] in WELD_KINDS and e['a'] in parca and e['b'] in parca:
            kok[bul(e['a'])] = bul(e['b'])
    kume = {}
    for i, p in parca.items():
        if p['geometry']['kind'] == 'turbo_csg':
            kume.setdefault('unit:' + p['group'], []).append(i)
        elif i not in bagli:
            kume.setdefault(bul(i), []).append(i)
    komsu = {}
    for e in mates:
        for a, b in ((e['a'], e['b']), (e['b'], e['a'])):
            komsu.setdefault(a, []).append((b, e['id']))
    adimlar, takili_takim, birimler = [], set(), []

    def yaz(eylem, idler, es=(), civata=None):
        k = {'step': first_step + len(adimlar), 'action': eylem,
             'appears': True, 'insert_direction': None, 'at_bench': False,
             'path_checked': False, 'extra_group': parca[idler[0]]['group'],
             'mates_made': sorted(es), 'moves': [
                 {'part': i, 'name': parca[i]['name'], 'instances': None,
                  'from_mm': [0.0, 0.0, 0.0], 'to_mm': [0.0, 0.0, 0.0],
                  'radial_from_mm': 0.0} for i in idler]}
        if civata:
            k['fastening'] = {
                'count': civata, 'cross_pattern': tightening_order(civata),
                'torque_nm': None, 'input_required': 'tightening_torque_nm'}
        adimlar.append(k)

    def kapat():
        """İki yanı da yerinde olan birleşimlerin cıvataları."""
        for ad, t in takim.items():
            if ad in takili_takim or not t['joins'] or not all(
                    j in yerde for j in t['joins']):
                continue
            takili_takim.add(ad)
            b, n = t['parts'].get('bolts'), t['parts'].get('nuts')
            on = [t['parts'][k]['id'] for k in ('bolts', 'washers-head')
                  if k in t['parts']]
            son = [t['parts'][k]['id'] for k in ('nuts', 'washers-nut')
                   if k in t['parts']]
            # Dişli delikte somun yoktur: sıkma cıvata adımındadır.
            yaz('insert_bolts', on, civata=None if son else b['count'])
            if son:
                yaz('fit_nuts', son, civata=(n or b)['count'])
            yerde.update(on + son)
    kalan = dict(kume)
    while kalan:
        aday = None
        for k, uye in kalan.items():
            es = [m for i in uye for b, m in komsu.get(i, ()) if b in yerde]
            if es:
                aday = (k, uye, es)
                break
        if aday is None:
            break
        k, uye, es = aday
        for t in takim.values():
            c = t['seal']
            if c and c['id'] not in yerde and any(
                    j in uye for j in t['joins']) and any(
                        j in yerde for j in t['joins']):
                yaz('place_seal', [c['id']])
                yerde.add(c['id'])
        ana = sorted(uye, key=lambda i: -(parca[i].get('volume_mm3') or 0.0))
        yaz('mount_subassembly' if len(uye) > 1 else 'insert', ana, es)
        if k.startswith('unit:'):
            adimlar[-1]['order_not_defined'] = True
            birimler.append({
                'group': k[5:], 'step': adimlar[-1]['step'], 'parts': uye,
                'names': [parca[i]['name'] for i in uye],
                'code': 'order_not_defined', 'reason_key': 'pump_internal',
                'reason': NOT_SEQUENCED_TEXT['pump_internal']})
        yerde.update(uye)
        kalan.pop(k)
        kapat()
    acik = [{'part': i, 'name': p['name'], 'group': p['group'],
             'code': 'order_not_defined', 'reason_key': 'no_mate',
             'reason': NOT_SEQUENCED_TEXT['no_mate']}
            for i, p in parca.items() if i not in yerde]
    return {'steps': adimlar, 'not_sequenced': acik,
            'units_without_order': birimler}


# ---------------------------------------------------------------------------
# Kütle, parça listesi, çakışma
# ---------------------------------------------------------------------------
def extra_mass(ek, solids) -> Dict:
    """Parça kütleleri ve ek grup toplamı (katı hacmi x yoğunluk)."""
    from hrma.export import cad_feed_system as cfs
    from hrma.export import cad_turbopump as ctp
    satir, eksik, grup = {}, [], {}
    M, C = 0.0, np.zeros(3)
    donen = 0.0
    for p in ek['parts']:
        if p['id'] not in solids:
            continue
        key = (p.get('material') or {}).get('key')
        try:
            rho = float(get_material(key)['density']) if key else None
        except KeyError:
            rho = None
        if p['geometry']['kind'] == 'turbo_csg':
            q = [ctp._properties(k.wrapped) for k in solids[p['id']]]
            V = sum(g.Mass() for g in q)
            c = sum(g.Mass() * np.array([g.CentreOfMass().X(),
                                         g.CentreOfMass().Y(),
                                         g.CentreOfMass().Z()])
                    for g in q)
        else:
            V, c, _I = cfs._inertia(solids[p['id']], 0.0)
        p['volume_mm3'], p['volume_source'] = float(V), 'occ'
        kg = None if rho is None else V * rho * 1e-9
        p['mass_kg'] = kg
        satir[p['id']] = {
            'volume_mm3': float(V), 'count': p['count'],
            'centroid_mm': [float(v) for v in c / V],
            'density_kg_m3': rho, 'mass_kg': kg,
            'density_source': None if rho is None else {
                'kind': 'solver', 'field':
                f'materials_db.{canonical_name(key) or key}.density'},
            'volume_notes': []}
        if kg is None:
            eksik.append({'part': p['id'], 'input': 'density of material '
                          f'used by {p["name"]}'})
            continue
        M += kg
        C += c * rho * 1e-9
        grup[p['group']] = grup.get(p['group'], 0.0) + kg
        if p.get('motion') != 'vehicle':
            donen += kg
    return {'parts': satir, 'mass_kg': M, 'cg_mm': (C / M).tolist() if M
            else None, 'groups_kg': grup, 'moves_with_engine_kg': donen,
            'complete': not eksik, 'missing_inputs': eksik,
            'basis': 'volume of every drawn solid times the material '
                     'density; propellant, threads and items listed as not '
                     'drawn are not included'}


def _rounded(o):
    """Biçim anahtarı için 1e-6 mm'ye yuvarlanmış kopya: ayna hatların aynı
    parçası yuvarlama gürültüsüyle ayrı satır olmasın."""
    if isinstance(o, float):
        return round(o, 6) + 0.0
    if isinstance(o, dict):
        return {k: _rounded(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_rounded(v) for v in o]
    return o


def dimension_rows(p) -> List[Dict]:
    """``bom_export.dimension_rows`` + boyutlandırma işlevinden gelen ölçünün
    kaynağı: hat, gimbal ve pompa ölçülerinin çoğu motor yanıtının alanı
    değil, hesap işlevinin (``source.function``) çıktısıdır."""
    from hrma.export.bom_export import dimension_rows as satirlar
    islev = {ad: (d.get('source') or {}).get('function')
             for ad, d in p['dims'].items() if isinstance(d, dict)}
    out = satirlar(p)
    for s in out:
        if not s['source']:
            s['source'] = islev.get(s['name'] + (
                f"_{s['unit']}" if s['unit'] else ''))
    return out


def extra_bom_rows(ek, mass, first_item) -> List[Dict]:
    """Parça listesi satırları: aynı biçim, malzeme ve ad kökü tek satırdır.

    Motorun satırlarından fazlası ``dimensions``tır: her ölçü değeri ve
    kaynağıyla (``dimension_rows``)."""
    import re
    from hrma.export.motor_assembly import canonical_json
    satir, yer = [], {}
    for p in ek['parts']:
        k = mass['parts'].get(p['id'])
        if k is None:
            continue
        ad = re.sub(r'^(ox|fuel)_\d+_', '', p['name'])
        ad = re.sub(r'^actuator_\d+_', 'actuator_', ad)
        geo = p['geometry']
        bicim = _rounded({i: v for i, v in geo.items() if i not in (
            'frames', 'route', 's0_mm', 's1_mm', 'placement', 'bosses')})
        if geo['kind'] == 'sweep_pipe':
            bicim['volume'] = round(k['volume_mm3'], 3)
        anahtar = (ad, p['group'], (p['material'] or {}).get('key'),
                   canonical_json(bicim))
        birim = None if k['mass_kg'] is None else k['mass_kg'] / p['count']
        if anahtar in yer:
            s = yer[anahtar]
            s['quantity'] += p['count']
            s['part_ids'].append(p['id'])
            if s['total_mass_kg'] is not None and k['mass_kg'] is not None:
                s['total_mass_kg'] += k['mass_kg']
            continue
        s = {'item': first_item + len(satir), 'name': ad,
             'part_ids': [p['id']], 'class': p['class'], 'role': p['role'],
             'group': p['group'], 'designation': p.get('designation'),
             'quantity': p['count'],
             'material': (p['material'] or {}).get('key')
             or (p['material'] or {}).get('compound'),
             'unit_mass_kg': birim, 'total_mass_kg': k['mass_kg'],
             'features': [], 'dimensions': dimension_rows(p)}
        yer[anahtar] = s
        satir.append(s)
    return satir


def extra_interference(ek, solids, engine_solids, progress=None) -> Dict:
    """Ek parçaların OCC çakışması: kendi aralarında ve motorla.

    Turbopompanın içi birimin kendi denetimiyle ölçülür (dönen parça bütün
    açılarda süpürdüğü hacimle); dışarıya karşı bütün parçaları kurulu
    konumda ölçülür."""
    from hrma.export import cad_feed_system as cfs
    from hrma.export import cad_turbopump as ctp
    pompa = {p['id']: p['group'] for p in ek['parts']
             if p['geometry']['kind'] == 'turbo_csg'}
    hat = {i: ks for i, ks in solids.items() if i not in pompa}
    out = {'units': {}, 'pairs': [], 'pairs_checked': 0}

    def isle(r):
        out['pairs'] += r['pairs']
        out['pairs_checked'] += r['pairs_checked']
        out['tolerance_mm'] = r['tolerance_mm']
    if hat:
        isle(cfs.check_interference(hat, engine_solids, progress=progress))
    dis = dict(hat, **engine_solids)
    gorulen = {}
    for g in dict.fromkeys(pompa.values()):
        kume = {i: solids[i] for i in pompa
                if pompa[i] == g and i in solids}
        isle(cfs.check_interference(kume, dict(dis, **gorulen),
                                    skip=lambda a, b: a in kume
                                    and b in kume, progress=progress))
        gorulen.update(kume)
    for s, yerel in (ek.get('pump_solids') or {}).items():
        r = ctp.check_interference(ek['pumps'][s]['unit'], yerel,
                                   progress=progress)
        out['units'][s] = r
        out['pairs_checked'] += r['pairs_checked']
        for c in r['interferences']:
            out['pairs'].append({'a': c['a'], 'b': c['b'], 'volume_mm3':
                                 c['volume_mm3'], 'depth_mm': None})
    out['ok'] = not out['pairs'] and all(u['ok'] for u in
                                         out['units'].values())
    return out


# ---------------------------------------------------------------------------
# Motor montajıyla birleşme
# ---------------------------------------------------------------------------
def attach_to_plan(plan, ek) -> Dict:
    """Motor planı + ek gruplar: yerini ek parçaya bırakan motor parçası
    (gimballi motorda L13 → itki çerçevesi) düşer, çizilmeyenler eklenir."""
    duser = set(ek['supersedes']) & {p['id'] for p in plan['parts']}
    yerine = next((p['id'] for p in ek['parts']
                   if set(p.get('supersedes') or ()) & duser), None)
    cizilen = {p['id'] for p in ek['parts']}
    ek['attached_plan'] = yeni = dict(
        plan, parts=[p for p in plan['parts'] if p['id'] not in duser],
        not_modelled=[n for n in plan['not_modelled'] if n['id'] not in
                      cizilen and n['id'] not in ek['supersedes']]
        + ek['not_modelled'],
        superseded=list(plan.get('superseded') or ()) + [
            {'id': i, 'superseded_by': [yerine]} for i in sorted(duser)],
        sources=dict(plan['sources'], **ek['sources']),
        checks=dict(plan['checks'], **{f'extra_{k}': v for k, v in
                                       ek['checks'].items()}),
        extra_groups=ek['groups'])
    return yeni


def drawn_subset(ek, solids) -> Dict:
    """Katısı kurulmuş parçalarla sınırlı ek grup (aşamalı ekran modeli)."""
    parca = [p for p in ek['parts'] if p['id'] in solids]
    var = {p['id'] for p in parca}
    yan = {s: b for s, b in ek['pumps'].items() if all(
        p['id'] in var for p in b['unit']['parts'])}
    return dict(ek, parts=parca, pumps=yan, placements={
        s: y for s, y in ek['placements'].items() if s in yan})


def extend_records(ek, solids, models, engine_solids, mates, sequence, mass,
                   bom) -> Dict:
    """Motor montajının kayıtları + ek gruplar (girdiler değişmez).

    Motorun boş kütlesi AYNI kalır; ek grupların kütlesi ``mass['extra']``
    alanındadır."""
    from hrma.export.assembly_model import ModelSet
    alt = drawn_subset(ek, solids)
    motor = [m.record for m in models.values()]
    ek_model = extra_models(alt, solids)
    hepsi = ModelSet(models)
    hepsi.issues, hepsi.rejected = models.issues, models.rejected
    hepsi.update(ek_model)
    es = extra_mates(alt, motor)
    m = extra_mass(alt, solids)
    sira = dict(sequence)
    if sequence.get('ok'):
        q = extra_sequence(alt, es, motor, len(sequence['steps']) + 1)
        sira['steps'] = list(sequence['steps']) + q['steps']
        sira['not_sequenced'] = q['not_sequenced']
        sira['units_without_order'] = q['units_without_order']
        sira['explode'] = _explode_block(sequence['explode'], alt)
    satir = extra_bom_rows(alt, m, len(bom['rows']) + 1)
    for p in alt['parts']:
        k = ek_model[p['id']]
        k.welded_to = tuple(sorted({
            e['b'] if e['a'] == p['id'] else e['a'] for e in es
            if e['kind'] in WELD_KINDS and p['id'] in (e['a'], e['b'])}))
    return {
        'models': hepsi, 'solids': dict(engine_solids, **{
            i: solids[i] for i in ek_model}),
        'mates': dict(mates, mates=list(mates['mates']) + es),
        'sequence': sira,
        'mass': dict(mass, parts=dict(mass['parts'], **m['parts']),
                     extra={k: v for k, v in m.items() if k != 'parts'}),
        'bom': dict(bom, rows=list(bom['rows']) + satir,
                    solid_count=bom['solid_count'] + sum(
                        r['quantity'] for r in satir))}


def _explode_block(explode, ek):
    """Patlatılmış görünümde ek gruplar tek blok olarak öne (−X) çekilir:
    yol hesabı yoktur, blok motorun açılmış parçalarının önünde durur."""
    if not explode or not ek['parts']:
        return explode
    x0, x1 = explode['x_range_mm']
    son = max(p['bbox_xyz_mm'][0][1] for p in ek['parts'])
    ilk = min(p['bbox_xyz_mm'][0][0] for p in ek['parts'])
    kay = min(0.0, x0 - EXPLODE_BLOCK_GAP * (x1 - x0) - son)
    return dict(explode, x_range_mm=[min(x0, ilk + kay), x1],
                simultaneous_safe=False, offsets=list(explode['offsets']) + [
        {'part': p['id'], 'name': p['name'], 'instances': None,
         'offset_mm': [kay, 0.0, 0.0], 'radial_mm': 0.0, 'locked_by': None}
        for p in ek['parts']])


#: Patlatılmış görünümde ek blok ile motor arasındaki boşluk: açılmış boyun
#: kesri. GÖRÜNÜM ayarıdır.
EXPLODE_BLOCK_GAP = 0.04

__all__ = ['EXTRA_GROUPS', 'FEED_INPUTS', 'ExtraGroupError', 'ExtraPart',
           'attach_to_plan', 'build_extra_solids', 'drawn_subset',
           'extend_records', 'extra_interference', 'extra_mass',
           'extra_mates', 'extra_models', 'extra_sequence',
           'pump_discharge', 'pump_fed', 'size_discharge_header',
           'size_extra_groups', 'size_turbopump_unit', 'solid_names',
           'tee_wall_mm']
