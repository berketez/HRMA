"""İtici giriş ağızları (H05, L04): çap, et, konik geçiş, yerleşim.

V308 / PARÇA-KAFA (22 Ara 2026). Tasarım: B1 §3.3 (portlar). Kanıt:
``docs/scofield/raw/OH/V308/parca-kafa/``.

* **Hat ucu çapı** çözücünün hat çapıdır (``line_diameter_mm``). Hibrit çözücü
  besleme hattı boyutlandırmaz; hat uzunluğu ve çapı girilmediyse çap, sıvı
  çözücünün hat hızı hedefinden (``FEED_LINE_TARGET_VELOCITY_MS``) gelir.
* **Kubbe ucu çapı** SP-8089 s. 88'in 10 ft/s sınırından gelir; hat daha dar ise
  iki uç arasında konik geçiş vardır. Toplam koniklik açısı 15 dereceyi geçmez
  (SP-8089 s. 48 ve 88: üstünde akış cidardan ayrılır).
* **Et** hat basıncında ince cidar + UG-37 ağız güçlendirmesinden gelir
  (``part_manifold.design_head`` / ``design_ring`` kubbe ve halkayla BİRLİKTE
  çözer; burada ikinci hesap yoktur).

Yarıçap doğrultusundaki ve eksenden kaçık ağızlar motor ekseni etrafında dönel
değildir: ``geometry.kind = 'revolve_placed'`` (kendi ekseninde dönel profil +
``placement``). Bugünkü katı kurucu bu türü ADLI reddeder; örnek kurucu kanıt
dizinindedir (``kur_katilar.py``).
"""

import math

from hrma.analysis.part_manifold import (
    ASSUMED_RULES as _MANIFOLD_RULES, DOME_VELOCITY_LIMIT_M_S, LOAD_CITES,
    Body, Missing, PartSet, circuit, design_head, design_pressure, inlet_id,
    is_regenerative, line_count, manifold_loads, head_material,
    run_part, safety_target, strength, ROOM_TEMPERATURE_K)

__all__ = ['size_parts', 'oxidizer_ports', 'fuel_port']

#: Konik geçişin toplam açısı [derece] (SP-8089 s. 48, 88 sınırı; metin
#: çıktısı "18" okuyor, sayfa görüntüsü 15 derecedir).
TAPER_TOTAL_ANGLE_DEG = 15.0
#: Kaynak erişimi için düz uç boyu = oran x ağız dış çapı.
STUB_STRAIGHT_RATIO = 0.5

ASSUMED_RULES = {
    'INLET_STUB_LENGTH_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_inlets.STUB_STRAIGHT_RATIO',
        'text': ('assumed: straight inlet ends of half an outside diameter '
                 'for welding access; the taper between them follows the 15 '
                 'deg total angle limit'),
        'parts': ('L04', 'H05'), 'replaced_by': 'BS-7 (feed line)'},
}
RULES = dict(_MANIFOLD_RULES, **ASSUMED_RULES)

#: Alan adları (eksik girdi adıyla bildirilir).
LINE_FIELDS = {
    'ox': 'feed_system.pressure_drops.oxidizer_line.line_diameter_mm',
    'fuel': 'feed_system.pressure_drops.fuel_line.line_diameter_mm'}
HYBRID_LINE_FIELDS = (
    'combustion_stability.chug_loop.feed_line.line_inner_diameter_mm',
    'feed_line_inner_diameter_mm')
PUMP_FIELDS = {
    'ox': 'feed_system.pressure_drops.pump_discharge_pressure_ox',
    'fuel': 'feed_system.pressure_drops.pump_discharge_pressure_fuel'}


def bore_for_velocity_mm(mdot, rho, velocity):
    """Verilen hızı aşmayan daire çapı [mm]."""
    return math.sqrt(4.0 * mdot / (rho * velocity * math.pi)) * 1e3


def _line_bore(body, side, c, n):
    """Hat iç çapı ``(mm, yayımlanan alan | None)``."""
    if body.motor_type == 'hybrid':
        d, yol = body.num(*HYBRID_LINE_FIELDS)
        if d is not None:
            return d, yol
        from hrma.engines.liquid_rocket_engine import \
            FEED_LINE_TARGET_VELOCITY_MS
        return float(math.ceil(bore_for_velocity_mm(
            c['mdot'] / n, c['rho'], FEED_LINE_TARGET_VELOCITY_MS))), None
    d, yol = body.num(LINE_FIELDS[side])
    if d is None:
        raise Missing(f'the {side} feed line diameter is not published',
                      [LINE_FIELDS[side]])
    return d, yol


def _wall_required_mm(body, side, bore):
    """Ağız borusu eti [mm]: UG-27 biçimi, hat basıncında."""
    _a, kayit, _m = head_material(body)
    sf, _y = safety_target(body)
    yuk = dict(manifold_loads(body, side))
    pompa, _y = body.num(PUMP_FIELDS[side])
    if pompa is not None:
        yuk['steady_Pa'] = max(yuk['steady_Pa'], pompa * 1e5)
    P, _d = design_pressure(yuk, sf)
    S = strength(kayit, ROOM_TEMPERATURE_K)[0] / sf
    if S <= 0.6 * P:
        raise Missing('the inlet pressure exceeds what this material can '
                      'carry at any thickness', ['injector_material'],
                      code='fit_failed')
    return P * bore / 2.0 / (S - 0.6 * P)


def oxidizer_ports(body):
    """Kubbe girişi: sayı, hat çapı, kubbe ucu çapı, gereken et."""
    c = circuit(body, 'ox')
    n = line_count(body, 'ox') if body.motor_type == 'liquid' else 1
    d_hat, yol = _line_bore(body, 'ox', c, n)
    gerek = bore_for_velocity_mm(c['mdot'] / n, c['rho'],
                                 DOME_VELOCITY_LIMIT_M_S)
    bore = max(d_hat, float(math.ceil(gerek - 1e-9)))
    return {'count': n, 'line_bore_mm': d_hat, 'line_field': yol,
            'bore_required_mm': gerek, 'bore_mm': bore,
            'wall_required_mm': _wall_required_mm(body, 'ox', bore),
            'line_velocity_m_s': c['mdot'] / n / (
                c['rho'] * math.pi / 4.0 * (d_hat * 1e-3) ** 2)}


def fuel_port(body):
    """Yakıt halka manifoldunun girişi: ağız çapı hat çapıdır."""
    c = circuit(body, 'fuel')
    n = line_count(body, 'fuel')
    d_hat, yol = _line_bore(body, 'fuel', c, n)
    return {'count': n, 'bore_mm': d_hat, 'line_bore_mm': d_hat,
            'line_field': yol,
            'line_velocity_m_s': c['mdot'] / n / (
                c['rho'] * math.pi / 4.0 * (d_hat * 1e-3) ** 2)}


def stub_profile(start, through, bore, od, line_bore, sign=-1.0):
    """Ağız borusunun [x, r] profili (kendi ekseninde).

    ``start``: iç uç konumu; ``through``: kabuğun dışına çıkılan konum;
    ``sign``: dışarı yönü. Düz uç + (gerekirse) koni + düz uç. Döner
    ``(profil, etiketler, toplam boy)``.
    """
    t = (od - bore) / 2.0
    od_hat = line_bore + 2.0 * t
    x1 = through + sign * STUB_STRAIGHT_RATIO * od
    koni = (bore - line_bore) / 2.0 / math.tan(
        math.radians(TAPER_TOTAL_ANGLE_DEG / 2.0))
    ic, dis = [(start, bore / 2.0), (x1, bore / 2.0)], \
        [(start, od / 2.0), (x1, od / 2.0)]
    x2 = x1
    if koni > 1e-9:
        x2 = x1 + sign * koni
        x3 = x2 + sign * STUB_STRAIGHT_RATIO * od_hat
        ic += [(x2, line_bore / 2.0), (x3, line_bore / 2.0)]
        dis += [(x2, od_hat / 2.0), (x3, od_hat / 2.0)]
        x2 = x3
    p = ic + list(reversed(dis))
    et = [('INNER_PRESSURE',) if i < len(ic) - 1 else ()
          for i in range(len(p))]
    return p, et, abs(x2 - start)


def _wall_dim(ps, wall, port, governing):
    return ps.calc(
        wall, 'part_manifold.' + governing, 'sp8123_wall',
        f"pressure wall {port['ledger']['nozzle_required_wall_mm']:.4g} mm, "
        'raised until the opening is reinforced by area replacement')


def _stub_part(ps, pid, suffix, name, prof, et, boy, bore, wall, port,
               governing, line, placement, malz, weld_to, target):
    nr = port['ledger']['nozzle_required_wall_mm']
    dims = {
        'bore_diameter_mm': (
            ps.calc(bore, 'oxidizer_ports', 'sp8089_dome',
                    f"smallest whole-mm bore that keeps the inlet at or below "
                    f"{DOME_VELOCITY_LIMIT_M_S:.4g} m/s (needs "
                    f"{line['bore_required_mm']:.4g} mm)")
            if line.get('bore_required_mm') and bore > line['line_bore_mm']
            else ps.field(bore, line['line_field'])
            if line['line_field'] else _line_dim(ps, bore)),
        'line_bore_mm': (ps.field(line['line_bore_mm'], line['line_field'])
                         if line['line_field']
                         else _line_dim(ps, line['line_bore_mm'])),
        'wall_thickness_mm': _wall_dim(ps, wall, port, governing),
        'length_mm': ps.rule(boy, 'INLET_STUB_LENGTH_RULE', RULES)}
    return ps.part(
        pid, prof, dims, malz, suffix=suffix, name=name, tags=et,
        kind='revolve_placed' if placement else 'revolve',
        placement=placement, cites=LOAD_CITES + ('sp8089_taper',
                                                 'asme_ug37'),
        safety={'opening': port['ledger'], 'ok': port['ledger']['ok'],
                # UG-27: P = S t / (R + 0,6 t); gereken et hedef SF'yi verir.
                'safety_factor': target * (wall / (bore / 2.0 + 0.6 * wall))
                / (nr / (bore / 2.0 + 0.6 * nr)),
                'target_safety_factor': target},
        interfaces=[{'kind': 'full_penetration_weld', 'with': weld_to},
                    {'kind': 'feed_line_butt_weld',
                     'line_bore_mm': line['line_bore_mm'],
                     'note': 'the feed line (BS-7) starts here'}],
        declared=('set-in inlet, square cut inside; the feed line joins by '
                  'butt weld, no line flange is drawn',))


def _line_dim(ps, value):
    return ps.calc(value, '_line_bore', 'sp8123_wall',
                   'no feed line is published by the hybrid solver: bore '
                   'from the line velocity target of the liquid feed model '
                   '(FEED_LINE_TARGET_VELOCITY_MS), whole mm')


def oxidizer_parts(ps, pid):
    """H05 ya da L04-ox-i: kubbe girişleri."""
    from hrma.analysis.part_manifold import dome_height_at
    b = ps.b
    k = design_head(b)
    a = k['port']
    n, r_p, od = a['count'], a['circle_radius_mm'], a['od_mm']
    # İç uç: ağzın eksenden en uzak kenarında kubbe iç yüzü. Dış geçiş:
    # eksene en yakın kenarda dış yüz (paralel eğri; + et yeterli üst sınır).
    x_ic = -dome_height_at(r_p + od / 2.0, k['radius_mm'], k['skirt_mm'])
    x_dis = -(dome_height_at(max(r_p - od / 2.0, 0.0), k['radius_mm'],
                             k['skirt_mm']) + k['thickness_mm'])
    prof, et, boy = stub_profile(x_ic, x_dis, a['bore_mm'], od,
                                 a['design']['line_bore_mm'])
    kubbe = 'H04' if pid == 'H05' else 'L02'
    for i in range(n):
        aci = 2.0 * math.pi * i / n
        yer = None if r_p == 0.0 else [{
            'origin_mm': [0.0, r_p * math.cos(aci), r_p * math.sin(aci)],
            'axis': [1.0, 0.0, 0.0]}]
        kimlik = inlet_id(b, 'ox', i, n)
        _stub_part(ps, pid, kimlik[len(pid):],
                   None if pid == 'H05' and n == 1 else
                   f'propellant_inlet_oxidizer_{i + 1}', prof, et, boy,
                   a['bore_mm'], a['wall_mm'], a, 'design_head', a['design'],
                   yer, k['material'], kubbe, k['sf_target'])
    v = k['port_velocity_m_s']
    ps.check(f'{pid}_oxidizer_velocity',
             v <= DOME_VELOCITY_LIMIT_M_S * (1 + 1e-9), velocity_m_s=v,
             limit_m_s=DOME_VELOCITY_LIMIT_M_S,
             line_velocity_m_s=a['design']['line_velocity_m_s'])


def fuel_parts(ps):
    """L04-fuel-i: rejeneratifte ceket giriş manifoldu, yoksa L03 tepesi."""
    b = ps.b
    if is_regenerative(b):
        from hrma.analysis.part_cooling_jacket import design_inlet_ring
        h, hedef, ad = design_inlet_ring(b), 'L08', 'design_inlet_ring'
    else:
        from hrma.analysis.part_manifold import design_fuel_ring
        h, hedef, ad = design_fuel_ring(b), 'L03', 'design_fuel_ring'
    a, hat = h['port'], fuel_port(b)
    r_ic = h['centre_r_mm'] + math.sqrt(max(
        h['r_flow_mm'] ** 2 - (a['bore_mm'] / 2.0) ** 2, 0.0))
    r_dis = h['centre_r_mm'] + h['r_flow_mm'] + h['thickness_mm']
    prof, et, boy = stub_profile(r_ic, r_dis, a['bore_mm'], a['od_mm'],
                                 a['bore_mm'], sign=1.0)
    for i in range(hat['count']):
        aci = math.pi / 2.0 + 2.0 * math.pi * i / hat['count']
        _stub_part(ps, 'L04', f'-fuel-{i + 1}',
                   f'propellant_inlet_fuel_{i + 1}', prof, et, boy,
                   a['bore_mm'], a['wall_mm'], a, ad, hat,
                   [{'origin_mm': [h['centre_x_mm'], 0.0, 0.0],
                     'axis': [0.0, math.cos(aci), math.sin(aci)]}],
                   h['material'], hedef, h['sf_target'])
    ps.check('L04_fuel_opening', a['ledger']['ok'], inlet=a['ledger'],
             line_velocity_m_s=hat['line_velocity_m_s'])


def size_parts(motor_data, motor_type, context=None):
    """H05 (hibrit) ya da L04 (sıvı: oksitleyici + yakıt girişleri)."""
    ps = PartSet(Body(motor_data, motor_type, context),
                 'hrma.analysis.part_inlets')
    if ps.b.motor_type == 'hybrid':
        run_part(ps, 'H05', lambda: oxidizer_parts(ps, 'H05'))
    elif ps.b.motor_type == 'liquid':
        run_part(ps, 'L04', lambda: oxidizer_parts(ps, 'L04'), '-ox')
        run_part(ps, 'L04', lambda: fuel_parts(ps), '-fuel')
    return ps.result()
