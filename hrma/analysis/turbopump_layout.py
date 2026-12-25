"""Motor yanıtından turbopompa birimi: pompa, türbin, mil ve yerleşim (B21).

TEK KAYNAK. Turbopompa kartı (``hrma.api_turbopompa``) ile tam motor CAD'i
(``hrma.export.assembly_feed``) aynı birimi ``size_turbopump_unit`` ile kurar:
ekrandaki sayı çizilen parçanın sayısıdır. İşlev B16'nın
``assembly_feed``indeydi; içeriği değişmeden buraya taşındı, tek fark yanıta
rotor hesabının da (``rotor``, ``shaft_sizing``) eklenmesidir.

Zincir: motorun yayımladığı devir, debi, basınç ve çark çapı →
``turbopump_design.design_pump`` → (yakıt milinde) ``turbine_design`` →
``rotor_design`` → ``turbopump_housing.turbopump_unit``. OCC kullanılmaz.

MİMARİ: türbin yakıt pompasının milindedir, oksitleyici pompası dişliyle
sürülür (TURBO-CAD kararı). Motor yanıtının yayımlamadığı malzemeler
``PUMP_MATERIAL_RULE``dan gelir ve kaynağında "typical" yazar.
"""

import math
from typing import Dict, Optional

import numpy as np

from hrma.analysis import part_retention as pr
from hrma.analysis.turbopump_housing import TurbopumpLayoutError
from hrma.data.materials_db import get_material


#: Pompa tarafındaki itici adı -> hat tarafı (``part_feed_lines.SIDES``).
PUMPS = {'ox': ('oxidizer_pump', 'TO', 'ox'),
         'fuel': ('fuel_pump', 'TF', 'fuel')}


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
    pompa = PUMPS[side][0]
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
    ``{'reason', 'fields'}``. ``rotor``: ``design_turbopump_rotor`` çıktısı
    (yalnız türbinli mil; kritik devri çizilen yatak yerleriyle); ``drawn_rotor``: türbinsiz milin çizilen
    geometriden rotoru; ``shaft_sizing``: çizilen milin çap hesabı."""
    from hrma.analysis import (rotor_design, turbopump_design,
                               turbopump_housing)
    from hrma.engines import liquid_rocket_engine as lre
    pompa, on, _h = PUMPS[side]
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
        r = cizilen = None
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
            mil = r['shaft']
            r = _rotor_as_drawn(u, r, malz['shaft'][1])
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
            mil = dict(d, pump_seat_diameter_m=otur['diameter_m'],
                       pump_seat=otur)
            cizilen = drawn_rotor(u, p, malz, n)
        _tap_discharge(u)
    except ValueError as exc:       # TurbopumpLayoutError de ValueError'dır
        return {'reason': str(exc), 'fields': [kok],
                'reason_code': getattr(exc, 'code', 'layout_failed')}
    return {'unit': u, 'pump': p, 'turbine': tur, 'material_source': kaynak,
            'discharge_pressure_bar': v['p_out'], 'rotor': r,
            'shaft_sizing': mil, 'drawn_rotor': cizilen}


#: Yatak ya da disk bu kadardan çok kaydıysa kritik devir çizilen milden [m].
DRAWN_ROTOR_SHIFT_TOL_M = 1.0e-4


def _rotor_as_drawn(unit, rotor, shaft_material) -> Dict:
    """Türbinli milin kritik devri, ÇİZİLEN yatak ve disk yerleriyle (T21).

    Rotor tasarımı yatakları kuralla yerleştirir. Çizimde türbinin nozul
    halkası gövdenin arkasına sığmazsa ikinci yatak öne çekilir (ya da mil
    uzar): diskler daha çok sarkar ve kritik devir düşer. Örnek motorda aralık
    41,0 → 33,2 mm, birinci kritik 68 329 → 52 975 dev/dk. Kart çizilen mili
    gösterir, devri de onunkidir. Yerler aynıysa rotor aynen döner; diskler,
    malzeme ve yatak katılığı rotor tasarımınındır. İkinci yol
    (``drawn_rotor``, parçalardan) tests/test_v310_api_turbopompa.py'de.
    """
    from hrma.analysis import rotor_design as rd
    lay, st = rotor['layout'], unit['stations_mm']
    x0 = next(q for q in unit['parts'] if q['role'] == 'shaft')[
        'geometry']['steps'][0]['profile'][0][0]
    bas = next(q['start_m'] for q in lay['parts']
               if q['name'] == 'turbine_disc_1')
    kayma = (st['turbine_disc_1'] - x0) * 1e-3 - bas
    yatak = [dict(b, position_m=(sum(st[ad]) / 2.0 - x0) * 1e-3)
             for ad, b in zip(('bearing_1', 'bearing_2'), lay['bearings'])]
    fark = [abs(y['position_m'] - b['position_m'])
            for y, b in zip(yatak, lay['bearings'])]
    if max(abs(kayma), *fark) <= DRAWN_ROTOR_SHIFT_TOL_M:
        return rotor
    on, arka = lay['segments']
    ortak = dict(
        segments=[on, dict(arka, length_m=arka['length_m'] + kayma)],
        discs=[dict(d, position_m=d['position_m'] + (
            kayma if d['name'].startswith('turbine_disc') else 0.0))
            for d in lay['discs']],
        elastic_modulus_Pa=shaft_material['elastic_modulus'],
        density_kg_m3=shaft_material['density'])
    eski = rotor['critical_speed']
    c = rd.critical_speeds(bearings=yatak, **ortak)
    jiro = rd.critical_speeds(bearings=yatak, gyroscopic=True, **ortak)
    rijit = rd.critical_speeds(
        bearings=[{'position_m': y['position_m']} for y in yatak], **ortak)
    dm = shaft_material['density'] * math.pi / 4.0 * arka[
        'diameter_m'] ** 2 * kayma
    m = rotor['mass']
    return dict(
        rotor, critical_speed=dict(
            eski, **c, first_critical_gyroscopic_rpm=jiro[
                'critical_speeds_rpm'][0],
            rigid_support_critical_rpm=rijit['critical_speeds_rpm'][0],
            layout_rule_critical_rpm=eski['critical_speeds_rpm'],
            verdict=rd.critical_speed_verdict(rotor['speed_rpm'],
                                              c['critical_speeds_rpm'])),
        mass=dict(m, rotating_total_kg=m['rotating_total_kg'] + dm, parts=[
            dict(q, mass_kg=q['mass_kg'] + dm) if q['name'] == 'shaft'
            else q for q in m['parts']]))


def drawn_rotor(unit, pump, materials, speed_rpm, discs=()) -> Dict:
    """Türbinsiz milin rotoru ÇİZİLEN geometriden: mil profili, çark ve
    indüser kütlesi, yatak yerleri. ``design_turbopump_rotor`` türbin ister;
    dişliyle sürülen pompa milinde bu işlev kullanılır.

    Dişli boyutlandırılmadığı için kütlesi YOKTUR. Mile kütle eklemek hiçbir
    kritik devri yükseltmez (Rayleigh bölümü), yani bulunan devir bir ÜST
    SINIRDIR: çalışma devrine yakınsa hüküm olumsuzdur, uzaksa hüküm yoktur.
    ``discs``: ek diskler (yakıt milinde sınama için türbin diskleri).
    """
    from hrma.analysis import blade_geometry as bg
    from hrma.analysis import rotor_design as rd
    mil = next(p for p in unit['parts'] if p['role'] == 'shaft')
    prof = mil['geometry']['steps'][0]['profile']
    x0 = prof[0][0]
    seg = []
    for (xa, ra), (xb, rb) in zip(prof[1:], prof[2:]):
        if xb - xa > 1e-9:      # pah: iki ucun ortalama yarıçapı
            seg.append({'length_m': (xb - xa) * 1e-3,
                        'diameter_m': (ra + rb) * 1e-3})
    imp, ind = pump['impeller'], pump['inducer']
    rho = materials['impeller'][1]['density']
    st = unit['stations_mm']
    yuk = [dict(d) for d in discs]
    for i, x in enumerate(st['impeller_eye']):
        delik = next(p for p in unit['parts'] if p['name'].endswith(
            f'impeller_{i + 1}'))['geometry']['steps'][0]['profile'][0][1]
        m = rd.impeller_mass_properties(imp, bore_radius_m=delik * 1e-3,
                                        density_kg_m3=rho)
        yuk.append(dict({k: v for k, v in m.items() if k != 'length_m'},
                        name=f'impeller_{i + 1}',
                        position_m=(x - x0) * 1e-3 + m['length_m'] / 2.0))
    if ind:
        g = next(p for p in unit['parts'] if p['role'] == 'inducer')[
            'geometry']['steps'][0]['profile']
        a, b, ri, ro = g[0][0], g[1][0], g[0][1], g[2][1]
        kan = bg.inducer_blades(ind, thickness_m=imp['blade']['thickness_m'],
                                root_overlap_mm=0.0, points=161)[0]
        yuk.append({'name': 'inducer', 'position_m': ((a + b) / 2.0 - x0)
                    * 1e-3, 'mass_kg': rho * 1e-9 * (
                        math.pi * (ro ** 2 - ri ** 2) * (b - a)
                        + kan['count'] * bg.blade_volume_mm3(kan))})
    celik = materials['shaft'][1]
    zarf = rd.bearing_envelope(unit['bearing']['bore_mm'] * 1e-3)
    k = rd.ball_bearing_stiffness(bore_m=unit['bearing']['bore_mm'] * 1e-3,
                                  speed_rpm=speed_rpm, envelope=zarf)
    yatak = [{'position_m': (sum(st[a]) / 2.0 - x0) * 1e-3}
             for a in ('bearing_1', 'bearing_2')]
    ortak = dict(segments=seg, discs=yuk,
                 elastic_modulus_Pa=celik['elastic_modulus'],
                 density_kg_m3=celik['density'])
    rijit = rd.critical_speeds(bearings=[dict(b) for b in yatak], **ortak)
    for b in yatak:
        b['stiffness_N_m'] = k['radial_stiffness_N_m']
    c = rd.critical_speeds(bearings=yatak, **ortak)
    m_mil = celik['density'] * sum(math.pi / 4.0 * q['diameter_m'] ** 2
                                   * q['length_m'] for q in seg)
    parca = [{'name': d['name'], 'mass_kg': d['mass_kg']} for d in yuk] + [
        {'name': 'shaft', 'mass_kg': m_mil}]
    return {'critical_speed': dict(
        c, rigid_support_critical_rpm=rijit['critical_speeds_rpm'][0],
        bearing_support='elastic',
        bearing_stiffness_N_m=k['radial_stiffness_N_m'],
        bound='upper', bound_reason='the drive gear is not sized; its mass '
        'would lower every critical speed',
        verdict=rd.critical_speed_verdict(speed_rpm,
                                          c['critical_speeds_rpm'])),
        'mass': {'rotating_total_kg': sum(q['mass_kg'] for q in parca),
                 'parts': parca, '_basis': 'impellers, inducer and shaft '
                 'from the drawn geometry; the drive gear is not sized and '
                 'not included'}}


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
        raise TurbopumpLayoutError('pump_flange_holes_not_found', 'the bolt holes '
                              'of the pump discharge flange were not found')
    p['declared'] = list(p['declared']) + [
        'discharge flange holes are tapped: no nut fits between the flange '
        'and the housing; threads are not drawn']
