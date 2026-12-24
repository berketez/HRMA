"""O-ring contaları ve olukları: S13 (katı), H13 (hibrit), L15'in contaları.

V308 PARÇA-ISIL (F-CAD-6). Tablolar ``hrma.data.seal_tables``te; burada yalnız
seçim, yerleşim ve denetim vardır.

BAĞLANTILAR
-----------
* Katı: ön kapağın ve lüle gövdesinin çevre yüzünde RADYAL (çapsal
  sıkıştırmalı) oluk; parça kasa borusunun uzantısına girer. SP-8115 s. 69:
  çapsal sıkıştırmada eksenel açılma contayı açmaz. Kamara hacmi [0, L]
  değişmez: ön oluk x < 0'da, arka oluk giriş astarının cebini geçtiği yerde
  (x > L). Kasa borusu iki uçta oraya kadar uzamalıdır (``parent_requirement``).
* Hibrit ve sıvı: flanş YÜZÜNDE oluk, delik ile cıvata dairesi arasında
  (CAD v2 B1 §3.3).
* Sıvıda oksitleyici kubbesi: kriyojenik ise metal O-ring (SP-125 s. 366 ve
  Tablo 9-6). Kubbe kaydı (L02) bağlamda yoksa yeri belirsizdir ve eksik
  parça adıyla yazılır.

SEÇİM: "O-ring kesiti, yerin izin verdiği kadar büyük seçilir" (SP-125 s. 289).

DENETİMLER: sıkıştırma SP-8119 Tablo V bandında; en kötü toleransta oluk
doluluğu < %100 (elastomer sıkışmaz); basınç ⟷ sertlik ⟷ boşluk (SP-125 Tablo
7-5); radyal olukta 1500 psi üstünde iki yedek halka (SP-8119 Tablo V); oluk
omzunun kesme ve eğilmesi; sıcaklık ve akışkan uyumu.

ÇİZİM: halka TAKILI hâliyle çizilir: yüksekliği oluk derinliği, iki yanı yarım
daire olan kesit; alanı serbest dairenin alanıdır (hacim korunur). Oluk ana
parçadan çıkarılacak dikdörtgendir (``cuts``).
"""

import copy
import math

from hrma.analysis.part_insulation import (
    context_parts, dim, first_field, frame, lookup, make_not_modelled,
    make_part, positive, result, thermal_environment, _text)
from hrma.data.seal_tables import (
    BACKUP_RING_COUNT, ELASTOMERS_BY_FLUID, ELASTOMER_FLANGE_MAX_PSI,
    ELASTOMER_SERVICE_F, FACE_GLAND_FINISH_RMS, FACE_GLAND_SP125_IN,
    FLUID_ALIASES, HARDNESS_BY_PRESSURE_PSI, INCH_MM, METAL_ORING_FINISH_RMS,
    METAL_ORING_MAX_PSI, METAL_ORING_SERVICE_F, METAL_ORING_SP125_IN,
    ORING_SECTIONS_IN, PARKER_BACKUP_DEPTH_FACTOR,
    RADIAL_BACKUP_VERIFIED_MAX_PSI, RADIAL_GLAND_PARKER_IN,
    RADIAL_GLAND_SP125_IN, RADIAL_NO_BACKUP_MAX_PSI, SQUEEZE_BAND_SP8119_PCT,
    fahrenheit_to_kelvin)

PART_IDS = {'solid': 'S13', 'hybrid': 'H13', 'liquid': 'L15'}
#: Yüz oluğunun iki yanında bırakılan metal / oluk genişliği (YERLEŞİM kuralı
#: SEAL_LAND_RULE; B1 §3.3 "kenar payları ≥ oluk genişliği").
LAND_TO_GROOVE_WIDTH = 1.0
#: Radyal contanın çevre yüzü boyu / kapak kalınlığı (YERLEŞİM kuralı
#: SEAL_SPIGOT_RULE: ön conta kapağın kendi çevresindedir).
SPIGOT_LENGTH_FRACTION = 1.0
#: Halka kesitinin yarım dairelerindeki kenar sayısı (çizim ayrıntısı).
ARC_SEGMENTS = 12
#: Kriyojenik sayılan akışkan sıcaklığı: elastomer bandının altı.
ELASTOMER_MIN_K = fahrenheit_to_kelvin(ELASTOMER_SERVICE_F[0])
ELASTOMER_MAX_K = fahrenheit_to_kelvin(ELASTOMER_SERVICE_F[1])
#: Tabloda (SP-8119 VI) olmayan akışkanda seçilen bileşik: çalışma sıcaklığı
#: bandı en geniş genel amaçlı aile. Uyum hükmü VERİLMEZ, kullanıcıya sorulur.
DEFAULT_COMPOUND = 'fluorocarbon'


def _psi(pressure_pa):
    from hrma.analysis.valve_feedline import PSI_PA
    return pressure_pa / PSI_PA


def hardness_for(pressure_psi):
    """Shore A sertliği (SP-125 Tablo 7-5)."""
    for limit, shore in HARDNESS_BY_PRESSURE_PSI:
        if limit is None or pressure_psi <= limit:
            return shore


def ring_width_mm(section_mm, height_mm):
    """Takılı halkanın genişliği: yarım daire uçlu kesit, alan korunur."""
    return height_mm + math.pi * (section_mm ** 2 - height_mm ** 2) \
        / (4.0 * height_mm)


def installed_section(center_u, v_low, height, width):
    """Takılı kesit ``[(u, v)]``: v yönünde ``height`` yüksek, u yönünde
    ``width`` geniş, u uçları yarım daire."""
    radius, half = height / 2.0, (width - height) / 2.0
    points = []
    for sign, start in ((1.0, -math.pi / 2.0), (-1.0, math.pi / 2.0)):
        for i in range(ARC_SEGMENTS + 1):
            a = start + math.pi * i / ARC_SEGMENTS
            points.append((center_u + sign * half + radius * math.cos(a),
                           v_low + radius + radius * math.sin(a)))
    return points


def fill_range(section_in, tolerance_in, depth_range, width_range):
    """Oluk doluluğu ``(anma, en kötü)``: halka alanı / oluk alanı."""
    area = math.pi / 4.0
    depth = sum(depth_range) / 2.0
    width = sum(width_range) / 2.0
    return (area * section_in ** 2 / (depth * width),
            area * (section_in + tolerance_in) ** 2
            / (min(depth_range) * min(width_range)))


def land_thickness_mm(pressure_pa, depth_mm, allowable_pa):
    """Basınçlı halkanın dayandığı oluk omzu: ankastre halka levha şeridi.
    Eğilme s = h·sqrt(3p/σ), kesme s = p·h/(0,577σ) (von Mises)."""
    bending = depth_mm * math.sqrt(3.0 * pressure_pa / allowable_pa)
    shear = pressure_pa * depth_mm / (0.577 * allowable_pa)
    return max(bending, shear)


def radial_gland(section_in, pressure_pa, allowable_pa):
    """Bir kesit için radyal oluk [mm].

    Derinlik Parker 4-1 aralığı ile SP-8119 Tablo V bandının ORTAK aralığının
    ortasıdır; 1500 psi üstünde iki yedek halka ve onların bandı.
    """
    psi = _psi(pressure_pa)
    backups = 0 if psi <= RADIAL_NO_BACKUP_MAX_PSI else BACKUP_RING_COUNT
    row = RADIAL_GLAND_PARKER_IN[section_in]
    tol = ORING_SECTIONS_IN[section_in]['tol']
    band = SQUEEZE_BAND_SP8119_PCT[section_in][
        'radial_backup' if backups else 'radial']
    low = max(row['gland'][0], section_in * (1.0 - band[1] / 100.0))
    high = min(row['gland'][1] * (PARKER_BACKUP_DEPTH_FACTOR if backups
                                  else 1.0),
               section_in * (1.0 - band[0] / 100.0))
    gland = (low + high) / 2.0
    width = sum(row['width'][backups]) / 2.0
    clearance = sum(row['clearance']) / 2.0
    squeeze = 100.0 * (1.0 - gland / section_in)
    # Doluluk O-ring'in kendi payına düşen genişlikte (yedek halka hariç).
    nominal, worst = fill_range(section_in, tol, (min(low, high),
                                                  max(low, high)),
                                row['width'][0])
    depth_mm = (gland - clearance / 2.0) * INCH_MM
    land = land_thickness_mm(pressure_pa, depth_mm, allowable_pa)
    return {'section_in': section_in, 'gland_depth_mm': gland * INCH_MM,
            'groove_depth_mm': depth_mm, 'groove_width_mm': width * INCH_MM,
            'radius_mm': sum(row['radius']) / 2.0 * INCH_MM,
            'diametral_clearance_mm': clearance * INCH_MM,
            'clearance_limit_mm': RADIAL_GLAND_SP125_IN[section_in]
            ['clearance_max'] * INCH_MM,
            'backup_rings': backups, 'squeeze_pct': squeeze,
            'squeeze_band_pct': list(band),
            'squeeze_ok': (high >= low - 1e-9
                           and band[0] - 1e-6 <= squeeze <= band[1] + 1e-6),
            'fill_nominal': nominal, 'fill_worst': worst,
            'fill_ok': worst < 1.0, 'land_mm': land,
            'required_length_mm': width * INCH_MM + 2.0 * land}


def face_gland(section_in):
    """Bir kesit için yüz oluğu [mm].

    Genişlik ve dip yarıçapı SP-125 Tablo 9-5. Derinlik iki kaynağın ORTAK
    aralığının ortasıdır: sıkıştırma SP-8119 Tablo V bandında VE en kötü
    toleransta SP-125'in "minimum squeeze" sütunundan az değil. (SP-125'in
    kendi anma derinliği 1/16 kesitte SP-8119 bandının üstüne, 3/16 ve 1/4
    kesitte altına düşer; bekçili.)
    """
    row = FACE_GLAND_SP125_IN[section_in]
    tol = ORING_SECTIONS_IN[section_in]['tol']
    band = SQUEEZE_BAND_SP8119_PCT[section_in]['face']
    shallow = section_in * (1.0 - band[1] / 100.0)
    deep = min(section_in * (1.0 - band[0] / 100.0),
               section_in - tol - row['min_squeeze'])
    depth = (shallow + deep) / 2.0
    depth_tol = min((deep - shallow) / 2.0, row['depth_tol'])
    nominal, worst = fill_range(
        section_in, tol, (depth - depth_tol, depth + depth_tol),
        (row['width'], row['width']))
    squeeze = 100.0 * (1.0 - depth / section_in)
    return {'section_in': section_in, 'groove_depth_mm': depth * INCH_MM,
            'groove_depth_tolerance_mm': depth_tol * INCH_MM,
            'gland_depth_mm': depth * INCH_MM,
            'groove_width_mm': row['width'] * INCH_MM,
            'radius_mm': row['radius'] * INCH_MM, 'squeeze_pct': squeeze,
            'squeeze_band_pct': list(band),
            'squeeze_ok': band[0] <= squeeze <= band[1],
            'min_squeeze_in': section_in - tol - depth - depth_tol,
            'min_squeeze_required_in': row['min_squeeze'],
            'fill_nominal': nominal, 'fill_worst': worst,
            'fill_ok': worst < 1.0, 'backup_rings': 0,
            'land_mm': LAND_TO_GROOVE_WIDTH * row['width'] * INCH_MM}


def compound_for(fluids):
    """Bileşik: bütün akışkanlarla uyumlu ilk aile (SP-8119 Tablo VI)."""
    known, unknown = [], []
    for fluid in fluids:
        key = str(fluid).strip().lower().replace(' ', '_')
        key = FLUID_ALIASES.get(key, key)
        (known if key in ELASTOMERS_BY_FLUID else unknown).append(key)
    common = None
    for key in known:
        options = ELASTOMERS_BY_FLUID[key]
        common = (list(options) if common is None
                  else [o for o in common if o in options])
    if common == []:
        return {'compound': None, 'fluids': known, 'unlisted_fluids': unknown,
                'compatible': False,
                'basis': 'NASA SP-8119 Table VI: no elastomer is recommended '
                         'for this fluid combination'}
    if common and DEFAULT_COMPOUND in common:
        choice = DEFAULT_COMPOUND
    else:
        choice = common[0] if common else DEFAULT_COMPOUND
    return {'compound': choice, 'fluids': known, 'unlisted_fluids': unknown,
            'compatible': True if known and not unknown else None,
            'basis': 'NASA SP-8119 (1976) Table VI, p. 115'
                     + ('; not listed there, compatibility NOT verified: '
                        + ', '.join(unknown) if unknown else '')}


def service_check(temperature_K, pressure_pa, kind):
    """Sıcaklık ve basınç uygunluğu (SP-125 s. 366)."""
    if kind == 'metal':
        low, high = (fahrenheit_to_kelvin(f) for f in METAL_ORING_SERVICE_F)
        p_max = METAL_ORING_MAX_PSI
    else:
        low, high, p_max = (ELASTOMER_MIN_K, ELASTOMER_MAX_K,
                            ELASTOMER_FLANGE_MAX_PSI)
    psi = _psi(pressure_pa)
    return {'temperature_K': temperature_K, 'range_K': [low, high],
            'temperature_ok': (None if temperature_K is None
                               else low <= temperature_K <= high),
            'pressure_psi': psi, 'pressure_demonstrated_psi': p_max,
            'pressure_ok': psi <= p_max,
            'source': 'NASA SP-125 (1967) p. 366'}


# ---------------------------------------------------------------------------
# Parça kayıtları
# ---------------------------------------------------------------------------
def _ring_material(compound, hardness):
    """Elastomer ``materials_db``de yok: anahtar ``None``, bileşik adıyla."""
    return {'key': None, 'compound': compound, 'hardness_shore_a': hardness,
            'field': None, 'note': 'no elastomer record in materials_db; '
                                   'compound family from NASA SP-8119 '
                                   'Table VI'}


def _gasket_tags(_mid, _normal):
    return ['GASKET_SEAT']


def _ring_dims(gland, table, inner_diameter_mm, selected_by):
    section = gland['section_in']
    tables = {'groove_width_mm': table, 'groove_radius_mm': table,
              'groove_depth_mm': ('SP8119_TABLE_V'
                                  if table == 'SP125_TABLE_9_5' else table)}
    dims = {'section_diameter_mm': dim(section * INCH_MM, 'standard',
                                       table=table, raw=section * INCH_MM,
                                       unit='mm', selected_by=selected_by)}
    for name, key in (('groove_width_mm', 'groove_width_mm'),
                      ('groove_depth_mm', 'groove_depth_mm'),
                      ('groove_radius_mm', 'radius_mm')):
        dims[name] = dim(gland[key], 'standard', table=tables[name],
                         selected_by=selected_by)
    dims['ring_inner_diameter_mm'] = dim(
        inner_diameter_mm, 'solver',
        basis='O-ring cut from cord to the groove diameter and bonded (NASA '
              'SP-125 p. 366); no AS568 dash number is claimed')
    dims['squeeze_pct'] = dim(gland['squeeze_pct'], 'standard',
                              table='SP8119_TABLE_V',
                              selected_by=selected_by)
    return dims


def _seal_declared(gland, compound, hardness, finish=None):
    rows = [f"squeeze {gland['squeeze_pct']:.1f} % (band "
            f"{gland['squeeze_band_pct'][0]:g}-"
            f"{gland['squeeze_band_pct'][1]:g} %, NASA SP-8119 Table V); "
            f"worst-case gland fill {gland['fill_worst'] * 100:.0f} %",
            f"compound {compound['compound']}, {hardness} Shore A "
            f"({compound['basis']})", 'drawn as installed: flattened section '
            'of the free-section area']
    if finish:
        rows.append(f'sealing surface finish {finish} rms or better')
    return rows


def _allowable(motor_data):
    """Conta omzunu taşıyan parçanın izin gerilmesi [Pa] ve kaynağı."""
    from hrma.data.materials_db import get_material_safe
    base = 'structural_analysis.end_cap_analysis'
    name = None
    for field in (base + '.material_key', base + '.case_material',
                  'structural_analysis.case_analysis.case_material',
                  'chamber_material'):
        name = _text(lookup(motor_data, field))
        if name:
            break
    sf, sf_field = first_field(motor_data, (
        base + '.design_safety_factor_target',
        'structural_analysis.case_analysis.design_safety_factor'))
    if name is None or sf is None:
        return None, None
    try:
        mat, _key = get_material_safe(name)
    except KeyError:
        return None, None
    return mat['yield_strength'] / sf, f'{field}; {sf_field}'


def _closure_rim(neighbours, base_ids, bore_mm, inside):
    """Delik içine giren kapak silindiri ``(x0, x1, kimlik)`` ya da None:
    yarıçapı deliğe 1 mm'den yakın en uzun eksenel kenar."""
    best = None
    for pid, part in neighbours.items():
        if pid.split('-')[0] not in base_ids:
            continue
        poly = part['geometry'].get('profile_rz_mm') or []
        for (xa, ra), (xb, rb) in zip(poly, poly[1:] + poly[:1]):
            if abs(ra - rb) > 1e-6 or not \
                    0.0 <= bore_mm / 2.0 - ra <= 1.0:
                continue
            x0, x1 = min(xa, xb), max(xa, xb)
            if inside(0.5 * (x0 + x1)) and (
                    best is None or x1 - x0 > best[1] - best[0]):
                best = (x0, x1, pid, ra)
    return best


def _own_part(motor_data, motor_type, neighbours, base):
    """Aynı ailenin komşu parçası: bağlamda yoksa kendi modülünden."""
    found = [p for pid, p in neighbours.items() if pid.split('-')[0] == base]
    if found:
        return found
    from hrma.analysis import part_ablative, part_insulation
    module = part_ablative if base == 'L09' else part_insulation
    return [p for p in module.size_parts(motor_data, motor_type,
                                         neighbours)['parts']
            if p['id'].split('-')[0] == base]


def _outer_radius_at(parts, x):
    """``x`` düzlemini kesen parçaların en büyük yarıçapı (yoksa 0)."""
    best = 0.0
    for part in parts:
        poly = part['geometry']['profile_rz_mm']
        for (xa, ra), (xb, rb) in zip(poly, poly[1:] + poly[:1]):
            if min(xa, xb) - 1e-9 <= x <= max(xa, xb) + 1e-9:
                f = 0.0 if xa == xb else (x - xa) / (xb - xa)
                best = max(best, ra + f * (rb - ra),
                           max(ra, rb) if xa == xb else 0.0)
    return best


def _radial_joint(pid, name, parent, bore_mm, rim, env, liners=()):
    """Tek radyal conta. ``rim``: oluğun açılacağı çevre yüzü ``(x0, x1)``;
    ``x1`` None ise yüz x0'dan ileri, ``liners`` cebini geçtiği yerde."""
    p, allowable = env['pressure_pa'], env['allowable_pa']
    glands = [radial_gland(s, p, allowable) for s in
              sorted(ORING_SECTIONS_IN, reverse=True)]
    usable = [g for g in glands if g['squeeze_ok'] and g['fill_ok']]
    available = (env['closure_mm'] * SPIGOT_LENGTH_FRACTION
                 if rim[1] is None else rim[1] - rim[0])
    fitting = [g for g in usable if g['required_length_mm'] <= available
               and bore_mm > 8.0 * g['gland_depth_mm']]
    if not fitting:
        smallest = min(g['required_length_mm'] for g in usable)
        return None, make_not_modelled(
            pid, 'fit_failed',
            f'the smallest radial gland needs {smallest:.3g} mm of closure '
            f'rim in a {bore_mm:.4g} mm bore; {available:.3g} mm is '
            'available', name=name,
            missing_inputs=['closure rim length (longer) or case bore '
                            '(larger)']), None
    gland = fitting[0]
    r_bore = bore_mm / 2.0
    r_bottom = r_bore - gland['gland_depth_mm']
    x0, length = rim[0], gland['required_length_mm']
    if rim[1] is None:
        # Oluk dibi ile astar cebi arasında omuz kadar metal kalsın.
        limit = r_bottom - gland['land_mm']
        reach = max((p_['bbox_mm']['x_mm'][1] for p_ in liners), default=x0)
        step = (reach - x0) / 400.0
        while x0 < reach and _outer_radius_at(liners, x0) > limit:
            x0 += step
    else:
        length = rim[1] - rim[0]
    centre = x0 + length / 2.0
    half = gland['groove_width_mm'] / 2.0
    r_spigot = r_bore - gland['diametral_clearance_mm'] / 2.0
    section_mm = gland['section_in'] * INCH_MM
    width = ring_width_mm(section_mm, gland['gland_depth_mm'])
    # İnce kasa basınçla genişler; boşluk iki yanda büyür.
    growth = env['bore_growth_mm']
    clearance = gland['diametral_clearance_mm'] + 2.0 * growth
    hardness = hardness_for(_psi(p))
    profile = installed_section(centre, r_bottom, gland['gland_depth_mm'],
                                width)
    dims = _ring_dims(gland, 'PARKER_5700_CHART_4_1', 2.0 * r_bottom,
                      'part_seals.radial_gland (largest section that fits)')
    dims['rim_length_mm'] = dim(length, 'assumed', rule='SEAL_SPIGOT_RULE')
    dims['diametral_clearance_mm'] = dim(
        gland['diametral_clearance_mm'], 'standard',
        table='PARKER_5700_CHART_4_1',
        selected_by='part_seals.radial_gland')
    # Kapak anma ölçüsüyle çizildiyse (boşluk tolerans bölgesindedir) oluk
    # onun çevre yüzüne kadar açılır.
    r_acik = max(r_spigot, rim[3]) if len(rim) > 3 else r_spigot
    groove = [[centre - half, r_bottom], [centre + half, r_bottom],
              [centre + half, r_acik], [centre - half, r_acik]]
    part = make_part(
        pid, profile, dims, name=name, tags=_gasket_tags,
        declared=_seal_declared(gland, env['compound'], hardness)
        + ([f"{gland['backup_rings']} backup rings, one on each side of the "
            'O-ring (NASA SP-8119 p. 50)'] if gland['backup_rings'] else []),
        material=_ring_material(env['compound']['compound'], hardness),
        extra={'rim_x_mm': [x0, x0 + length],
               'cuts': [{'op': 'groove', 'type': 'radial', 'parent': parent,
                         'profile_rz_mm': groove}]})
    checks = dict(
        gland, joint='radial', parent=parent, seal_diameter_mm=bore_mm,
        separating_load_at_design_pressure_N=(
            p * math.pi / 4.0 * (bore_mm / 1e3) ** 2),
        hardness_shore_a=hardness, bore_growth_mm=growth,
        clearance_under_pressure_mm=clearance,
        clearance_ok=clearance <= gland['clearance_limit_mm'],
        pressure_limit_ok=_psi(p) <= RADIAL_BACKUP_VERIFIED_MAX_PSI,
        parent_requirement={
            'rim_outer_diameter_mm': 2.0 * r_spigot,
            'rim_x_mm': [x0, x0 + length],
            'case_tube_must_cover_x_mm': [x0, x0 + length]},
        compound=env['compound'],
        service=service_check(env['temperature_K'], p, 'elastomer'))
    return part, None, checks


def _face_joint(pid, name, parent, face_x, side, bore_mm, bolts, env,
                metal=False, section_name=None):
    """Tek yüz contası. ``side`` −1: oluk x < face_x tarafındaki parçada.
    ``bore_mm``: conta düzlemindeki açıklığın çapı (astar cebi dahil)."""
    p = env['pressure_pa']
    r_bore = bore_mm / 2.0
    r_limit = None
    if bolts['circle_radius_mm'] is not None:
        r_limit = bolts['circle_radius_mm'] - (bolts['hole_mm'] or 0.0) / 2.0
    if metal:
        gland = _metal_gland(bore_mm)
        if gland is None:
            return None, make_not_modelled(
                pid, 'fit_failed', f'the {bore_mm:.4g} mm joint is outside '
                'NASA SP-125 Table 9-6 (1 to 30 in.)', name=name,
                missing_inputs=['joint diameter inside 25-762 mm']), None
        candidates = [gland]
    else:
        candidates = [g for g in (face_gland(s) for s in sorted(
            ORING_SECTIONS_IN, reverse=True)) if g['fill_ok']]
        if section_name is not None:
            candidates = [g for g in candidates if ORING_SECTIONS_IN[
                g['section_in']]['nominal'] == section_name] or candidates
    chosen = None
    for gland in candidates:
        w, land = gland['groove_width_mm'], gland['land_mm']
        inner = r_bore + land
        if bore_mm > 8.0 * gland['gland_depth_mm'] and (
                r_limit is None or inner + w + land <= r_limit):
            chosen = gland
            break
    if chosen is None:
        need = min(3.0 * g['groove_width_mm'] for g in candidates)
        return None, make_not_modelled(
            pid, 'fit_failed',
            f'a face groove needs {need:.3g} mm between the bore '
            f'({r_bore:.4g} mm) and the bolt holes '
            f'({r_limit if r_limit is not None else float("nan"):.4g} mm)',
            name=name, missing_inputs=['bolt circle diameter (larger)']), None
    gland = chosen
    w, depth = gland['groove_width_mm'], gland['groove_depth_mm']
    r_in = r_bore + gland['land_mm']
    r_out = r_in + w
    section_mm = gland['section_in'] * INCH_MM
    if metal:
        width = min(section_mm, w)
        hardness = None
    else:
        width = ring_width_mm(section_mm, depth)
        hardness = hardness_for(_psi(p))
    # İç basınç halkayı oluğun DIŞ çapına bastırır: halka oraya oturur.
    low = face_x - depth if side < 0 else face_x
    profile = [(v, u) for u, v in installed_section(
        r_out - width / 2.0, low, depth, max(width, depth))]
    table = 'SP125_TABLE_9_6' if metal else 'SP125_TABLE_9_5'
    dims = _ring_dims(gland, table, 2.0 * r_out - 2.0 * section_mm,
                      'part_seals.face_gland (largest section that fits)')
    if metal:
        # Metal halkada sıkıştırma ve derinlik kendi tablosundan.
        for key in ('groove_depth_mm', 'squeeze_pct'):
            dims[key]['source']['table'] = table
        dims['tube_wall_mm'] = dim(gland['tube_wall_mm'], 'standard',
                                   table=table,
                                   selected_by='part_seals._metal_gland')
        dims['ring_inner_diameter_mm']['source']['basis'] = (
            'ring outer diameter = groove outer diameter (internal '
            'pressure); NASA SP-125 Table 9-6')
        declared = ['hollow stainless-steel O-ring, Kel-F or Teflon coated '
                    'for cryogenic service (NASA SP-125 p. 366); drawn as a '
                    'flattened solid section',
                    f'sealing surface finish {METAL_ORING_FINISH_RMS} rms']
        material = {'key': None, 'compound': 'hollow stainless steel tube',
                    'field': None, 'note': 'alloy not named by the source'}
    else:
        declared = _seal_declared(gland, env['compound'], hardness,
                                  FACE_GLAND_FINISH_RMS)
        material = _ring_material(env['compound']['compound'], hardness)
    dims['inner_land_mm'] = dim(gland['land_mm'], 'assumed',
                                rule='SEAL_LAND_RULE')
    groove = [[low, r_in], [low + depth, r_in], [low + depth, r_out],
              [low, r_out]]
    part = make_part(pid, profile, dims, name=name, tags=_gasket_tags,
                     declared=declared, material=material,
                     extra={'cuts': [{'op': 'groove', 'type': 'face',
                                      'parent': parent,
                                      'profile_rz_mm': groove}]})
    checks = dict(
        gland, joint='face', parent=parent, seal_diameter_mm=2.0 * r_out,
        separating_load_at_design_pressure_N=(
            p * math.pi * (r_out / 1e3) ** 2),
        hardness_shore_a=hardness,
        outer_land_mm=(None if r_limit is None else r_limit - r_out),
        outer_land_ok=(None if r_limit is None
                       else r_limit - r_out >= gland['land_mm'] - 1e-9),
        bolts=bolts, flange_outer_radius_min_mm=r_out + gland['land_mm'],
        compound=None if metal else env['compound'],
        service=service_check(env['temperature_K'], p,
                              'metal' if metal else 'elastomer'))
    return part, None, checks


def _metal_gland(bore_mm):
    """SP-125 Tablo 9-6: anma çapı bağlantıyı karşılayan en küçük satır."""
    for nominal, _od, tube, wall, d2, d3, depth in METAL_ORING_SP125_IN:
        width = (d3 - d2) / 2.0 * INCH_MM
        if nominal * INCH_MM >= bore_mm + 2.0 * width:
            squeeze = 100.0 * (1.0 - depth / tube)
            return {'section_in': tube, 'tube_wall_mm': wall * INCH_MM,
                    'groove_depth_mm': depth * INCH_MM,
                    'gland_depth_mm': depth * INCH_MM,
                    'groove_width_mm': width, 'radius_mm': None,
                    'squeeze_pct': squeeze, 'squeeze_band_pct': None,
                    'squeeze_ok': True, 'fill_nominal': None,
                    'fill_worst': None, 'fill_ok': True, 'backup_rings': 0,
                    'land_mm': LAND_TO_GROOVE_WIDTH * width,
                    'table_nominal_in': nominal}
    return None


def _bolts(motor_data, neighbours):
    """Cıvata dairesi ve deliği: bağlamdaki kayıt, yoksa yayımlanan alan."""
    from hrma.analysis.bolted_joint import BOLT_CLEARANCE_HOLE_DIAMETER_MM
    for pid, part in neighbours.items():
        if pid.split('-')[0] in ('H14', 'S14', 'L15', 'L12', 'H12',
                                 'S03'):
            dims = part.get('dims') or {}
            circle = positive((dims.get('bolt_circle_diameter_mm') or {})
                              .get('value'))
            if circle:
                return {'circle_radius_mm': circle / 2.0, 'hole_mm': positive(
                    (dims.get('clearance_hole_diameter_mm') or {})
                    .get('value')), 'source': pid}
    radius, field = first_field(motor_data, (
        'structural_analysis.fastener_analysis.bolt_circle_radius',))
    if radius is None:
        diameter, field = first_field(motor_data, (
            'structural_analysis.end_cap_analysis.bolt_circle_diameter',))
        radius = None if diameter is None else diameter / 2.0
    size = _text(lookup(motor_data, 'structural_analysis.fastener_analysis'
                                    '.recommended_bolt_size'))
    hole = BOLT_CLEARANCE_HOLE_DIAMETER_MM.get(size) if size else None
    return {'circle_radius_mm': radius, 'hole_mm': hole, 'bolt_size': size,
            'source': field}


def _face_inner_radius(part, x_face):
    """Parçanın ``x = x_face`` yüzündeki en küçük yarıçapı [mm]."""
    return min(r for x, r in part['geometry']['profile_rz_mm']
               if abs(x - x_face) <= 1e-6)


def _seal_temperature(motor_data, motor_type, env):
    """Contanın gördüğü sıcaklık [K] ve gerekçesi.

    Yalıtım arkasında: başlangıç + %1 kuralı (``part_insulation``).
    Rejeneratif kamarada flanş soğutucu çıkışındadır: çıkış sıcaklığı.
    """
    from hrma.engines.hybrid_rocket_engine import LINER_BACK_FACE_RISE_FRACTION
    if motor_type == 'liquid':
        T = positive(lookup(motor_data, 'cooling_system'
                                        '.coolant_exit_temperature'))
        if T is not None and _text(motor_data.get('cooling_type')) \
                != 'ablative':
            return T, 'cooling_system.coolant_exit_temperature (the head ' \
                      'flange carries the heated coolant)'
    T_r = env['chamber'].get('T_recovery')
    if T_r is None:
        return None, 'no thermal block in this body'
    T0 = env['T_initial_K']
    return T0 + LINER_BACK_FACE_RISE_FRACTION * (T_r - T0), \
        'initial temperature + 1 % of the gas-to-initial difference (back ' \
        'face of the insulation in front of the seal)'


def _fluids(motor_data, motor_type):
    """Contanın gördüğü akışkanlar."""
    if motor_type == 'liquid':
        return [f for f in (_text(motor_data.get('fuel_type')),) if f] \
            + ['combustion_gas']
    ox = (_text(motor_data.get('oxidizer_type'))
          or _text(lookup(motor_data, 'oxidizer_inlet_state.oxidizer')))
    return ([ox] if motor_type == 'hybrid' and ox else []) \
        + ['combustion_gas']


def size_parts(motor_data, motor_type, context=None):
    """S13 / H13 / L15 conta kayıtları."""
    from hrma.analysis.structural_analysis import \
        STRUCTURAL_DESIGN_PRESSURE_FACTOR
    md = copy.deepcopy(motor_data) if isinstance(motor_data, dict) else {}
    base = PART_IDS[motor_type]
    fr, thermal = frame(md), thermal_environment(md, motor_type)
    missing = [m for m in fr['missing'] if m != 'throat_diameter']
    if thermal['pc_bar'] is None:
        missing.append('chamber_pressure')
    if missing:
        return result([], [make_not_modelled(
            base, 'field_missing', 'the solver result does not carry: '
            + ', '.join(missing), missing_inputs=missing, fields=missing)],
            {})
    neighbours = context_parts(md, motor_type, context)
    p = thermal['pc_bar'] * 1e5 * STRUCTURAL_DESIGN_PRESSURE_FACTOR
    T, T_basis = _seal_temperature(md, motor_type, thermal)
    env = {'pressure_pa': p, 'temperature_K': T,
           'compound': compound_for(_fluids(md, motor_type))}
    L, bore = fr['length_mm'], fr['bore_mm']
    parts, absent, checks = [], [], {}

    def add(outcome, pid):
        part, nm, check = outcome
        if part is not None:
            parts.append(part)
            checks[pid] = check
        else:
            absent.append(nm)

    if motor_type == 'solid':
        env['allowable_pa'], allow_field = _allowable(md)
        env['closure_mm'], _f = first_field(md, (
            'structural_analysis.end_cap_analysis.flat_head_thickness',))
        env['bore_growth_mm'] = positive(lookup(
            md, 'structural_analysis.grain_structural'
                '.case_radial_expansion_mm')) or 0.0
        gaps = [n for n, v in (
            ('structural_analysis.end_cap_analysis.flat_head_thickness',
             env['closure_mm']),
            ('case material and design safety factor', env['allowable_pa']))
            if v is None]
        if gaps:
            return result([], [make_not_modelled(
                base, 'field_missing', 'the radial gland needs: '
                + ', '.join(gaps), missing_inputs=gaps, fields=gaps)], {})
        # Kapak, kasa uç halkasına (S01-fwd) giriyorsa conta o deliğe basar.
        uc = neighbours.get('S01-fwd')
        bore_fwd = bore if uc is None else max(
            bore, 2.0 * uc['bbox_mm']['r_mm'][0])
        front = _closure_rim(neighbours, ('S02',), bore_fwd,
                             lambda x: x < L / 2.0)
        aft = _closure_rim(neighbours, ('S03', 'S09'), bore,
                           lambda x: x > L / 2.0)
        if 'S14-fwd' in neighbours and 'S02' in neighbours:
            # B29: cıvatalı düz kapak kasanın alnına oturur; oluk kapağın o
            # yüzünde, cıvata çemberinin içindedir (yuva birleşimin yük
            # hesabında ayrılanınkidir). Radyal oluk segmanlı kapak içindir.
            from hrma.analysis.part_flange_joint import seal_land
            add(_face_joint(
                f'{base}-1', 'oring_forward_closure', 'S02', 0.0, -1.0, bore,
                _bolts(md, {'S14': neighbours['S14-fwd'],
                            'S02': neighbours['S02']}), env,
                section_name=seal_land(bore / 2.0)['oring_section_in']),
                f'{base}-1')
        else:
            add(_radial_joint(
                f'{base}-1', 'oring_forward_closure', front[2] if front
                else 'S02', bore_fwd, front if front
                else (-env['closure_mm'], 0.0), env), f'{base}-1')
        flansli = 'S03' in neighbours and 'S01-aft' in neighbours
        liners = [] if aft else _own_part(md, motor_type, neighbours, 'S08b')
        has_grain = any(i.split('-')[0] == 'S05' for i in neighbours)
        if flansli:
            # Arka birleşim cıvatalı yüz birleşimidir: oluk tutucunun kasa
            # flanşına oturan yüzünde, lüle gövdesinin dışındadır.
            from hrma.analysis.part_flange_joint import seal_land
            r_yuz = _face_inner_radius(neighbours['S03'], L)
            add(_face_joint(
                f'{base}-2', 'oring_nozzle', 'S03', L, 1.0, 2.0 * r_yuz,
                _bolts(md, {'S14': neighbours.get('S14') or {},
                            'S03': neighbours['S03']}), env,
                section_name=seal_land(r_yuz)['oring_section_in']),
                f'{base}-2')
        elif not aft and not liners and not has_grain:
            absent.append(make_not_modelled(
                f'{base}-2', 'input_required', 'the nozzle groove must clear '
                'the entry liner pocket, and that liner needs the grain '
                'record', name='oring_nozzle', missing_inputs=[
                    'S08b (or S05) record in context']))
        else:
            add(_radial_joint(
                f'{base}-2', 'oring_nozzle', aft[2] if aft else 'S09', bore,
                aft[:2] if aft else (L, None), env, liners), f'{base}-2')
        checks['allowable'] = {'value_MPa': env['allowable_pa'] / 1e6,
                               'fields': allow_field}
    else:
        bolts = _bolts(md, neighbours)
        closure = 'H02' if motor_type == 'hybrid' else 'L16'
        if any(i.split('-')[0] == 'L17' for i in neighbours):
            closure = 'L17'
        head, kesit = bore, None
        dome_flange = {'hybrid': 'H04-flange',
                       'liquid': 'L12-dome'}[motor_type]
        if dome_flange in neighbours:
            # Kubbeli başta oluk kubbe flanşının oturma yüzüne açılır; kubbe
            # duvarı flanşın içindedir. Kesit, birleşimin yük hesabında
            # ayrılan yuvanınkidir (ayırıcı yük o çapla hesaplandı).
            from hrma.analysis.part_flange_joint import seal_land
            closure = dome_flange
            head = max(bore, 2.0 * _face_inner_radius(
                neighbours[dome_flange], 0.0))
            kesit = seal_land(head / 2.0)['oring_section_in']
        if _text(md.get('cooling_type')) == 'ablative':
            # Astar gaz yolunun dışındadır: conta kabuk deliğinin dışında.
            head = max(head, 2.0 * _outer_radius_at(_own_part(
                md, motor_type, neighbours, 'L09'), 0.0))
        add(_face_joint(f'{base}-1', 'oring_head_flange', closure, 0.0, -1.0,
                        head, bolts, env, section_name=kesit), f'{base}-1')
        if motor_type == 'hybrid':
            aft = 'H12' if 'H12' in neighbours else 'H10'
            opening = max(bore, 2.0 * _outer_radius_at(_own_part(
                md, motor_type, neighbours, 'H09c'), L))
            kesit, civata = None, bolts
            if aft == 'H12':
                # Tutucunun yüzü lüle gövdesinin dışında başlar; oluk iki
                # parçanın ek yerine açılamaz. Yuva ve cıvata dairesi arka
                # birleşimin kendisidir.
                from hrma.analysis.part_flange_joint import seal_land
                r_yuz = _face_inner_radius(neighbours['H12'], L)
                if r_yuz > opening / 2.0:
                    opening = 2.0 * r_yuz
                    kesit = seal_land(r_yuz)['oring_section_in']
                    civata = _bolts(md, {'H12': neighbours['H12']})
            add(_face_joint(f'{base}-2', 'oring_nozzle_flange', aft, L, 1.0,
                            opening, civata, env, section_name=kesit),
                f'{base}-2')
        else:
            _dome_seal(md, neighbours, thermal, add, base)
    govde = neighbours.get({'solid': 'S09', 'hybrid': 'H10'}.get(motor_type))
    if govde is not None and 'largest_pocket_diameter_mm' in (
            govde.get('dims') or {}):
        # Ayrı metal gövde: gaz, astarın önünden gövde ile kasa flanşı arasına
        # girer. Yolu gövdenin kendi ön yüzündeki conta kapatır.
        yuz = [r for x, r in govde['geometry']['profile_rz_mm']
               if abs(x - L) <= 1e-6]
        add(_face_joint(
            f'{base}-3', 'oring_nozzle_housing', govde['id'], L, 1.0,
            2.0 * min(yuz), {'circle_radius_mm': max(yuz), 'hole_mm': None,
                             'source': govde['id']}, env), f'{base}-3')
    checks['design_pressure_bar'] = p / 1e5
    checks['temperature_basis'] = T_basis
    if env['compound']['unlisted_fluids']:
        checks['input_to_confirm'] = {
            'name': 'seal_compound', 'reason': env['compound']['basis']}
    return result(parts, absent, checks)


def dome_rim_need(motor_data, dome):
    """Kubbe contasının istediği ağız: ``{'outer_radius_mm',
    'groove_depth_mm', 'land_mm'}``; conta seçilemiyorsa ``None``.

    Birleşim boyutlanmadan ÖNCE çağrılır: kubbe flanşı kalınlaşmış ağza
    oturur (``hrma.export.dome_rim``)."""
    md = motor_data if isinstance(motor_data, dict) else {}
    thermal = thermal_environment(md, 'liquid')
    if thermal['pc_bar'] is None:
        return None
    al = []
    _dome_seal(md, {'L02': dome}, thermal,
               lambda outcome, pid: al.append(outcome), PART_IDS['liquid'])
    part, _absent, check = al[0]
    if part is None:
        return None
    return {'outer_radius_mm': check['flange_outer_radius_min_mm'],
            'groove_depth_mm': check['groove_depth_mm'],
            'land_mm': check['land_mm']}


def _dome_seal(md, neighbours, thermal, add, base):
    """Oksitleyici kubbesi ⟷ enjektör contası (L15-2).

    Elastomerde kesit, ağız yüzüne iki dudağıyla sığan en büyüğüdür (SP-125
    s. 289 "yerin izin verdiği kadar büyük"); hiçbiri sığmıyorsa en küçüğü
    seçilir ve ağız ona göre kalınlaşır. Metal halkanın kesiti çapa göre
    tablodandır, seçilemez."""
    pid = f'{base}-2'
    dome = next((p for i, p in neighbours.items()
                 if i.split('-')[0] == 'L02'), None)
    ox = _text(md.get('oxidizer_type'))
    drop, _f = first_field(md, (
        'injector_design.injection_pressure_drop_ox_bar',))
    gaps = [n for n, v in (('L02 oxidizer_manifold_dome record in context',
                            dome), ('oxidizer_type', ox),
                           ('injector_design.injection_pressure_drop_ox_bar',
                            drop)) if v is None]
    if gaps:
        add((None, make_not_modelled(
            pid, 'input_required', 'the dome joint has no published '
            'diameter yet; needed: ' + ', '.join(gaps),
            name='oring_oxidizer_dome', missing_inputs=gaps), None), pid)
        return
    key = FLUID_ALIASES.get(ox.lower(), ox.lower())
    metal = ELASTOMERS_BY_FLUID.get(key) == ()
    box = dome['bbox_mm']
    from hrma.analysis.structural_analysis import \
        STRUCTURAL_DESIGN_PRESSURE_FACTOR
    env = {'pressure_pa': (thermal['pc_bar'] + drop) * 1e5
           * STRUCTURAL_DESIGN_PRESSURE_FACTOR,
           'temperature_K': positive(lookup(
               md, 'injector_design.oxidizer_temperature_K')),
           'compound': compound_for([ox])}
    # Kubbenin iç yarıçapı: profilin enjektöre değen yüzündeki en küçük r.
    x_face = box['x_mm'][1]
    radii = [r for x, r in dome['geometry']['profile_rz_mm']
             if abs(x - x_face) <= 1e-6 and r > 0.0]
    inner = min(radii) if radii else box['r_mm'][1]
    no_bolts = {'circle_radius_mm': None, 'hole_mm': None, 'source': None}

    def conta(sinir, kesit=None):
        return _face_joint(pid, 'oring_oxidizer_dome', dome['id'], x_face,
                           -1.0, 2.0 * inner, sinir, env, metal=metal,
                           section_name=kesit)
    if metal:
        add(conta(no_bolts), pid)
        return
    sonuc = conta(dict(no_bolts, circle_radius_mm=max(radii)
                       if radii else box['r_mm'][1]))
    if sonuc[0] is None:
        sonuc = conta(no_bolts, ORING_SECTIONS_IN[
            min(ORING_SECTIONS_IN)]['nominal'])
    if sonuc[2] is not None:
        # Sınır ağız yüzünün kendisidir, cıvata dairesi değil.
        sonuc[2].update(bolts=no_bolts, outer_land_mm=None,
                        outer_land_ok=None)
    add(sonuc, pid)
