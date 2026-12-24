"""Soğutma ceketi (L07) ve soğutucu giriş manifoldu (L08).

V308 / PARÇA-KAFA (22 Ara 2026). Tasarım: B1 §3.4. Kanıt:
``docs/scofield/raw/OH/V308/parca-kafa/``.

* **Ceket eti** sıvı çözücünün iki katmanlı cidarının dış kabuğudur
  (``structural_analysis.chamber_structure.wall_layers``, rol ``closeout``):
  yayımlanıyorsa OKUNUR, yayımlanmıyorsa aynı bağıntıyla burada bulunur
  (``sigma = p r_dış / t``; NASA SP-125 s. 109: dış kabuk yalnız soğutucu
  basıncının çevresel gerilmesini taşır).
* **Ofsetler gaz konturuna NORMAL yöndedir** (B1 §3.4): radyal ofset eğimde
  eti ``cos alfa`` kadar inceltirdi.
* **Denetimler** (çözücü yapmıyor): (a) her istasyonda koni kabuğun çevresel
  gerilmesi ``sigma = p r / (t cos alfa)``; (b) kaburgalar arası açıklıkta eğilme
  ``p w² / (2 t²)``; (c) astar ile kabuk arasındaki ısıl uzama farkının kabukta
  doğurduğu çekme (iki eksenli, astarın akmasıyla sınırlı).
* **Giriş manifoldu** lüle çıkışında torus (SP-8087 s. 19, 62: halka biçimli
  giriş manifoldu). Hız sınırı enjektör manifoldunun hız oranının kanal hızına
  uygulanmasıdır (B1 §3.4: uyarlama). **Çıkış manifoldu L03'tür:** kanallar
  yakıt halka manifolduna doğrudan boşalır (SP-8089 s. 89, SP-8087 s. 20).
"""

import copy
import math

from hrma.analysis.part_manifold import (
    ASSUMED_RULES as _MANIFOLD_RULES, CHANNEL_WINDOW_LENGTH_RATIO,
    INTERPROPELLANT_METAL_MM, ROOM_TEMPERATURE_K, START_RAM_FACTOR, Body,
    Missing, PartSet, circuit, design_ring, inlet_id, is_regenerative,
    line_count, per_body, ring_cites, ring_dims, run_part, safety_target,
    standard_thickness_mm, strength)

__all__ = ['size_parts', 'closeout', 'design_jacket', 'design_inlet_ring']

LAYERS_FIELD = 'structural_analysis.chamber_structure.wall_layers'
COOLANT_PRESSURE_FIELDS = (
    'feed_system.pressure_drops.pump_discharge_pressure_fuel',
    'thermal_protection.station_march.coolant_inlet_pressure_bar')
ASSUMED_RULES = {
    'COOLANT_MANIFOLD_POSITION_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_cooling_jacket.EXIT_OFFSET_MM',
        'text': ('assumed: the coolant inlet manifold ends at the nozzle '
                 'exit plane, where the cooled length ends'),
        'parts': ('L08',), 'replaced_by': None},
}
#: Giriş manifoldunun arka ucunun lüle çıkış düzleminden uzaklığı [mm].
EXIT_OFFSET_MM = 0.0
RULES = dict(_MANIFOLD_RULES, **ASSUMED_RULES)


def require_regenerative(body):
    tip, _y = body.text('cooling_type')
    if tip is None:
        raise Missing('cooling_type is not in this body', ['cooling_type'])
    if tip == 'dump_cooling':
        raise Missing('dump cooling: this part designer covers the '
                      'regenerative jacket (coolant returned to the '
                      'injector); the open-ended dump jacket has no part yet '
                      '(its solution, when a dumped share is entered, is '
                      'cooling_system.dump_cooling)',
                      ['cooling_system.dump_cooling_jacket_status'],
                      code='calc_status_not_sized')
    if not is_regenerative(body):
        raise Missing(f'cooling_type = {tip!r}: a cooling jacket belongs to a '
                      'regeneratively cooled chamber only', ['cooling_type'],
                      code='not_applicable')


def _layer(body, role):
    """``wall_layers`` içindeki katman sözlüğü ya da ``None``."""
    blok, _y = body.block('structural_analysis.chamber_structure')
    liste = (blok or {}).get('wall_layers')
    for k in liste if isinstance(liste, (list, tuple)) else ():
        if isinstance(k, dict) and k.get('role') == role:
            return k
    return None


def jacket_required_mm(p_pa, r_inner_mm, s_pa):
    """``p (r + t) / t = S`` -> ``t = p r / (S - p)`` [mm]."""
    if s_pa <= p_pa:
        return math.inf
    return p_pa * r_inner_mm / (s_pa - p_pa)


def closeout(body):
    """Dış kabuk: et, malzeme, sıcaklık, basınç (yayımlanan ya da hesap)."""
    require_regenerative(body)
    poz = body.ma._pozitif
    kat = _layer(body, 'closeout') or {}
    oku = {a: poz(kat.get(a)) for a in (
        'thickness_mm', 'coolant_pressure_bar', 'max_temperature_K',
        'inner_radius_mm')}
    anahtar = kat.get('material_key')
    if all(oku.values()) and isinstance(anahtar, str):
        return {'thickness_mm': oku['thickness_mm'], 'published': True,
                'pressure_Pa': oku['coolant_pressure_bar'] * 1e5,
                'temperature_K': oku['max_temperature_K'],
                'inner_radius_mm': oku['inner_radius_mm'],
                'required_mm': poz(kat.get('required_thickness_mm')),
                'material_key': anahtar,
                'material_field': LAYERS_FIELD + '[closeout].material_key'}
    # Yayımlanmamış: aynı bağıntı, çözücünün yayımladığı girdilerle.
    from hrma.data.materials_db import get_material_safe
    sf, _y = safety_target(body)
    p, py = body.num(*COOLANT_PRESSURE_FIELDS)
    T, ty = body.num('cooling_system.coolant_exit_temperature')
    D, _k = body.length_mm('exit_diameter')
    Dc, _k = body.length_mm('chamber_diameter')
    ad, ay = body.text('structural_analysis.chamber_structure.material_key',
                       'chamber_material')
    t_i, h = _hot_wall_and_channel(body)
    eksik = [a for a, v in ((COOLANT_PRESSURE_FIELDS[0], p),
                            ('cooling_system.coolant_exit_temperature', T),
                            ('chamber_diameter', Dc),
                            ('chamber_material', ad)) if v is None]
    if eksik:
        raise Missing('the closeout is not published and cannot be sized',
                      [LAYERS_FIELD] + eksik)
    try:
        kayit, anahtar = get_material_safe(ad)
    except KeyError:
        raise Missing(f'the material named in {ay} is not in the material '
                      'database', [ay], code='field_not_positive')
    r = max(Dc, D or 0.0) / 2.0 + t_i + h
    gerek = jacket_required_mm(p * 1e5, r, strength(kayit, T)[0] / sf)
    return {'thickness_mm': standard_thickness_mm(gerek)[0],
            'published': False, 'pressure_Pa': p * 1e5, 'temperature_K': T,
            'inner_radius_mm': r, 'required_mm': gerek,
            'material_key': anahtar, 'material_field': ay}


def _hot_wall_and_channel(body):
    """Astar eti ve kanal yüksekliği [mm]."""
    kat = _layer(body, 'liner') or {}
    t = body.ma._pozitif(kat.get('thickness_mm'))
    if t is None:
        t, _y = body.num('cooling_system.channel_count_fit'
                         '.hot_wall_thickness_mm')
    h, _y = body.num('cooling_system.channel_height_mm',
                     'structural_analysis.chamber_structure.channel_depth_mm')
    eksik = [a for a, v in (
        ('cooling_system.channel_count_fit.hot_wall_thickness_mm', t),
        ('cooling_system.channel_height_mm', h)) if v is None]
    if eksik:
        raise Missing('hot wall and channel height are needed to place the '
                      'jacket', eksik)
    return t, h


def gas_contour(body):
    """Gaz yüzü ``[(x, r), ...]``: kamara silindiri + lüle (tek kaynak:
    ``cad_visualization.nozzle_wall_profile``)."""
    from hrma.export.cad_visualization import nozzle_wall_profile
    from hrma.export.motor_geometry import normalise_export_geometry
    D, _k = body.length_mm('chamber_diameter')
    L, _k = body.length_mm('chamber_length')
    eksik = [a for a, v in (('chamber_diameter', D), ('chamber_length', L))
             if v is None]
    if eksik:
        raise Missing('the chamber is not anchored', eksik)
    try:
        ic = nozzle_wall_profile(normalise_export_geometry(body.md)[0],
                                 unit='mm', require_solved_length=True)[
                                     'inner']
    except (ValueError, KeyError, TypeError) as e:
        raise Missing(f'nozzle contour refused: {type(e).__name__}',
                      ['throat_diameter', 'exit_diameter',
                       'nozzle_divergent_length'], code='gate_refused')
    n = [(0.0, D / 2.0)] + [(L + float(z), float(r)) for z, r in ic]
    return [p for i, p in enumerate(n) if i == 0 or p[0] > n[i - 1][0] + 1e-9]


def normal_offset(contour, distance):
    """Konturun normal yönde ``distance`` dışındaki eğrisi, AYNI ``x``
    istasyonlarında. Uçlar düz uzatılır (yüzler ``x`` düzleminde biter).
    Eğri kendini keserse adlı ret.

    Teğet, üç noktadan geçen parabolündür (iki eğim ters aralık ağırlığıyla).
    Eski hâli iki komşuyu birleştiren kirişti: istasyon aralığı boğazda 2,2 →
    0,47 mm değiştiğinden normal orada 2,4° sapıyor ve eğrilik yarıçapı 12,7 mm
    olan boğazda 6,2 mm'lik ceket 'katlanıyor' diye reddediliyordu (sıvı
    örnek, 3,2 mm dış kabuk)."""
    n = len(contour)
    egim = [(rb - ra) / (xb - xa) for (xa, ra), (xb, rb)
            in zip(contour, contour[1:])]
    k = []
    for i, (x, r) in enumerate(contour):
        if i in (0, n - 1):
            m = egim[0 if i == 0 else -1]
        else:
            ha, hb = x - contour[i - 1][0], contour[i + 1][0] - x
            m = (egim[i - 1] * hb + egim[i] * ha) / (ha + hb)
        L = math.hypot(1.0, m)
        k.append((x - distance * m / L, r + distance / L))
    if any(b[0] <= a[0] for a, b in zip(k, k[1:])):
        raise Missing('the wall offset folds onto itself at the throat '
                      'radius', ['throat_diameter'], code='fit_failed')
    out, j = [], 0
    for x, _r in contour:
        while j < n - 2 and k[j + 1][0] < x:
            j += 1
        (xa, ra), (xb, rb) = k[j], k[j + 1]
        out.append((x, ra + (rb - ra) * (x - xa) / (xb - xa)))
    return out


@per_body
def design_jacket(body):
    """Ceket profili ve denetimleri."""
    k = closeout(body)
    t_i, h = _hot_wall_and_channel(body)
    from hrma.data.materials_db import get_material
    kayit = get_material(k['material_key'])
    sf, sfy = safety_target(body)
    gaz = gas_contour(body)
    ara, t, p = t_i + h, k['thickness_mm'], k['pressure_Pa']
    ic = normal_offset(gaz, ara)
    cizilen = plan_jacket(body)
    sy, su = strength(kayit, k['temperature_K'])

    def koni(t):
        """(a) koni kabuğun çevresel gerilmesi, istasyon istasyon."""
        dis, en = normal_offset(gaz, ara + t), (0.0, None)
        for (xa, ra), (xb, rb) in zip(dis, dis[1:]):
            cos = (xb - xa) / math.hypot(xb - xa, rb - ra)
            s = p * max(ra, rb) / (t * cos)
            if s > en[0]:
                en = (s, 0.5 * (xa + xb))
        return dis, en
    dis, en = koni(t)
    # ``closeout`` yayımlanmamış kabuğu silindir bağıntısıyla boyutlandırır;
    # lüle konisi 1/cos a kadar fazla ister. Levha yuvarlaması bunu
    # karşılamıyorsa (çok büyük motor) et, koni denetimi tutana dek artar.
    for _ in range(20):
        if k['published'] or sy / en[0] >= sf * (1.0 - 1e-9):
            break
        t = standard_thickness_mm(t * sf * en[0] / sy)[0]
        k['thickness_mm'] = t
        dis, en = koni(t)
    # (b) kaburgalar arası açıklık: iki ucu ankastre şerit.
    w, _y = body.num('cooling_system.channel_width_mm')
    # SAYI/K13: kabuk boğazda en incedir; açıklık eğilmesi o ette denetlenir.
    t_ince = (body.ma._pozitif((_layer(body, 'closeout') or {}).get(
        'throat_thickness_mm')) or t) if k['published'] else t
    egilme = p * w ** 2 / (2.0 * t_ince ** 2) if w else None
    return {'closeout': k, 'record': kayit, 'inner': ic, 'outer': dis,
            'gas': gaz, 'interface_mm': ara, 'sf_target': sf,
            'drawn': cizilen, 'seat': cizilen['outer'] if cizilen else dis,
            'sf_field': sfy, 'yield_Pa': sy, 'ultimate_Pa': su,
            'hoop_Pa': en[0], 'hoop_x_mm': en[1], 'span_Pa': egilme,
            'channel_width_mm': w,
            'thermal': thermal_mismatch(body, k, kayit, t_i, h)}


def plan_jacket(body):
    """Planın kanallı astarla ortak kenardan çizdiği ceket (CV-5) ve yüz
    noktaları; bağlamda yoksa ``None`` (hesabın kendi konturu çizilir).

    İki eğri aynı kalınlığı anlatır ama aynı kenar değildir: astar B-spline,
    hesabın konturu istasyonlar arası doğrudur. İkisi birlikte çizilirse
    kiriş farkı kadar iç içe geçerler; bu yüzden astarın kendi kenarı
    kullanılır."""
    rec, astar = body.context.get('L07'), body.context.get('L05')
    if rec is None or (astar or {}).get('geometry', {}).get('kind') \
            != 'channel_array':
        return None
    from hrma.export.assembly_model import _spline_points
    ic, dis = [], []
    for s, tags in zip(rec['geometry']['segments'],
                       rec['geometry']['edge_tags']):
        p = [tuple(map(float, q)) for q in s['points']]
        if p[0][0] == p[-1][0]:
            continue                                    # uç yüzü
        if s['type'] == 'bspline_interp':
            p = _spline_points(dict(s, points=p))
        (ic if 'MATING_L05' in tags else dis).extend(p)

    def artan(n):
        n = sorted(n)
        return [q for i, q in enumerate(n)
                if i == 0 or q[0] > n[i - 1][0] + 1e-9]
    return {'record': rec, 'inner': artan(ic), 'outer': artan(dis)}


def thermal_mismatch(body, k, kayit, t_liner, h):
    """Astar–kabuk ısıl uzama farkı: kabuktaki iki eksenli çekme [Pa].

    ``eps = a_l (T_l - T_0) - a_k (T_k - T_0)``; iki katman aynı boyda kalmaya
    zorlanır, kuvvet ``F = eps K_l K_k / (K_l + K_k)``, ``K = E t / (1 - nu)``.
    Astar akmayı aşamaz: ``F <= sigma_y,l t_l``. Eksik alan -> ``None``.
    """
    kat = _layer(body, 'liner') or {}
    T_l = body.ma._pozitif(kat.get('mean_temperature_K'))
    anahtar = kat.get('material_key')
    if T_l is None or not isinstance(anahtar, str):
        return None
    from hrma.data.materials_db import get_material_safe
    try:
        ast, _a = get_material_safe(anahtar)
    except KeyError:
        return None
    n, _y = body.num('cooling_system.cooling_channels')
    w, _y = body.num('cooling_system.channel_width_mm')
    r = k['inner_radius_mm']
    dolu = max(0.0, 1.0 - (n or 0.0) * (w or 0.0) / (2.0 * math.pi * r))
    t_l = t_liner + h * dolu
    eps = ast['thermal_expansion'] * (T_l - ROOM_TEMPERATURE_K) \
        - kayit['thermal_expansion'] * (k['temperature_K']
                                        - ROOM_TEMPERATURE_K)
    K_l = ast['elastic_modulus'] * t_l / (1.0 - ast['poisson_ratio'])
    K_k = kayit['elastic_modulus'] * k['thickness_mm'] \
        / (1.0 - kayit['poisson_ratio'])
    F = eps * K_l * K_k / (K_l + K_k)
    sinir = strength(ast, T_l)[0] * t_l
    akti = abs(F) > sinir
    F = math.copysign(min(abs(F), sinir), F)
    return {'mismatch_strain': eps, 'closeout_Pa': F / k['thickness_mm'],
            'liner_Pa': -F / t_l, 'liner_yields': akti,
            'liner_effective_mm': t_l}


@per_body
def design_inlet_ring(body):
    """L08: lüle çıkışındaki soğutucu giriş torusu."""
    from hrma.analysis.part_inlets import fuel_port
    from hrma.engines.injector_design import MANIFOLD_V_RATIO_TARGET
    j = design_jacket(body)
    k = j['closeout']
    mdot, _y = body.num('cooling_system.coolant_flow_rate')
    v_k, _y = body.num('cooling_system.coolant_velocity')
    T, _y = body.num('cooling_system.coolant_inlet_temperature')
    h_k, _y = body.num('cooling_system.channel_height_mm')
    eksik = [a for a, v in (
        ('cooling_system.coolant_flow_rate', mdot),
        ('cooling_system.coolant_velocity', v_k),
        ('cooling_system.coolant_inlet_temperature', T),
        ('cooling_system.channel_height_mm', h_k)) if v is None]
    if eksik:
        raise Missing('the coolant side does not publish everything the '
                      'inlet manifold needs', eksik)
    besleme, _y = body.num('feed_system.tank_pressure_bar')
    n = line_count(body, 'fuel')
    h = design_ring(
        seat=j['seat'], x_from=None, x_to=j['seat'][-1][0] - EXIT_OFFSET_MM,
        mdot=mdot, rho=circuit(body, 'fuel')['rho'],
        v_limit=MANIFOLD_V_RATIO_TARGET * v_k, branches=2 * n,
        loads={'steady_Pa': k['pressure_Pa'], 'supply_bar': besleme,
               'ram_Pa': (START_RAM_FACTOR * besleme * 1e5
                          if besleme else None)},
        record=j['record'], temperature_K=max(T, ROOM_TEMPERATURE_K),
        sf_target=j['sf_target'], port_bore_mm=fuel_port(body)['bore_mm'],
        min_opening_mm=CHANNEL_WINDOW_LENGTH_RATIO * h_k
        + INTERPROPELLANT_METAL_MM)
    h.update({'inlets': n, 'regenerative': True, 'channel_velocity_m_s': v_k,
              'material': {'key': k['material_key'],
                           'field': k['material_field'],
                           'note': 'same material as the closeout it is '
                                   'welded to'}})
    return h


def jacket_part(ps):
    j = design_jacket(ps.b)
    k, t = j['closeout'], j['closeout']['thickness_mm']
    p = j['inner'] + list(reversed(j['outer']))
    # Kenar başına bir doğru: L08'in oturduğu yüzle birebir aynı çoklu doğru.
    egri = [{'type': 'line', 'points': [q, p[(i + 1) % len(p)]],
             'tags': ('COOLANT', 'INNER_PRESSURE')
             if i < len(j['inner']) - 1 else ()} for i, q in enumerate(p)]
    if k['published']:
        et_dim = ps.field(t, LAYERS_FIELD + '[closeout].thickness_mm',
                          basis='closeout hoop under the jacket coolant '
                                'pressure at the largest radius, sized by '
                                'the liquid solver')
    else:
        et_dim = ps.calc(t, 'closeout', 'sp125_shell',
                         f"required {k['required_mm']:.4g} mm, next standard "
                         'plate', {'required_mm': k['required_mm']})
    dims = {'wall_thickness_mm': et_dim,
            'inner_offset_from_gas_mm': ps.calc(
                j['interface_mm'], 'design_jacket', 'sp125_shell',
                'hot wall plus channel height, offset normal to the gas '
                'contour'),
            'length_mm': ps.calc(
                j['outer'][-1][0], 'gas_contour', 'sp125_shell',
                'injector face to nozzle exit (the whole cooled length)')}
    sf = j['yield_Pa'] / j['hoop_Pa']
    r_max = max(r for _x, r in j['outer'])
    rec = ps.part(
        'L07', p, dims, {'key': k['material_key'],
                         'field': k['material_field']}, curve=egri,
        cites=('sp125_shell',),
        safety={'safety_factor': sf, 'target_safety_factor': j['sf_target'],
                'ok': sf >= j['sf_target'] * (1 - 1e-9)},
        interfaces=[{'kind': 'envelope', 'with': 'L05', 'outer_radius_mm':
                     j['inner'][0][1], 'note': 'the chamber tube must be '
                     'drawn as liner + channel layer; today it is drawn as '
                     'the full stack and would overlap this jacket'},
                    {'kind': 'envelope', 'with': 'L10',
                     'wall_mm': j['interface_mm'], 'note': 'same for the '
                     'nozzle housing'}],
        declared=('one closeout shell from the injector face to the nozzle '
                  'exit; the coolant channels are part of the liner',
                  'low-cycle fatigue, creep and the land bond strength are '
                  'not modelled'))
    if j['drawn']:
        for a in ('geometry', 'bbox_mm', 'volume_mm3', 'volume_basis',
                  'face_tags'):
            if a in j['drawn']['record']:
                rec[a] = copy.deepcopy(j['drawn']['record'][a])
        rec['assembly_method'] = 'formed_in_place'
        rec['formed_on'] = ['L05']
        rec['interfaces'] = []
        rec['declared'] = [
            'one closeout shell electroformed over the milled channel lands '
            'from the injector face to the nozzle exit: a one-piece shell '
            'cannot be slid over the throat',
            'low-cycle fatigue, creep and the land bond strength are not '
            'modelled']
    rec['geometry']['outer_contour_mm'] = [list(q) for q in j['seat']]
    ps.check('L07_strength', sf >= j['sf_target'] * (1 - 1e-9),
             hoop_MPa=j['hoop_Pa'] / 1e6, x_mm=j['hoop_x_mm'],
             yield_safety_factor=sf, target=j['sf_target'],
             largest_outer_radius_mm=r_max,
             basis='hoop stress of a conical shell at every contour '
                   'station')
    if j['span_Pa'] is None:
        ps.check('L07_land_span', None, reason='channel width not published')
    else:
        s = j['hoop_Pa'] + j['span_Pa']
        ps.check('L07_land_span', j['yield_Pa'] / s >= j['sf_target'],
                 bending_MPa=j['span_Pa'] / 1e6,
                 yield_safety_factor=j['yield_Pa'] / s,
                 target=j['sf_target'],
                 span_mm=j['channel_width_mm'])
    th = j['thermal']
    if th is None:
        ps.check('L07_thermal_mismatch', None,
                 reason='liner mean temperature or material not published')
    else:
        s = j['hoop_Pa'] + max(th['closeout_Pa'], 0.0)
        ps.check('L07_thermal_mismatch', j['yield_Pa'] / s >= 1.0,
                 closeout_MPa=th['closeout_Pa'] / 1e6,
                 liner_MPa=th['liner_Pa'] / 1e6,
                 liner_yields=th['liner_yields'],
                 combined_yield_safety_factor=j['yield_Pa'] / s,
                 limit=1.0, basis='secondary stress: the sum of pressure and '
                 'thermal stress must stay elastic')
    if k['published'] and k['required_mm']:
        kendi = jacket_required_mm(
            k['pressure_Pa'], k['inner_radius_mm'],
            j['yield_Pa'] / j['sf_target'])
        ps.check('L07_solver_agreement',
                 abs(kendi / k['required_mm'] - 1.0) <= 1e-6,
                 recomputed_mm=kendi, published_mm=k['required_mm'])
    return rec


def _window_centres(opening, length):
    """İki pencere, halkanın iç ağzının iki ucuna yaslı: pencere ağzın
    dışına (kaynak ayağının altına) taşmaz. Ağız tek pencereye yetiyorsa
    ortada tek pencere."""
    a, b = opening
    if b - a < 2.0 * length:
        return [0.5 * (a + b)]
    return [a + length / 2.0, b - length / 2.0]


def inlet_ring_part(ps):
    require_regenerative(ps.b)
    h = design_inlet_ring(ps.b)
    r = h['ring']
    dims = ring_dims(
        ps, h, 'L08', 'design_inlet_ring',
        f"section velocity {h['velocity_m_s']:.4g} m/s against "
        f"{h['velocity_limit_m_s']:.4g} m/s, the injector manifold velocity "
        f"ratio applied to the {h['channel_velocity_m_s']:.4g} m/s channel "
        f"velocity; {h['branches']} branches")
    dims['axial_position_mm'] = ps.rule(
        h['centre_x_mm'], 'COOLANT_MANIFOLD_POSITION_RULE', RULES)
    nk, _y = ps.b.num('cooling_system.cooling_channels')
    cw, _y = ps.b.num('cooling_system.channel_width_mm')
    ch, _y = ps.b.num('cooling_system.channel_height_mm')
    rec = ps.part(
        'L08', r['profile'], dims, h['material'],
        name='coolant_inlet_manifold', tags=r['tags'], curve=r['curve'],
        cites=ring_cites(h), safety=h['verdict'],
        features=[{'op': 'bore', 'appearance': False,
                   'for_part': inlet_id(ps.b, 'fuel', i, h['inlets']),
                   'd_mm': h['port']['od_mm'], 'axis': 'radial',
                   'x_mm': h['centre_x_mm'],
                   'angle_deg': 90.0 + 360.0 * i / h['inlets']}
                  for i in range(h['inlets'])],
        torus_ring={'R_center_mm': h['centre_r_mm'],
                    'r_flow_mm': h['r_flow_mm'],
                    'wall_mm': h['thickness_mm'], 'x_mm': h['centre_x_mm']},
        interfaces=[{'kind': 'full_penetration_weld', 'with': 'L07',
                     'x_mm': list(r['feet_mm'])},
                    {'kind': 'channel_windows', 'in_parts': ['L07'],
                     'count': int(nk) if nk else None, 'width_mm': cw,
                     'length_mm': CHANNEL_WINDOW_LENGTH_RATIO * ch,
                     'x_mm': _window_centres(r['opening_mm'],
                                             CHANNEL_WINDOW_LENGTH_RATIO
                                             * ch)}],
        declared=('coolant INLET manifold; the outlet manifold is the fuel '
                  'manifold ring L03, which the channels feed directly',
                  'weld discontinuity stress is not modelled'))
    ps.check('L08_strength', h['verdict']['ok'], **{
        x: y for x, y in h['verdict'].items() if x != 'ok'})
    ps.check('L08_velocity', h['velocity_m_s']
             <= h['velocity_limit_m_s'] * (1 + 1e-9),
             velocity_m_s=h['velocity_m_s'],
             limit_m_s=h['velocity_limit_m_s'])
    ps.check('L08_opening', h['port']['ledger']['ok'],
             inlet=h['port']['ledger'])
    ps.check('L08_uncooled_end', None, length_mm=(
        design_jacket(ps.b)['outer'][-1][0] - r['opening_mm'][1]),
        reason='nozzle length downstream of the manifold window: coolant '
               'enters ahead of it, so this end is cooled by conduction only')
    return rec


def size_parts(motor_data, motor_type, context=None):
    """L07 + L08 (yalnız sıvı motor)."""
    ps = PartSet(Body(motor_data, motor_type, context),
                 'hrma.analysis.part_cooling_jacket')
    if ps.b.motor_type == 'liquid':
        run_part(ps, 'L07', lambda: jacket_part(ps))
        run_part(ps, 'L08', lambda: inlet_ring_part(ps))
    return ps.result()
