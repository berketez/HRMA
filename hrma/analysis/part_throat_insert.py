"""Boğaz eki ve arkasındaki yalıtkan kovan: S10 + S10b (katı), H11 + H11b
(hibrit).

V308 PARÇA-ISIL (F-CAD-4). Çözücü bugün hibrit ekin kalınlığını yalnız beklenen
gerilemeye eşitler (``nozzle_construction.insert``: 1,58 mm ek, 1,58 mm
gerileme), yani yanma sonunda ek kalmaz; ısıl gerilme ve ek ile gövde arasındaki
yalıtım için kendi metni "NOT modelled" der. Bu modül üçünü de hesaplar.

YÖNTEM
------
1. Gerileme: çözücünün YAYIMLADIĞI hız x yanma süresi x 1,5 (SP-8115 s. 52,
   bandın üst ucu). Hız burada yeniden modellenmez.
2. Kalan et ≥ 0,2 x boğaz çapı (SP-8124 §3.1.2.1.1, s. 65: kalınlık / iç çap
   0,2-0,3; boy / kalınlık ≤ 6).
3. Çekme emniyeti ≥ 1,25 (SP-8115 s. 65, 1,15-1,25 bandının üst ucu). İki an
   denetlenir:
   - ısınma: dış yüz soğukken çekme = E·α/(1−ν)·(T_ort − T_dış) (Timoshenko &
     Goodier, dönel ısıl gerilme) + Lamé basınç bileşeni;
   - yanma sonu: erozyonla incelmiş halkada iç yüz Lamé çekmesi.
   Gövde desteği sayılmaz (SP-8115 s. 63). Kalınlık 0,20-0,30 x D_t aralığında
   taranır; ölçütü sağlayan en ince, yoksa emniyeti en yüksek olan seçilir ve
   hüküm ``FAIL`` yazılır (sayı gizlenmez).
4. Yalıtkan kovan: gövde yüzünün artışı ≤ %1 (``part_insulation`` kuralı);
   çok katmanlı çözücüyle ikinci yoldan denetlenir.
5. Yerleşim: dış yüz öne doğru genişleyen koni (SP-8115 s. 43, SP-8124 s. 65);
   önde eksenel genleşme boşluğu, çevrede yapıştırma boşluğu (SP-8115
   §3.2.2.2: 5-30 mil); boy > 2 x kalınlık ise halkalara bölünür (SP-8115
   s. 41: 2:1'e kadar kesit).

Malzeme: iletkenlik ve özgül ısı SP-8115 Tablo II (s. 46; oda ve 4000 °F
sütunları, arası doğrusal). Dayanım, E, α, ν merkezî ``materials_db``den.
Tablo dipnotu: "typical properties, not design properties".
"""

import copy
import math

import numpy as np

from hrma.analysis.part_insulation import (
    BARTZ_AREA_EXPONENT, BTU_FT_HR_FT2_F_W_MK, BTU_LBM_F_J_KGK,
    INSERT_AREA_RATIO, RECESSION_DESIGN_MARGIN, clean_profile,
    conduction_allowance_mm,
    context_parts, contour_radius, contour_slice, contour_station, dim,
    EROSION_RATE_FIELDS, first_field, frame, gas_tags, housing_pocket,
    layered_cylinder_transient, liner_diffusivity, liner_material_record,
    _liner_conductivity, local_station, lookup, make_not_modelled, make_part,
    NOZZLE_MATERIAL_FIELDS, normal_offset, nozzle_contour, positive, result,
    select_liner, substitution_note, thermal_environment, _missing_env, _text)
from hrma.data.seal_tables import INCH_MM

#: Dış yüz konisinin yarım açısı [derece] (YERLEŞİM kuralı INSERT_RAMP_RULE).
INSERT_RAMP_DEG = 5.0
#: Erozyondan SONRA kalan et / başlangıç boğaz çapı (SP-8124 s. 65).
RESIDUAL_TO_THROAT_BAND = (0.20, 0.30)
#: Boy / kalınlık üst sınırı (SP-8124 s. 65).
LENGTH_TO_THICKNESS_MAX = 6.0
#: Halka kesiti boy / kalınlık üst sınırı (SP-8115 s. 41).
RING_ASPECT_MAX = 2.0
#: Çekme emniyeti (SP-8115 s. 65).
REQUIRED_SAFETY_FACTOR = 1.25
#: Ölçüt hiçbir kalınlıkta tutmuyorsa eşdeğer sayılan emniyet farkı (HRMA
#: seçimi; yalnız daha ince eti seçtirir, hükmü değiştirmez).
SAFETY_TIE_FRACTION = 0.02
#: Isıl bileşenler arası yapıştırma boşluğu [inç] (SP-8115 §3.2.2.2, s. 95).
BOND_GAP_BAND_IN = (0.005, 0.030)
#: Çok kristalli grafit ek için boğaz çapı sınırı [inç] (SP-8115 s. 93:
#: üstü "developmental").
GRAPHITE_THROAT_MAX_IN = 8.0

#: NASA SP-8115 Tablo II sıcaklık sütunları [K]: oda (70 °F) ve 4000 °F.
TABLE_II_T_K = (294.26, 2477.59)
#: Tablo II [Btu·ft/(h·ft²·°F), Btu/(lbm·°F), g/cm³]. ``k_with`` / ``k_across``
#: tane yönü; ekin hangi yönde işlendiği bilinmediği için gerilmede düşük,
#: arka yüz sıcaklığında yüksek iletkenlik kullanılır (ikisi de muhafazakâr).
#: 4000 °F değeri basılmamışsa oda değeri tutulur.
INSERT_PROPERTIES = {
    'graphite': {'k_with': (70.0, 16.0), 'k_across': (40.0, 15.0),
                 'cp': (0.25, 0.60), 'rho': 1.75},
    'carbon_carbon': {'k_with': (18.0, 18.0), 'k_across': (8.0, 8.0),
                      'cp': (0.31, 0.54), 'rho': 1.45},
    'tungsten': {'k_with': (96.0, 60.0), 'k_across': (96.0, 60.0),
                 'cp': (0.033, 0.047), 'rho': 19.0},
}
#: Ek ve kovan kimlikleri.
PART_IDS = {'solid': ('S10', 'S10b', 'S09'), 'hybrid': ('H11', 'H11b', 'H10')}

INSERT_BASIS = (
    'throat insert wall = published throat recession x 1.5 + residual wall; '
    'residual wall >= 0.2 x throat diameter (NASA SP-8124 (1977) sec. '
    '3.1.2.1.1, p. 65) and tensile safety factor >= 1.25 (NASA SP-8115 '
    '(1975) p. 65) against Lame pressure stress plus the transient thermal '
    'stress E*alpha/(1-nu)*(T_mean - T_outer) (Timoshenko & Goodier); '
    'recession margin 0.5: NASA SP-8115 p. 52')
SLEEVE_BASIS = (
    'insulating sleeve behind the throat insert: housing face rises by at '
    'most 1 % of the gas-to-initial temperature difference by the end of the '
    'burn (same rule as the chamber liner, hybrid_rocket_engine'
    '.LINER_CONDUCTION_FOURIER); NASA SP-8115 p. 43 requires the insulation')
GAP_BASIS = ('free thermal growth alpha x length x temperature rise of the '
             'insert; NASA SP-8115 pp. 43, 93 require the gap')


def table_property(material, name):
    """Tablo II özelliği: ``f(T_K) -> SI`` (iki nokta arası doğrusal)."""
    cold, hot = INSERT_PROPERTIES[material][name]
    scale = BTU_LBM_F_J_KGK if name == 'cp' else BTU_FT_HR_FT2_F_W_MK

    def value(T):
        return np.interp(T, TABLE_II_T_K, (cold * scale, hot * scale))
    return value


def insert_layer(material, thickness_m, conductivity):
    """Çözücü katmanı; ``conductivity``: 'k_with' ya da 'k_across'."""
    return {'thickness_m': thickness_m,
            'rho': INSERT_PROPERTIES[material]['rho'] * 1000.0,
            'k': table_property(material, conductivity),
            'cp': table_property(material, 'cp')}


def lame_hoop(p, a, b):
    """İç basınçlı kalın halka: ``(iç yüz, dış yüz)`` çevresel gerilmesi."""
    d = b * b - a * a
    return p * (b * b + a * a) / d, 2.0 * p * a * a / d


def tensile_check(material, a_mm, b_mm, recession_mm, h_gas, env, T_recovery,
                  pressure_pa, sleeve):
    """Bir istasyonda iki çekme denetimi. Döner sözlük (MPa, SF)."""
    from hrma.data.materials_db import get_material
    mat = get_material(material)
    a, b = a_mm / 1e3, b_mm / 1e3
    run = layered_cylinder_transient(
        [insert_layer(material, b - a, 'k_across'), sleeve], a, h_gas,
        T_recovery, env['burn_time_s'], env['T_initial_K'], cells=40,
        steps=300)
    delta = run['history']['layer_mean_K'][:, 0] \
        - run['history']['layer_outer_K'][:, 0]
    i = int(np.argmax(delta))
    stiffness = mat['elastic_modulus'] * mat['thermal_expansion'] \
        / (1.0 - mat['poisson_ratio'])
    thermal = stiffness * max(float(delta[i]), 0.0)
    _bore, outer = lame_hoop(pressure_pa, a, b)
    eroded = min(a + recession_mm / 1e3, b - 1e-9)
    bore_end, _outer_end = lame_hoop(pressure_pa, eroded, b)
    # Gevrek malzemede çekme dayanımı; refrakter metalde sıcaklıkla düşer.
    curve = sorted(mat['derating_curve'].items())
    T_c = float(run['history']['layer_mean_K'][-1, 0]) - 273.15
    factor = float(np.interp(T_c, [c[0] for c in curve],
                             [c[1] for c in curve]))
    strength = mat['yield_strength']
    sf_heating = strength / (thermal + outer)
    sf_end = strength * factor / bore_end
    return {'inner_radius_mm': a_mm, 'outer_radius_mm': b_mm,
            'thermal_tension_MPa': thermal / 1e6,
            'pressure_tension_outer_MPa': outer / 1e6,
            'pressure_tension_bore_eroded_MPa': bore_end / 1e6,
            'time_of_peak_s': float(run['history']['t_s'][i + 1]),
            'strength_MPa': strength / 1e6,
            'strength_retention_end': factor,
            'safety_factor_heating': sf_heating,
            'safety_factor_end_of_burn': sf_end,
            'safety_factor': min(sf_heating, sf_end),
            'mean_temperature_end_K': T_c + 273.15,
            'wall_temperature_end_K': run['T_wall_final_K']}


def _envelope(contour, x_front, x_aft, wall_mm):
    """Konik dış yüz: her noktada normal et ≥ ``wall_mm``.
    Döner ``(R_ön, R_arka)``."""
    slope = math.tan(math.radians(INSERT_RAMP_DEG))
    need = normal_offset(contour_slice(contour, x_front, x_aft), wall_mm)
    aft = max(r - (x_aft - x) * slope for x, r in need)
    return aft + (x_aft - x_front) * slope, aft


def gas_coefficient(motor_data, env):
    """Boğazda ekin gördüğü ısı taşınım katsayısı: ``(h, künye)``.

    Çözücü iki değer yayımlayabilir: kamara malzemesinin soğuk cidarında ve
    lüle malzemesinin sıcak cidarında (Bartz σ düzeltmesi). İkisi de referans
    cidar sıcaklığıyla varsa h(T_cidar) aralarında doğrusal, dışında sabittir;
    yoksa boğaz istasyonu bloğunun değeri (soğuk cidar: muhafazakâr).
    """
    cold = env['throat']['h_gas']
    T_cold = positive(lookup(
        motor_data, 'heat_transfer_analysis.heat_transfer_coefficients'
                    '.gas_side_reference_wall_temperature'))
    base = 'nozzle_material_analysis.throat_thermal'
    hot = positive(lookup(motor_data, base + '.throat_h_g_W_m2K'))
    T_hot = positive(lookup(
        motor_data, base + '.gas_side_reference_wall_temperature'))
    if None in (T_cold, hot, T_hot) or T_hot <= T_cold or hot >= cold:
        return (lambda _T: cold), {
            'kind': 'constant', 'h_W_m2K': cold,
            'field': env['throat']['field'] + '.h_gas_W_m2K'}
    return (lambda T: float(np.interp(T, (T_cold, T_hot), (cold, hot)))), {
        'kind': 'linear_in_wall_temperature',
        'points': [[T_cold, cold], [T_hot, hot]],
        'field': base + '.throat_h_g_W_m2K'}


def _limit_pressure(motor_data, env):
    """En yüksek İŞLETME basıncı [Pa]. SP-8115 s. 65 emniyet katsayısı
    işletme yüküne uygulanır; 1,5 tasarım katsayısı ayrıca ÇARPILMAZ."""
    peaks = [(env['pc_bar'], env['pc_field'])]
    for field in ('safety_analysis.pressure_safety'
                  '.max_operating_pressure_bar',
                  'throat_sizing.peak_chamber_pressure_bar'):
        v = positive(lookup(motor_data, field))
        if v is not None:
            peaks.append((v, field))
    p, field = max(peaks)
    return p * 1e5, field


def pressure_factor(motor_data):
    """Oda basıncını tasarım basıncına çeviren katsayı ve kaynağı.

    Motor kendi katsayısını yayımlıyorsa o (hibrit, karar K6: 1,0; emniyet
    tek katsayıyla akmaya uygulanır). Yayımlamayan motorda (katı, sıvı)
    ``structural_analysis.STRUCTURAL_DESIGN_PRESSURE_FACTOR``."""
    from hrma.analysis.structural_analysis import \
        STRUCTURAL_DESIGN_PRESSURE_FACTOR
    k, field = first_field(motor_data, (
        'structural_analysis.design_parameters.design_pressure_factor',))
    if k is not None:
        return k, field
    return (STRUCTURAL_DESIGN_PRESSURE_FACTOR,
            'STRUCTURAL_DESIGN_PRESSURE_FACTOR')


def _design_pressure(motor_data, env):
    """Tasarım basıncı [Pa]: yayımlanan gövde basıncı, yoksa Pc x
    :func:`pressure_factor`."""
    p, field = first_field(motor_data, (
        'nozzle_geometry.nozzle_construction.housing.design_pressure_bar',))
    if p is not None:
        return p * 1e5, field
    k, field = pressure_factor(motor_data)
    return env['pc_bar'] * k * 1e5, f'chamber_pressure x {field}'


def housing_wall(motor_data, pocket_radius_mm, pressure_pa):
    """Cep yarıçapında gövde eti (deponun TEK kuralı
    ``structural_analysis.nozzle_throat_wall_sizing``). Malzeme: yayımlanan
    gövde, yoksa kasa malzemesi (hibrit çözücünün kendi seçimi)."""
    from hrma.analysis.structural_analysis import nozzle_throat_wall_sizing
    from hrma.data.materials_db import get_material_safe
    base = 'nozzle_geometry.nozzle_construction.housing'
    key = (_text(lookup(motor_data, base + '.material_key'))
           or _text(lookup(motor_data,
                           'structural_analysis.case_analysis.case_material'))
           or _text(lookup(motor_data, 'chamber_material')))
    sf, sf_field = first_field(motor_data, (
        base + '.safety_factor_target',
        'structural_analysis.case_analysis.design_safety_factor',
        # Hibrit: grafit dışı boğaz ekinde motor gövde bloğu yayımlamaz;
        # hedef kasanınkidir (tek katsayı).
        'structural_analysis.chamber_analysis.design_safety_factor_target'))
    if key is None or sf is None:
        return {'min_wall_mm': None, 'missing_inputs': [
            n for n, v in (('chamber_material', key),
                           ('safety_factor', sf)) if v is None]}
    try:
        mat, key = get_material_safe(key)
    except KeyError:
        return {'min_wall_mm': None, 'missing_inputs': ['chamber_material']}
    sizing = nozzle_throat_wall_sizing(
        pressure_pa, pocket_radius_mm / 1e3, mat['yield_strength'], sf,
        _text(motor_data.get('nozzle_type')) or 'conical')
    return {'min_wall_mm': sizing['required_throat_thickness_m'] * 1e3,
            'material_key': key, 'safety_factor_target': sf,
            'safety_factor_field': sf_field,
            'inner_radius_mm': pocket_radius_mm,
            'design_pressure_bar': pressure_pa / 1e5,
            'basis': 'structural_analysis.nozzle_throat_wall_sizing at the '
                     'pocket radius'}


def housing_shell(outer_lines, wall_mm):
    """Isıl parçaların dışını saran gövde kabuğu ``[[x, r]]`` (öneri).

    İç yüz = dış yüz çizgilerinin üst zarfı, dış yüz = normal ofset
    ``wall_mm``. Flanş, segman yuvası ve conta çevre yüzü bu kabuğa
    birleştirme kartında eklenir.
    """
    lines = sorted(outer_lines, key=lambda line: line[0][0])
    inner = []
    for line in lines:
        for x, r in line:
            if inner and x < inner[-1][0]:
                continue
            inner.append((x, r))
    outer = normal_offset(inner, wall_mm, samples=121)
    # Basamakta iç yüz dikeydir; ofset zarfı onu zaten dıştan sarar.
    return [[x, r] for x, r in clean_profile(inner + outer[::-1])]


def _size_wall(erosion_mm, throat_mm, evaluate):
    """Kalan et taraması: ``evaluate(et) -> (SF, istasyonlar)``.

    Ölçütü sağlayan en ince et; hiçbiri sağlamıyorsa en yüksek emniyetin
    ``SAFETY_TIE_FRACTION`` kadar yakınındaki en ince et (ısıl şok kalınlıkla
    düzelmez; boşuna kalınlaştırılmaz).
    """
    lo, hi = RESIDUAL_TO_THROAT_BAND
    rows = []
    for f in np.linspace(lo, hi, 6):
        wall = erosion_mm + float(f) * throat_mm
        sf, stations = evaluate(wall)
        rows.append((wall, float(f), sf, stations))
        if sf >= REQUIRED_SAFETY_FACTOR:
            return rows[-1]
    best = max(r[2] for r in rows)
    return next(r for r in rows if r[2] >= best * (1.0
                                                   - SAFETY_TIE_FRACTION))


def _refuse(ids, code, reason, missing, **kw):
    return result([], [make_not_modelled(p, code, reason,
                                         missing_inputs=missing, **kw)
                       for p in ids], {})


def size_parts(motor_data, motor_type, context=None):
    """S10 + S10b (katı) / H11 + H11b (hibrit); sıvıda parça yoktur."""
    if motor_type not in PART_IDS:
        return result([], [], {})
    md = copy.deepcopy(motor_data) if isinstance(motor_data, dict) else {}
    insert_id, sleeve_id, housing_id = PART_IDS[motor_type]
    ids = (insert_id, sleeve_id)
    env, fr = thermal_environment(md, motor_type), frame(md)
    if env['pc_bar'] is None:
        env['missing'].append('chamber_pressure')
    contour, why = ((None, None) if fr['missing']
                    else nozzle_contour(md, fr['length_mm']))
    if fr['missing'] or env['missing'] or contour is None:
        return result([], _missing_env(ids, env, fr, why), {})

    # ---- Malzeme ve gerileme ----------------------------------------------
    material, material_field = None, None
    for field in NOZZLE_MATERIAL_FIELDS:
        material = _text(lookup(md, field))
        if material:
            material_field = field
            break
    if material is None:
        return _refuse(ids, 'field_missing', 'no nozzle material is '
                       'published', ['nozzle_material'],
                       fields=NOZZLE_MATERIAL_FIELDS)
    if material not in INSERT_PROPERTIES:
        return _refuse(
            ids, 'input_required',
            f'nozzle_material = {material!r} is not a throat insert material '
            '(NASA SP-8115 sec. 2.2.2.1: graphite, carbon-carbon, refractory '
            'metal); a metal nozzle is one pressure wall without an insert',
            ['nozzle_material (one of ' + ', '.join(
                sorted(INSERT_PROPERTIES)) + ')'])
    rate, rate_field = first_field(md, EROSION_RATE_FIELDS)
    if rate is None:
        return _refuse(
            ids, 'calc_status_not_sized',
            f'the solver publishes no throat erosion rate for {material!r}; '
            'the insert wall cannot be sized without it',
            ['throat erosion rate [mm/s] (measured coefficient of the insert '
             'material)'])
    t_b, D_t = env['burn_time_s'], fr['throat_mm']
    recession = rate * t_b
    erosion = recession * RECESSION_DESIGN_MARGIN

    # ---- Eksenel yerleşim ---------------------------------------------------
    x_t, r_t = min(contour, key=lambda p: p[1])
    radius = r_t * math.sqrt(INSERT_AREA_RATIO)
    x_front = contour_station(contour, radius, 'up')
    aft_ratio = (contour_radius(contour, x_front) / r_t) ** 2
    edge = select_liner(local_station(env['throat'], env, aft_ratio), env,
                        area_ratio=aft_ratio)
    if edge['thickness_mm'] is None:
        return _refuse(ids, 'calc_status_not_sized', edge['reason'],
                       ['burn_time or chamber_pressure inside the liner '
                        'model envelope'])
    sleeve_t = conduction_allowance_mm(edge['material'], t_b)
    x_aft = min(contour_station(contour, radius, 'down'),
                contour[-1][0] - sleeve_t)
    if x_aft - x_t < 0.1 * r_t:
        return _refuse(
            ids, 'fit_failed',
            f'the divergent section is too short for the insert and its '
            f'{sleeve_t:.3g} mm insulating lip',
            ['expansion_ratio (larger) or burn_time (shorter)'])

    # ---- Kalınlık -----------------------------------------------------------
    p_limit, limit_field = _limit_pressure(md, env)
    h_throat, h_basis = gas_coefficient(md, env)
    alpha, _basis = liner_diffusivity(edge['material'])
    k_sleeve = _liner_conductivity(edge['material'])
    sleeve_layer = {'thickness_m': sleeve_t / 1e3, 'rho': 1.0,
                    'k': k_sleeve, 'cp': k_sleeve / alpha}
    T_r = env['throat']['T_recovery']
    slope = math.tan(math.radians(INSERT_RAMP_DEG))

    def evaluate(wall, key=material, loss=erosion):
        front, aft = _envelope(contour, x_front, x_aft, wall)
        out = {}
        for name, x in (('throat', x_t), ('front', x_front), ('aft', x_aft)):
            r_in = contour_radius(contour, x)
            scale = (r_in / r_t) ** (-2.0 * BARTZ_AREA_EXPONENT)
            out[name] = tensile_check(
                key, r_in, aft + (x_aft - x) * slope, loss * scale,
                lambda T, k=scale: h_throat(T) * k, env, T_r, p_limit,
                sleeve_layer)
        return min(s['safety_factor'] for s in out.values()), out
    wall, residual_ratio, sf, stations = _size_wall(erosion, D_t, evaluate)
    alternative = None
    if sf < REQUIRED_SAFETY_FACTOR and material != 'carbon_carbon':
        # Çare adıyla ve sayısıyla: aynı yerleşimde C-C ek.
        from hrma.analysis.transient_ballistics import ThroatErosionModel
        loss = (ThroatErosionModel.for_material('carbon_carbon')
                .rate_mm_s(env['pc_bar']) * t_b * RECESSION_DESIGN_MARGIN)
        alt_wall, _f, alt_sf, _s = _size_wall(
            loss, D_t, lambda w: evaluate(w, 'carbon_carbon', loss))
        from hrma.data.materials_db import temperature_limits as _limits
        alternative = {'material': 'carbon_carbon',
                       'service_limit_K': _limits('carbon_carbon')[
                           'allowable_K'],
                       'wall_temperature_K': max(
                           s['wall_temperature_end_K'] for s in _s.values()),
                       'min_normal_wall_mm': alt_wall,
                       'erosion_allowance_mm': loss,
                       'safety_factor': alt_sf,
                       'verdict': ('PASS' if alt_sf >= REQUIRED_SAFETY_FACTOR
                                   else 'FAIL')}
    R_front, R_aft = _envelope(contour, x_front, x_aft, wall)
    R_throat = R_aft + (x_aft - x_t) * slope

    # ---- Boşluklar, kovan, halkalar ----------------------------------------
    from hrma.data.materials_db import get_material, temperature_limits
    mat = get_material(material)
    hot = layered_cylinder_transient(
        [insert_layer(material, (R_throat - r_t) / 1e3, 'k_with'),
         sleeve_layer], r_t / 1e3, h_throat, T_r, t_b,
        env['T_initial_K'])
    T_mean = float(hot['history']['layer_mean_K'][-1, 0])
    growth = mat['thermal_expansion'] * (T_mean - env['T_initial_K'])
    length = x_aft - x_front
    axial_gap = growth * length
    radial_gap = max(growth * R_front, BOND_GAP_BAND_IN[0] * INCH_MM)
    t_throat = R_throat - r_t
    rings = max(1, math.ceil(length / (RING_ASPECT_MAX * t_throat) - 1e-9))
    x_lip = x_aft + sleeve_t
    cosine = math.cos(math.radians(INSERT_RAMP_DEG))

    def back(x):
        return R_aft + (x_aft - x) * slope
    sleeve_outer = [(x_front, back(x_front) + radial_gap + sleeve_t / cosine),
                    (x_aft, R_aft + radial_gap + sleeve_t / cosine),
                    (x_lip, R_aft + radial_gap + sleeve_t / cosine)]
    tags = gas_tags(contour, fr['bore_mm'], fr['length_mm'])
    from hrma.engines.hybrid_rocket_engine import LINER_BACK_FACE_RISE_FRACTION
    limit = env['T_initial_K'] + LINER_BACK_FACE_RISE_FRACTION \
        * (T_r - env['T_initial_K'])
    housing_T = hot['interface_max_K'][1]
    allowable = temperature_limits(mat)['allowable_K']
    verdict = 'PASS' if sf >= REQUIRED_SAFETY_FACTOR else 'FAIL'

    # ---- Kayıtlar -----------------------------------------------------------
    function = 'hrma.analysis.part_throat_insert.size_parts'
    dims = {
        'thickness_mm': dim(t_throat, 'solver', basis=INSERT_BASIS,
                            function=function),
        'min_normal_wall_mm': dim(wall, 'solver', basis=INSERT_BASIS),
        'erosion_allowance_mm': dim(erosion, 'solver', basis=INSERT_BASIS),
        'erosion_rate_mm_s': dim(rate, 'solver', field=rate_field),
        'throat_diameter_mm': dim(D_t, 'solver',
                                  field=fr['throat_mm_source']['field'],
                                  raw=fr['throat_mm_source']['raw'],
                                  unit=fr['throat_mm_source']['unit']),
        'front_outer_diameter_mm': dim(2.0 * R_front, 'solver',
                                       basis=INSERT_BASIS),
        'aft_outer_diameter_mm': dim(2.0 * R_aft, 'solver',
                                     basis=INSERT_BASIS),
        'length_mm': dim(length, 'assumed', rule='INSERT_AREA_RATIO_RULE'),
        'ramp_half_angle_deg': dim(INSERT_RAMP_DEG, 'assumed',
                                   rule='INSERT_RAMP_RULE'),
        'axial_expansion_gap_mm': dim(axial_gap, 'solver', basis=GAP_BASIS),
        'radial_gap_mm': dim(radial_gap, 'solver', basis=GAP_BASIS),
        'number_of_rings': dim(rings, 'solver', basis=(
            'rings no longer than 2 x wall (NASA SP-8115 p. 41)'))}
    declared = [
        f'tensile safety factor {sf:.2f} (required '
        f'{REQUIRED_SAFETY_FACTOR:g}): {verdict}',
        'typical insert properties (NASA SP-8115 Table II footnote), not '
        'design allowables; a firing test must confirm the insert',
        f'fill the {axial_gap:.3g} mm forward gap with a material that '
        'pyrolyses below 600 F (NASA SP-8115 p. 93)']
    if verdict == 'FAIL':
        declared.append(
            'the tensile criterion is not met: change the insert material '
            '(see checks.alternative), or prove a segmented insert by test '
            '(NASA SP-8115 pp. 41-43)')
    if hot['T_wall_final_K'] > allowable:
        declared.append(
            f"the insert surface reaches {hot['T_wall_final_K']:.0f} K, above "
            f'the {allowable:g} K allowable of the materials_db record')
    if material == 'graphite' and D_t > GRAPHITE_THROAT_MAX_IN * INCH_MM:
        declared.append('throat above 8 in.: bulk graphite inserts are '
                        'developmental at this size (NASA SP-8115 p. 93)')
    material_record = {'key': material, 'field': material_field}
    parts = []
    cuts = [x_front + length * i / rings for i in range(rings + 1)]
    for i in range(rings):
        xa, xb = cuts[i], cuts[i + 1]
        profile = contour_slice(contour, xa, xb) + [(xb, back(xb)),
                                                    (xa, back(xa))]
        parts.append(make_part(
            insert_id if rings == 1 else f'{insert_id}-{i + 1}', profile,
            copy.deepcopy(dims), declared=declared, material=material_record,
            tags=tags, name=(None if rings == 1 else
                             f'throat_insert_ring_{i + 1}_of_{rings}')))
    sleeve_profile = (
        [(x_front, R_front + radial_gap), (x_aft, R_aft + radial_gap),
         (x_aft, contour_radius(contour, x_aft))]
        + contour_slice(contour, x_aft, x_lip)[1:] + sleeve_outer[::-1])
    parts.append(make_part(
        sleeve_id, sleeve_profile, {
            'thickness_mm': dim(sleeve_t, 'solver', basis=SLEEVE_BASIS,
                                function=function),
            'lip_length_mm': dim(sleeve_t, 'solver', basis=SLEEVE_BASIS)},
        declared=['the aft lip carries the insert and separates its hot aft '
                  'face from the housing'] + substitution_note(edge),
        material=liner_material_record(
            edge, (env['throat']['field'] or '') + '.material'), tags=tags))

    p_design, p_field = _design_pressure(md, env)
    eject = p_limit * math.pi * (contour_radius(contour, x_front) ** 2
                                  - r_t ** 2) * 1e-6
    bearing_area = math.pi * (R_aft ** 2
                              - contour_radius(contour, x_aft) ** 2)
    pocket = housing_pocket([sleeve_outer], contour)
    pocket_radius = max(r for _x, r in sleeve_outer)
    checks = {insert_id: {
        'verdict': verdict, 'safety_factor': sf,
        'required_safety_factor': REQUIRED_SAFETY_FACTOR,
        'stations': stations, 'limit_pressure_bar': p_limit / 1e5,
        'limit_pressure_field': limit_field, 'gas_coefficient': h_basis,
        'recession_mm': recession, 'erosion_allowance_mm': erosion,
        'residual_wall_to_throat': residual_ratio,
        'alternative': alternative,
        'wall_to_throat': t_throat / D_t,
        'length_to_thickness': length / t_throat,
        'length_to_thickness_ok': length / t_throat
        <= LENGTH_TO_THICKNESS_MAX,
        'insert_wall_temperature_K': hot['T_wall_final_K'],
        'insert_allowable_K': allowable,
        'insert_temperature_ok': hot['T_wall_final_K'] <= allowable,
        'published_insert_thickness_mm': positive(lookup(
            md, 'nozzle_geometry.nozzle_construction.insert.thickness_mm')),
        'ejection_load_N': eject,
        'lip_bearing_stress_MPa': eject / bearing_area},
        sleeve_id: {'housing_face_K': housing_T, 'limit_K': limit,
                    'ok': bool(housing_T <= limit + 1e-6)},
        'housing_pocket': {
            'parent': housing_id, 'profile_rz_mm': pocket,
            'wall': dict(housing_wall(md, pocket_radius, p_design),
                         design_pressure_field=p_field)},
        'exit_cone': {
            'starts_at_x_mm': x_lip, 'ok': None,
            'note': 'the housing sees the gas aft of the insert lip; an exit '
                    'cone liner is not in the part catalogue. Proposed liner: '
                    'the thickness of the area-ratio-2 station (hottest)',
            'proposed_liner': None}}
    exit_outer = None
    if contour[-1][0] - x_lip > 1e-6:
        exit_inner = contour_slice(contour, x_lip, contour[-1][0])
        exit_outer = normal_offset(exit_inner, edge['thickness_mm'])
        checks['exit_cone']['proposed_liner'] = {
            'material': edge['material'],
            'thickness_mm': edge['thickness_mm'],
            'profile_rz_mm': [[x, r] for x, r in clean_profile(
                exit_inner + exit_outer[::-1])]}
    # Komşu yalıtımla temas (bağlam verildiyse): giriş astarı ek ön yüzünden
    # genleşme boşluğu kadar geride bitmeli.
    liner_id = {'solid': 'S08b', 'hybrid': 'H09c'}[motor_type]
    liner = context_parts(md, motor_type, context if context is not None
                          else {}).get(liner_id)
    if liner is not None:
        gap = x_front - liner['bbox_mm']['x_mm'][1]
        checks[insert_id]['forward_gap_to_liner_mm'] = gap
        checks[insert_id]['forward_gap_ok'] = gap >= axial_gap - 1e-6
        wall_mm = checks['housing_pocket']['wall']['min_wall_mm']
        if wall_mm is not None and exit_outer is not None:
            entry_outer = normal_offset(
                contour_slice(contour, fr['length_mm'],
                              liner['bbox_mm']['x_mm'][1]),
                liner['dims']['thickness_mm']['value'])
            # Astarın arka ucu kovanın ön yarıçapına kadar dolgudur
            # (``part_insulation``): cep kovandan önce daralmaz.
            entry_outer = [(x, max(r, pocket_radius))
                           for x, r in entry_outer]
            checks['housing_shell'] = {
                'parent': housing_id, 'wall_mm': wall_mm,
                'profile_rz_mm': housing_shell(
                    [entry_outer, sleeve_outer, exit_outer], wall_mm)}
    return result(parts, [], checks)
