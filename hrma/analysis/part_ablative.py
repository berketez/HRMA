"""Ablatif soğutmalı sıvı motorun ısıl astarı: L09.

V308 PARÇA-ISIL. Sıvı çözücü bu soğutma türünde yalnız gerileme payını
yayımlar (iletim payı yok: ``thermal_protection.LINER_RULE_RECESSION_ONLY``)
ve boğaz istasyonunda çoğu noktada kalınlık vermez. Burada astar dört kesimde
boyutlanır; kural ``part_insulation.liner_thickness``tir (hibrit ile aynı).

    L09-1  kamara silindiri            (kamara istasyonu)
    L09-2  yakınsak giriş              (A/A_t = 2 istasyonu, en sıcak ucu)
    L09-3  boğaz                       (boğaz istasyonu)
    L09-4  ıraksak kesim               (A/A_t = 2 istasyonu, en sıcak ucu)

YERLEŞİM: astar gaz konturunun DIŞINDADIR. Böylece çözücünün boğazı, daralma
oranı ve L*'ı değişmez; bedeli, yapısal kabuğun (L05, L10) astar kadar geniş
olmasıdır (``checks.shell``). Astar deliğin içine konsaydı daralma oranı ve L*
düşer, çizilen motor hesaplanan motor olmazdı.

KABUK (V310): astarların dışını saran metal kabuk burada boyutlanır ve planın
L05 / L10 kaydının yerini alır (``shell_parts``): ön halka plakayı tutar ve
baş flanşının kaynaklandığı kalın bölümdür; kamara kabuğu ile nozul kabuğu,
astar kesimleri yerlerine yapıştırıldıktan sonra kamara ⟷ nozul düzleminde alın kaynağıyla birleşir
(arkadan giren kamara astarı ile önden giren boğaz astarı tek parça kabuğa
takılamaz). Et: kalın cidar + eksenel yük (``part_nozzle_housing``), malzeme
kamara malzemesi, sıcaklık astarın izin verilen arka yüz sıcaklığı. Iraksak
bölümde yerel statik basınç (izentropik, ``NozzleDesigner``) kullanılır.
Yakıt halkası baş flanşının arkasında kaldığı için plakaya yakıt, kabuğun
ön bileziğine delinen eksenel geçitlerden gider.

Kaynak: NASA SP-8124 (1977) §2.1.1.1, §3.1.1.1, Şekil 1 (astar + boğaz + dış
kabuk düzeni, s. 5), s. 11 Denk. 2 (kömür derinliği, bağımsız denetim).
"""

import copy
import math

from hrma.analysis.part_insulation import (
    INSERT_AREA_RATIO, _back_face_check, _missing_env, context_parts,
    contour_radius, contour_slice, contour_station, dim, first_field, frame,
    gas_tags, housing_pocket, liner_dims, liner_material_record,
    local_station, lookup, make_not_modelled, make_part, normal_offset,
    nozzle_contour, positive, result, select_liner, substitution_note,
    thermal_environment, _text)
from hrma.data.seal_tables import INCH_MM

PART_ID = 'L09'
#: Ablatif kamaraların toplam yanma süresi sınırı [s] (SP-8124 s. 5: "total
#: firing durations of less than 10 minutes").
MAX_FIRING_DURATION_S = 600.0
#: Silika-fenolik kömür derinliği [inç] = 0,04·sqrt(t) (SP-8124 s. 11 Denk. 2;
#: 90-125 psi motorlar, ±%25). Boyutlandırmaz; ikinci yol denetimidir.
SP8124_CHAR_COEFFICIENT_IN = 0.04


def sp8124_char_depth_mm(burn_time_s):
    """SP-8124 Denk. 2 [mm]."""
    return SP8124_CHAR_COEFFICIENT_IN * math.sqrt(burn_time_s) * INCH_MM


def _shell(motor_data, bore_mm, liner_mm):
    """Astarın istediği kabuk deliği ve etin aynı çevresel gerilmede
    ölçeklenmiş değeri (t ∝ r; ince cidar)."""
    wall, field = first_field(motor_data, (
        'structural_analysis.chamber_structure.wall_thickness',))
    new_bore = bore_mm + 2.0 * liner_mm
    return {'parent': 'L05', 'bore_diameter_mm': new_bore,
            'published_bore_mm': bore_mm,
            'min_wall_mm': (None if wall is None
                            else wall * new_bore / bore_mm),
            'published_wall_mm': wall, 'wall_field': field,
            'basis': 'published chamber wall scaled with the bore radius '
                     '(thin-wall hoop, same stress)'}


#: Kabuk etinin yuvarlama basamağı [mm] (talaşlı imalat; ``part_nozzle_
#: housing.WALL_STEP_MM`` ile aynı).
SHELL_STEP_MM = 0.5
#: Oda kabuğunun arka ucu nozul ağzına bu eğimle kalınlaşır (eksenel / radyal;
#: ASME BPVC VIII-1 UW-9(c) kalınlık geçişi 3:1, madde metni doğrulanmadı).
WELD_END_TAPER = 3.0
#: Bilezik ucunun halkanın arka ayağından taşması [mm] (kaynak payı).
COLLAR_MARGIN_MM = 3.0
#: Eksenel yakıt matkabının radyal delikten büyüklüğü [mm].
AXIAL_DRILL_STEP_MM = 1.0
#: Dış yüz istasyonları ve örtme zarfı örnek aralığı [mm].
SHELL_SAMPLES = 121
COVER_STEP_MM = 0.25


def _dense(line, step=COVER_STEP_MM):
    out = []
    for (xa, ra), (xb, rb) in zip(line, line[1:]):
        n = max(1, int(math.ceil(math.hypot(xb - xa, rb - ra) / step)))
        out += [(xa + (xb - xa) * i / n, ra + (rb - ra) * i / n)
                for i in range(n)]
    return out + [line[-1]]


def _cover_radius(points, t, x):
    """``x``te, çizginin her noktasına en az ``t`` uzak dış yarıçap."""
    return max((r + math.sqrt(t * t - (x - a) ** 2) for a, r in points
                if abs(x - a) <= t), default=0.0)


def filled_outer(lines):
    """Astar kesimlerinin takılabilir dış yüzleri.

    ``lines``: yakınsak, boğaz, ıraksak kesimin dış çizgileri. Boğaz kesimi
    silindire doldurulur; yakınsak kesim ondan dar olamaz (boğaz astarı önden
    girer); ıraksak kesim arkaya doğru daralamaz (arkadan girer)."""
    giris, bogaz, cikis = lines
    r3 = max(r for _x, r in bogaz)
    giris = [(x, max(r, r3)) for x, r in giris]
    for i in range(len(giris) - 2, -1, -1):     # öne doğru daralmaz
        giris[i] = (giris[i][0], max(giris[i][1], giris[i + 1][1]))
    bogaz = [(bogaz[0][0], r3), (bogaz[-1][0], r3)]
    out = [cikis[0]]
    for x, r in cikis[1:]:
        out.append((x, max(r, out[-1][1])))
    return giris, bogaz, out


def _static_pressure_ratio(area_ratio, gamma):
    """Iraksak kesimde ``p/P_c`` (izentropik, sesüstü kol)."""
    from hrma.engines.nozzle_design import NozzleDesigner
    if area_ratio <= 1.0:
        return (2.0 / (gamma + 1.0)) ** (gamma / (gamma - 1.0))
    M = NozzleDesigner.mach_from_area_ratio(area_ratio, gamma)
    return (1.0 + 0.5 * (gamma - 1.0) * M * M) ** (-gamma / (gamma - 1.0))


def shell_parts(md, motor_type, context, env, fr, contour, x_plate, r_liner,
                nozzle_outer, x_split):
    """Metal kabuk: ``L05`` (ön bilezik + kamara) ve ``L10`` (nozul).

    ``nozzle_outer``: ``filled_outer`` çıktısı; ``x_split``: ıraksak kesimin
    başı (basınç basamağı). Döner ``(parçalar, eksik, denetim)``."""
    from hrma.analysis.part_insulation import first_field as ilk
    from hrma.analysis.part_manifold import (Body, INTERPROPELLANT_METAL_MM,
                                             Missing, design_fuel_ring,
                                             strength)
    from hrma.analysis.part_nozzle_housing import (flatten_near_cylinders,
                                                   housing_stress,
                                                   required_wall_mm)
    from hrma.analysis.part_retention import SF_FIELDS, WELD_EFFICIENCY
    from hrma.analysis.part_throat_insert import _design_pressure
    from hrma.data.materials_db import get_material_safe
    from hrma.engines.hybrid_rocket_engine import \
        LINER_BACK_FACE_RISE_FRACTION
    from hrma.export.motor_assembly import PART_CATALOG
    base = 'structural_analysis.chamber_structure.'
    ad = _text(lookup(md, base + 'material_key')) or _text(
        md.get('chamber_material'))
    sf, sf_f = ilk(md, SF_FIELDS)
    gamma, g_f = ilk(md, ('gamma',))
    eksik = [n for n, v in ((base + 'material_key', ad),
                            (SF_FIELDS[0], sf), ('gamma', gamma))
             if v is None]
    if eksik:
        return [], [make_not_modelled(
            PART_ID, 'field_missing', 'the metal shell around the ablative '
            'liner needs: ' + ', '.join(eksik), missing_inputs=eksik,
            fields=eksik)], {'ok': None, 'missing': eksik}
    mat, key = get_material_safe(ad)
    T_r = env['chamber']['T_recovery']
    T = env['T_initial_K'] + LINER_BACK_FACE_RISE_FRACTION * (
        T_r - env['T_initial_K'])
    sy = strength(mat, T)[0] / 1e6
    p = _design_pressure(md, env)[0] / 1e6
    rc, L = fr['bore_mm'] / 2.0, fr['length_mm']
    r_t = fr['throat_mm'] / 2.0
    giris, bogaz, cikis = nozzle_outer
    r_up = r_liner
    izin = sy / sf
    t_up = required_wall_mm(p, r_up, r_t, izin)
    on, _f = ilk(md, (base + 'wall_thickness',))
    # Nozul astarı oda astarından kalın olabilir: nozul kabuğunun ağzı onun
    # dış yüzündedir. Oda kabuğunun iç yüzü hep ``shell_bore_diameter_mm``.
    r_agiz = max(r_liner, giris[0][1])
    t_agiz = required_wall_mm(p, r_agiz, r_t, izin)
    ist = []
    for x, r in cikis:
        r_g = contour_radius(contour, x)
        ist.append(required_wall_mm(
            p * _static_pressure_ratio((r_g / r_t) ** 2, gamma), r, r_g,
            izin))
    if t_up is None or t_agiz is None or any(t is None for t in ist):
        return [], [make_not_modelled(
            PART_ID, 'fit_failed', f'no wall of {key} carries {p:.4g} MPa',
            missing_inputs=['chamber_material'])], {'ok': False}

    def basamak(t):
        # Çözücünün yayımladığı cidar yetiyorsa et odur (tek ölçü kaynağı).
        if on is not None and on >= t - 1e-9:
            return on
        return math.ceil(t / SHELL_STEP_MM - 1e-9) * SHELL_STEP_MM
    t1, t2 = basamak(t_up), basamak(max(ist))
    t_n = basamak(t_agiz)
    # --- Nozul kabuğu -------------------------------------------------------
    cep1 = giris + bogaz
    cep2 = cikis
    n1, n2 = _dense(cep1), _dense(cep2)
    x_son = cikis[-1][0]
    xs = [L + (x_son - L) * i / (SHELL_SAMPLES - 1)
          for i in range(SHELL_SAMPLES)] + [x_split + t_n]
    dis = flatten_near_cylinders([(x, max(
        _cover_radius(n1, t_n, x), _cover_radius(n2, t2, x)))
        for x in sorted(xs)])
    r_kap = r_liner + t1
    # Birleşim yüzü: iki kabuğun dış yarıçapı aynıdır (alın kaynağı). Nozul
    # ağzı daha genişse oda kabuğunun arka ucu DIŞTAN kalınlaşır; iç yüzü
    # düz kalır (astar arkadan girer) ve nozul astarının önüne omuz olur.
    r_dudak = r_agiz + t_n
    x_kon = L - WELD_END_TAPER * (r_dudak - r_kap)
    dis = [(L, r_dudak)] + [(x, min(r, r_dudak) if x <= x_split else r)
                            for x, r in dis if x > L + 1e-9]

    def kayit(pid, prof, dims, **k):
        r = make_part('S09', prof, dims, **k)
        _i, isim, grup, rol, sinif = next(
            q for q in PART_CATALOG['liquid'] if q[0] == pid)
        r.update(id=pid, name=isim, group=grup, role=rol)
        r['class'] = sinif
        return r
    malz = {'key': key, 'field': base + 'material_key',
            'note': 'the chamber material carries the shell around the liner'}
    taban = ('Lame thick wall + axial load, von Mises <= yield/SF at '
             f'{T:.0f} K')
    alan = 'hrma.analysis.part_ablative.shell_parts'
    s1 = housing_stress(p, r_up, r_up + t1, r_t)
    pay = sy / s1['von_mises_MPa']
    # --- Ön bilezik ve yakıt geçitleri --------------------------------------
    delik, r_bil, x_bil, gecit = [], r_kap, L, None
    try:
        kayitli = (context or {}).get('parts') if isinstance(
            context, dict) else None
        halka = next((q for q in kayitli or () if q['id'] == 'L03'), None)
        plaka = next((q for q in kayitli or () if q['id'] == 'L01'), None)
        gal = (plaka or {}).get('fuel_gallery')
        besle = design_fuel_ring(Body(md, motor_type, context))['feed']
    except Missing as e:
        gal, besle = None, None
        gecit = {'missing': e.reason}
    if gal and besle:
        d_b, n_b = besle['diameter_mm'], besle['count']
        # Eksenel matkap bir basamak büyük: radyal delik onun içinde biter
        # (eş çaplı iki deliğin dirseği hem darboğazdır hem teğet yüzdür).
        d_e = d_b + AXIAL_DRILL_STEP_MM
        r_ek = r_liner + INTERPROPELLANT_METAL_MM + d_e / 2.0
        r_bil = max(r_kap, r_ek + d_e / 2.0 + INTERPROPELLANT_METAL_MM)
        x_g = 0.5 * sum(gal['x_mm'])
        radyal = next((f for f in (halka or {}).get('interfaces') or ()
                       if f.get('kind') == 'radial_bores'), None)
        if radyal is not None:
            x_h = radyal['x_mm']
            x_bil = min(x_bil, max(
                halka['bbox_mm']['x_mm'][1],
                x_h + d_b / 2.0) + COLLAR_MARGIN_MM)
            delik = [
                {'circuit': 'bore', 'purpose': 'fuel_feed_radial', 'n': n_b,
                 'd_mm': d_b, 'ring_r_mm': 0.5 * (rc + r_bil),
                 'phase_deg': 0.0, 'incline_deg': 90.0, 'x_mm': x_g},
                {'circuit': 'bore', 'purpose': 'fuel_feed_axial', 'n': n_b,
                 'd_mm': d_e, 'ring_r_mm': r_ek, 'phase_deg': 0.0,
                 # Uçlar radyal deliklerin İÇİNDE biter (teğet yüz yok).
                 'incline_deg': 0.0, 'x_mm': x_h + d_b / 4.0,
                 'depth': x_h - x_g + d_b / 2.0, 'direction': '-x'}]
        gecit = {'count': n_b, 'diameter_mm': d_e, 'radial_diameter_mm': d_b,
                 'ring_radius_mm': r_ek}
    if r_bil <= r_kap:
        x_bil = 0.0                     # geçit yok: bilezik de yok

    def konik(x):
        return max(r_kap, r_dudak - (L - x) / WELD_END_TAPER)
    x_dip = min(max(x_kon, x_bil), L)
    r_bil = max(r_bil, konik(x_bil))
    # Ön ağız: plaka varsa bilezik onu gaz çapında tutar, yoksa astar baştan.
    on_yuz = [(0.0, rc), (x_plate, rc), (x_plate, r_liner)] \
        if x_plate > 1e-9 else [(0.0, r_liner)]
    prof = on_yuz + [
        (L, r_liner), (L, r_dudak), (x_dip, konik(x_dip)),
        (x_bil, konik(x_bil)), (x_bil, r_bil), (0.0, r_bil)]
    tags = gas_tags(contour, fr['bore_mm'], L, x_plate)
    govde = kayit(
        'L05', prof,
        {'wall_thickness_mm': dim(t1, 'solver', basis=taban, function=alan),
         'inner_diameter_mm': dim(
             2.0 * r_liner, 'solver', function=alan,
             basis='outer diameter of the chamber liner (the published '
                   'shell_bore_diameter_mm)'),
         'aft_outer_diameter_mm': dim(
             2.0 * r_dudak, 'solver', function=alan,
             basis='meets the nozzle shell at the girth weld, 3:1 taper'),
         'collar_outer_diameter_mm': dim(
             2.0 * r_bil, 'solver', function=alan,
             basis='wall + axial fuel passages with 0.100 in metal on both '
                   'sides (NASA SP-8089 p. 98)')},
        tags=tags, material=dict(malz), declared=[
            'the front collar holds the injector plate and the head flange; '
            'the chamber liner enters from the aft end before the nozzle '
            'shell is welded on; weld heat on the liner is not modelled',
            'the fuel drillings are closed by plug welds that are not drawn; '
            'the radial ones end under the head flange ring'],
        extra={'safety': {'safety_factor': pay, 'target_safety_factor': sf,
                          'yield_strength_MPa': sy,
                          'ok': pay >= sf * (1.0 - 1e-9)},
               # Arka birleşim ön bileziği değil bu kesiti görür.
               'aft_shell_r_mm': [r_liner, r_kap],
               # Baş flanşı da arka ucun kalın ağzını değil bunu.
               'front_shell_r_mm': [on_yuz[0][1], r_bil]})
    if delik:
        govde['geometry']['holes'] = delik
    nozul = kayit(
        'L10', cep1 + cep2 + dis[::-1],
        {'wall_thickness_mm': dim(t_n, 'solver', basis=taban, function=alan),
         'entry_inner_diameter_mm': dim(
             2.0 * r_agiz, 'solver', function=alan,
             basis='outer face of the nozzle liner at the weld plane'),
         'exit_wall_thickness_mm': dim(
             t2, 'solver', function=alan, basis='same rule with the local '
             'static pressure of the divergent section (isentropic)')},
        tags=tags, material=dict(malz), declared=[
            'separate nozzle shell: the throat liner enters from the front '
            'and rests on the shoulder at the divergent section, the exit '
            'liner enters from the aft end',
            'not modelled: throat bending, plume side loads, thermal stress'],
        extra={'safety': {'safety_factor': pay, 'target_safety_factor': sf,
                          'yield_strength_MPa': sy,
                          'ok': pay >= sf * (1.0 - 1e-9)},
               'interfaces': [{'kind': 'full_penetration_weld',
                               'with': 'L05', 'x_mm': L}]})
    kaynak = WELD_EFFICIENCY * sy / s1['axial_MPa'] if s1['axial_MPa'] \
        else None
    return [govde, nozul], [], dict(
        s1, ok=pay >= sf * (1.0 - 1e-9), safety_factor=pay, target=sf,
        safety_factor_field=sf_f, yield_MPa=sy, temperature_K=T,
        design_pressure_MPa=p, wall_mm=t1, required_wall_mm=t_up,
        exit_wall_mm=t2, exit_required_wall_mm=max(ist), gamma_field=g_f,
        girth_weld_safety_factor=kaynak, girth_weld_ok=(
            kaynak is None or kaynak >= sf),
        fuel_passages=gecit, method='Lame thick cylinder + von Mises (page of '
        'the textbook not verified)')


def size_parts(motor_data, motor_type, context=None):
    """L09 kesimleri; ablatif olmayan motorda gerekçeli kayıt."""
    if motor_type != 'liquid':
        return result([], [], {})
    md = copy.deepcopy(motor_data) if isinstance(motor_data, dict) else {}
    cooling = _text(md.get('cooling_type'))
    if cooling is None:
        return result([], [make_not_modelled(
            PART_ID, 'field_missing', 'cooling_type is not in this body',
            missing_inputs=['cooling_type'], fields=['cooling_type'])], {})
    if cooling != 'ablative':
        return result([], [make_not_modelled(
            PART_ID, 'not_applicable', f'cooling_type = {cooling!r}: an '
            "ablative liner exists only for cooling_type 'ablative'")], {})
    env, fr = thermal_environment(md, motor_type), frame(md)
    contour, why = ((None, None) if fr['missing']
                    else nozzle_contour(md, fr['length_mm']))
    if fr['missing'] or env['missing'] or contour is None:
        return result([], _missing_env((PART_ID,), env, fr, why), {})

    neighbours = context_parts(md, motor_type, context)
    plate = neighbours.get('L01')
    x0 = plate['bbox_mm']['x_mm'][1] if plate else 0.0
    L, rc = fr['length_mm'], fr['bore_mm'] / 2.0
    x_t, r_t = min(contour, key=lambda p: p[1])
    radius = r_t * math.sqrt(INSERT_AREA_RATIO)
    x_up = contour_station(contour, radius, 'up')
    x_down = contour_station(contour, radius, 'down')
    x_exit = contour[-1][0]
    barrel = [(x0, rc), (L, rc)]
    ratio_c = (rc / r_t) ** 2
    sections = [('1', 'ablative_liner_chamber', barrel, ratio_c,
                 env['chamber'], rc)]
    for suffix, name, xa, xb, x_hot in (
            ('2', 'ablative_liner_convergent', L, x_up, x_up),
            ('3', 'ablative_liner_throat', x_up, x_down, x_t),
            ('4', 'ablative_liner_divergent', x_down, x_exit, x_down)):
        if xb - xa <= 1e-6:
            continue
        r_hot = contour_radius(contour, x_hot)
        ratio = (r_hot / r_t) ** 2
        sections.append((suffix, name, contour_slice(contour, xa, xb), ratio,
                         local_station(env['throat'], env, ratio), r_hot))

    parts, absent, checks, outers = [], [], {}, []
    ham = {}
    tags = gas_tags(contour, fr['bore_mm'], L, x0)
    for suffix, name, inner, ratio, station, r_hot in sections:
        pid = f'{PART_ID}-{suffix}'
        sizing = select_liner(station, env, area_ratio=ratio)
        checks[pid] = {'sizing': sizing}
        if sizing['thickness_mm'] is None:
            absent.append(make_not_modelled(
                pid, 'calc_status_not_sized', sizing['reason'], name=name,
                missing_inputs=['burn_time or chamber_pressure inside the '
                                'liner model envelope']))
            continue
        t = sizing['thickness_mm']
        outer = normal_offset(inner, t) if suffix != '1' else \
            [(x0, rc + t), (L, rc + t)]
        ham[suffix] = (inner, outer, sizing, station, name, r_hot)
    # Takılabilir dış yüzler: boğaz kesimi silindir, komşuları ona uyar. Oda
    # astarı kendi etinde kalır: dış çapı motorun ``shell_bore_diameter_mm``i.
    if all(i in ham for i in '234'):
        for i, yeni in zip('234', filled_outer([ham[i][1] for i in '234'])):
            ham[i] = (ham[i][0], yeni) + ham[i][2:]
    for suffix in sorted(ham):
        inner, outer, sizing, station, name, r_hot = ham[suffix]
        pid = f'{PART_ID}-{suffix}'
        outers.append(outer)
        parts.append(make_part(
            pid, list(inner) + outer[::-1], liner_dims(sizing, {
                'section_length_mm': dim(
                    inner[-1][0] - inner[0][0], 'solver',
                    basis='gas contour section between the sizing '
                          'stations')}),
            name=name, tags=tags,
            declared=['the liner lies outside the gas contour; the '
                      'structural shell must be opened by the liner '
                      'thickness (checks.shell)'] + substitution_note(sizing),
            material=liner_material_record(
                sizing, (station['field'] or '') + '.material')))
        checks[pid]['back_face'] = _back_face_check(
            sizing, env, r_hot + sizing['recession_mm'], station)
        if sizing['material'] == 'silica_phenolic':
            second = sp8124_char_depth_mm(env['burn_time_s'])
            checks[pid]['char_second_source'] = {
                'sp8124_eq2_mm': second, 'sp8115_mm': sizing['char_depth_mm'],
                'ok': sizing['thickness_mm'] - sizing['recession_mm']
                > second * 1.25}
    if parts:
        checks['shell'] = _shell(
            md, fr['bore_mm'], checks[f'{PART_ID}-1']['sizing']
            .get('thickness_mm') or 0.0)
        checks['housing_pocket'] = {
            'parent': ['L05', 'L10'],
            'profile_rz_mm': housing_pocket(outers, [
                (x0, rc)] + [p for p in contour if p[0] > x0])}
        # Enjektör plakası çizilemese de kabuk astarın dışındadır (plaka
        # yokken astar x = 0'dan başlar).
        if all(i in ham for i in '1234'):
            kabuk, eksik, checks['shell_design'] = shell_parts(
                md, motor_type, context, env, fr, contour, x0,
                ham['1'][1][0][1], [ham[i][1] for i in '234'], x_down)
            if kabuk:
                # Boğazı saran kesimler tek parça kabuğa sonradan girmez:
                # iki yarıda yerlerine yapıştırılır, sonra kabuk kaynaklanır.
                for q in parts:
                    ev = {'L09-1': 'L05', 'L09-2': 'L10',
                          'L09-3': 'L10'}.get(q['id'])
                    if ev:
                        q['assembly_method'] = 'formed_in_place'
                        q['formed_on'] = [ev]
                        q['declared'] = q['declared'] + [
                            'bonded into its shell half before the girth '
                            'weld']
            parts += kabuk
            absent += eksik
    throat = checks.get(f'{PART_ID}-3', {}).get('sizing')
    if throat and throat['thickness_mm'] is not None:
        checks['throat_area_growth'] = (
            (r_t + throat['recession_mm']) / r_t) ** 2 - 1.0
    checks['firing_duration'] = {
        'burn_time_s': env['burn_time_s'], 'limit_s': MAX_FIRING_DURATION_S,
        'ok': env['burn_time_s'] <= MAX_FIRING_DURATION_S,
        'source': 'NASA SP-8124 (1977) p. 5'}
    checks['published_recession_only_mm'] = positive(lookup(
        md, 'thermal_protection.passive_thermal_protection.chamber_liner'
            '.thickness'))
    return result(parts, absent, checks)
