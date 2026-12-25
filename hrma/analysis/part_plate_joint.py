"""Enjektör plakasının (L01) kenar bağı: oksitleyici kubbesine köşe kaynağı.

3.1.0 (Y2, 25 Ara 2026). Plaka oda deliğine geçme oturur ve hiçbir parçaya
bağlı değildi: enjektör düşümü onu odaya iter (+x), oda basıncı da besleme
kesilince öne iter (-x). İkisini de bu kaynak taşır.

Neden kubbeye kaynak
--------------------
* Plakanın ön yüzü ile kubbenin iç yüzü kubbe ağzında (``x = 0, r = R``) dik
  köşe yapar: başka hiçbir parça değişmez.
* İki parça aynı malzemedendir (``head_material``) ve soğuk taraftadır. Oda
  cidarına kaynak bakır astarın düşük dayanımıyla boyutlanırdı ve plakanın
  çevre galerisini keserdi; plaka kenarını flanşların arasında sıkmak soğutma
  kanallarının ağzını keserdi.
* Kesintisiz dikiş oksitleyiciyi plakanın çevre aralığından (yakıt galerisi)
  ayırır; orada başka conta yoktur.

Yük yolu: +x yönünde plaka -> kaynak -> kubbe ağzı -> oda flanşının yüzü
(basma); -x yönünde plaka -> kaynak -> kubbe -> kubbe flanşı -> cıvatalar.

Hesap
-----
* Yük: plakanın kendi yük hâlleri (``safety.load_cases``) x ``pi R²`` (+x) ve
  oda basıncı x ``pi R²`` (-x; besleme tarafı boş, en kötü hâl).
* Ayak: ``part_retention.weld_capacity_n`` (boğaz kesmesi, NASA SP-125 kaynak
  verimi 0,75), dikişin en küçük boğaz çapında. Bu, ASME VIII-1 UW-18'in ayak
  alanı x 0,55 S kuralından temkinlidir (0,306 h ⟷ 0,55 h); o yol sınamadadır.
* Çevre galerisi plakanın ön yüzünün altını oyuyorsa yük ince ön metalden
  geçer: o metal ile üstündeki kaynak metali birlikte konsol gibi denetlenir;
  yetmezse ayak oyuğun ötesindeki dolu metale kadar büyür.

Modellenmeyen: ısıl genleşme farkı, yorulma, kenar dönmesinin dikiş köküne
verdiği eğilme ve kaynağın erişimi (kapalı kubbenin içindedir). Kullanıcıya
görünen metinler İngilizce'dir.
"""

import copy
import math

from hrma.analysis import part_retention as pr

__all__ = ['size_edge_weld', 'without_dome', 'PLATE_WELD_ID', 'SOURCES']

PLATE_WELD_ID = 'L01-weld'
CHECK_ID = 'L01_edge_joint'
FUNCTION = 'hrma.analysis.part_plate_joint.size_edge_weld'
#: Kordonun ucu ile plakanın ön yüzündeki komşu ağız ya da galeri kapağı
#: arasında bırakılan boşluk [mm] (yerleşim payı, yük hesabına girmez).
CLEARANCE_MM = 0.5
#: Eşit olmayan ayakların en büyük oranı (yerleşim kuralı; kaynağı yok).
MAX_LEG_RATIO = 3.0
REVERSED = 'reversed'
SOURCES = {
    'method:plate_edge_weld': {
        'kind': 'solver',
        'text': 'plate edge weld: throat shear F/(0.707 h pi D) <= 0.75 x '
                '0.577 sigma_y/SF at the smallest throat diameter; F = face '
                'pressure x plate area, '
                'toward the chamber for the plate load cases and toward the '
                'dome for chamber pressure against an empty dome. The metal '
                'over a rim fuel gallery, weld included, is checked as a '
                'cantilever (bending and shear, von Mises)',
        'citation': 'force balance on the plate; weld efficiency: NASA '
                    'SP-125 sample calculation 9-2, p. 364',
        'page': '364', 'confidence': 'text_read'}}


def _weld_yield_mpa(plate, dome):
    """Dikişin akma dayanımı [MPa]: iki parçanın zayıf olanı, kubbenin tasarım
    sıcaklığında. Dikiş plakanın sıcak yüzünde değil, oksitleyicinin ıslattığı
    ön yüzündedir; kubbe de aynı sıcaklıkla boyutlanır (``part_manifold``)."""
    from hrma.analysis.part_manifold import ROOM_TEMPERATURE_K, strength
    from hrma.data.materials_db import get_material
    return min([strength(get_material(p['material']['key']),
                         ROOM_TEMPERATURE_K)[0] / 1e6 for p in (plate, dome)]
               + [dome['safety']['yield_strength_MPa']]), ROOM_TEMPERATURE_K


def _rim_groove(plate, R):
    """``(radyal derinlik, önündeki metal)``: plakanın çevresine açılan yakıt
    kanalı; yoksa ``(0, 0)``."""
    g = plate.get('fuel_gallery') or {}
    cevre = [a for a, b in g.get('grooves_r_mm') or () if b >= R - 1e-6]
    return (R - min(cevre), g['x_mm'][0]) if cevre else (0.0, 0.0)


def _free_face_radius(plate, R):
    """Ön yüzde kaynağın inebileceği en küçük yarıçap [mm]: galeri kapakları
    ve oksitleyici havşaları bunun içinde kalır."""
    uc = [plate['bbox_mm']['r_mm'][0]]
    uc += [b for a, b in (plate.get('fuel_gallery') or {}).get(
        'grooves_r_mm') or () if b < R - 1e-6]
    geo = plate.get('geometry') or {}
    t = plate['bbox_mm']['x_mm'][1] - plate['bbox_mm']['x_mm'][0]
    havsa = next((f for f in geo.get('features') or plate.get('features')
                  or () if f.get('op') == 'counterbore'), None)
    boy = t - havsa['depth_mm'] if havsa else t
    oran = havsa['d_ratio'] if havsa else 1.0
    kor = (havsa or {}).get('blind_start_mm') or {}
    for h in geo.get('holes') or ():
        if h.get('circuit') == 'bore' or h.get('circuit') in kor:
            continue                    # ön yüze açılmaz
        eg = math.radians(h.get('incline_deg') or 0.0)
        uc.append(h['ring_r_mm'] + boy * math.tan(eg)
                  + oran * h['d_mm'] / 2.0 / math.cos(eg))
    return max(uc) + CLEARANCE_MM


def _dome_wall(dome, R):
    """Kubbenin iç yüzü, ağızdan öne doğru: ``[(x, r)]`` (azalan x)."""
    pts = pr.profile_points(dome['geometry'])
    dis = set(pr._outer_chain(pts))
    ic = sorted((p for p in pts if p not in dis or abs(p[1] - R) <= 1e-6
                 and abs(p[0]) <= 1e-6), reverse=True)
    out = [(0.0, R)]
    for x, r in ic:
        if x < out[-1][0] - 1e-9 and r <= out[-1][1] + 1e-9:
            out.append((x, r))
    return out


def _wall_radius(duvar, x):
    for (xa, ra), (xb, rb) in zip(duvar, duvar[1:]):
        if xb <= x <= xa:
            return ra + (rb - ra) * (xa - x) / (xa - xb)
    return None


def _bead(duvar, R, a, b):
    """Kordonun [x, r] kesiti: plaka yüzünde ``a``, kubbe yüzünde x = -b'ye
    kadar. Kubbe yüzü içeri kıvrıldığı için iki yüzün arası 90 dereceden
    dardır; boğaz dik köşedeki ``a b / sqrt(a² + b²)``den küçük değildir."""
    from shapely.geometry import Polygon
    r_uc = _wall_radius(duvar, -b)
    if r_uc is None:
        return None
    ara = [q for q in duvar if -b + 1e-6 < q[0] < -1e-9]
    kesit = [[0.0, R - a], [0.0, R]] + [list(q) for q in ara] + [[-b, r_uc]]
    return kesit if Polygon(kesit).is_valid else None


def _legs(R, a_max, b_max):
    """Denenecek ayak çiftleri ``(plakada, kubbede)``: önce yere sığan eşit
    ayaklar, sonra yerin izin verdiği eşit olmayanlar (küçük kesitten büyüğe),
    en son, yalnız gereken ölçüyü söylemek için, sığmayan eşit ayaklar."""
    adim, h0 = pr.THICKNESS_STEP_MM, pr.MIN_FILLET_LEG_MM
    tum = [round(h0 + i * adim, 6) for i in range(
        max(0, int((R / 2.0 - h0) / adim)) + 1)]
    esit = min(a_max, b_max)
    yield from ((h, h) for h in tum if h <= esit)
    yield from sorted(
        ((a, b) for a in tum for b in tum if a != b and a <= a_max
         and b <= b_max and max(a, b) <= MAX_LEG_RATIO * min(a, b)),
        key=lambda q: (q[0] * q[1], q))
    yield from ((h, h) for h in tum if h > esit)


def _loads(plate, chamber_pressure_bar):
    """``{ad: (yön, bar, hedef)}``: plakanın yük hâlleri (+x) ve oda basıncı
    boş kubbeye karşı (-x)."""
    durum = plate['safety']['load_cases']
    out = {ad: ('+x', c['load_bar'], c['target'])
           for ad, c in durum.items()}
    out[REVERSED] = ('-x', chamber_pressure_bar,
                     max(c['target'] for c in durum.values()))
    return out


def _evaluate(a, b, R, u, kapak, durumlar, sy):
    """Plakada ``a``, kubbede ``b`` ayağıyla bütün yük hâlleri; emniyetler
    akmaya göredir."""
    out = {}
    bogaz = a * b / math.hypot(a, b)
    D = 2.0 * R - a                     # eşit ayakta boğazın iç ucu
    for ad, (yon, bar, hedef) in durumlar.items():
        F = bar / 10.0 * math.pi * R ** 2
        v = F / (2.0 * math.pi * R)     # birim çevreye düşen kuvvet
        sf = {'throat_shear': pr.weld_capacity_n(
            bogaz * math.sqrt(2.0), D, sy) / F}
        if u:
            # Galerinin üstündeki köprü (ön metal + üstündeki kaynak metali):
            # kökü r = R - u, yükü kubbe yüzünde (kol u). Kubbenin köprüyü
            # döndürmeye karşı tutması sayılmaz (temkinli konsol).
            H = kapak + b * max(1.0 - u / a, 0.0)
            sf['bridge_over_rim_gallery'] = pr.WELD_EFFICIENCY * sy \
                / math.hypot(6.0 * v * u / H ** 2, math.sqrt(3.0) * v / H)
        en = min(sf, key=sf.get)
        out[ad] = {'direction': yon, 'pressure_bar': bar, 'force_n': F,
                   'throat_shear_mpa': F / (bogaz * math.pi * D),
                   'safety_factors': sf, 'safety_factor': sf[en],
                   'governing': en, 'target': hedef,
                   'ok': sf[en] >= hedef * (1.0 - 1e-9)}
    return out


def without_dome(plate, reason):
    """Kubbesi olmayan baş taraf: ``(None, denetim, eksik)``."""
    return None, *_refusal(
        plate, 'the weld that holds the injector plate joins it to the '
        'oxidizer dome, and the dome is not drawn'
        + (f' ({reason})' if reason else ''), 'calc_not_available', ['L02'])


def _refusal(plate, reason, code, fields):
    return ({CHECK_ID: {'ok': False, 'reason_code': code, 'reason': reason}},
            {**{k: plate.get(k) for k in ('group', 'role', 'class')},
             'id': PLATE_WELD_ID, 'catalog_id': plate.get('catalog_id'),
             'name': 'injector_plate_weld', 'kind': 'not_modelled',
             'reason_code': code, 'reason': reason,
             'fields_looked_for': list(fields)})


def size_edge_weld(plate, dome, chamber_pressure_bar, joint=None):
    """Plakanın kenar kaynağı: ``(kayıt | None, denetim, eksik | None)``.

    ``plate``, ``dome``: L01 ve L02 kayıtları. ``joint``: baş birleşimin
    denetim kaydı (``checks.joints.head_end``); -x yükünü cıvatalar taşır."""
    R = plate['bbox_mm']['r_mm'][1]
    pc = pr.positive(chamber_pressure_bar)
    if pc is None:
        return None, *_refusal(plate, 'the chamber pressure is not published',
                               'input_required', ['chamber_pressure'])
    duvar = _dome_wall(dome, R)
    agiz = min(r for x, r in pr.profile_points(dome['geometry'])
               if abs(x) <= 1e-6)
    if abs(plate['bbox_mm']['x_mm'][0]) > 1e-6 or abs(agiz - R) > 1e-3:
        return None, *_refusal(
            plate, f'the plate (r = {R:.2f} mm) and the mouth of the dome '
            f'(r = {agiz:.2f} mm) do not meet in a corner', 'fit_failed',
            ['L02'])
    sy, T = _weld_yield_mpa(plate, dome)
    durumlar = _loads(plate, pc)
    u, kapak = _rim_groove(plate, R)
    r_min = _free_face_radius(plate, R)
    from hrma.export.dome_flange_fit import inlet_reach_mm
    giris = inlet_reach_mm(dome) or 0.0
    # Yer: plakada kapak ve havşalara, kubbede girişlere kadar.
    a_max = R - r_min
    b_max = max((-x for x, r in duvar if r >= giris), default=0.0)
    secim = gerek = None
    for a, b in _legs(R, a_max, b_max):
        y = _evaluate(a, b, R, u, kapak, durumlar, sy)
        if not all(c['ok'] for c in y.values()):
            continue
        gerek = gerek or (a if a == b else None)
        kesit = _bead(duvar, R, a, b)
        if kesit and a <= a_max and b <= b_max:
            secim = (a, b, y, kesit)
            break
    if secim is None:
        return None, *_refusal(
            plate, (f'the plate edge needs a {gerek:.1f} mm weld leg'
                    if gerek else 'no weld leg up to half the plate radius '
                    'carries the plate load')
            + ', and the corner between the plate and the dome has room for '
            f'{max(a_max, 0.0):.1f} mm on the plate and {b_max:.1f} mm on the '
            'dome (gallery covers, oxidizer orifices and dome inlets stay '
            'clear); a stronger injector material needs a smaller weld',
            'fit_failed', ['chamber_pressure', 'injector_material'])
    a, b, y, kesit = secim
    en = min(y, key=lambda a: y[a]['safety_factor'] / y[a]['target'])
    from hrma.export.assembly_details import _record
    c = y[en]
    ters = y[REVERSED]['force_n']
    cekme = pr.positive((joint or {}).get('separating_force_n'))
    rec = _record(
        PLATE_WELD_ID, 'injector_plate_weld', plate, {
            'kind': 'weld_bead', 'between': [plate['id'], dome['id']],
            'type': 'fillet', 'throat_mm': a * b / math.hypot(a, b),
            'profile_axes': ['x', 'r'], 'profile_rz_mm': kesit,
            'edge_tags': []},
        {ad: {'value': v, 'source': {
            'kind': 'solver', 'function': FUNCTION,
            'kunye_id': 'method:plate_edge_weld',
            'basis': f"{en} case governs: {c['force_n'] / 1e3:.4g} kN toward "
                     + ('the chamber' if c['direction'] == '+x'
                        else 'the dome')
                     + f"; next {pr.THICKNESS_STEP_MM:g} mm step, at least "
                     f'{pr.MIN_FILLET_LEG_MM:g} mm'}}
         for ad, v in ((('leg_mm', a),) if a == b else (
             ('plate_leg_mm', a), ('dome_leg_mm', b)))},
        kesit, [
            'continuous fillet weld between the front face of the injector '
            'plate and the inside of the oxidizer dome; it holds the plate in '
            'both directions and separates the oxidizer from the gap around '
            'the plate',
            'the weld lies inside the closed dome: access for the weld is not '
            'checked (from the chamber-side joint face or through the inlet '
            'bores)',
            'thermal growth, fatigue and the bending from the rotation of the '
            'plate edge are not modelled'],
        joins=dome['id'], joint_method='fillet_weld', load_bearing=True)
    rec['material'] = copy.deepcopy(plate.get('material'))
    rec['safety'] = {'safety_factor': c['safety_factor'],
                     'target_safety_factor': c['target'],
                     'governing_case': en, 'load_cases': y,
                     'yield_strength_MPa': sy, 'temperature_K': T,
                     'ok': all(q['ok'] for q in y.values())}
    denetim = {
        'ok': rec['safety']['ok'] and (cekme is None or cekme >= ters),
        'method': 'fillet_weld', 'between': [plate['id'], dome['id']],
        'plate_leg_mm': a, 'dome_leg_mm': b,
        'governing_case': en, 'load_cases': y,
        'yield_strength_MPa': sy, 'temperature_K': T,
        'safety_factor': c['safety_factor'], 'target': c['target'],
        'rim_groove_depth_mm': u or None,
        'load_path': {
            '+x': 'plate, weld, dome rim, face of the chamber flange',
            '-x': 'plate, weld, dome, dome flange, bolts'},
        'reversed_force_n': ters, 'joint_separating_force_n': cekme}
    return rec, {CHECK_ID: denetim}, None
