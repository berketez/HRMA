"""Metal lüle gövdesi (S09 / H10) ve çıkış konisi astarı (S10c / H11c).

V308 TAM-MOTOR (22 Ara 2026). Kanıt: ``docs/scofield/raw/OH/V308/tam-motor/``.

NE YAPAR
--------
Boğaz eki, ek kovanı ve giriş astarı ayrı parça olunca lüle artık tek parça
grafit değildir: onları içine alan, basıncı ve eksenel yükü taşıyan ayrı bir
metal gövde gerekir. Bu modül o gövdeyi boyutlandırır.

* **İç yüz (cep):** komşu ısıl parçaların DIŞ yüzleri, kendi kayıtlarından
  (ölçü burada türetilmez). Gaz konturu, boğaz ve çıkış çapı değişmez.
* **Et:** üç koşulun büyüğü, imalat adımına yukarı yuvarlanır:

  1. deponun tek kuralı ``structural_analysis.nozzle_throat_wall_sizing``
     (ince cidar çevresel gerilme x gerilme yığılması) EN BÜYÜK cep
     yarıçapında;
  2. kalın cidar (Lamé) + eksenel yük, iç yüzde von Mises eşdeğeri, her
     istasyonda::

         s_t = p (Ro² + Ri²) / (Ro² - Ri²),  s_r = -p
         s_x = p (Ri² - r_t²) / (Ro² - Ri²)

     Eksenel yük: tutucudan çıkışa doğru gövde parçasını basıncın ittiği net
     alan, cep dairesi eksi boğaz dairesi (ıraksak kesimin geri itişi
     düşülmez; güvenli taraf);
  3. ön yüze bir yüz contası sığar (en dar oluk + iki omuz): gaz, giriş
     astarının önünden gövde ile kasa flanşı arasına, oradan tutucu konisine
     yürüyebilir; tutucudaki conta o yolu kapatmaz;
  4. dayanım, astar kuralının izin verdiği arka yüz sıcaklığında okunur
     (``LINER_BACK_FACE_RISE_FRACTION``), oda sıcaklığında değil.
* **Çıkış konisi astarı:** gövdenin ekten sonra çıplak kalan yüzünü örter.
  Eti ``part_throat_insert``in alan oranı 2 istasyonunda hesapladığı değerdir
  (``checks.exit_cone.proposed_liner``); burada yalnız parçaya çevrilir.

MODELLENMEYEN (adıyla kayıtta): boğaz bölgesinin eğilmesi, tutucu konisindeki
yerel ezilme, ateşleme darbesi, ısıl gerilme.
"""

import copy
import math

from hrma.analysis.part_insulation import (
    clean_profile, dim, first_field, frame, gas_tags, make_not_modelled,
    make_part, nozzle_contour, normal_offset, result, thermal_environment)

__all__ = ['size_parts', 'housing_stress', 'required_wall_mm']

HOUSING_IDS = {'solid': 'S09', 'hybrid': 'H10'}
ENTRY_IDS = {'solid': 'S08b', 'hybrid': 'H09c'}
SLEEVE_IDS = {'solid': 'S10b', 'hybrid': 'H11b'}
EXIT_IDS = {'solid': 'S10c', 'hybrid': 'H11c'}
#: Et bu adıma YUKARI yuvarlanır [mm] (talaşlı imalat ölçüsü; flanş
#: modülünün ``THICKNESS_STEP_MM`` değeriyle aynı, testte sınanır).
WALL_STEP_MM = 0.5
#: Dış yüz istasyonları (ofset zarfı); örnekleme hatası yoktur, yalnız çokgen
#: sıklığıdır.
OUTER_SAMPLES = 121

#: Bu eğimin altındaki koni kenarı silindir sayılır (yarıçapı en çok 1 µm/mm
#: büyütür).
NEAR_CYLINDER_SLOPE = 1e-3

FUNCTION = 'hrma.analysis.part_nozzle_housing.size_parts'
WALL_BASIS = ('largest of: the one repo throat-wall rule at the largest '
              'pocket radius; the thick-wall (Lame) von Mises stress with the '
              'axial blow-off load at every station; the front-face width '
              'the smallest face-seal groove needs; rounded up to 0.5 mm')


def housing_stress(p_mpa, r_in, r_out, r_throat):
    """İç yüzde çevresel, eksenel, radyal gerilme ve von Mises [MPa]."""
    fark = r_out ** 2 - r_in ** 2
    s_t = p_mpa * (r_out ** 2 + r_in ** 2) / fark
    s_x = p_mpa * max(r_in ** 2 - r_throat ** 2, 0.0) / fark
    s_r = -p_mpa
    vm = math.sqrt(0.5 * ((s_t - s_x) ** 2 + (s_x - s_r) ** 2
                          + (s_r - s_t) ** 2))
    return {'hoop_MPa': s_t, 'axial_MPa': s_x, 'radial_MPa': s_r,
            'von_mises_MPa': vm}


def required_wall_mm(p_mpa, r_in, r_throat, allowable_mpa):
    """von Mises = izin olan et (kapalı biçim, sonra tek kök).

    ``None``: basınç izin verilenin üstünde kalır, hiçbir et yetmez
    (kalın cidarın sınırı: s_t -> p)."""
    def vm(t):
        return housing_stress(p_mpa, r_in, r_in + t,
                              r_throat)['von_mises_MPa']
    hi = r_in
    for _ in range(60):
        if vm(hi) <= allowable_mpa:
            break
        hi *= 2.0
    else:
        return None
    lo = 0.0
    for _ in range(200):
        orta = 0.5 * (lo + hi)
        if vm(orta) > allowable_mpa:
            lo = orta
        else:
            hi = orta
        if hi - lo <= 1e-12 * r_in:
            break
    return hi


def _own(neighbours, base):
    """Ailenin kayıtları (``S08b`` ve ``S08b-2`` gibi), kimlik sırasıyla."""
    return [p for i, p in sorted(neighbours.items())
            if i.split('-')[0] == base]


def _outer_line(part, x_from=None):
    """Parçanın dış yüzü ``[(x, r)]``, x artan (düşey kenarlar dahil)."""
    from hrma.analysis.part_retention import _outer_chain
    zincir = _outer_chain(part['geometry']['profile_rz_mm'])
    if x_from is not None:
        zincir = [q for q in zincir if q[0] >= x_from - 1e-9]
        # Aynı düzlemde başlayan düşey kenarın yalnız üst ucu dış yüzdür.
        while len(zincir) > 1 and zincir[1][0] - zincir[0][0] <= 1e-9:
            zincir.pop(0)
    return zincir


def pocket_line(lines):
    """Isıl parçaların dış yüzlerinden cep: x artan çoklu çizgi.

    Eksenel genleşme boşluğunda (iki parça arası) cep, boşluğun iki yanındaki
    BÜYÜK yarıçapta sürer: parçalar gövdeye önden girer."""
    out = []
    for i, line in enumerate(lines):
        line = list(line)
        if out and line[0][0] - out[-1][0] > 1e-9:
            r = max(out[-1][1], line[0][1])
            if r > out[-1][1] + 1e-9:
                out.append((out[-1][0], r))
            out.append((line[0][0], r))
        for q in line:
            if not out or math.dist(q, out[-1]) > 1e-9:
                out.append(q)
    return out


def seal_face_width_mm():
    """Yüz contasının istediği en dar halka [mm]: oluk + iki omuz
    (``part_seals`` tabloları ve omuz kuralı)."""
    from hrma.analysis.part_seals import face_gland
    from hrma.data.seal_tables import ORING_SECTIONS_IN
    return min(g['groove_width_mm'] + 2.0 * g['land_mm'] for g in (
        face_gland(s) for s in ORING_SECTIONS_IN) if g['fill_ok'])


def flatten_near_cylinders(line):
    """Eğimi ``NEAR_CYLINDER_SLOPE``un altındaki dış yüz kenarları silindir
    olur (büyük yarıçapta: et azalmaz). Ofset zarfı düz kesimin sonunda
    binde bir eğimli kenar bırakır; torna da CAD çekirdeği de onu silindir
    sayar ve hacim kayıttan ayrılır."""
    out = [list(q) for q in line]
    for _ in range(len(out)):
        degisti = False
        for a, b in zip(out, out[1:]):
            if 0.0 < abs(a[1] - b[1]) <= NEAR_CYLINDER_SLOPE * (b[0] - a[0]):
                a[1] = b[1] = max(a[1], b[1])
                degisti = True
        if not degisti:
            break
    # Aynı silindirin ara noktaları tek kenardır.
    return [tuple(q) for i, q in enumerate(out)
            if not 0 < i < len(out) - 1
            or not out[i - 1][1] == q[1] == out[i + 1][1]]


def size_parts(motor_data, motor_type, context=None):
    """S09 + S10c (katı) ya da H10 + H11c (hibrit). Sıvıda gövde L05/L07'dir.

    ``context['parts']``: ısıl parçaların kayıtları (zorunlu; yoksa adlı
    eksik). ``context['checks']``: ``part_throat_insert`` denetimleri (çıkış
    konisi astarı oradan okunur)."""
    if motor_type not in HOUSING_IDS:
        return result([], [], {})
    from hrma.analysis.part_insulation import context_parts
    from hrma.analysis.part_manifold import strength
    from hrma.analysis.part_throat_insert import (_design_pressure,
                                                  housing_wall)
    from hrma.data.materials_db import get_material_safe
    from hrma.engines.hybrid_rocket_engine import \
        LINER_BACK_FACE_RISE_FRACTION
    pid, exit_id = HOUSING_IDS[motor_type], EXIT_IDS[motor_type]
    md = copy.deepcopy(motor_data) if isinstance(motor_data, dict) else {}
    env, fr = thermal_environment(md, motor_type), frame(md)
    ctx = context if isinstance(context, dict) else {}
    neighbours = context_parts(md, motor_type, context or {})
    eksik = list(fr['missing']) + list(env['missing'])
    giris = _own(neighbours, ENTRY_IDS[motor_type])
    kovan = _own(neighbours, SLEEVE_IDS[motor_type])
    for ad, v in ((ENTRY_IDS[motor_type], giris),
                  (SLEEVE_IDS[motor_type], kovan)):
        if not v:
            eksik.append(f'{ad} record in context')
    contour = None
    if not fr['missing']:
        contour, why = nozzle_contour(md, fr['length_mm'])
        if contour is None:
            eksik.append(f'nozzle contour ({why})')
    if eksik:
        return result([], [make_not_modelled(
            pid, 'field_missing', 'the housing pocket follows the thermal '
            'parts; missing: ' + ', '.join(eksik), missing_inputs=eksik,
            fields=eksik)], {})
    L, r_t = fr['length_mm'], fr['throat_mm'] / 2.0
    parts, absent, checks = [], [], {}

    # ---- Çıkış konisi astarı -----------------------------------------------
    oneri = ((ctx.get('checks') or {}).get('exit_cone') or {}).get(
        'proposed_liner')
    lines = [_outer_line(giris[0], L), _outer_line(kovan[0])]
    tags = gas_tags(contour, fr['bore_mm'], L)
    if oneri:
        cikis = make_part(
            exit_id, oneri['profile_rz_mm'],
            {'thickness_mm': dim(
                oneri['thickness_mm'], 'solver',
                function='hrma.analysis.part_throat_insert.size_parts',
                basis='liner thickness of the area-ratio-2 station (the '
                      'hottest one of the exit cone)')},
            declared=['bonded to the housing; the bond line is not '
                      'dimensioned (bond_line_thickness_mm not supplied)'],
            material=copy.deepcopy(kovan[0]['material']), tags=tags)
        parts.append(cikis)
        lines.append(_outer_line(cikis))
    else:
        absent.append(make_not_modelled(
            exit_id, 'input_required', 'the exit cone liner needs the '
            'throat insert checks (exit_cone.proposed_liner)',
            missing_inputs=['checks.exit_cone.proposed_liner']))
    cep = pocket_line(lines)
    if not oneri:       # çıplak kesimde cep gaz konturudur
        cep += [q for q in contour if q[0] > cep[-1][0] + 1e-9]

    # ---- Et ----------------------------------------------------------------
    p, p_field = _design_pressure(md, env)
    r_max = max(r for _x, r in cep)
    kural = housing_wall(md, r_max, p)
    if kural['min_wall_mm'] is None:
        absent.append(make_not_modelled(
            pid, 'field_missing', 'the housing wall needs: '
            + ', '.join(kural['missing_inputs']),
            missing_inputs=kural['missing_inputs'],
            fields=kural['missing_inputs']))
        return result(parts, absent, checks)
    mat, key = get_material_safe(kural['material_key'])
    T_r = env['throat'].get('T_recovery') or env['chamber']['T_recovery']
    T = env['T_initial_K'] + LINER_BACK_FACE_RISE_FRACTION \
        * (T_r - env['T_initial_K'])
    sy = strength(mat, T)[0] / 1e6
    sf = kural['safety_factor_target']
    p_mpa = p / 1e6
    istasyon = [required_wall_mm(p_mpa, r, r_t, sy / sf)
                for r in sorted({round(r, 9) for _x, r in cep})]
    if any(t is None for t in istasyon):
        absent.append(make_not_modelled(
            pid, 'fit_failed', f'no wall of {key} carries '
            f'{p_mpa:.4g} MPa with a safety factor of {sf:.3g}',
            missing_inputs=['a stronger nozzle housing material']))
        return result(parts, absent, checks)
    conta = seal_face_width_mm()
    gerek = max(max(istasyon), kural['min_wall_mm'], conta)
    t = math.ceil(gerek / WALL_STEP_MM - 1e-9) * WALL_STEP_MM
    dis = flatten_near_cylinders(normal_offset(cep, t,
                                               samples=OUTER_SAMPLES))
    gerilme = housing_stress(p_mpa, r_max, r_max + t, r_t)
    # İki gerilme kuralı vardır; parçanın emniyeti düşük olanınkidir (yanıt
    # ``nozzle_body`` ile aynı sayıyı yazar).
    pay = min(sy / gerilme['von_mises_MPa'], sf * t / kural['min_wall_mm'])
    yuk = p_mpa * math.pi * (r_max ** 2 - r_t ** 2)
    alan = (f'nozzle_geometry.nozzle_construction.housing.material_key, '
            'else the case material')
    govde = make_part(
        pid, clean_profile(cep + dis[::-1]),
        {'wall_thickness_mm': dim(t, 'solver', basis=WALL_BASIS,
                                  function=FUNCTION),
         'throat_diameter_mm': dim(
             fr['throat_mm'], 'solver',
             field=fr['throat_mm_source']['field'],
             raw=fr['throat_mm_source']['raw'],
             unit=fr['throat_mm_source']['unit']),
         'largest_pocket_diameter_mm': dim(
             2.0 * r_max, 'solver', function=FUNCTION,
             basis='outer face of the entry liner')},
        declared=[
            'separate metal housing: the pocket follows the outer faces of '
            'the entry liner, the insert sleeve and the exit cone liner; the '
            'gas contour is unchanged',
            'constant wall measured normal to the pocket',
            'not modelled: throat bending, local bearing on the retainer '
            'cone, ignition shock, thermal stress'],
        material={'key': key, 'field': alan},
        extra={'safety': {
            'safety_factor': pay, 'target_safety_factor': sf,
            'yield_strength_MPa': sy, 'ok': pay >= sf * (1.0 - 1e-9)}})
    parts.append(govde)
    checks[pid] = dict(
        gerilme, ok=pay >= sf * (1.0 - 1e-9), safety_factor=pay, target=sf,
        safety_factor_field=kural['safety_factor_field'],
        yield_MPa=sy, temperature_K=T, design_pressure_bar=p / 1e5,
        design_pressure_field=p_field, required_wall_mm=gerek,
        rule_wall_mm=kural['min_wall_mm'],
        lame_wall_mm=max(istasyon), seal_face_wall_mm=conta, wall_mm=t, axial_load_N=yuk,
        source='Lame thick cylinder + von Mises (page of the textbook not '
               'verified); hrma.analysis.structural_analysis'
               '.nozzle_throat_wall_sizing')
    return result(parts, absent, checks)
