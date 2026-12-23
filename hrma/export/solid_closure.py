"""Katı motorun ön kapağı: tek geometri (mm), dört okuyucu.

Karar K5 (22 Ara 2026). Çözücünün önerdiği kapak (bombeli ya da düz) ya da
kullanıcının seçtiği tip çizilir, tartılır ve sınanır. Çözücü (kütle), CAD
planı, STL, çizim ve sonlu eleman montajı aynı ölçüyü buradan alır; seçim ve
kalınlık yanıtın ``structural_analysis.end_cap_analysis`` bloğundadır
(``closure_type``, ``closure_thickness_mm``).

Biçim (x = 0 kapağın kasa ağzındaki yüzü, kapak x < 0'da):

* ``'flat'``: kasa dış çapında disk, tüpün alnına oturur (3.0.x çizimi).
* ``'dished'``: 2:1 elipsoidal kabuk. İç yüz yarı eksenleri kasa iç
  yarıçapı ``a`` ve ``a/2``; et iç yüzeye dik ve her yerde aynıdır
  (``TankMeridian`` ile aynı tanım ve kapalı biçim hacim). Kabuk tüpün
  alnına alın kaynağıyla bağlanır; düz eteği çizilmez.
"""

import math

__all__ = ['CLOSURE_TYPES', 'closure_geometry', 'published_closure',
           'dished_segments', 'CLOSURE_ARC_SAMPLES']

CLOSURE_TYPES = ('dished', 'flat')

#: Bombeli yüzün eğri düğümü sayısı (parametre açısında eşit adım). Planın
#: çokgen hacmi eğri hacminden %0,02 sapar (24 düğümde %0,13).
CLOSURE_ARC_SAMPLES = 64


def _meridian(bore_radius_mm, thickness_mm):
    from hrma.analysis.tank_mass_properties import (HEAD_ELLIPSOIDAL,
                                                    TankMeridian)
    # Gövde boyu kapağı etkilemez; yalnız sınıf bir gövde ister.
    return TankMeridian(HEAD_ELLIPSOIDAL, float(bore_radius_mm), 1.0,
                        float(thickness_mm), float(thickness_mm))


def closure_geometry(closure_type, bore_radius_mm, case_outer_radius_mm,
                     thickness_mm):
    """Kapağın ölçüleri [mm, mm³]; geçersiz girdide ``ValueError``.

    ``depth_mm``: kasa ağzından iç yüzün en uzak noktasına (düzde 0);
    ``length_mm``: kapağın motora kattığı boy; ``cavity_volume_mm3``: kapağın
    içindeki ek gaz hacmi.
    """
    a, ro, t = (float(bore_radius_mm), float(case_outer_radius_mm),
                float(thickness_mm))
    if closure_type not in CLOSURE_TYPES:
        raise ValueError(f'unknown closure type {closure_type!r}')
    if not (all(map(math.isfinite, (a, ro, t))) and 0.0 < a < ro and t > 0.0):
        raise ValueError('the closure needs 0 < case bore < case outer '
                         'radius and a positive thickness')
    if closure_type == 'flat':
        return {'type': 'flat', 'thickness_mm': t, 'depth_mm': 0.0,
                'length_mm': t, 'outer_radius_mm': ro,
                'volume_mm3': math.pi * ro * ro * t,
                'cavity_volume_mm3': 0.0}
    m = _meridian(a, t)
    h = m.head_depth_m
    return {'type': 'dished', 'thickness_mm': t, 'depth_mm': h,
            'length_mm': h + t, 'outer_radius_mm': a + t,
            'volume_mm3': 0.5 * m.shell_volumes_m3()['heads'],
            'cavity_volume_mm3': 2.0 / 3.0 * math.pi * a * a * h}


def _arc(bore_radius_mm, thickness_mm, offset_mm, samples):
    """(x, r): kasa ağzından (x = 0) kutba."""
    m = _meridian(bore_radius_mm, thickness_mm)
    pts = [[-d, r] for r, d in m._bas(samples, offset_mm)]
    pts[0] = [0.0, float(bore_radius_mm) + offset_mm]
    pts[-1] = [-(m.head_depth_m + offset_mm), 0.0]
    return pts


def dished_segments(bore_radius_mm, thickness_mm,
                    samples=CLOSURE_ARC_SAMPLES):
    """Bombeli kabuğun kapalı kenar zinciri (``revolve_curve``).

    İç yüz ağızdan kutba, eksen, dış yüz kutuptan ağıza, ağız halkası.
    """
    a, t = float(bore_radius_mm), float(thickness_mm)
    ic = _arc(a, t, 0.0, samples)
    dis = _arc(a, t, t, samples)[::-1]
    return [
        {'type': 'bspline_interp', 'points': ic,
         'start_tangent': [-1.0, 0.0], 'end_tangent': [0.0, -1.0]},
        {'type': 'line', 'points': [ic[-1], dis[0]]},
        {'type': 'bspline_interp', 'points': dis,
         'start_tangent': [0.0, 1.0], 'end_tangent': [1.0, 0.0]},
        {'type': 'line', 'points': [dis[-1], ic[0]]}]


def dished_profile(bore_radius_mm, thickness_mm, samples=96):
    """(iç, dış) nokta dizileri, ikisi de ağızdan kutba (STL için)."""
    a, t = float(bore_radius_mm), float(thickness_mm)
    return _arc(a, t, 0.0, samples), _arc(a, t, t, samples)


def published_closure(motor_data):
    """Yanıtta seçilmiş kapak: ``(tip, kalınlık mm)``; yoksa ``(None, None)``.

    Yalnız katı motor yazar. Alan yoksa (hibrit, sıvı, 3.0.x yanıtı) çağıran
    düz kapağı bugünkü alanından okur. Tip yazılı ama tipi ya da kalınlığı
    okunamıyorsa kalınlık ``None``dır: başka tipe sessizce geçilmez.
    """
    blok = (motor_data or {}).get('structural_analysis')
    blok = blok.get('end_cap_analysis') if isinstance(blok, dict) else None
    if not isinstance(blok, dict):
        return None, None
    tip, t = blok.get('closure_type'), blok.get('closure_thickness_mm')
    if tip is None:
        return None, None
    if tip not in CLOSURE_TYPES or isinstance(t, bool) or not isinstance(
            t, (int, float)) or not (math.isfinite(t) and t > 0.0):
        return str(tip), None
    return tip, float(t)


# ---------------------------------------------------------------------------
# Tam montaj: bombeli kapak kasaya alın kaynaklıdır
# ---------------------------------------------------------------------------
# Parça modülleri (``hrma.analysis.part_*``) ön kapağı düz plaka sayar.
# Bombeli kapakta birleşim kaynaktır: segman, kasa uç halkası, ön cıvata ve
# ön conta YOKTUR; ateşleyici kubbenin kutbuna, ön yalıtım kubbenin iç yüzüne
# oturur. Uyarlama modüllerin girdisinde ve çıktısında, tek yerdedir.

WELDED_JOINT = {'joins': 'S01', 'joint': 'forward_closure',
                'joint_method': 'butt_weld'}
_FORWARD_JOINT_PARTS = ('S04', 'S01-fwd', 'S01-fwd-groove', 'S01-fwd-weld',
                        'S13-1')


def is_dished(record):
    """Plan kaydı bombeli kapak mı?"""
    return ((record or {}).get('id') == 'S02'
            and 'head_depth_mm' in (record.get('dims') or {}))


def _plate_at_pole(record):
    """Düz plaka bekleyen modüllere kubbenin kutbundaki et."""
    t = record['dims']['thickness_mm']['value']
    h = record['dims']['head_depth_mm']['value']
    r = record['bbox_mm']['r_mm'][1]
    prof = [[-h - t, 0.0], [-h, 0.0], [-h, r], [-h - t, r]]
    return dict(record, bbox_mm={'x_mm': [-h - t, -h], 'r_mm': [0.0, r]},
                geometry={'kind': 'revolve', 'profile_axes': ['x', 'r'],
                          'profile_rz_mm': prof})


def dished_context(module_name, context, record):
    """Modülün göreceği bağlam (S02 kaydı modülün diliyle)."""
    if module_name in ('part_igniter', 'part_retention',
                       'part_flange_joint'):
        parts = [_plate_at_pole(p) if p['id'] == 'S02' else p
                 for p in context['parts']]
        return dict(context, parts=parts,
                    forward_closure_joint='retaining_ring')
    return context


def welded_retention(motor_data, motor_type, record):
    """Segman modülünün yerine: kaynaklı ön birleşim ve kaynağın emniyeti.

    Alın kaynağının kesiti kubbenin ağzındaki ettir: eksenel gerilme
    ``p·a² / ((a + t)² − a²)``. Kaynak verimi 1'dir (UG-32(d) bağıntısının
    kabulüyle aynı: tam nüfuziyetli, tam radyografili dikiş).
    """
    from hrma.analysis import part_retention as pr
    led = pr.Ledger(motor_type, pr.SOURCES, pr.LAYOUT_RULES, pr.GENERATOR_ID)
    p_bar, _a = pr.lookup(motor_data, pr.PRESSURE_FIELDS)
    sf, _b = pr.lookup(motor_data, pr.SF_FIELDS)
    sy, _c = pr.lookup(motor_data, pr.HEAD_YIELD_FIELDS)
    t = record['dims']['thickness_mm']['value']
    a = 2.0 * record['dims']['head_depth_mm']['value']
    ger = (None if p_bar is None else
           p_bar / 10.0 * a * a / ((a + t) ** 2 - a * a))
    emniyet = None if not ger or sy is None else sy / ger
    led.checks['forward_closure_joint'] = {
        'type': 'butt_weld',
        'reason': 'the dished closure is welded to the case tube',
        'target_safety_factor': sf, 'design_pressure_bar': p_bar,
        'separating_force_n': (None if p_bar is None else
                               p_bar / 10.0 * math.pi * a * a),
        'weld_axial_stress_mpa': ger,
        'safety_factors': {'butt_weld_axial': emniyet},
        'minimum_safety_factor': emniyet, 'weld_efficiency': 1.0,
        'ok': (None if emniyet is None or sf is None else
               emniyet >= sf * (1.0 - 1e-9)),
        'not_checked': ['weld distortion', 'heat-affected zone strength',
                        'discontinuity stress at the head-to-tube junction']}
    for pid, name, group, role, cls in pr._ROWS['solid']:
        led.skip(pid, name, group, role, cls, 'not_applicable',
                 'the dished forward closure is butt-welded to the case '
                 'tube, so there is no retaining ring, end ring or forward '
                 'O-ring; choose the flat closure for a removable one')
    return led.result()


def _lined_dome(insulation, record):
    """Ön yalıtım: disk yerine kubbenin iç yüzünü izleyen kabuk + bilezik."""
    from hrma.analysis import part_insulation as pi
    t = insulation['dims']['thickness_mm']['value']
    a = 2.0 * record['dims']['head_depth_mm']['value']
    if not t < 0.225 * a:            # iç yüzün en küçük eğrilik yarıçapı a/4
        return None, pi.make_not_modelled(
            'S08a', 'fit_failed', f'a {t:.3g} mm liner cannot follow the '
            f'knuckle of the dished closure (radius {a / 4.0:.3g} mm)',
            missing_inputs=['closure_type (flat)'])
    x1 = insulation['bbox_mm']['x_mm'][1]
    dis = _arc(a, t, 0.0, CLOSURE_ARC_SAMPLES)[::-1]
    ic = _arc(a, t, -t, CLOSURE_ARC_SAMPLES)
    prof = [tuple(p) for p in dis] + [(x1, a), (x1, a - t)] + [
        tuple(p) for p in ic]
    yeni = pi.make_part(
        'S08a', prof, insulation['dims'], material=insulation['material'],
        declared=['lines the inside of the dished closure at constant '
                  'thickness, then a sleeve on the case bore up to the '
                  'grain'] + [d for d in insulation['declared']
                              if not d.startswith('disc on the closure')])
    return dict(insulation, **{k: yeni[k] for k in (
        'geometry', 'declared', 'face_tags', 'bbox_mm', 'volume_mm3')}), None


def dished_result(module_name, result, record):
    """Modül çıktısından bombeli kapağa uymayanı çıkarır ya da uyarlar."""
    parts, eksik = [], [n for n in result.get('not_modelled') or ()
                        if n['id'] not in _FORWARD_JOINT_PARTS]
    checks = dict(result.get('checks') or {})
    for p in result.get('parts') or ():
        if p['id'] in _FORWARD_JOINT_PARTS or (
                p['id'].startswith('S14-fwd')) or (
                p['id'] == 'S02' and module_name != 'plan'):
            checks.pop(p['id'], None)
            continue
        if p['id'] == 'S08a':
            p, yok = _lined_dome(p, record)
            if p is None:
                eksik.append(yok)
                continue
        parts.append(p)
    if module_name == 'part_igniter' and 'S12_closure_opening' in checks:
        checks['S12_closure_opening'] = dict(
            checks['S12_closure_opening'],
            closure_thickness_with_opening_mm=None,
            reason='the dished closure was sized without the igniter '
                   'opening at its pole; the opening needs a reinforcing '
                   'boss (UG-37 area replacement), which is not sized')
    return dict(result, parts=parts, not_modelled=eksik, checks=checks)


def hold_by_weld(report, plan):
    """Eksenel tutma raporuna alın kaynağını ekler (iki yönde tutar)."""
    kaynakli = {p['id']: p['joins'] for p in plan['parts']
                if p.get('joint_method') == 'butt_weld'}
    if not kaynakli:
        return report
    parts = {k: dict(v) for k, v in report['parts'].items()}
    for pid, taban in kaynakli.items():
        for yon in ('+x', '-x'):
            parts[pid][yon] = list(parts[pid].get(yon) or ()) + [
                {'method': 'butt_weld', 'to': taban}]
    acik = [u for u in report['unheld'] if u[0] not in kaynakli]
    return dict(report, ok=not acik, unheld=acik, parts=parts,
                bond_only=[u for u in report['bond_only']
                           if u[0] not in kaynakli])
